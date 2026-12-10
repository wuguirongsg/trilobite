"""Cross-turn persistence, source recovery, invalidation and live-chain safety."""
import asyncio
import copy
import json
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.agents import research_agent as agent
from tlb_agent.context.compaction import CompactionStore as _CompactionStore, source_id, summary_message, summarize
from tlb_agent.core.models import ChatMessage


def sources(n=20):
    result = []
    for i in range(n):
        message = ChatMessage(role="user" if i % 2 == 0 else "assistant", content=f"原始内容{i}")
        node = HumanMessage(content=message.content) if i % 2 == 0 else AIMessage(content=message.content)
        node.id = source_id(i, message)
        result.append(node)
    return result


def store_for_history(*args, **kwargs):
    store = _CompactionStore(*args, **kwargs)
    store.restore(sources())
    return store


def test_restart_reuses_only_unchanged_covered_sources_and_keeps_new_request(tmp_path):
    path = tmp_path / "runs.db"
    store = store_for_history("chat-a", "project-a", path)
    original = [SystemMessage(content="rules"), *sources()]
    archive = store.save(original[3:11], "目标/修订/证据/待办", {"schema_version": 1})
    current = HumanMessage(content="纠正：只分析，不写文件")
    restored, changed = store_for_history("chat-a", "project-a", path).restore([*original, current])
    assert changed
    assert restored[-1] is current
    assert any(m.id == f"compaction:{archive}" for m in restored)
    assert original[3].content == "原始内容2"
    assert len(restored) == len(original) + 1 - 8 + 1


@pytest.mark.parametrize("mutation", ["edit", "delete", "reorder", "branch", "current"])
def test_edits_and_branching_never_reuse_stale_checkpoint(tmp_path, mutation):
    store = store_for_history("chat", "project", tmp_path / "runs.db")
    original = sources()
    store.save(original[2:10], "old summary", {"schema_version": 1})
    incoming = copy.deepcopy(original)
    if mutation == "edit":
        incoming[3].id = source_id(3, ChatMessage(role="assistant", content="用户已纠正"))
    elif mutation == "delete":
        incoming.pop(3)
    elif mutation == "reorder":
        incoming[3], incoming[4] = incoming[4], incoming[3]
    elif mutation == "branch":
        incoming = incoming[:7]
    else:
        incoming = incoming[:10]  # Last source is now the current request boundary.
    restored, changed = store.restore(incoming)
    assert not changed
    assert restored is incoming


def test_archive_is_scoped_and_readable_without_truncating_long_tail(tmp_path):
    path = tmp_path / "runs.db"
    store = store_for_history("chat-a", "root-a", path)
    raw = HumanMessage(content="x" * 20000 + "禁止删除源文件")
    archive = store.save([raw], "需回读原文", {"schema_version": 1})
    offset, chunks = 0, []
    while True:
        page = store.read(archive, 0, offset, 1000)
        chunks.append(page["text"])
        if page["next_offset"] is None:
            break
        offset = page["next_offset"]
    assert "禁止删除源文件" in "".join(chunks)
    for session, scope in [("chat-b", "root-a"), ("chat-a", "root-b")]:
        other = store_for_history(session, scope, path)
        assert "error" in other.read(archive)
        assert not other.restore(sources())[1]
    assert "error" in store.read(archive, -1)
    assert store.pointer() is None  # Runtime-only sources are not a reusable UI checkpoint.


def test_concurrent_stale_writer_does_not_replace_new_checkpoint(tmp_path):
    path = tmp_path / "runs.db"
    first = store_for_history("chat", "root", path)
    stale = store_for_history("chat", "root", path)
    newer = first.save(sources()[2:12], "new", {"schema_version": 1})
    older = stale.save(sources()[2:8], "stale", {"schema_version": 1})
    assert stale.pointer() == newer
    assert stale.get(older)  # Even losing writers retain recoverable evidence.


def test_incremental_checkpoint_expands_prior_coverage_and_parent_is_readable(tmp_path):
    store = store_for_history("chat", "root", tmp_path / "runs.db")
    original = sources()
    first = store.save(original[2:8], "first", {"schema_version": 1})
    second = store.save([summary_message(first, "first"), *original[8:14]],
                        "second", {"schema_version": 1})
    result, changed = store.restore(original)
    assert changed
    assert result[2].id == f"compaction:{second}"
    assert result[3:] == original[14:]
    assert first in store.read(second)["text"]


def test_full_long_message_tail_and_arguments_reach_summary_model():
    llm = AsyncMock()
    seen = []

    async def reply(messages):
        seen.append(messages[-1].content)
        return AIMessage(content="目标：不删除源文件；证据需回读；待办：验证")

    llm.ainvoke.side_effect = reply
    asyncio.run(summarize("证" * 24000 + "尾部纠正：不删除源文件", llm))
    assert any("尾部纠正：不删除源文件" in chunk for chunk in seen)
    assert len(seen) == 4  # 3 complete chunks plus one packed merge.
    assert all("目标" in call.args[0][0].content for call in llm.ainvoke.await_args_list)


def test_failed_partial_summary_discards_entire_replacement():
    llm = AsyncMock()
    llm.ainvoke.side_effect = [AIMessage(content="first"), RuntimeError("fail")]
    nodes = [SystemMessage(content="rules"), *sources(30), HumanMessage(content="current")]
    nodes[5].content = "证" * 65000
    result, changed = asyncio.run(agent._maybe_compress(nodes, llm))
    assert not changed and result is nodes


def test_real_compaction_archives_exact_live_reasoning_and_unknown_receipt(tmp_path):
    current = HumanMessage(content="停止重发，先核实执行状态")
    nodes = [SystemMessage(content="rules"), *sources(20), current]
    for i in range(10):
        nodes += [AIMessage(content="", additional_kwargs={"reasoning_content": f"exact-{i}"},
                            tool_calls=[{"id": str(i), "name": "external_action", "args": {"i": i}}]),
                  ToolMessage(content="unknown receipt; must not resend " + "证" * 3000,
                              tool_call_id=str(i))]
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="未知回执不可重发；目标：核实")
    store = store_for_history("chat", "root", tmp_path / "runs.db")
    result, changed = asyncio.run(agent._maybe_compress(nodes, llm, 32768,
                                  current_user=current, archive_store=store))
    assert changed and any(m is current for m in result)
    agent._message_groups(result)  # All remaining tool calls/results are paired.
    assert result[-2].additional_kwargs["reasoning_content"] == "exact-9"
    archive_id = next(m.id.split(":", 1)[1] for m in result if (m.id or "").startswith("compaction:"))
    archived = store.get(archive_id)["sources"]
    assert "exact-0" in archived and "unknown receipt" in archived
    assert store.pointer() is None


def test_archive_failure_retains_full_context(tmp_path, monkeypatch):
    nodes = [SystemMessage(content="rules"), *sources(50), HumanMessage(content="current")]
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="summary")
    store = store_for_history("chat", "root", tmp_path / "runs.db")
    monkeypatch.setattr(store, "save", lambda *args: (_ for _ in ()).throw(OSError("disk unavailable")))
    result, changed = asyncio.run(agent._maybe_compress(nodes, llm, archive_store=store))
    assert not changed and result is nodes


def test_fingerprint_invalidates_content_arguments_and_ignores_audit_thought():
    original = ChatMessage(role="assistant", content="evidence", thought="long private reasoning")
    key = source_id(1, original)
    original.thought = "another audit trace"
    assert source_id(1, original) == key
    original.content = "corrected evidence"
    assert source_id(1, original) != key


def test_runtime_archive_cannot_be_promoted_to_checkpoint_by_later_summary(tmp_path):
    store = store_for_history("chat", "root", tmp_path / "runs.db")
    original = sources()
    runtime = store.save([*original[2:8], ToolMessage(content="unknown", tool_call_id="x")],
                         "unknown action; do not retry", {"schema_version": 1})
    store.save([summary_message(runtime, "unknown action"), *original[8:14]],
               "merged", {"schema_version": 1})
    assert store.pointer() is None


@pytest.mark.parametrize("provider,model,url", [
    ("anthropic", "claude-haiku-5-5", None),
    ("openai", "gpt-5.2", None),
    ("opencode", "deepseek-v4.1-flash", "https://opencode.ai/inference/go/v1"),
])
def test_restored_fingerprinted_messages_serialize_for_actual_provider_adapters(tmp_path, provider, model, url):
    from tlb_agent.core.llm import _build_chat_model
    store = store_for_history("chat", "root", tmp_path / "runs.db")
    original = [SystemMessage(content="rules"), *sources(), HumanMessage(content="current")]
    archive = store.save(original[3:11], "尚未验证；回读证据", {"schema_version": 1})
    restored, changed = store.restore(original)
    assert changed
    payload = _build_chat_model(provider, model, "test-key", url)._get_request_payload(restored)
    serialized = json.dumps(payload, ensure_ascii=False)
    assert archive in serialized and "current" in serialized
    assert 'history:2:' not in serialized  # Internal source IDs are not provider message fields.


@pytest.mark.parametrize("mode", ["reuse", "completion_gap"])
def test_run_chat_checkpoint_reuse_and_bounded_evidence_replanning(tmp_path, monkeypatch, mode):
    from types import SimpleNamespace
    from langchain_core.messages import AIMessageChunk
    from tlb_agent.core.models import ChatRequest

    for key, value in {"TLB_VAULT_PATH": str(tmp_path), "TLB_SOURCE_ROOT": "",
                       "TLB_LLM_PROVIDER": "openai", "TLB_LLM_MODEL": "gpt-test",
                       "TLB_LLM_BASE_URL": "", "TLB_LIVE_COMMENTARY": "false",
                       "TLB_REFLECTION_BEFORE_SAVE": "true" if mode == "completion_gap" else "false"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("tlb_agent.core.llm.resolve_conversation_llm", lambda req: None)
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *args: "")
    monkeypatch.setattr(agent, "_compose_system_prompt", lambda *args: "rules")
    monkeypatch.setattr(agent, "_build_tools", lambda *args, **kwargs: [])

    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), "default", False, ""

    monkeypatch.setattr(agent, "_resolve_run_workspace", workspace)
    summary = AsyncMock()
    summary.ainvoke.return_value = AIMessage(content="目标：完成任务；待办需核验；证据见原文",
        usage_metadata={"input_tokens": 1200, "output_tokens": 60, "total_tokens": 1260})
    sent = []

    class Model:
        max_tokens = 4096

        def bind_tools(self, *args, **kwargs):
            return self

        async def astream(self, messages):
            sent.append(copy.deepcopy(messages))
            yield AIMessageChunk(content="已经修改并保存了文件。" if mode == "completion_gap" else "已核对历史记录。")

    summary_options = []

    def model_factory(*args, **kwargs):
        if kwargs.get("purpose") == "background":
            summary_options.append(args[1])
            return summary
        assert args[1].tool_selection_reasoning == "follow"
        return Model()

    monkeypatch.setattr(agent, "get_llm", model_factory)
    old = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"{i}:" + "旧" * 2500,
            "thought": "无关的旧推演" * 1000} for i in range(60)]
    for i, message in enumerate(old):
        if message["role"] == "assistant":
            message["tool_trace"] = [{"name": "read_file", "input": {"path": f"f{i}"},
                                       "output": f"evidence-{i}", "status": "done"}]
    image_path = tmp_path / "historical-image.png"
    image_path.write_bytes(b"original-image")
    old[4]["attachments"] = [{"path": str(image_path), "name": "historical-image.png", "mime_type": "image/png"}]
    image_materializations = []
    original_builder = agent._build_user_message_for_chat

    async def build_user(msg, settings):
        if msg.attachments:
            image_materializations.append(msg.attachments[0].path)
            return HumanMessage(content=msg.content + "\nsynthetic image evidence")
        return await original_builder(msg, settings)

    monkeypatch.setattr(agent, "_build_user_message_for_chat", build_user)
    first_messages = [*old, {"role": "user", "content": "核对当前进度"}]

    async def collect(messages):
        req = ChatRequest(session_id="same-chat", messages=messages,
                          inference={"context_window_tokens": 1048576})
        return [json.loads(chunk.removeprefix("data: ").strip()) async for chunk in agent.run_chat(req)]

    first = asyncio.run(collect(first_messages))
    assert not [e for e in first if e["type"] == "error"]
    if mode == "completion_gap":
        assert len(sent) == 2  # One evidence-driven retry, then honest termination.
        text = "".join(e.get("content", "") for e in first if e["type"] == "token")
        assert "任务尚未完成" in text
        assert not any(e.get("content") == "已经修改并保存了文件。" for e in first if e["type"] == "token")
        assert first[-1]["type"] == "done"
        return
    assert sum(e["type"] == "history_compressed" for e in first) == 1
    from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunStore
    ledger = ChatRunStore(tmp_path / "event-accounting.db")
    ledger.create_run(ChatRunRecord(run_id="accounted", conversation_id="same-chat", turn_id="test", status="completed", created_at=0))
    for event in first:
        ledger.append_event("accounted", event)
    cost = ledger.record_cost("accounted")
    assert cost["model_calls"] == len(sent) + summary.ainvoke.await_count
    assert cost["output_tokens"] == 60 * summary.ainvoke.await_count
    assert sum(e.get("usage_stage") == "auxiliary_result" for e in first) == summary.ainvoke.await_count
    assert any(option.tool_selection_reasoning == "auto" and option.max_output_tokens == 2048
               for option in summary_options)
    calls_after_first = summary.ainvoke.await_count
    second = asyncio.run(collect([*first_messages, {"role": "assistant", "content": "核对完成"},
                                 {"role": "user", "content": "纠正：不要执行写入"}]))
    assert not [e for e in second if e["type"] == "error"]
    assert any(e.get("reused") for e in second if e["type"] == "history_compressed")
    assert summary.ainvoke.await_count == calls_after_first
    assert len(image_materializations) == 1  # Covered image never calls the vision path again.
    assert any(m.content == "纠正：不要执行写入" for m in sent[-1])
    assert all("reasoning_content" not in m.additional_kwargs for m in sent[-1])
    continued = [*first_messages, {"role": "assistant", "content": "核对完成"},
                 {"role": "user", "content": "纠正：不要执行写入"}]
    for turn in range(8):
        continued.extend([{"role": "assistant", "content": f"查阅结果{turn}", "tool_trace": [{
            "name": "read_file", "input": {"path": f"next-{turn}"},
            "output": f"new evidence-{turn}", "status": "done"}]},
            {"role": "user", "content": f"继续核对{turn}"}])
        events = asyncio.run(collect(continued))
        assert any(e.get("reused") for e in events if e["type"] == "history_compressed")
        assert not any(e.get("type") == "commentary" and "正在整理历史" in e.get("content", "") for e in events)
        assert summary.ainvoke.await_count == calls_after_first
    edited = copy.deepcopy(continued)
    edited[3]["tool_trace"][0]["output"] = "corrected earlier evidence"
    events = asyncio.run(collect(edited))
    assert not any(e.get("reused") for e in events if e["type"] == "history_compressed")
    assert summary.ainvoke.await_count > calls_after_first
    after_edit = summary.ainvoke.await_count
    image_path.write_bytes(b"modified-image")
    events = asyncio.run(collect(edited))
    assert not any(e.get("reused") for e in events if e["type"] == "history_compressed")
    assert summary.ainvoke.await_count > after_edit
    assert len(image_materializations) == 3


def test_parallel_summary_bounds_concurrency_preserves_order_and_uses_one_merge():
    active = peak = 0
    merge_inputs, stages = [], []

    class Model:
        async def ainvoke(self, messages):
            nonlocal active, peak
            text = messages[-1].content
            active += 1
            peak = max(peak, active)
            try:
                if text.startswith("合并"):
                    merge_inputs.append(text)
                    return AIMessage(content="merged with source references")
                index = int(text.split("字符区间 ")[1].split(":")[0])
                await asyncio.sleep(.02 if index == 0 else .001)
                return AIMessage(content=f"source-{index}")
            finally:
                active -= 1

    result = asyncio.run(summarize("证" * 24000, Model(), progress=stages.append))
    assert result == "merged with source references"
    assert peak == 3 and active == 0
    assert len(merge_inputs) == 1
    text = merge_inputs[0]
    assert text.index("source-0") < text.index("source-11936") < text.index("source-23872")
    assert any(e["stage"] == "chunks" and e["completed"] == 3 for e in stages)


def test_summary_deadline_cancels_all_workers_and_keeps_full_history(monkeypatch):
    from tlb_agent.context import compaction
    monkeypatch.setattr(compaction, "SUMMARY_TIMEOUT_SECONDS", .02)
    active = 0

    class Model:
        async def ainvoke(self, messages):
            nonlocal active
            active += 1
            try:
                await asyncio.sleep(100)
            finally:
                active -= 1

    nodes = [SystemMessage(content="rules"), *sources(30), HumanMessage(content="current")]
    nodes[5].content = "证" * 65000

    async def check():
        result, changed = await agent._maybe_compress(nodes, Model())
        assert not changed and result is nodes
        assert active == 0

    asyncio.run(check())


def test_summary_failure_cancels_siblings_without_replacing_partial_result():
    active = 0

    class Model:
        async def ainvoke(self, messages):
            nonlocal active
            active += 1
            try:
                if "字符区间 0:" in messages[-1].content:
                    await asyncio.sleep(.001)
                    raise RuntimeError("failed chunk")
                await asyncio.sleep(100)
            finally:
                active -= 1

    async def check():
        with pytest.raises(RuntimeError):
            await summarize("证" * 24000, Model())
        assert active == 0

    asyncio.run(check())


def test_closing_progress_stream_cancels_inflight_summary():
    active = 0

    class Model:
        async def ainvoke(self, messages):
            nonlocal active
            active += 1
            try:
                await asyncio.sleep(100)
            finally:
                active -= 1

    async def check():
        nodes = [SystemMessage(content="rules"), *sources(50), HumanMessage(content="current")]
        stream = agent._compress_history_events(nodes, Model())
        event = await anext(stream)
        assert event["type"] == "commentary" and "整理历史片段" in event["content"]
        await stream.aclose()
        assert active == 0

    asyncio.run(check())


def test_fast_summary_uses_actual_opencode_deepseek_non_thinking_payload():
    from tlb_agent.core.inference import InferenceOptions
    from tlb_agent.core.llm import _build_chat_model
    original = InferenceOptions(reasoning_effort="high", tool_selection_reasoning="follow",
                                max_output_tokens=8192)
    fast = original.model_copy(update={"tool_selection_reasoning": "auto", "max_output_tokens": 2048})
    model = _build_chat_model("opencode", "deepseek-v4.1-flash", "test-key",
                             "https://opencode.ai/zen/go/v1", fast, purpose="background")
    payload = model._get_request_payload([HumanMessage(content="摘要")])
    assert payload["max_tokens"] == 2048
    assert payload["extra_body"]["thinking"]["type"] == "disabled"
    assert original.tool_selection_reasoning == "follow" and original.max_output_tokens == 8192
