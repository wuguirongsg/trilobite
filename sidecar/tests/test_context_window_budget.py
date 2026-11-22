"""窗口探测 → 压缩阈值 → 发送前裁剪（REQ-CTX-WINDOW）。

背景：本地 llama-server 只开了 8192 的窗口，但界面按 128K 兜底值显示，
压缩阈值又是固定 120k 字符，结果一轮带工具结果的对话被算成 87,978 token，
直接 400。这里覆盖三件事：真实窗口能被读到、阈值随窗口缩放、超窗时先裁工具结果。
"""

from __future__ import annotations

import json

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

import json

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
    # 8k 窗口下必须明显低于固定阈值，否则压缩永远不会触发。
    assert ra._history_char_budget(8_192) < 20_000
    assert ra._history_char_budget(8_192) < ra._history_char_budget(32_768)
    assert ra._history_char_budget(32_768) <= ra._MAX_HISTORY_CHARS
    assert ra._history_char_budget(None) == ra._MAX_HISTORY_CHARS


def test_fit_truncates_oversized_tool_result():
    messages = [
        SystemMessage(content="sys"),
        HumanMessage(content="看一下项目"),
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
    assert len(fitted) <= 1 + 2 + ra._KEEP_RECENT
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
        AIMessage(content=""),
        ToolMessage(content=payload, tool_call_id="c1"),
    ]

    fitted, changed = ra._fit_messages_to_window(messages, 32_768)

    assert changed is True
    assert estimate_prompt_tokens(fitted) <= int(32_768 * ra._SEND_WINDOW_RATIO)
