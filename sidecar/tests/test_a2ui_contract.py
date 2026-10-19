# sidecar/tests/test_a2ui_contract.py
"""I1（feat-a2ui-contract）：A2UI 契约、双闸门校验与 render_ui 工具。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tlb_agent.a2ui import (
    CATALOG_ID,
    COMPONENTS,
    ICON_NAMES,
    LIMITS,
    THEME_PACKS,
    apply_messages,
    build_a2ui_tools,
    catalog_schema,
)
from tlb_agent.a2ui.store import SurfaceStore

CONV = "conv-a2ui"


@pytest.fixture(autouse=True)
def _clean_state():
    SurfaceStore.reset()
    yield
    SurfaceStore.reset()


def _create(surface_id: str = "s1", **extra) -> dict:
    body = {"surfaceId": surface_id, "catalogId": CATALOG_ID}
    body.update(extra)
    return {"createSurface": body}


def _update(surface_id: str = "s1", items: list | None = None) -> dict:
    return {"updateComponents": {"surfaceId": surface_id, "components": items or []}}


def _data(surface_id: str = "s1", value=None, **extra) -> dict:
    body = {"surfaceId": surface_id, "value": value if value is not None else {"city": "上海"}}
    body.update(extra)
    return {"updateDataModel": body}


def _tree(surface_id: str = "s1", text: str = "你好") -> dict:
    return _update(
        surface_id,
        [
            {"id": "root", "component": "Column", "props": {"children": ["card"], "gap": "m"}},
            {"id": "card", "component": "Card", "props": {"children": ["title"], "variant": "filled"}},
            {"id": "title", "component": "Text", "props": {"text": text}},
        ],
    )


def _apply(messages, *, surface_id: str = "s1", summary: str = "演示界面"):
    return apply_messages(CONV, surface_id, messages, summary=summary)


# ── 正常路径 ────────────────────────────────────────────────────────────────

def test_create_components_and_data_model_ok():
    result = _apply([_create(theme={"themeId": "calm"}), _tree(), _data()])

    assert result["ok"] is True, result.get("errors")
    assert result["revision"] == 1
    assert result["created"] is True
    assert result["catalog_id"] == CATALOG_ID
    assert result["theme_id"] == "calm"
    assert result["component_count"] == 3
    assert result["data_model"] == {"city": "上海"}
    assert {item["id"] for item in result["components"]} == {"root", "card", "title"}


def test_second_call_merges_and_bumps_revision():
    first = _apply([_create(), _tree()])
    assert first["ok"] is True

    second = _apply(
        [
            _update(
                items=[
                    {
                        "id": "submit",
                        "component": "Button",
                        "props": {
                            "label": "提交",
                            "variant": "primary",
                            "action": {"name": "submit", "context": {"kind": "form"}},
                        },
                    },
                    {"id": "root", "component": "Column", "props": {"children": ["card", "submit"]}},
                ]
            )
        ]
    )

    assert second["ok"] is True, second.get("errors")
    assert second["revision"] == 2
    assert second["created"] is False
    assert second["component_count"] == 4
    submit = next(item for item in second["components"] if item["id"] == "submit")
    assert submit["props"]["action"]["name"] == "submit"


def test_visible_title_is_separate_from_summary_and_survives_updates():
    first = apply_messages(CONV, "s1", [_create(), _tree()], summary="完整的上下文摘要", title="今日要闻")
    assert first["ok"] is True
    assert first["title"] == "今日要闻"
    assert first["summary"] == "完整的上下文摘要"

    second = apply_messages(CONV, "s1", [_tree()], summary="更新后的摘要")
    assert second["title"] == "今日要闻"
    assert second["summary"] == "更新后的摘要"


def test_binding_and_pointer_update():
    result = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["field"]}},
                    {
                        "id": "field",
                        "component": "TextField",
                        "props": {"label": "城市", "value": {"path": "/city"}},
                    },
                ]
            ),
            _data(value={"city": "上海", "days": 2}),
            _data(surface_id="s1", value=3, path="/days"),
        ]
    )

    assert result["ok"] is True, result.get("errors")
    assert result["data_model"] == {"city": "上海", "days": 3}


# ── 原子性 ──────────────────────────────────────────────────────────────────

def test_failed_call_does_not_commit():
    assert _apply([_create(), _tree()])["ok"] is True
    before = SurfaceStore.get().get_record(CONV, "s1")

    failed = _apply([_update(items=[{"id": "x", "component": "Grid", "props": {}}])])

    assert failed["ok"] is False
    after = SurfaceStore.get().get_record(CONV, "s1")
    assert after["revision"] == before["revision"] == 1
    assert after["components"] == before["components"]


def test_partial_batch_is_not_committed():
    assert _apply([_create(), _tree()])["ok"] is True
    failed = _apply(
        [
            _update(items=[{"id": "ok1", "component": "Text", "props": {"text": "新"}}]),
            _update(items=[{"id": "bad", "component": "Nope", "props": {}}]),
        ]
    )

    assert failed["ok"] is False
    surface = SurfaceStore.get().get_record(CONV, "s1")
    assert "ok1" not in surface["components"]
    assert surface["revision"] == 1


# ── 错误格式与闸门 ──────────────────────────────────────────────────────────

def test_error_uses_standard_validation_error_format():
    failed = _apply([_update(items=[{"id": "x", "component": "Grid", "props": {}}])])
    # 未创建 surface 时先报"尚未创建"
    assert failed["errors"][0]["code"] == "VALIDATION_FAILED"

    assert _apply([_create(), _tree()])["ok"] is True
    failed = _apply([_update(items=[{"id": "x", "component": "Grid", "props": {}}])])
    error = failed["errors"][0]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["path"].startswith("/messages/0/updateComponents/components/0")
    assert "可用组件" in error["message"]
    assert error["surfaceId"] == "s1"


def test_create_surface_gate():
    assert _apply([_create()])["ok"] is False  # 缺组件树 -> root 缺失
    assert _apply([_create(catalogId="https://example.com/other"), _tree()])["ok"] is False
    assert _apply([{"createSurface": {"surfaceId": "other", "catalogId": CATALOG_ID}}, _tree()])["ok"] is False
    assert _apply([_create(theme={"themeId": "rainbow"}), _tree()])["ok"] is False
    assert _apply([_create(theme={"themeId": "calm", "color": "#fff"}), _tree()])["ok"] is False
    assert _apply([_create(sendDataModel=True), _tree()])["ok"] is False


def test_create_existing_surface_rejected():
    assert _apply([_create(), _tree()])["ok"] is True
    again = _apply([_create(), _tree()])
    assert again["ok"] is False
    assert "已存在" in again["errors"][0]["message"]


def test_surface_count_limit():
    for index in range(LIMITS["max_surfaces_per_conversation"]):
        sid = f"s{index}"
        assert _apply([_create(sid), _tree(sid)], surface_id=sid)["ok"] is True
    overflow = _apply([_create("s-extra"), _tree("s-extra")], surface_id="s-extra")
    assert overflow["ok"] is False


def test_unknown_prop_and_enum_rejected():
    failed = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["t"], "gap": "huge"}},
                    {"id": "t", "component": "Text", "props": {"text": "x", "color": "red"}},
                ]
            ),
        ]
    )
    messages = " | ".join(error["message"] for error in failed["errors"])
    assert "gap" in messages
    assert "color" in messages


def test_duplicate_and_invalid_ids_rejected():
    failed = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": []}},
                    {"id": "root", "component": "Text", "props": {"text": "dupe"}},
                ]
            ),
        ]
    )
    assert failed["ok"] is False
    assert "重复" in " | ".join(error["message"] for error in failed["errors"])


def test_dangling_reference_rejected():
    failed = _apply(
        [
            _create(),
            _update(items=[{"id": "root", "component": "Column", "props": {"children": ["ghost"]}}]),
        ]
    )
    assert failed["ok"] is False
    assert "不存在的组件" in " | ".join(error["message"] for error in failed["errors"])


def test_cycle_and_depth_rejected():
    cycle = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["a"]}},
                    {"id": "a", "component": "Column", "props": {"children": ["b"]}},
                    {"id": "b", "component": "Column", "props": {"children": ["a"]}},
                ]
            ),
        ]
    )
    assert cycle["ok"] is False
    assert "环" in " | ".join(error["message"] for error in cycle["errors"])

    deep_items = [{"id": "root", "component": "Column", "props": {"children": ["n1"]}}]
    for index in range(1, LIMITS["max_depth"] + 2):
        deep_items.append(
            {"id": f"n{index}", "component": "Column", "props": {"children": [f"n{index + 1}"]}}
        )
    deep_items.append({"id": f"n{LIMITS['max_depth'] + 2}", "component": "Text", "props": {"text": "底"}})
    deep = _apply([_create(), _update(items=deep_items)])
    assert deep["ok"] is False
    assert "深度" in " | ".join(error["message"] for error in deep["errors"])


def test_limits_on_messages_and_components():
    assert _apply([])["ok"] is False
    assert _apply("nope")["ok"] is False
    too_many_messages = [_create()] + [_data()] * (LIMITS["max_messages_per_call"])
    assert _apply(too_many_messages)["ok"] is False

    many = [{"id": "root", "component": "Column", "props": {"children": []}}]
    for index in range(LIMITS["max_components_per_call"]):
        many.append({"id": f"t{index}", "component": "Text", "props": {"text": str(index)}})
    assert _apply([_create(), _update(items=many)])["ok"] is False


def test_envelope_rejects_unknown_field_and_two_kinds():
    failed = _apply([{**_create(), "updateComponents": {"surfaceId": "s1", "components": []}}, _tree()])
    assert failed["ok"] is False
    assert "只能包含" in failed["errors"][0]["message"]

    failed = _apply([{"createSurface": {"surfaceId": "s1", "catalogId": CATALOG_ID, "foo": 1}}, _tree()])
    assert failed["ok"] is False
    assert "不支持字段" in " | ".join(error["message"] for error in failed["errors"])


def test_delete_surface():
    assert _apply([_create(), _tree()])["ok"] is True
    deleted = _apply([{"deleteSurface": {"surfaceId": "s1"}}])
    assert deleted["ok"] is True
    assert deleted["deleted"] is True
    assert SurfaceStore.get().get_record(CONV, "s1") is None
    assert _apply([_update(items=[{"id": "root", "component": "Column", "props": {"children": []}}])])["ok"] is False


def test_data_model_size_limit():
    big = {"blob": "x" * (LIMITS["max_data_model_bytes"] + 10)}
    failed = _apply([_create(), _tree(), _data(value=big)])
    assert failed["ok"] is False
    assert "dataModel" in " | ".join(error["message"] for error in failed["errors"])


def test_surfaces_are_conversation_scoped():
    assert apply_messages(CONV, "s1", [_create(), _tree()])["ok"] is True
    other = apply_messages("conv-other", "s1", [_update(items=[{"id": "root", "component": "Column", "props": {"children": []}}])])
    assert other["ok"] is False


# ── 工具 ────────────────────────────────────────────────────────────────────

def test_tool_is_always_available():
    """工具恒定可用。

    2026-10-13 按用户要求移除了 `TLB_A2UI_ENABLED` 环境变量开关，因此不再有
    「关闭时不暴露」这条分支；`feat-a2ui-verify` 里「总开关关闭后回到纯文本」
    那半条验收随之失效，已在需求与开发日志里如实标注。
    """
    assert [tool.name for tool in build_a2ui_tools(CONV)] == ["render_ui"]


def test_tool_description_carries_catalog_and_theme_packs():
    tool = build_a2ui_tools(CONV)[0]
    assert CATALOG_ID in tool.description
    assert "title: 界面顶部可见的短标题" in tool.description
    for theme in THEME_PACKS:
        assert theme in tool.description


def test_render_ui_tool_happy_path_and_errors():
    tool = build_a2ui_tools(CONV)[0]

    missing_summary = json.loads(
        tool.invoke({"surface_id": "s1", "messages": [_create(), _tree()], "summary": "   "})
    )
    assert missing_summary["ok"] is False
    assert missing_summary["errors"][0]["path"] == "/summary"

    bad_id = json.loads(
        tool.invoke({"surface_id": "bad id!", "messages": [_create(), _tree()], "summary": "x"})
    )
    assert bad_id["ok"] is False

    long_title = json.loads(
        tool.invoke({"surface_id": "s1", "messages": [_create(), _tree()], "summary": "x", "title": "太" * 61})
    )
    assert long_title["ok"] is False
    assert long_title["errors"][0]["path"] == "/title"

    ok = json.loads(
        tool.invoke({"surface_id": "s1", "messages": [_create(), _tree()], "summary": "一张卡片", "title": "演示"})
    )
    assert ok["ok"] is True
    assert ok["ui_surface"]["revision"] == 1
    assert ok["ui_surface"]["summary"] == "一张卡片"
    assert ok["ui_surface"]["title"] == "演示"
    assert "文字摘要" in ok["note"]

    retry = json.loads(
        tool.invoke({"surface_id": "s1", "messages": [_update(items=[{"id": "z", "component": "Nope"}])], "summary": "x"})
    )
    assert retry["ok"] is False
    assert "retry_hint" in retry


def test_tools_catalog_lists_render_ui():
    from tlb_agent.tools.catalog import build_tools_catalog

    data = build_tools_catalog()
    core = next(group for group in data["groups"] if group["id"] == "core")
    assert "render_ui" in {tool["name"] for tool in core["tools"]}


def test_catalog_schema_shape():
    schema = catalog_schema()
    assert schema["catalogId"] == CATALOG_ID
    assert schema["themePacks"] == list(THEME_PACKS)
    assert set(schema["components"]) == set(COMPONENTS)
    assert schema["limits"] == LIMITS
    assert schema["icons"] == sorted(ICON_NAMES)


def test_icon_whitelist_matches_installed_lucide():
    """白名单里的图标必须在已装的 lucide-react 里真实存在（名字写错 = 运行时静默降级）。

    别按后缀写死：lucide 1.x 发的是 `.mjs`（早期是 `.js`），写死 `.js` 会让这条守卫
    在目录存在时全线误报、目录不存在时被 skip——等于一个不报警的假守卫（2026-10-01 踩过）。
    这里按 stem 收集，后缀只作过滤。
    """
    root = Path(__file__).resolve().parents[2] / "ui" / "node_modules" / "lucide-react" / "dist"
    candidates = [root / "esm" / "icons", root / "cjs" / "icons"]
    icons_dir = next((path for path in candidates if path.is_dir()), None)
    if icons_dir is None:
        pytest.skip("lucide-react 未安装，跳过图标白名单核对")

    installed = {path.stem for path in icons_dir.iterdir() if path.suffix in {".js", ".mjs"}}
    missing = sorted(name for name in ICON_NAMES if name not in installed)
    assert missing == [], f"白名单中这些图标在 lucide-react 里不存在：{missing}"

def test_frontend_icon_registry_matches_whitelist():
    """前端图标适配注册表（ui/src/components/a2ui/icons.ts）的键必须与 ICON_NAMES 一致。

    R2（REQ-68）把 A2UI 图标改成经前端注册表分发（Radix 为主、lucide 局部回退）。
    两侧漂移会表现为「契约允许的图标名，界面渲染成空占位」——静默降级，故在此互校。
    """
    repo_root = Path(__file__).resolve().parents[2]
    path = repo_root / "ui" / "src" / "components" / "a2ui" / "icons.ts"
    if not path.exists():
        pytest.skip("前端 icons.ts 不存在，跳过图标注册表互校")

    source = path.read_text(encoding="utf-8")
    block = re.search(r"A2UI_ICONS[^=]*=\s*\{(.*?)\n\};", source, re.S)
    assert block, "未在 icons.ts 找到 A2UI_ICONS 表"
    keys = set(re.findall(r'^\s*"?([a-z][a-z-]*)"?:\s*\{', block.group(1), re.M))
    assert keys == set(ICON_NAMES), (
        f"前端注册表与白名单不一致：仅前端 {sorted(keys - ICON_NAMES)}，仅白名单 {sorted(ICON_NAMES - keys)}"
    )


def test_wired_into_agent_tool_surface():
    repo_root = Path(__file__).resolve().parents[2]
    source = (repo_root / "sidecar" / "tlb_agent" / "agents" / "research_agent.py").read_text(encoding="utf-8")
    assert "build_a2ui_tools(conversation_id)" in source
    assert 'if "render_ui" in names' in source



def test_render_ui_guidance_is_default_action():
    """触发规则必须写成「默认动作」，不能退回可选建议。

    回归来源（2026-09-30 实机案例）：用户在真实对话里问「今天有什么新鲜事」，
    模型在思考里明确权衡后选择了纯文本（原话：「我认为纯文本 markdown 列表足够了。就文本吧。」），
    render_ui 一次都没被调用——工具已暴露、开关已开、渲染器已就位，问题出在触发规则太弱。
    """
    from tlb_agent.agents.research_agent import _build_capability_guidance
    from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS

    guidance = _build_capability_guidance(list(A2UI_CATALOG_TOOLS))
    assert "render_ui" in guidance
    assert "默认动作" in guidance, "生成界面必须写成默认动作，否则模型会退回纯文本"
    assert "不要把界面里的条目再复述一遍" in guidance, "必须明确分工，消解「会重复」的顾虑"



# ── 表现力包（feat-a2ui-expression-pack）──────────────────────────────────

def test_expression_pack_components_declared():
    """Chip / Stat / Section 必须声明，且属性集合与前端渲染器能力一一对应。"""
    assert {"Chip", "Stat", "Section"} <= set(COMPONENTS)
    assert set(COMPONENTS["Chip"]["props"]) == {"label", "icon", "tone"}
    assert COMPONENTS["Chip"]["props"]["label"]["required"] is True
    # icon 是 REQ-110 加的视觉锚点槽位：骨架组件不给图标位，整张界面就只能靠文字分层。
    assert set(COMPONENTS["Stat"]["props"]) == {"value", "label", "hint", "tone", "icon"}
    assert COMPONENTS["Stat"]["props"]["value"]["required"] is True
    assert COMPONENTS["Section"]["children"] == ("children",)
    assert set(COMPONENTS["Section"]["props"]) == {"children", "title", "subtitle", "variant", "accent", "icon"}
    assert COMPONENTS["Section"]["props"]["accent"]["values"] == ["primary", "secondary", "warning", "danger"]
    assert catalog_schema()["components"]["Chip"]["props"]["tone"]["values"] == [
        "neutral",
        "primary",
        "secondary",
        "tertiary",
        "error",
    ]


# ── 表达性小元素（feat-a2ui-expressive-tokens）──────────────────────────────

def test_avatar_component_declared():
    """Avatar 必须声明，属性集合与前端渲染器一一对应。

    name 必填是刻意的：它既是"拿不到头像图"时的首字兜底来源，也是无障碍标签，
    所以缺头像图不该成为不写这个组件的理由。
    """
    assert "Avatar" in COMPONENTS
    assert COMPONENTS["Avatar"]["children"] == ()
    assert set(COMPONENTS["Avatar"]["props"]) == {"name", "src", "alt", "size"}
    assert COMPONENTS["Avatar"]["props"]["name"]["required"] is True
    assert COMPONENTS["Avatar"]["props"]["size"]["values"] == ["s", "m", "l"]
    schema = catalog_schema()["components"]["Avatar"]
    assert schema["props"]["src"]["type"] == "url"
    assert schema["props"]["name"]["required"] is True


def test_chip_tone_is_closed_set():
    """tone 必须是闭集，且错误信息要给出可用取值——否则模型只会反复试错。"""
    result = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["c"]}},
                    {"id": "c", "component": "Chip", "props": {"label": "AI 监管", "tone": "critical"}},
                ]
            ),
        ]
    )
    assert result["ok"] is False
    blob = json.dumps(result["errors"], ensure_ascii=False)
    assert "critical" not in blob, "错误信息不应回显模型写的非法值"
    assert "neutral" in blob and "error" in blob


def test_expression_pack_requires_core_fields():
    missing_label = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["c"]}},
                    {"id": "c", "component": "Chip", "props": {"tone": "primary"}},
                ]
            ),
        ]
    )
    assert missing_label["ok"] is False
    assert "label" in json.dumps(missing_label["errors"], ensure_ascii=False)

    missing_value = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["s"]}},
                    {"id": "s", "component": "Stat", "props": {"label": "条数"}},
                ]
            ),
        ]
    )
    assert missing_value["ok"] is False
    assert "value" in json.dumps(missing_value["errors"], ensure_ascii=False)


def test_expression_pack_tree_renders():
    result = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["sec"], "gap": "m"}},
                    {"id": "sec", "component": "Section", "props": {"title": "今日要闻", "children": ["chip", "stat"]}},
                    {"id": "chip", "component": "Chip", "props": {"label": "AI 监管", "icon": "shield", "tone": "primary"}},
                    {"id": "stat", "component": "Stat", "props": {"value": "10", "label": "条", "hint": "24 小时内"}},
                ]
            ),
        ]
    )
    assert result["ok"] is True, result.get("errors")
    assert result["component_count"] == 4
    assert {item["component"] for item in result["components"]} == {"Column", "Section", "Chip", "Stat"}



def test_prompt_block_is_generated_from_contract():
    """提示词里的组件清单必须由契约生成：手写清单会漏掉新组件（实机踩过）。"""
    from tlb_agent.a2ui.catalog import catalog_prompt_block

    block = catalog_prompt_block()
    for name, spec in COMPONENTS.items():
        assert f"{name}(" in block, f"{name} 未出现在提示词清单里"
        for key in spec["props"]:
            assert f"{key}:" in block, f"{name}.{key} 未出现在提示词清单里"
    assert "Chip(" in block and "Stat(" in block and "Section(" in block
    assert "tone:neutral|primary|secondary|tertiary|error" in block
    # 图标枚举不能在提示词里按 name:值 展开（44 个名字会挤占上下文），单独一行列出
    assert "图标名只能取：" in block
    assert "arrow-left" in block


def test_render_ui_description_exposes_new_components():
    """模型是从工具描述里认识组件目录的：新组件必须出现在那里，占位符必须被替换。"""
    from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS

    tool = next(item for item in A2UI_CATALOG_TOOLS if item.name == "render_ui")
    description = tool.description or ""
    assert "__COMPONENTS__" not in description
    assert "__CATALOG_ID__" not in description
    assert "Chip(" in description and "Stat(" in description and "Section(" in description
    assert "NewsItem(" in description and "url:http(s)URL!" in description
    assert "tone:neutral|primary|secondary|tertiary|error" in description


def test_news_item_requires_story_text_and_source_link():
    from tlb_agent.a2ui.catalog import catalog_prompt_block

    assert set(COMPONENTS["NewsItem"]["props"]) == {
        "headline", "summary", "source", "url", "imageUrl", "imageAlt", "category", "time", "prominence",
    }
    assert "NewsItem(" in catalog_prompt_block()
    valid = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["news"]}},
            {"id": "news", "component": "NewsItem", "props": {
                "headline": "今日头条", "summary": "事件的简短正文。", "source": "示例媒体",
                "url": "https://example.com/story", "imageUrl": "https://example.com/photo.jpg",
                "time": "10:30", "prominence": "lead",
            }},
        ]),
    ])
    assert valid["ok"] is True, valid.get("errors")

    for overrides in ({"summary": None}, {"summary": "  "}, {"url": "javascript:alert(1)"}, {"url": "http://127.0.0.1/a"}, {"imageUrl": "file:///tmp/a.png"}):
        props = {"headline": "标题", "summary": "正文。", "source": "媒体", "url": "https://example.com/story"}
        props.update(overrides)
        if "summary" in overrides and overrides["summary"] is None:
            props.pop("summary")
        bad = _apply([_update(items=[{"id": "news", "component": "NewsItem", "props": props}])])
        assert bad["ok"] is False


def test_render_ui_enriches_news_images_from_original_links(monkeypatch):
    from tlb_agent.a2ui import tools as a2ui_tools

    seen = []

    def previews(urls):
        seen.extend(urls)
        return [{"url": urls[0], "image_url": "https://news.example.com/photo.jpg",
                 "published_at": "2026-10-01T10:30:00+08:00"}]

    monkeypatch.setattr(a2ui_tools, "get_article_previews", previews)
    messages = [_create(), _update(items=[
        {"id": "root", "component": "Column", "props": {"children": ["story"]}},
        {"id": "story", "component": "NewsItem", "props": {
            "headline": "今日头条", "summary": "事件的简短正文。", "source": "示例媒体",
            "url": "https://news.example.com/story", "prominence": "lead",
        }},
    ])]
    tool = a2ui_tools.build_a2ui_tools(CONV)[0]
    result = json.loads(tool.invoke({"surface_id": "s1", "messages": messages,
                                     "summary": "新闻摘要", "title": "今日要闻"}))
    assert result["ok"] is True
    story = next(item for item in result["ui_surface"]["components"] if item["id"] == "story")
    assert story["props"]["imageUrl"] == "https://news.example.com/photo.jpg"
    assert story["props"]["time"] == "2026-10-01T10:30:00+08:00"
    assert "imageUrl" not in messages[1]["updateComponents"]["components"][1]["props"]
    assert seen == ["https://news.example.com/story"]


def test_render_ui_enriches_news_time_when_image_already_exists(monkeypatch):
    from tlb_agent.a2ui import tools as a2ui_tools

    def previews(urls):
        return [{"url": urls[0], "image_url": "https://news.example.com/other.jpg",
                 "published_at": "2026-10-01T10:30:00+08:00"}]

    monkeypatch.setattr(a2ui_tools, "get_article_previews", previews)
    messages = [_create(), _update(items=[
        {"id": "root", "component": "Column", "props": {"children": ["story"]}},
        {"id": "story", "component": "NewsItem", "props": {
            "headline": "今日头条", "summary": "事件的简短正文。", "source": "示例媒体",
            "url": "https://news.example.com/story",
            "imageUrl": "https://news.example.com/photo.jpg",
        }},
    ])]
    tool = a2ui_tools.build_a2ui_tools(CONV)[0]
    result = json.loads(tool.invoke({"surface_id": "s1", "messages": messages,
                                     "summary": "新闻摘要", "title": "今日要闻"}))
    assert result["ok"] is True
    story = next(item for item in result["ui_surface"]["components"] if item["id"] == "story")
    assert story["props"]["imageUrl"] == "https://news.example.com/photo.jpg"
    assert story["props"]["time"] == "2026-10-01T10:30:00+08:00"


def test_render_ui_requires_at_least_one_news_image(monkeypatch):
    from tlb_agent.a2ui import tools as a2ui_tools

    monkeypatch.setattr(a2ui_tools, "get_article_previews",
                        lambda urls: [{"url": url, "image_url": "", "published_at": ""} for url in urls])
    messages = [_create(), _update(items=[
        {"id": "root", "component": "Column", "props": {"children": ["story"]}},
        {"id": "story", "component": "NewsItem", "props": {
            "headline": "今日头条", "summary": "事件的简短正文。", "source": "示例媒体",
            "url": "https://news.example.com/story",
        }},
    ])]
    tool = a2ui_tools.build_a2ui_tools(CONV)[0]
    result = json.loads(tool.invoke({"surface_id": "s1", "messages": messages,
                                     "summary": "新闻摘要", "title": "今日要闻"}))
    assert result["ok"] is False
    assert "配图" in result["errors"][0]["message"]
    assert SurfaceStore.get().get_record(CONV, "s1") is None



# ── 表现力包补充（Progress / DataTable）────────────────────────────────────

def test_progress_and_data_table_declared():
    """两个组件必须在契约里声明，rows 是新引入的有界二维类型，提示词清单要跟上。"""
    from tlb_agent.a2ui.catalog import catalog_prompt_block

    assert {"Progress", "DataTable"} <= set(COMPONENTS)
    assert set(COMPONENTS["Progress"]["props"]) == {"value", "label", "variant", "tone"}
    assert COMPONENTS["Progress"]["props"]["value"]["min"] == 0
    assert COMPONENTS["Progress"]["props"]["value"]["max"] == 100
    assert set(COMPONENTS["DataTable"]["props"]) == {"columns", "rows", "caption"}
    # REQ-114：rows 从「有界二维表」放宽为「字面量表或远端只读绑定」，
    # 二维表本身的上限（行/列/单元格）不变，只是多了 {source, select} 一种来源。
    assert COMPONENTS["DataTable"]["props"]["rows"]["type"] == "databinding"
    assert COMPONENTS["DataTable"]["props"]["rows"]["maxRows"] == 30
    block = catalog_prompt_block()
    assert "Progress(" in block and "DataTable(" in block
    assert "rows:str|{path}|{source,select}" in block


def test_progress_value_must_be_in_range():
    result = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["p"]}},
                    {"id": "p", "component": "Progress", "props": {"value": 120}},
                ]
            ),
        ]
    )
    assert result["ok"] is False
    assert "不能大于 100" in json.dumps(result["errors"], ensure_ascii=False)


def test_progress_without_value_is_indeterminate_not_missing():
    """不给 value 是合法的「不确定进度」，不能被当成漏字段。"""
    result = _apply(
        [
            _create(),
            _update(
                items=[
                    {"id": "root", "component": "Column", "props": {"children": ["p"]}},
                    {"id": "p", "component": "Progress", "props": {"variant": "circular", "label": "正在核对"}},
                ]
            ),
        ]
    )
    assert result["ok"] is True, result.get("errors")
    assert result["component_count"] == 2


def test_data_table_rows_shape_is_bounded():
    def run(rows, surface_id: str = "s1"):
        return _apply(
            [
                _create(surface_id),
                _update(
                    surface_id,
                    [
                        {"id": "root", "component": "Column", "props": {"children": ["t"]}},
                        {
                            "id": "t",
                            "component": "DataTable",
                            "props": {"columns": ["来源", "条数"], "rows": rows},
                        },
                    ],
                ),
            ],
            surface_id=surface_id,
        )

    assert run([["The Verge", "3"], ["BBC", "2"]])["ok"] is True
    assert run([["x"]] * 31, "s2")["ok"] is False  # 行数上限
    assert run([["a", "b", "c", "d", "e", "f", "g"]], "s3")["ok"] is False  # 列数上限
    assert run(["The Verge"], "s4")["ok"] is False  # 一行不是列表
    assert run([[1, "2"]], "s5")["ok"] is False  # 单元格不是字符串
    assert run([["The Verge"]], "s6")["ok"] is True  # 缺列不算错：前端按 columns 取用、缺列留空



# ── 实体条目形态（EntityItem / Link / Image 尺寸）──────────────────────────────

def test_entity_item_and_link_declared_with_bounded_attributes():
    """实体条目与链接位必须在契约里声明；attributes 复用有界二维表。"""
    from tlb_agent.a2ui.catalog import catalog_prompt_block

    assert {"EntityItem", "Link"} <= set(COMPONENTS)
    assert set(COMPONENTS["EntityItem"]["props"]) == {
        "title", "subtitle", "image", "imageAlt", "attributes", "source", "prominence", "children",
    }
    attributes = COMPONENTS["EntityItem"]["props"]["attributes"]
    assert attributes["type"] == "rows"
    assert (attributes["maxRows"], attributes["maxColumns"]) == (6, 2)
    assert set(COMPONENTS["Link"]["props"]) == {"label", "href", "icon"}
    assert COMPONENTS["Link"]["props"]["href"]["type"] == "url"

    # 提示词清单由契约生成：新组件与图片档位必须出现在模型能看到的那份文本里
    block = catalog_prompt_block()
    assert "EntityItem(" in block and "attributes:str[][]" in block
    assert "Link(" in block and "href:http(s)URL!" in block
    assert "ratio:auto|1:1|4:3|16:9|3:4" in block

    from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS

    description = next(item for item in A2UI_CATALOG_TOOLS if item.name == "render_ui").description or ""
    assert "EntityItem(" in description and "Link(" in description


def test_entity_item_accepts_product_shape_and_rejects_oversized_attributes():
    """商品条目是 EntityItem 的第一个真实样本：能表达，但属性表必须有界。"""
    valid = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["sku"]}},
            {"id": "sku", "component": "EntityItem", "props": {
                "title": "狗狗四季雨靴 · 中大型犬",
                "subtitle": "防水 + 软底 + 防掉，适合做类目引流基本款。",
                "image": "https://example.com/shoe.jpg",
                "imageAlt": "商品主图",
                "attributes": [["价格", "需登录查看"], ["起订量", "2 双"], ["材质", "TPR 软底"]],
                "source": "1688 供应商 A",
                "prominence": "lead",
                "children": ["detail"],
            }},
            {"id": "detail", "component": "Link", "props": {
                "label": "查看详情", "href": "https://detail.1688.com/offer/1.html",
            }},
        ]),
    ])
    assert valid["ok"] is True, valid.get("errors")

    for overrides in (
        {"title": None},
        {"attributes": [["价格", "1"]] * 7},
        {"attributes": [["价格", "1", "多出来的第三列"]]},
        {"attributes": ["价格"]},
        {"image": "javascript:alert(1)"},
    ):
        props: dict = {"title": "商品", "attributes": [["价格", "1"]]}
        props.update(overrides)
        if overrides.get("title", "x") is None:
            props.pop("title")
        bad = _apply([_update(items=[{"id": "sku", "component": "EntityItem", "props": props}])])
        assert bad["ok"] is False, overrides


def test_link_rejects_non_public_href():
    """外链地址与 NewsItem 同一套闸门：公开 http/https 之外一律拒绝。"""
    created = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["go"]}},
            {"id": "go", "component": "Link", "props": {
                "label": "查看详情", "href": "https://detail.1688.com/offer/1.html",
            }},
        ]),
    ])
    assert created["ok"] is True, created.get("errors")

    for href in ("javascript:alert(1)", "http://127.0.0.1/x", "file:///tmp/a", "https://example.com/a b", "http://localhost/x"):
        bad = _apply([_update(items=[{"id": "go", "component": "Link", "props": {"label": "查看详情", "href": href}}])])
        assert bad["ok"] is False, href


def test_image_ratio_and_size_are_closed_sets():
    """图片档位是闭集：写错要被挡下，而不是静默渲染成奇怪比例。"""
    created = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["pic"]}},
            {"id": "pic", "component": "Image", "props": {
                "src": "https://example.com/a.jpg", "alt": "图", "ratio": "4:3", "size": "s",
            }},
        ]),
    ])
    assert created["ok"] is True, created.get("errors")

    for overrides in ({"ratio": "5:4"}, {"size": "xl"}, {"ratio": "auto"}):
        props: dict = {"src": "https://example.com/a.jpg", "alt": "图", "ratio": "4:3", "size": "s"}
        props.update(overrides)
        result = _apply([_update(items=[{"id": "pic", "component": "Image", "props": props}])])
        assert result["ok"] is (overrides.get("ratio") == "auto"), overrides



# ── 选择组（ChoiceGroup）─────────────────────────────────────────────────────

def test_choice_group_contract_declared():
    """ChoiceGroup 必须声明，且属性集合与前端渲染器能力一一对应。"""
    assert "ChoiceGroup" in COMPONENTS
    assert COMPONENTS["ChoiceGroup"]["children"] == ()
    assert set(COMPONENTS["ChoiceGroup"]["props"]) == {
        "label", "options", "selected", "descriptions", "metrics", "variant", "mode",
        "submit", "name", "action", "confirmLabel", "tone",
    }
    props = COMPONENTS["ChoiceGroup"]["props"]
    assert props["options"]["required"] is True
    assert props["options"]["type"] == "stringlist"
    assert props["options"]["maxItems"] == 6
    # action 自 2026-10-17（REQ-105）改为可选：放进 Form 的字段不再是独立提交点，
    # "独立使用时必须有 action"改由 design-lint L7 守（见 test_a2ui_lint.py）。
    assert props["action"].get("required") is None
    assert props["action"]["type"] == "action"
    assert props["mode"]["values"] == ["single", "multi"]
    assert props["variant"]["values"] == ["plain", "matrix"]
    # 单选默认要显式确认（REQ-104）；instant 是显式开启的旧行为
    assert props["submit"]["values"] == ["confirm", "instant"]
    assert props["name"]["minLength"] == 1
    assert props["name"]["maxLength"] == 40
    assert COMPONENTS["Row"]["props"]["layout"]["values"] == ["two", "three", "metrics"]

    from tlb_agent.a2ui.catalog import catalog_prompt_block

    block = catalog_prompt_block()
    assert "ChoiceGroup(" in block, "契约生成器必须自动带出新组件（手写清单会漏）"
    assert "options:str[]!" in block
    assert "Form(" in block, "新组件必须自动出现在提示词清单里"
    assert "confirm" in block and "instant" in block


def test_choice_group_matrix_details_are_bounded():
    base = {"options": ["甲", "乙"], "variant": "matrix", "action": {"name": "pick"}}
    valid = _apply([_create(), _update(items=[
        {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
        {"id": "cg", "component": "ChoiceGroup", "props": {
            **base, "selected": "甲", "descriptions": ["快速", "节能"], "metrics": [["1.2ms", "99%"], ["4.8ms", "低功耗"]],
        }},
    ])])
    assert valid["ok"] is True, valid.get("errors")

    oversized = _apply([_create(), _update(items=[
        {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
        {"id": "cg", "component": "ChoiceGroup", "props": {
            **base, "metrics": [["a", "b", "c"]],
        }},
    ])])
    assert oversized["ok"] is False


def test_choice_group_tree_renders():
    result = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {
                "label": "接下来做什么？",
                "options": ["先改提示词", "补选择组组件", "两件事一起做"],
                "mode": "single",
                "action": {"name": "choose_next"},
            }},
        ]),
    ])
    assert result["ok"] is True, result.get("errors")
    assert {item["component"] for item in result["components"]} == {"Column", "ChoiceGroup"}


def test_choice_group_options_required_action_optional():
    """options 必填；action 可选（放在 Form 里的字段由表单提交，不再各自提交）。"""
    missing_options = _apply([
        _create("s_missing"),
        _update("s_missing", items=[
            {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {"action": {"name": "pick"}}},
        ]),
    ], surface_id="s_missing")
    assert missing_options["ok"] is False
    assert "options" in json.dumps(missing_options["errors"], ensure_ascii=False)

    in_form = _apply([
        _create("s_form"),
        _update("s_form", items=[
            {"id": "root", "component": "Column", "props": {"children": ["form"]}},
            {"id": "form", "component": "Form", "props": {"action": {"name": "answer"}, "children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {"options": ["甲", "乙"], "name": "pick_one"}},
        ]),
    ], surface_id="s_form")
    assert in_form["ok"] is True, in_form.get("errors")


def test_choice_group_instant_submit_only_for_single():
    """submit=instant 只适用于单选：多选本来就要勾若干个再确认（REQ-104）。"""
    def run(surface_id: str, mode: str, submit: str) -> dict:
        return _apply(
            [
                _create(surface_id),
                _update(surface_id, items=[
                    {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
                    {"id": "cg", "component": "ChoiceGroup", "props": {
                        "options": ["甲", "乙"], "mode": mode, "submit": submit, "action": {"name": "pick"},
                    }},
                ]),
            ],
            surface_id=surface_id,
        )

    single = run("s_single_instant", "single", "instant")
    assert single["ok"] is True, single.get("errors")
    multi = run("s_multi_instant", "multi", "instant")
    assert multi["ok"] is False
    blob = json.dumps(multi["errors"], ensure_ascii=False)
    assert "single" in blob and "instant" in blob
    assert run("s_multi_confirm", "multi", "confirm")["ok"] is True


def test_form_contract_declared():
    """Form 把一屏多问收成一次提交：契约必须与前端渲染器能力一一对应（REQ-105）。"""
    assert "Form" in COMPONENTS
    assert COMPONENTS["Form"]["children"] == ("children",)
    props = COMPONENTS["Form"]["props"]
    assert set(props) == {"children", "action", "confirmLabel"}
    assert props["children"]["type"] == "childlist"
    assert props["children"]["required"] is True
    assert props["action"]["required"] is True
    assert props["action"]["type"] == "action"
    assert props["confirmLabel"]["maxLength"] == 40

    from tlb_agent.a2ui.catalog import component_names

    assert "Form" in component_names()


def test_form_tree_renders_with_named_fields():
    """一次提交的合法形状：Form 带 action，字段写 name、不带 action。"""
    result = _apply([
        _create("s_tree"),
        _update("s_tree", items=[
            {"id": "root", "component": "Column", "props": {"children": ["form"]}},
            {"id": "form", "component": "Form", "props": {
                "confirmLabel": "提交这两个决定", "action": {"name": "choose_decisions"}, "children": ["q1", "q2"]}},
            {"id": "q1", "component": "ChoiceGroup", "props": {
                "label": "下单到哪一步？", "name": "order_boundary",
                "options": ["备到提交前，付款我按", "可以点下单，付款我按"], "mode": "single"}},
            {"id": "q2", "component": "TextField", "props": {"label": "补充说明", "name": "note"}},
        ]),
    ], surface_id="s_tree")
    assert result["ok"] is True, result.get("errors")
    assert {item["component"] for item in result["components"]} == {"Column", "Form", "ChoiceGroup", "TextField"}


def test_form_rejects_missing_action_and_oversized_name():
    missing_action = _apply([
        _create("s_no_action"),
        _update("s_no_action", items=[
            {"id": "root", "component": "Column", "props": {"children": ["form"]}},
            {"id": "form", "component": "Form", "props": {"children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {"options": ["甲"], "name": "a"}},
        ]),
    ], surface_id="s_no_action")
    assert missing_action["ok"] is False
    assert "action" in json.dumps(missing_action["errors"], ensure_ascii=False)

    oversized_name = _apply([
        _create("s_long_name"),
        _update("s_long_name", items=[
            {"id": "root", "component": "Column", "props": {"children": ["form"]}},
            {"id": "form", "component": "Form", "props": {"action": {"name": "answer"}, "children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {"options": ["甲"], "name": "x" * 41}},
        ]),
    ], surface_id="s_long_name")
    assert oversized_name["ok"] is False
    assert "40" in json.dumps(oversized_name["errors"], ensure_ascii=False)


def test_choice_group_rejects_unknown_mode_and_oversized_options():
    bad_mode = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {
                "options": ["甲", "乙"], "mode": "multiple", "action": {"name": "pick"},
            }},
        ]),
    ])
    assert bad_mode["ok"] is False
    blob = json.dumps(bad_mode["errors"], ensure_ascii=False)
    assert "multiple" not in blob, "错误信息不应回显模型写的非法值"
    assert "single" in blob and "multi" in blob

    too_many = _apply([
        _create(),
        _update(items=[
            {"id": "root", "component": "Column", "props": {"children": ["cg"]}},
            {"id": "cg", "component": "ChoiceGroup", "props": {
                "options": [f"选项{i}" for i in range(7)], "action": {"name": "pick"},
            }},
        ]),
    ])
    assert too_many["ok"] is False
    assert "6" in json.dumps(too_many["errors"], ensure_ascii=False)
