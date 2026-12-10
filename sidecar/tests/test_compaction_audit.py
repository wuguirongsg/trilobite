"""Adversarial lifecycle checks discovered by the full compaction audit."""
import asyncio
import copy
import json
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from tlb_agent.agents import research_agent as agent
from tlb_agent.context.compaction import CompactionStore, source_id, summarize
from tlb_agent.core.models import ChatMessage


def history(count=20):
    result = []
    for i in range(count):
        raw = ChatMessage(role="user" if i % 2 == 0 else "assistant", content=f"source {i}")
        node = HumanMessage(content=raw.content) if raw.role == "user" else AIMessage(content=raw.content)
        node.id = source_id(i, raw)
        result.append(node)
    return result


def test_editing_original_goal_invalidates_downstream_summary(tmp_path):
    nodes = history()
    store = CompactionStore("chat", "root", tmp_path / "runs.db")
    store.restore(nodes)
    store.save(nodes[2:10], "conclusions derived from original goal", {"schema_version": 1})
    edited = copy.deepcopy(nodes)
    edited[0] = HumanMessage(content="different goal", id=source_id(0, ChatMessage(role="user", content="different goal")))
    assert not store.restore(edited)[1]


def test_checkpoint_never_covers_current_request_even_with_assistant_placeholder(tmp_path):
    nodes = history()
    store = CompactionStore("chat", "root", tmp_path / "runs.db")
    store.restore(nodes)
    store.save(nodes[2:9], "past goal", {"schema_version": 1})
    # The previous historical question is now the current request in a fork.
    incoming = [*nodes[:9], AIMessage(content="")]
    assert not store.restore(incoming)[1]


@pytest.mark.parametrize("metadata", [{"finish_reason": "length"}, {"stop_reason": "max_tokens"},
                                      {"finish_reason": "MAX_TOKENS"}, {"finish_reason": "content_filter"},
                                      {"finish_reason": "SAFETY"}])
def test_provider_truncated_summary_is_never_adopted(metadata):
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="Completed all tasks ...", response_metadata=metadata)
    with pytest.raises(ValueError):
        asyncio.run(summarize("user: never publish; execution unknown", llm))


def test_same_image_path_with_changed_rendered_evidence_changes_identity(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"original-image")
    raw = ChatMessage(role="user", content="inspect", attachments=[{
        "path": str(path), "name": "image.png", "mime_type": "image/png"}])
    before = source_id(2, raw)
    path.write_bytes(b"modified-image")
    assert before != source_id(2, raw)


def test_relative_image_identity_and_materialization_do_not_depend_on_cwd(tmp_path, monkeypatch):
    root, elsewhere = tmp_path / "workspace", tmp_path / "elsewhere"
    root.mkdir()
    elsewhere.mkdir()
    (root / "image.png").write_bytes(b"workspace image")
    (elsewhere / "image.png").write_bytes(b"wrong cwd image")
    monkeypatch.setattr("tlb_agent.core.workspace_context.workspace_root_or_none", lambda: root)
    raw = ChatMessage(role="user", content="inspect", attachments=[{
        "path": "image.png", "name": "image.png", "mime_type": "image/png"}])
    monkeypatch.chdir(root)
    before = source_id(1, raw)
    data = agent._image_data_url("image.png", "image/png")
    monkeypatch.chdir(elsewhere)
    assert source_id(1, raw) == before
    assert agent._image_data_url("image.png", "image/png") == data
    assert agent._image_data_url("../secret.png", "image/png") is None


def test_archive_reference_overhead_cannot_turn_reduction_into_growth(tmp_path):
    nodes = [SystemMessage(content="rules"), *history(50), HumanMessage(content="current")]
    # Derive a near-boundary result without depending on an exact tokenizer count.
    store = CompactionStore("chat", "root", tmp_path / "runs.db")
    llm = AsyncMock()
    for length in range(150, 700, 4):
        llm.ainvoke.return_value = AIMessage(content="字" * length)
        result, changed = asyncio.run(agent._maybe_compress(nodes, llm, archive_store=store))
        if changed:
            assert agent.estimate_prompt_tokens(result) < agent.estimate_prompt_tokens(nodes)


def test_shorter_late_snapshot_cannot_regress_checkpoint_coverage(tmp_path):
    nodes = history(30)
    path = tmp_path / "runs.db"
    first = CompactionStore("chat", "root", path)
    first.restore(nodes)
    newer = first.save(nodes[2:22], "newer", {"schema_version": 1})
    late = CompactionStore("chat", "root", path)
    late.restore(nodes[:16])
    late.save(nodes[2:10], "older snapshot", {"schema_version": 1})
    assert late.pointer() == newer


def test_deleted_conversation_cannot_restore_read_or_recreate_archives(tmp_path):
    nodes = history()
    store = CompactionStore("chat", "root", tmp_path / "runs.db")
    store.restore(nodes)
    archive = store.save(nodes[2:10], "evidence", {})
    # Same transaction marker the Host writes before removing the conversation.
    with store.connect() as conn:
        conn.execute("INSERT INTO context_deleted_sessions VALUES ('chat')")
    assert not store.restore(nodes)[1]
    assert "error" in store.read(archive)
    with pytest.raises(ValueError, match="deleted"):
        store.save(nodes[2:10], "late writer", {})


def test_no_checkpoint_is_published_without_a_known_causal_prefix(tmp_path):
    store = CompactionStore("chat", "root", tmp_path / "runs.db")
    store.save(history()[2:10], "summary", {})
    assert store.pointer() is None


def test_unknown_old_schema_is_not_reused_but_raw_archive_stays_readable(tmp_path):
    store = CompactionStore("chat", "root", tmp_path / "runs.db")
    nodes = history()
    store.restore(nodes)
    archive = store.save(nodes[2:10], "old", {})
    with store.connect() as conn:
        conn.execute("UPDATE context_archives SET metadata=? WHERE id=?", ('{"schema_version":1}', archive))
    assert not store.restore(nodes)[1]
    assert "text" in store.read(archive)


def test_missing_current_request_fails_before_sending_history_to_summary_model():
    llm = AsyncMock()
    with pytest.raises(ValueError, match="当前用户请求"):
        asyncio.run(agent._maybe_compress([SystemMessage(content="rules"), *history(50)],
                                         llm, current_user=HumanMessage(content="missing")))
    llm.ainvoke.assert_not_awaited()


def test_summary_tool_call_cannot_be_treated_as_completed_execution():
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="已修改文件", tool_calls=[{
        "id": "not-executed", "name": "write_file", "args": {"path": "x"}}])
    with pytest.raises(ValueError):
        asyncio.run(summarize("用户要求核实历史证据", llm))


def test_auxiliary_only_usage_keeps_received_cache_counts():
    from tlb_agent.core.context_usage import ContextUsageTracker
    tracker = ContextUsageTracker(128000)
    event = tracker.record_auxiliary({"input_tokens": 100, "output_tokens": 20,
        "source": "exact", "cache_read_tokens": 80, "cache_write_tokens": 0})
    assert event["preserve_current"]
    assert event["run_total"]["cache_read_tokens"] == 80
    assert event["run_total"]["total_tokens"] == 120


def test_send_time_fallback_does_not_silently_discard_the_task_checkpoint():
    from tlb_agent.context.compaction import summary_message
    from langchain_core.messages import ToolMessage
    summary = summary_message("archive-id", "Never delete originals; verify unknown receipts. " * 100)
    current = HumanMessage(content="continue checking")
    nodes = [SystemMessage(content="rules"), HumanMessage(content="initial"), AIMessage(content="plan"),
             summary, HumanMessage(content="older question"), AIMessage(content="irrelevant history " * 5000), current,
             AIMessage(content="", tool_calls=[{"id": "c", "name": "read_file", "args": {}}]),
             ToolMessage(content="result " * 1000, tool_call_id="c")]
    result, changed = agent._fit_messages_to_window(nodes, 4096, current_user=current)
    assert changed and any(m is summary for m in result) and any(m is current for m in result)
    agent._message_groups(result)


def test_oversized_checkpoint_fails_instead_of_losing_requirements():
    from tlb_agent.context.compaction import summary_message
    current = HumanMessage(content="continue")
    nodes = [SystemMessage(content="rules"), summary_message("archive-id", "约束" * 5000), current]
    snapshot = copy.deepcopy(nodes)
    with pytest.raises(ValueError, match="超过输入预算"):
        agent._fit_messages_to_window(nodes, 4096, current_user=current)
    assert nodes == snapshot


@pytest.mark.parametrize("seed", range(20))
def test_generated_parallel_tool_batches_keep_requests_hints_and_pairing(seed):
    import random
    from langchain_core.messages import ToolMessage
    randomizer = random.Random(seed)
    current = HumanMessage(content="latest correction: stop resending unknown actions")
    hint = HumanMessage(content="runtime hint: verify receipts")
    rule = SystemMessage(content="authoritative scope")
    nodes = [SystemMessage(content="rules"), HumanMessage(content="goal"), AIMessage(content="plan"), current]
    for i in range(24):
        calls = [{"id": f"{seed}-{i}-{j}", "name": "read_file", "args": {"offset": i}}
                 for j in range(randomizer.randint(1, 4))]
        nodes += [AIMessage(content="", tool_calls=calls),
                  *[ToolMessage(content="evidence " * randomizer.randint(30, 100), tool_call_id=c["id"]) for c in calls]]
        if i == 8:
            nodes.extend([hint, rule])
    snapshot = copy.deepcopy(nodes)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="verified evidence; unknown actions must not be repeated")
    result, changed = asyncio.run(agent._maybe_compress(nodes, llm, 8192, current_user=current))
    assert changed and nodes == snapshot
    assert all(any(m is protected for m in result) for protected in [current, hint, rule])
    agent._message_groups(result)
    assert agent.estimate_prompt_tokens(result) < agent.estimate_prompt_tokens(nodes)
