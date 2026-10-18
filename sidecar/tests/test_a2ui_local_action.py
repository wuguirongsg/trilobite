"""L1 本地交互（REQ-106）：`action.kind == "local"` 的契约与两道防线。

本组覆盖的核心不变量是"本地动作不可能变成提交"：
- 生成期：只有白名单操作符与有界的 path/value 能通过，且 local 动作不得带 name/context；
- 提交期：即便前端伪造一个 local 载荷，`parse_ui_action` 也必须显式拒绝，
  而不是靠"没有 name 会被后续校验顺带拒掉"这条副作用。
"""

from __future__ import annotations

import pytest

from tlb_agent.a2ui import CATALOG_ID, apply_messages
from tlb_agent.a2ui.action import (
    MAX_LOCAL_PATH_LEN,
    MAX_LOCAL_PATH_SEGMENTS,
    MAX_LOCAL_VALUE_LEN,
    check_local_action,
    parse_ui_action,
)
from tlb_agent.a2ui.store import SurfaceStore

CONV = "conv-local"


@pytest.fixture(autouse=True)
def _clean_state():
    SurfaceStore.reset()
    yield
    SurfaceStore.reset()


def _apply(action: dict) -> dict:
    messages = [
        {"createSurface": {"surfaceId": "s1", "catalogId": CATALOG_ID}},
        {
            "updateComponents": {
                "surfaceId": "s1",
                "components": [
                    {"id": "root", "component": "Column", "props": {"children": ["next"]}},
                    {"id": "next", "component": "Button", "props": {"label": "下一步", "action": action}},
                ],
            }
        },
    ]
    return apply_messages(CONV, "s1", messages, summary="多步向导")


def _action_of(result: dict) -> dict:
    button = next(item for item in result["components"] if item["id"] == "next")
    return button["props"]["action"]


# ── check_local_action：白名单与上限真的生效 ─────────────────────────────────

def test_local_set_is_normalized():
    action, errors = check_local_action({"kind": "local", "op": "set", "path": "/step", "value": 2})
    assert errors == []
    assert action == {"kind": "local", "op": "set", "path": "/step", "value": 2}


def test_local_toggle_does_not_take_value():
    action, errors = check_local_action({"kind": "local", "op": "toggle", "path": "/open"})
    assert errors == []
    assert action is not None and action["value"] is None


def test_local_rejects_unknown_op():
    action, errors = check_local_action({"kind": "local", "op": "eval", "path": "/x"})
    assert action is None
    assert any("op" in e["message"] for e in errors)


@pytest.mark.parametrize(
    "pointer, keyword",
    [
        ("step", "/"),                       # 不以 / 起头
        ("/" + "a" * MAX_LOCAL_PATH_LEN, "/"),  # 超长
        ("/a/b/c/d/e/f/g", "层"),             # 超深
    ],
)
def test_local_rejects_bad_path(pointer, keyword):
    action, errors = check_local_action({"kind": "local", "op": "set", "path": pointer, "value": 1})
    assert action is None
    assert any(keyword in e["message"] for e in errors)


def test_local_rejects_non_scalar_value():
    action, errors = check_local_action(
        {"kind": "local", "op": "set", "path": "/x", "value": {"nested": 1}}
    )
    assert action is None
    assert any("value" in e["message"] or "value" in e.get("path", "") for e in errors)


def test_local_rejects_oversized_value():
    action, errors = check_local_action(
        {"kind": "local", "op": "set", "path": "/x", "value": "y" * (MAX_LOCAL_VALUE_LEN + 1)}
    )
    assert action is None
    assert any(str(MAX_LOCAL_VALUE_LEN) in e["message"] for e in errors)


def test_local_rejects_set_without_value():
    action, errors = check_local_action({"kind": "local", "op": "set", "path": "/x"})
    assert action is None


def test_local_rejects_name_and_context():
    """local 是本地动作，写成提交型的样子必须被挡下（否则界面上会出现"点了不提交"的提交按钮）。"""
    _, with_name = check_local_action({"kind": "local", "op": "set", "path": "/x", "value": 1, "name": "go"})
    assert with_name and any("name" in e["message"] for e in with_name)

    _, with_ctx = check_local_action(
        {"kind": "local", "op": "set", "path": "/x", "value": 1, "context": {"a": 1}}
    )
    assert with_ctx and any("context" in e["message"] for e in with_ctx)


# ── 生成期：经 apply_messages 的端到端校验 ───────────────────────────────────

def test_generation_gate_keeps_valid_local_action():
    result = _apply({"kind": "local", "op": "add", "path": "/step", "value": 1})
    assert result["ok"] is True, result.get("errors")
    assert _action_of(result) == {"kind": "local", "op": "add", "path": "/step", "value": 1}


def test_generation_gate_rejects_bad_local_op():
    result = _apply({"kind": "local", "op": "shell", "path": "/x", "value": 1})
    assert result["ok"] is False
    assert any("op" in e["message"] for e in result["errors"])


def test_generation_gate_rejects_unknown_kind():
    result = _apply({"kind": "remote", "name": "go"})
    assert result["ok"] is False
    assert any("kind" in e["message"] or "kind" in e.get("path", "") for e in result["errors"])


def test_generation_gate_still_accepts_submit_action():
    """正向对照：加 kind 之后，原提交型（不带 kind）必须不受影响。"""
    result = _apply({"name": "go", "context": {"step": 2}})
    assert result["ok"] is True, result.get("errors")
    assert _action_of(result) == {"name": "go", "context": {"step": 2}}


# ── 提交期：local 载荷必须被显式拒绝 ─────────────────────────────────────────

def test_submission_gate_rejects_local_action():
    payload = {
        "surfaceId": "s1",
        "componentId": "next",
        "revision": 1,
        "action": {"kind": "local", "op": "add", "path": "/step", "value": 1},
        "idempotencyKey": "s1:next:1:add",
    }
    action, errors = parse_ui_action(payload)
    assert action is None
    assert any("local" in e["message"] for e in errors)



# ── Text 的数据绑定（REQ-111）：local 动作要有可见效果 ────────────────────────

def _apply_components(components: list[dict]) -> dict:
    messages = [
        {"createSurface": {"surfaceId": "s1", "catalogId": CATALOG_ID}},
        {"updateComponents": {"surfaceId": "s1", "components": components}},
    ]
    return apply_messages(CONV, "s1", messages, summary="绑定")


def test_text_accepts_path_binding():
    """Text.text 支持 {path}：否则 local 改完 dataModel 没有任何组件消费，效果为空。"""
    result = _apply_components([
        {"id": "root", "component": "Text", "props": {"text": {"path": "/temp"}}},
    ])
    assert result["ok"] is True
    assert result["components"][0]["props"]["text"] == {"path": "/temp"}


def test_text_literal_still_capped_at_4000():
    """放宽成 binding 不等于取消上限：超长字面量必须仍被拒。"""
    result = _apply_components([
        {"id": "root", "component": "Text", "props": {"text": "长" * 4001}},
    ])
    assert result["ok"] is False




# ── visible 条件渲染（REQ-112）：让 local toggle 真正可折叠 ──────────────────

def test_visible_accepts_bool_and_path():
    result = _apply_components([
        {"id": "root", "component": "Column", "props": {"children": ["t1", "t2", "t3"]}},
        {"id": "t1", "component": "Text", "props": {"text": "总是显示"}},
        {"id": "t2", "component": "Text", "props": {"text": "可能隐藏", "visible": False}},
        {"id": "t3", "component": "Text", "props": {"text": "跟随状态", "visible": {"path": "/open"}}},
    ])
    assert result["ok"] is True


def test_visible_rejects_string_literal():
    """"false" 是字符串，前端按真值判断会当成「显示」，属静默错误，契约层直接拒。"""
    result = _apply_components([
        {"id": "root", "component": "Column", "props": {"children": ["t1"]}},
        {"id": "t1", "component": "Text", "props": {"text": "x", "visible": "false"}},
    ])
    assert result["ok"] is False


def test_root_cannot_be_conditional():
    """root 消失等于整张卡片空白，对用户不可解释，契约层拒掉。"""
    result = _apply_components([
        {"id": "root", "component": "Text", "props": {"text": "x", "visible": False}},
    ])
    assert result["ok"] is False
