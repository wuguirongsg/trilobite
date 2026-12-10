"""窗口探测 → 压缩阈值 → 发送前裁剪（REQ-CTX-WINDOW）。

背景：本地 llama-server 只开了 8192 的窗口，但界面按 128K 兜底值显示，
压缩阈值又是固定 120k 字符，结果一轮带工具结果的对话被算成 87,978 token，
直接 400。这里覆盖三件事：真实窗口能被读到、阈值随窗口缩放、超窗时先裁工具结果。
"""

from __future__ import annotations

import json
import copy

import pytest

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from tlb_agent.agents import research_agent as ra
from tlb_agent.core import context_probe
from tlb_agent.core.context_usage import estimate_prompt_tokens, resolve_context_window
from tlb_agent.tools.project_tools import (
    _MAX_MAP_ITEMS,
    _cap_map_payload,
    _shape_map_rows,
)


def test_props_url_strips_v1_suffix():
    assert (
        context_probe.props_url("http://127.0.0.1:8080/v1")
        == "http://127.0.0.1:8080/props"
    )
    assert (
        context_probe.props_url("http://127.0.0.1:8080/v1/")
        == "http://127.0.0.1:8080/props"
    )
    assert context_probe.props_url("") is None


def test_window_from_props_reads_n_ctx():
    assert (
        context_probe.window_from_props({"default_generation_settings": {"n_ctx": 8192}})
        == 8192
    )
    assert context_probe.window_from_props({"n_ctx": 32768}) == 32768
    assert context_probe.window_from_props({}) is None
    assert context_probe.window_from_props({"default_generation_settings": {}}) is None


def test_local_window_wins_over_default(monkeypatch):
    monkeypatch.setattr(context_probe, "cached_local_window", lambda url: 8192)

    window, source = resolve_context_window(
        "llamacpp", "tlb-qwen3-5-4b-q4km", base_url="http://127.0.0.1:58643/v1"
    )

    assert (window, source) == (8192, "local")


def test_non_local_provider_does_not_use_props(monkeypatch):
    monkeypatch.setattr(context_probe, "cached_local_window", lambda url: 8192)

    window, source = resolve_context_window(
        "openai", "gpt-5.2", base_url="https://api.openai.com/v1"
    )

    assert source != "local"
    assert window > 8192


def test_history_budget_scales_with_window():
    assert ra._history_token_budget(8_192) == int(8_192 * .50)
    assert ra._history_token_budget(8_192) < ra._history_token_budget(32_768)
    assert ra._history_token_budget(1_048_576) == 128_000
    assert ra._history_token_budget(None) == ra._FALLBACK_HISTORY_TOKENS
    assert ra._history_token_budget(8_192, 6_000) == 2_192


def test_large_screenshots_do_not_evict_text_history_due_to_base64_length():
    messages = [SystemMessage(content="rules"), HumanMessage(content="初始目标"),
                AIMessage(content="已验证的发现" * 10_000), HumanMessage(content=[
                    {"type": "text", "text": "看这四张截图"},
                    *[{"type": "image_url", "image_url": {
                        "url": "data:image/png;base64," + "A" * 800_000,
                    }} for _ in range(4)],
                ])]
    snapshot = copy.deepcopy(messages)
    fitted, changed = ra._fit_messages_to_window(messages, 1_048_576)
    assert not changed
    assert fitted == snapshot
    assert estimate_prompt_tokens(fitted) < 150_000


def test_fit_truncates_oversized_tool_result():
    messages = [
        SystemMessage(content="sys"),
        HumanMessage(content="看一下项目"),
        AIMessage(content="", tool_calls=[{"id": "t1", "name": "read_file", "args": {}}]),
        ToolMessage(content="x" * 60_000, tool_call_id="t1"),
    ]

    fitted, changed = ra._fit_messages_to_window(messages, 8_192)

    assert changed is True
    tool = [m for m in fitted if isinstance(m, ToolMessage)][0]
    assert len(tool.content) < 60_000
    assert "已省略中间" in tool.content
    # 头尾都保留：结构字段与尾部统计不会丢
    assert tool.content.startswith("x")
    assert tool.content.endswith("x")


def test_fit_leaves_small_prompt_untouched():
    messages = [SystemMessage(content="sys"), HumanMessage(content="hi")]

    fitted, changed = ra._fit_messages_to_window(messages, 32_768)

    assert changed is False
    assert fitted is messages


def test_fit_drops_middle_history_when_still_over_window():
    messages: list = [SystemMessage(content="sys")]
    for _ in range(30):
        messages.append(HumanMessage(content="u" * 2_000))
        messages.append(AIMessage(content="a" * 2_000))

    fitted, changed = ra._fit_messages_to_window(messages, 8_192)

    assert changed is True
    assert estimate_prompt_tokens(fitted) <= int(8_192 * ra._SEND_WINDOW_RATIO)
    assert isinstance(fitted[0], SystemMessage)
    # 最近一轮必须保留，否则模型不知道当前在说什么
    assert fitted[-1].content == "a" * 2_000


def test_map_rows_drop_done_and_put_in_progress_first():
    rows = [
        {"id": f"done-{i}", "title": "已完成", "status": "done"} for i in range(37)
    ] + [
        {"id": f"todo-{i}", "title": "待开始", "status": "todo"} for i in range(40)
    ] + [
        {"id": f"wip-{i}", "title": "进行中", "status": "in_progress"} for i in range(30)
    ]

    page, meta = _shape_map_rows(rows)

    assert meta["total"] == 107
    assert meta["done"] == 37
    assert meta["active"] == 70
    assert all(r["status"] != "done" for r in page)
    # 进行中必须排在最前，否则模型会先看到一堆待开始任务
    assert [r["id"] for r in page[:3]] == ["wip-0", "wip-1", "wip-2"]
    # 有未返回条目时必须明确告诉模型「这不是全部」
    assert meta["hasMore"] is True
    assert meta["nextOffset"] == _MAX_MAP_ITEMS
    assert "未返回" in meta["notice"]
    assert "不要据此认为项目只有这些条目" in meta["notice"]


def test_map_rows_include_done_keeps_everything():
    rows = [
        {"id": "a", "status": "done"},
        {"id": "b", "status": "in_progress"},
    ]

    page, meta = _shape_map_rows(rows, include_done=True)

    assert [r["id"] for r in page] == ["b", "a"]
    assert meta["hasMore"] is False
    assert "notice" not in meta


def test_map_rows_offset_pages_through_active_items():
    rows = [{"id": f"t{i}", "status": "todo"} for i in range(40)]

    page, meta = _shape_map_rows(rows, offset=_MAX_MAP_ITEMS)

    assert meta["offset"] == _MAX_MAP_ITEMS
    assert meta["returned"] == 10
    assert meta["hasMore"] is False
    assert page[0]["id"] == f"t{_MAX_MAP_ITEMS}"


def test_cap_map_payload_reports_meta_and_stays_small():
    snap = {
        "tasks": [{"id": f"t{i}", "title": "任务", "status": "todo"} for i in range(95)],
        "requirements": [
            {"id": f"r{i}", "title": "需求", "status": "done"} for i in range(284)
        ],
        "materials": [],
    }

    payload = _cap_map_payload(snap)
    data = json.loads(payload)

    assert len(payload) <= 40000
    assert len(data["tasks"]) == _MAX_MAP_ITEMS
    assert data["requirements"] == []
    assert data["tasksMeta"]["total"] == 95
    assert data["requirementsMeta"]["done"] == 284
    assert "notice" in data["tasksMeta"]


def test_full_map_payload_is_capped_before_leaving_tool():
    """不带 sections 的 get_project_map 曾原样 dump 336KB，必须收敛。"""
    from tlb_agent.tools.project_tools import _cap_map_payload

    snap = {
        "projectRevision": 7,
        "requirements": [
            {"id": f"r{i}", "title": "需求", "description": "d" * 300} for i in range(284)
        ],
        "tasks": [{"id": f"t{i}", "title": "任务", "note": "n" * 300} for i in range(95)],
        "materials": [],
    }

    payload = _cap_map_payload(snap)
    data = json.loads(payload.split("\n…[")[0])

    assert len(data["tasks"]) == 30
    assert data["tasksMeta"]["total"] == 95
    assert data["tasksMeta"]["hasMore"] is True
    assert data["tasksMeta"]["nextOffset"] == 30
    assert len(data["requirements"]) == 30
    assert data["requirementsMeta"]["total"] == 284
    assert len(payload) <= 40_000


def test_fit_brings_real_project_map_under_budget():
    """真实体量的工具结果必须在发送前被压到窗口预算内。"""
    payload = json.dumps(
        [{"id": f"t{i}", "title": "任务标题" * 10, "note": "x" * 2500} for i in range(95)],
        ensure_ascii=False,
    )
    messages = [
        SystemMessage(content="sys"),
        HumanMessage(content="看项目"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "get_project_map", "args": {}}]),
        ToolMessage(content=payload, tool_call_id="c1"),
    ]

    fitted, changed = ra._fit_messages_to_window(messages, 32_768)

    assert changed is True
    assert estimate_prompt_tokens(fitted) <= int(32_768 * ra._SEND_WINDOW_RATIO)


def test_cloud_trim_preserves_current_request_and_complete_tool_batches():
    from tlb_agent.core.llm import _build_chat_model

    current = HumanMessage(content="current question")
    messages = [SystemMessage(content="规" * 25_000), HumanMessage(content="initial"),
                AIMessage(content="initial answer"), current]
    for i in range(4):
        messages.extend([
            AIMessage(content="文" * 8_000 if i == 0 else "", tool_calls=[
                {"id": f"c{i}", "name": "read_file", "args": {"path": f"{i}.md"}},
            ]),
            ToolMessage(content="证" * 20_000, tool_call_id=f"c{i}"),
        ])

    fitted, changed = ra._fit_messages_to_window(messages, 128_000, current_user=current)

    assert changed
    assert any(m is current for m in fitted)
    assert fitted[0].content == "规" * 25_000
    assert fitted[-1].tool_call_id == "c3"
    client = _build_chat_model("openai", "gpt-5.2", "test-key", None)
    payload = client._get_request_payload(fitted)["messages"]
    call_ids = {c["id"] for m in payload for c in m.get("tool_calls", [])}
    result_ids = {m["tool_call_id"] for m in payload if m["role"] == "tool"}
    assert call_ids == result_ids
    assert estimate_prompt_tokens(fitted) <= 108_800


def test_runtime_hint_does_not_replace_protected_user_request():
    current = HumanMessage(content="用户真正的要求")
    messages = [SystemMessage(content="rules"), current]
    for i in range(12):
        messages.extend([
            AIMessage(content="", tool_calls=[{"id": str(i), "name": "read_file", "args": {}}]),
            ToolMessage(content="证" * 4_000, tool_call_id=str(i)),
        ])
    hint = HumanMessage(content="【系统提示】请继续核对")
    messages.append(hint)

    fitted, changed = ra._fit_messages_to_window(messages, 8_192, current_user=current)

    assert changed
    assert any(m is current for m in fitted)
    assert fitted[-1] is hint
    assert fitted[-2].tool_call_id == "11"
    assert fitted[-3].tool_calls[0]["id"] == "11"


def test_short_history_has_no_overlap_or_lost_current_request():
    current = HumanMessage(content="问" * 3_000)
    latest = AIMessage(content="答" * 3_000)
    messages = [SystemMessage(content="sys"), HumanMessage(content="旧" * 3_000),
                AIMessage(content="旧答"), current, latest]

    fitted, _ = ra._fit_messages_to_window(messages, 8_192)

    assert fitted == [messages[0], current, latest]
    assert sum(m is current for m in fitted) == 1


def test_small_window_shrinks_parallel_results_without_losing_metadata_or_arguments():
    calls = [{"id": str(i), "name": "read_file", "args": {"path": f"{i}.md"}} for i in range(2)]
    messages = [SystemMessage(content="rules"), HumanMessage(content="对比文件"),
                AIMessage(content="", tool_calls=calls)]
    for i in (1, 0):  # Results can arrive in a different order from the calls.
        messages.append(ToolMessage(content="证" * 30_000, tool_call_id=str(i),
                                    name="read_file", status="error" if i else "success"))
    original_results = messages[-2:]
    original_calls = copy.deepcopy(messages[2].tool_calls)

    fitted, changed = ra._fit_messages_to_window(messages, 8_192, max_output_tokens=2_048)

    assert changed
    assert fitted[2].tool_calls == original_calls
    assert [m.tool_call_id for m in fitted[-2:]] == ["1", "0"]
    assert [m.status for m in fitted[-2:]] == ["error", "success"]
    assert all(m.name == "read_file" for m in fitted[-2:])
    assert all("已省略中间" in m.content for m in fitted[-2:])
    assert all(m.content == "证" * 30_000 for m in original_results)
    assert estimate_prompt_tokens(fitted) + 2_048 <= 8_192


@pytest.mark.parametrize("oversized", ["user", "system", "tool_arguments", "tool_description"])
def test_oversized_required_content_fails_without_mutation(oversized):
    from langchain_core.tools import StructuredTool

    messages = [SystemMessage(content="rules"), HumanMessage(content="question")]
    tools = []
    if oversized == "user":
        messages[-1] = HumanMessage(content="问" * 150_000)
    elif oversized == "system":
        messages[0] = SystemMessage(content="规" * 150_000)
    elif oversized == "tool_arguments":
        messages.extend([
            AIMessage(content="", tool_calls=[{"id": "c1", "name": "write_file",
                                              "args": {"content": "字" * 150_000}}]),
            ToolMessage(content="done", tool_call_id="c1"),
        ])
    else:
        tools = [StructuredTool.from_function(lambda: "ok", name="big", description="述" * 150_000)]
    snapshot = copy.deepcopy(messages)

    with pytest.raises(ValueError, match="超过输入预算"):
        ra._fit_messages_to_window(messages, 128_000, tools)

    assert messages == snapshot


def test_large_output_reservation_reduces_input_budget():
    messages = [SystemMessage(content="rules"), HumanMessage(content="问" * 70_000)]
    assert ra._fit_messages_to_window(messages, 128_000)[1] is False
    with pytest.raises(ValueError, match="超过输入预算"):
        ra._fit_messages_to_window(messages, 128_000, max_output_tokens=64_000)
    with pytest.raises(ValueError, match="输出额度已占满"):
        ra._fit_messages_to_window(messages, 128_000, max_output_tokens=128_000)


def test_missing_tool_results_are_rejected_before_sending():
    messages = [SystemMessage(content="rules"), HumanMessage(content="question"),
                AIMessage(content="", tool_calls=[{"id": "c1", "name": "read_file", "args": {}}])]
    with pytest.raises(ValueError, match="缺少完整结果"):
        ra._fit_messages_to_window(messages, 128_000)


@pytest.mark.parametrize("oversized_request", [False, True])
def test_real_chat_stream_fits_before_model_invocation(tmp_path, monkeypatch, oversized_request):
    import asyncio
    from types import SimpleNamespace
    from langchain_core.messages import AIMessageChunk
    from langchain_core.tools import StructuredTool
    from tlb_agent.core.models import ChatRequest

    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setenv("TLB_LLM_PROVIDER", "openai")
    monkeypatch.setenv("TLB_LLM_MODEL", "gpt-test")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "")
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setattr("tlb_agent.core.llm.resolve_conversation_llm", lambda req: None)
    monkeypatch.setattr(ra, "_get_model_tier", lambda: "tiny")
    monkeypatch.setattr(ra, "_memory_prompt_blocks", lambda *args: "")

    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), "default", False, ""

    monkeypatch.setattr(ra, "_resolve_run_workspace", workspace)
    async def read_evidence():
        return "证" * 90_000
    tool = StructuredTool.from_function(coroutine=read_evidence, name="read_evidence", description="test")
    monkeypatch.setattr(ra, "_build_tiny_tools", lambda *args: [tool])
    monkeypatch.setattr(ra, "_tool_needs_auth", lambda *args: False)
    sent = []
    class Model:
        max_tokens = 8_192
        def bind_tools(self, *args, **kwargs):
            return self
        async def astream(self, messages):
            sent.append(copy.deepcopy(messages))
            assert estimate_prompt_tokens(messages, [tool]) + self.max_tokens <= 32_768
            if len(sent) == 1:
                yield AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "read_evidence", "args": "{}", "id": "c1", "index": 0,
                }])
            else:
                assert any(m.content == "当前问题" for m in messages)
                assert messages[-1].tool_call_id == "c1"
                assert "已省略中间" in messages[-1].content
                yield AIMessageChunk(content="已核对。")
    monkeypatch.setattr(ra, "get_llm", lambda *args, **kwargs: Model())

    async def collect():
        req = ChatRequest(session_id="context-fit-test", messages=[{
            "role": "user", "content": "问" * 30_000 if oversized_request else "当前问题",
        }], inference={"context_window_tokens": 32_768})
        return [json.loads(chunk.removeprefix("data: ").strip()) async for chunk in ra.run_chat(req)]

    events = asyncio.run(collect())
    errors = [e for e in events if e["type"] == "error"]
    if oversized_request:
        assert sent == []
        assert len(errors) == 1 and "超过输入预算" in errors[0]["message"]
    else:
        assert not errors
        assert len(sent) == 2
        assert events[-1]["type"] == "done"


@pytest.mark.parametrize("summary_fails", [False, True])
def test_real_chat_summarizes_after_tool_growth_before_trimming(tmp_path, monkeypatch, summary_fails):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from langchain_core.messages import AIMessageChunk
    from langchain_core.tools import StructuredTool
    from tlb_agent.core.models import ChatRequest

    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setenv("TLB_LLM_PROVIDER", "openai")
    monkeypatch.setenv("TLB_LLM_MODEL", "gpt-test")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "")
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setenv("TLB_LIVE_COMMENTARY", "false")
    monkeypatch.setattr("tlb_agent.core.llm.resolve_conversation_llm", lambda req: None)
    monkeypatch.setattr(ra, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(ra, "_memory_prompt_blocks", lambda *args: "")
    monkeypatch.setattr(ra, "_compose_system_prompt", lambda *args: "rules")

    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), "default", False, ""

    monkeypatch.setattr(ra, "_resolve_run_workspace", workspace)

    async def read_evidence():
        return "证" * 12_000

    tool = StructuredTool.from_function(coroutine=read_evidence, name="read_evidence", description="test")
    monkeypatch.setattr(ra, "_build_tools", lambda *args, **kwargs: [tool])
    monkeypatch.setattr(ra, "_tool_needs_auth", lambda *args: False)
    summary = AsyncMock()
    if summary_fails:
        summary.ainvoke.side_effect = RuntimeError("summary unavailable")
    else:
        summary.ainvoke.return_value = AIMessage(content="之前的发现已核对。")
    sent = []

    class Model:
        max_tokens = 4_096

        def bind_tools(self, *args, **kwargs):
            return self

        async def astream(self, messages):
            sent.append(copy.deepcopy(messages))
            assert estimate_prompt_tokens(messages, [tool]) <= int(32_768 * ra._SEND_WINDOW_RATIO)
            assert any(m.content == "当前问题" for m in messages)
            # Validate complete tool exchanges in every actual model request.
            ra._message_groups(messages)
            if len(sent) <= 3:
                yield AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "read_evidence", "args": "{}", "id": f"c{len(sent)}", "index": 0,
                }])
            else:
                yield AIMessageChunk(content="核对结果见证据。")

    monkeypatch.setattr(ra, "get_llm", lambda *args, **kwargs:
                        summary if kwargs.get("purpose") == "background" else Model())
    old_history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": "旧" * 1_000}
        for i in range(14)
    ]

    async def collect():
        req = ChatRequest(session_id="compression-growth-test", messages=[
            *old_history, {"role": "user", "content": "当前问题"},
        ], inference={"context_window_tokens": 32_768})
        return [json.loads(chunk.removeprefix("data: ").strip()) async for chunk in ra.run_chat(req)]

    events = asyncio.run(collect())
    assert not [e for e in events if e["type"] == "error"]
    assert len(sent) == 4
    assert estimate_prompt_tokens(sent[0], [tool]) < int(32_768 * .70)
    assert not any("[历史摘要" in str(m.content) for m in sent[0])
    if summary_fails:
        assert 1 <= summary.ainvoke.await_count <= 3  # At most one bounded parallel attempt.
    else:
        assert summary.ainvoke.await_count > 1  # Full source chunks and hierarchical merges.
    prep = next(i for i, e in enumerate(events) if e.get("phase") == "context_preparation")
    notice = next(i for i, e in enumerate(events) if e.get("type") == "commentary" and "正在整理历史" in e.get("content", ""))
    assert prep < notice
    assert events[prep]["current"]["source"] == "estimate"
    assert events[prep]["current"]["input_tokens"] > ra._history_token_budget(32768, 4096)
    compressed = [e for e in events if e["type"] == "history_compressed"]
    assert len(compressed) == (0 if summary_fails else 3)
    assert any("[历史摘要" in str(m.content) for m in sent[1]) is not summary_fails
    assert events[-1]["type"] == "done"
