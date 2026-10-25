"""REQ-153：A2UI surface 跨 sidecar 重启的持久化，以及"门控不放宽"。

用户可见症状：重启项目（= sidecar 进程重启）后，历史对话里前端仍按消息快照渲染的
界面，一点提交就报「界面已失效（本对话里找不到 surface X）」。原因是 surface 状态
只活在进程内存里，而 L2 准入先查 surface 再比 revision。

本文件钉四条不变量：
① 恢复：丢掉进程内单例（等价重启）后 surface 仍在，revision 从库里继续递增；
② 门控不放宽：重启后 revision 不匹配的提交照样被拒；
③ 删除不可复活：delete 落盘，重启后提交仍报"界面已失效"；
④ 故障降级：持久层打不开时退化为纯内存，render_ui 不崩、不误报 ok=false。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tlb_agent.a2ui import CATALOG_ID, apply_messages
from tlb_agent.a2ui.action import build_idempotency_key
from tlb_agent.a2ui.store import SurfaceStore
from tlb_agent.a2ui.submission import resolve_submission, submission_turn_id

CONV = "conv-a2ui-persist"


@pytest.fixture(autouse=True)
def _clean_state():
    SurfaceStore.reset()
    yield
    SurfaceStore.reset()


def _restart() -> SurfaceStore:
    """模拟 sidecar 进程重启：丢弃内存单例，保留持久层。"""
    SurfaceStore.reset(clear_persisted=False)
    return SurfaceStore.get()


def _create_messages() -> list[dict]:
    return [
        {"createSurface": {"surfaceId": "s1", "catalogId": CATALOG_ID}},
        {
            "updateComponents": {
                "surfaceId": "s1",
                "components": [
                    {"id": "root", "component": "Column", "props": {"children": ["submit"]}},
                    {
                        "id": "submit",
                        "component": "Button",
                        "props": {"label": "确认", "action": {"name": "choose_plan", "context": {"plan": "B"}}},
                    },
                ],
            }
        },
    ]


def _make_surface() -> int:
    result = apply_messages(CONV, "s1", _create_messages(), summary="选品确认", title="方案确认")
    assert result["ok"] is True, result.get("errors")
    assert result["revision"] == 1
    return int(result["revision"])


def _submission_message(revision: int):
    payload = {
        "surfaceId": "s1",
        "componentId": "submit",
        "revision": revision,
        "action": {"name": "choose_plan", "context": {"plan": "B"}},
    }
    payload["idempotencyKey"] = build_idempotency_key("s1", "submit", revision, "choose_plan")
    return SimpleNamespace(role="user", content="", ui_action=payload)


def _turn_id(message) -> str:
    return submission_turn_id(message.ui_action["idempotencyKey"])


# ── ① 恢复 ──────────────────────────────────────────────────────────────────

def test_surface_survives_restart():
    _make_surface()
    store = _restart()

    record = store.get_record(CONV, "s1")
    assert record is not None, "重启后 surface 丢失：历史界面会变成看得见、点不动"
    assert record["revision"] == 1
    assert record["summary"] == "选品确认"
    assert record["title"] == "方案确认"
    assert set(record["components"]) == {"root", "submit"}


def test_revision_keeps_incrementing_after_restart():
    """revision 不能因为重启归零：归零会让旧卡片的提交重新变得"合法"。"""
    _make_surface()
    store = _restart()

    result = apply_messages(
        CONV,
        "s1",
        [
            {
                "updateComponents": {
                    "surfaceId": "s1",
                    "components": [
                        {"id": "root", "component": "Column", "props": {"children": ["note"]}},
                        {"id": "note", "component": "Text", "props": {"text": "已更新"}},
                    ],
                }
            }
        ],
        summary="更新",
        store=store,
    )
    assert result["ok"] is True, result.get("errors")
    assert result["revision"] == 2
    assert result["created"] is False


def test_restart_keeps_surface_listing_and_count():
    _make_surface()
    store = _restart()
    assert store.count(CONV) == 1
    assert [r["surface_id"] for r in store.list_records(CONV)] == ["s1"]


# ── ② 门控不放宽 ────────────────────────────────────────────────────────────

def test_submission_admitted_after_restart():
    revision = _make_surface()
    _restart()

    message = _submission_message(revision)
    outcome = resolve_submission(CONV, [message], _turn_id(message))
    assert outcome.kind == "ok", outcome.reason
    assert outcome.action is not None and outcome.action.name == "choose_plan"


def test_stale_submission_still_rejected_after_restart():
    revision = _make_surface()
    store = _restart()
    bumped = apply_messages(
        CONV,
        "s1",
        [
            {
                "updateComponents": {
                    "surfaceId": "s1",
                    "components": [
                        {"id": "root", "component": "Column", "props": {"children": ["note"]}},
                        {"id": "note", "component": "Text", "props": {"text": "已更新"}},
                    ],
                }
            }
        ],
        summary="更新",
        store=store,
    )
    assert bumped["ok"] is True, bumped.get("errors")

    message = _submission_message(revision)  # 旧修订：界面已经前进了
    outcome = resolve_submission(CONV, [message], _turn_id(message))
    assert outcome.kind == "rejected"
    assert "界面已更新" in outcome.reason


def test_surface_is_still_conversation_scoped_after_restart():
    revision = _make_surface()
    _restart()

    message = _submission_message(revision)
    outcome = resolve_submission("another-conv", [message], _turn_id(message))
    assert outcome.kind == "rejected"
    assert "界面已失效" in outcome.reason


# ── ③ 删除不可复活 ──────────────────────────────────────────────────────────

def test_deleted_surface_stays_gone_after_restart():
    revision = _make_surface()
    deleted = apply_messages(CONV, "s1", [{"deleteSurface": {"surfaceId": "s1"}}], summary="删除")
    assert deleted["ok"] is True and deleted["deleted"] is True

    store = _restart()
    assert store.get_record(CONV, "s1") is None

    message = _submission_message(revision)
    outcome = resolve_submission(CONV, [message], _turn_id(message))
    assert outcome.kind == "rejected"
    assert "界面已失效" in outcome.reason


# ── ④ 故障降级 ──────────────────────────────────────────────────────────────

def test_unwritable_persist_layer_degrades_to_memory(tmp_path, monkeypatch):
    """持久层打不开（这里用目录当库文件）时，界面照旧可用，只是不跨重启。

    必须走单例：`resolve_submission` 读的是 `SurfaceStore.get()`，注入实例测不到降级后的提交路径。
    """
    from tlb_agent.a2ui import store as store_module

    monkeypatch.setattr(store_module, "surface_db_path", lambda: tmp_path)
    store = SurfaceStore.get()

    result = apply_messages(CONV, "s1", _create_messages(), summary="选品确认")
    assert result["ok"] is True, result.get("errors")
    assert store.get_record(CONV, "s1") is not None

    message = _submission_message(result["revision"])
    outcome = resolve_submission(CONV, [message], _turn_id(message))
    assert outcome.kind == "ok", outcome.reason


def test_corrupted_row_is_skipped_not_fatal(tmp_path):
    import sqlite3

    from tlb_agent.a2ui.store import surface_db_path

    _make_surface()
    with sqlite3.connect(surface_db_path()) as conn:
        conn.execute("UPDATE a2ui_surfaces SET record = '{not json'")

    store = _restart()
    assert store.get_record(CONV, "s1") is None   # 坏行只跳过
    assert store.count(CONV) == 0                  # 不抛、不阻塞其它 surface


def test_reset_clears_persisted_state_by_default():
    """默认 reset 仍是"世界干净"：既有测试的前置假设不能被持久化悄悄破坏。"""
    _make_surface()
    SurfaceStore.reset()
    assert SurfaceStore.get().get_record(CONV, "s1") is None
