"""降级渲染：A2UI surface → 文本、截断、ui_surface 提取。"""

from __future__ import annotations

import json

from tlb_agent.tui.render import (
    clip,
    extract_surface,
    is_path_refusal,
    path_boundary_hint,
    surface_text,
    tool_params_text,
)


def _surface(components: list[dict], data_model: dict | None = None, **extra) -> dict:
    payload = {
        "ok": True,
        "surface_id": "s1",
        "revision": 1,
        "title": "今日要闻",
        "summary": "3 条可核实报道",
        "components": components,
        "data_model": data_model or {},
    }
    payload.update(extra)
    return payload


def test_text_and_stat_and_chip() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "Column", "props": {"children": ["t1", "s1", "c1"]}},
            {"id": "t1", "component": "Text", "props": {"text": "结论先行"}},
            {"id": "s1", "component": "Stat", "props": {"label": "温度", "value": "18°C", "hint": "体感偏凉"}},
            {"id": "c1", "component": "Chip", "props": {"label": "晴"}},
        ]
    )
    rendered = surface_text(surface)
    assert "[界面] 今日要闻" in rendered
    assert "结论先行" in rendered
    assert "温度：18°C（体感偏凉）" in rendered
    assert "[晴]" in rendered


def test_bound_value_from_data_model() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "Column", "props": {"children": ["s1"]}},
            {"id": "s1", "component": "Stat", "props": {"label": "价格", "value": {"path": "/price"}}},
        ],
        data_model={"price": 129},
    )
    assert "价格：129" in surface_text(surface)


def test_news_item_keeps_source_and_url() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "List", "props": {"children": ["n1"]}},
            {
                "id": "n1",
                "component": "NewsItem",
                "props": {
                    "headline": "标题一",
                    "summary": "摘要一",
                    "source": "示例站",
                    "url": "https://example.com/a",
                },
            },
        ]
    )
    rendered = surface_text(surface)
    assert "· 标题一（示例站）" in rendered
    assert "摘要一" in rendered
    assert "https://example.com/a" in rendered


def test_data_table_rows_render() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "Column", "props": {"children": ["d1"]}},
            {
                "id": "d1",
                "component": "DataTable",
                "props": {"columns": ["型号", "价格"], "rows": [["A", "1"], ["B", "2"]]},
            },
        ]
    )
    rendered = surface_text(surface)
    assert "型号 | 价格" in rendered
    assert "A | 1" in rendered


def test_choice_group_becomes_numbered_options() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "Column", "props": {"children": ["g1"]}},
            {
                "id": "g1",
                "component": "ChoiceGroup",
                "props": {
                    "label": "选一个档位",
                    "options": ["A 轻量", "B 完整"],
                    "descriptions": ["只改外圈", "连内容一起改"],
                    "selected": "A 轻量",
                },
            },
        ]
    )
    rendered = surface_text(surface)
    assert "选一个档位" in rendered
    assert "1) A 轻量（当前） — 只改外圈" in rendered
    assert "2) B 完整 — 连内容一起改" in rendered
    assert "回复序号" in rendered


def test_submit_controls_are_flagged_not_dropped() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "Form", "props": {"children": ["b1"], "action": {"name": "go"}}},
            {"id": "b1", "component": "Button", "props": {"label": "提交"}},
        ]
    )
    rendered = surface_text(surface)
    assert "[按钮] 提交（终端不渲染提交按钮）" in rendered
    assert "终端不支持表单提交" in rendered


def test_deleted_surface_is_reported() -> None:
    assert "界面已删除" in surface_text({"deleted": True, "surface_id": "s1", "components": []})


def test_unknown_component_is_marked() -> None:
    surface = _surface(
        [
            {"id": "root", "component": "Column", "props": {"children": ["x1"]}},
            {"id": "x1", "component": "Hologram", "props": {}},
        ]
    )
    assert "未支持的组件：Hologram" in surface_text(surface)


def test_surface_without_root_is_still_rendered() -> None:
    surface = _surface([{"id": "t1", "component": "Text", "props": {"text": "孤立文本"}}])
    rendered = surface_text(surface)
    assert "孤立文本" in rendered
    assert "没有 root 组件" in rendered


def test_clip_marks_truncation() -> None:
    text = "x" * 500
    clipped = clip(text, limit=100)
    assert clipped.startswith("x" * 100)
    assert "原文 500 字符" in clipped
    assert clip("短文本", limit=100) == "短文本"


def test_extract_surface_from_tool_output() -> None:
    payload = json.dumps({"ok": True, "ui_surface": {"surface_id": "s1", "components": []}})
    assert extract_surface(payload) == {"surface_id": "s1", "components": []}
    assert extract_surface("工具执行错误: 无此工具") is None
    assert extract_surface("not json") is None
    assert extract_surface(json.dumps({"ok": False})) is None


def test_tool_params_text_is_one_line() -> None:
    text = tool_params_text({"path": "docs/a.md", "content": "第一行\n第二行", "extra": "x", "more": "y"})
    assert "path=docs/a.md" in text
    assert "第一行 第二行" in text
    assert len(text.split(" ")) >= 3
    assert "more" not in text


# ── 越界路径：标记失败 + 人话提示 ────────────────────────────────────────────


def test_is_path_refusal_matches_tool_layer_messages() -> None:
    assert is_path_refusal("invalid path: parent traversal is not allowed")
    assert is_path_refusal("path outside vault and trusted roots")
    assert is_path_refusal("path_outside_workspace: 拒绝写入")
    assert not is_path_refusal("已写入：notes/a.md created=true")
    assert not is_path_refusal("not found")


def test_path_boundary_hint_for_write_and_read() -> None:
    write = path_boundary_hint(
        "write_file", "invalid path: parent traversal is not allowed", "/work/proj"
    )
    assert write is not None
    assert "越界写入被拒绝" in write
    assert "/work/proj" in write
    assert "notes/plan.md" in write

    read = path_boundary_hint("read_file", "path outside vault and trusted roots")
    assert read is not None and "越界读取被拒绝" in read


def test_path_boundary_hint_ignores_other_failures() -> None:
    """普通失败不该被说成越界（会误导用户去改路径）。"""
    assert path_boundary_hint("write_file", "工具执行错误: 磁盘已满") is None
    assert path_boundary_hint("shell_exec", "command not found") is None
