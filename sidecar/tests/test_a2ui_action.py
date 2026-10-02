"""L2（feat-a2ui-action-l2）：action.context 上限、ui_action 结构、幂等键。

这一组覆盖的核心不变量是"两处共用同一套边界"：生成期（validator 校验模型写进
`Button.action` 的 context）与提交期（`parse_ui_action` 校验前端提交的 ui_action）
必须同样对待越界内容，否则会出现"生成时放行、提交时拒绝"的行为不一致。
"""

from __future__ import annotations

import pytest

from tlb_agent.a2ui import CATALOG_ID, apply_messages
from tlb_agent.a2ui.action import (
    MAX_CONTEXT_BYTES,
    MAX_CONTEXT_KEYS,
    MAX_CONTEXT_VALUE_LEN,
    build_idempotency_key,
    check_context,
    parse_ui_action,
)
from tlb_agent.a2ui.store import SurfaceStore
from tlb_agent.a2ui.tools import set_a2ui_enabled_for_test

CONV = "conv-l2"


@pytest.fixture(autouse=True)
def _clean_state():
    SurfaceStore.reset()
    set_a2ui_enabled_for_test(None)
    yield
    SurfaceStore.reset()
    set_a2ui_enabled_for_test(None)


def _messages(action: dict) -> list[dict]:
    return [
        {"createSurface": {"surfaceId": "s1", "catalogId": CATALOG_ID}},
        {
            "updateComponents": {
                "surfaceId": "s1",
                "components": [
                    {"id": "root", "component": "Column", "props": {"children": ["submit"]}},
                    {"id": "submit", "component": "Button", "props": {"label": "提交", "action": action}},
                ],
            }
        },
    ]


def _apply(action: dict) -> dict:
    return apply_messages(CONV, "s1", _messages(action), summary="提交按钮")


def _valid_payload(**overrides) -> dict:
    payload = {
        "surfaceId": "s1",
        "componentId": "submit",
        "revision": 3,
        "action": {"name": "choose_plan", "context": {"plan": "B", "people": 2}},
    }
    payload["idempotencyKey"] = build_idempotency_key("s1", "submit", 3, "choose_plan")
    payload.update(overrides)
    return payload


# ── check_context：上限真的生效 ──────────────────────────────────────────────

def test_context_within_bounds_is_kept():
    context, errors = check_context({"kind": "form", "count": 3, "ok": True, "tags": ["a", "b"]})
    assert errors == []
    assert context == {"kind": "form", "count": 3, "ok": True, "tags": ["a", "b"]}


def test_context_rejects_too_many_keys():
    _, errors = check_context({f"k{i}": "v" for i in range(MAX_CONTEXT_KEYS + 1)})
    assert errors and f"最多 {MAX_CONTEXT_KEYS} 个字段" in errors[0]["message"]


def test_context_rejects_nested_and_oversized_values():
    _, nested = check_context({"a": {"b": 1}})
    assert nested and "只能是字符串 / 数字 / 布尔 / 字符串数组" in nested[0]["message"]

    _, too_long = check_context({"a": "x" * (MAX_CONTEXT_VALUE_LEN + 1)})
    assert too_long and "字符" in too_long[0]["message"]

    _, bad_item = check_context({"a": [1, 2]})
    assert bad_item and "数组元素只能是字符串" in bad_item[0]["message"]


def test_context_rejects_payload_over_byte_budget():
    # 12 × 190 字符 = 2280 字节 > 2048：键数与单值长度都在限内，只有总字节越界
    _, errors = check_context({f"k{i}": "x" * 190 for i in range(12)})
    assert errors and f"{MAX_CONTEXT_BYTES} 字节" in errors[0]["message"]


# ── 生成期：模型写超限 context 会被挡下（且合法内容不被误伤）───────────────

def test_generation_gate_blocks_oversized_context():
    result = _apply({"name": "submit", "context": {f"k{i}": "v" for i in range(MAX_CONTEXT_KEYS + 1)}})
    assert result["ok"] is False
    assert any(f"最多 {MAX_CONTEXT_KEYS} 个字段" in e["message"] for e in result["errors"])


def test_generation_gate_keeps_valid_context():
    """正向对照：门禁不是"什么都拒"，合法 context 必须原样保留。"""
    result = _apply({"name": "submit", "context": {"kind": "form", "people": 2}})
    assert result["ok"] is True, result.get("errors")
    submit = next(item for item in result["components"] if item["id"] == "submit")
    assert submit["props"]["action"]["context"] == {"kind": "form", "people": 2}


# ── 提交期：ui_action 结构校验 ───────────────────────────────────────────────

def test_parse_ui_action_accepts_well_formed_payload():
    action, errors = parse_ui_action(_valid_payload())
    assert errors == []
    assert action is not None
    assert (action.surface_id, action.component_id, action.revision, action.name) == ("s1", "submit", 3, "choose_plan")
    assert action.context == {"plan": "B", "people": 2}


def test_parse_ui_action_rejects_mismatched_idempotency_key():
    """幂等键由内容推导：前端发来的键与内容不一致就拒，避免用随机键绕过去重。"""
    action, errors = parse_ui_action(_valid_payload(idempotencyKey="s1:submit:3:other"))
    assert action is None
    assert any("不一致" in e["message"] for e in errors)


def test_parse_ui_action_rejects_oversized_context():
    action, errors = parse_ui_action(
        _valid_payload(action={"name": "choose_plan", "context": {f"k{i}": "v" for i in range(MAX_CONTEXT_KEYS + 1)}})
    )
    assert action is None
    assert any(f"最多 {MAX_CONTEXT_KEYS} 个字段" in e["message"] for e in errors)


@pytest.mark.parametrize(
    "overrides, keyword",
    [
        ({"revision": -1}, "revision"),
        ({"action": {}}, "action.name"),
        ({"action": {"name": "bad name"}}, "action.name"),
        ({"surfaceId": ""}, "surfaceId"),
        ({"idempotencyKey": ""}, "idempotencyKey"),
        ({"componentId": "x" * 65}, "componentId"),
    ],
)
def test_parse_ui_action_rejects_bad_fields(overrides, keyword):
    action, errors = parse_ui_action(_valid_payload(**overrides))
    assert action is None
    assert any(keyword in e["message"] or keyword in e.get("path", "") for e in errors)
