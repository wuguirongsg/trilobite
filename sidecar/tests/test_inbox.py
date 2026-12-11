"""应用内待办：幂等、分类计数与过期。

每个用例用临时 db，不碰真实数据根。
"""

from __future__ import annotations

import time

import pytest

from tlb_agent.core.inbox.store import (
    ACTION,
    INFO,
    InboxStore,
    InboxValidationError,
)


@pytest.fixture()
def store(tmp_path) -> InboxStore:
    return InboxStore(tmp_path / "inbox.db")


def test_same_source_ref_keeps_one_pending(store):
    """同一条日程反复卡在同一步，列表里只能有一条。"""
    first = store.add(kind=ACTION, source="schedule", ref_id="sch1", title="卡住了")
    second = store.add(kind=ACTION, source="schedule", ref_id="sch1", title="又卡住了")
    assert first["id"] == second["id"]
    assert second["title"] == "又卡住了"
    assert len(store.list_items()) == 1


def test_resolved_then_new_one_is_allowed(store):
    first = store.add(kind=ACTION, source="schedule", ref_id="sch1", title="卡住了")
    store.resolve(first["id"], "处理了")
    second = store.add(kind=ACTION, source="schedule", ref_id="sch1", title="又卡住了")
    assert second["id"] != first["id"]


def test_only_action_counts_toward_badge(store):
    store.add(kind=ACTION, source="schedule", ref_id="s1", title="待确认")
    store.add(kind=INFO, source="schedule", ref_id="r1", title="已完成")
    counts = store.counts()
    assert counts[ACTION] == 1 and counts[INFO] == 1
    assert counts["badge"] == 1


def test_action_listed_before_info(store):
    store.add(kind=INFO, source="schedule", ref_id="r1", title="已完成")
    store.add(kind=ACTION, source="schedule", ref_id="s1", title="待确认")
    assert [item["kind"] for item in store.list_items()] == [ACTION, INFO]


def test_stale_action_expires_but_info_stays(store):
    """卡住的待办会过期让位给第二天，已知晓的信息不参与过期。"""
    action = store.add(kind=ACTION, source="schedule", ref_id="s1", title="待确认")
    info = store.add(kind=INFO, source="schedule", ref_id="r1", title="已完成")
    with store._connect() as conn:
        conn.execute("UPDATE inbox_items SET created_at = ?", (time.time() - 25 * 3600,))
    assert store.expire_stale() == 1
    assert store.get(action["id"])["status"] == "expired"
    assert store.get(info["id"])["status"] == "pending"


def test_new_block_reraises_expiry_clock(store):
    """新一次卡住复用同一行时要续期，否则旧时间会让它立刻过期。

    回归：12-09 13:00 磁盘清理日程卡住，内容写进 12-08 13:16 建的那一行，
    created_at 没变，13:16 就被判「超过时限未处理」过期，用户在列表里什么
    都没看到——只看到日程页写着「等待你确认」。
    """
    first = store.add(kind=ACTION, source="schedule", ref_id="s1", title="卡住了",
                      detail={"run_id": "run_a"})
    with store._connect() as conn:
        conn.execute("UPDATE inbox_items SET created_at = ? WHERE id = ?",
                     (time.time() - 23 * 3600, first["id"]))

    second = store.add(kind=ACTION, source="schedule", ref_id="s1", title="又卡住了",
                       detail={"run_id": "run_b"})
    assert second["id"] == first["id"]
    assert second["created_at"] > first["created_at"]
    assert store.expire_stale() == 0
    assert store.get(second["id"])["status"] == "pending"


def test_same_block_keeps_created_at(store):
    """同一次卡住被重复登记只刷新内容，不该借机延长过期时间。"""
    first = store.add(kind=ACTION, source="schedule", ref_id="s1", title="卡住了",
                      detail={"run_id": "run_a"})
    again = store.add(kind=ACTION, source="schedule", ref_id="s1", title="还是卡住",
                      detail={"run_id": "run_a"})
    assert again["created_at"] == first["created_at"]
    assert again["title"] == "还是卡住"
    assert len(store.list_items()) == 1


def test_invalid_kind_rejected(store):
    with pytest.raises(InboxValidationError):
        store.add(kind="urgent", source="schedule", title="x")


def test_close_is_idempotent(store):
    item = store.add(kind=ACTION, source="schedule", ref_id="s1", title="待确认")
    assert store.dismiss(item["id"])["status"] == "dismissed"
    assert store.dismiss(item["id"])["status"] == "dismissed"


def test_detail_roundtrip(store):
    item = store.add(
        kind=ACTION, source="schedule", ref_id="s1", title="待确认",
        detail={"blocked_reason": "提交订单", "tool_calls": [{"name": "browser"}]},
    )
    assert store.get(item["id"])["detail"]["blocked_reason"] == "提交订单"



def test_routes_require_host_token(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import tlb_agent.core.inbox.store as inbox_store
    from tlb_agent.core.inbox.routes import router

    monkeypatch.setenv("TLB_HOST_TOKEN", "test-token")
    inbox = inbox_store.InboxStore(tmp_path / "inbox.db")
    monkeypatch.setattr(inbox_store, "_store", inbox)

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    assert client.get("/internal/inbox").status_code == 403

    item = inbox.add(kind=ACTION, source="schedule", ref_id="s1", title="卡住了")
    headers = {"x-tlb-host-token": "test-token"}

    listed = client.get("/internal/inbox", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    assert listed.json()["counts"]["badge"] == 1

    done = client.post(
        f"/internal/inbox/{item['id']}/resolve",
        headers=headers,
        json={"resolution": "处理了"},
    )
    assert done.status_code == 200
    assert done.json()["item"]["status"] == "resolved"
    assert client.get("/internal/inbox/count", headers=headers).json()["counts"]["badge"] == 0
