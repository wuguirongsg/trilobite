"""设置页事件记忆端点（M05）测试。

直接调用端点协程，避免启动整个 sidecar；数据根用 ``TRILOBITE_DATA_DIR`` 指向临时目录。
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import BackgroundTasks, HTTPException

from tlb_agent.memory import event_capture, event_index, overview as overview_module
from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import EventDraft, MemorySource


def _ingest(store, *, title, project_id=None, kind="decision"):
    source = MemorySource(
        kind="conversation_message",
        locator={"conversation_id": "c1", "message_id": f"m-{title}"},
        actor="assistant",
        text=f"正文：{title}",
        project_id=project_id,
        occurred_at=1_700_000_000.0,
        time_precision="second",
    )
    draft = EventDraft(key="a", title=title, description=f"正文：{title}", kind=kind,
                       evidence_state="reported")
    return store.ingest(source, [draft], extractor_version="test-v1")


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    event_capture.reset_capture_service()
    event_index.EventMemoryIndex.reset()
    overview_module.MemoryOverviewService.reset()
    from tlb_agent import server

    yield server
    event_capture.reset_capture_service()
    event_index.EventMemoryIndex.reset()
    overview_module.MemoryOverviewService.reset()


def _run(coro):
    return asyncio.run(coro)


def test_overview_endpoint_reports_capacity_and_state(api, tmp_path):
    body = _run(api.event_memory_overview(project_id=""))
    assert body["state"] == "empty"
    assert body["text"] == ""
    assert body["max_chars"] == 2000
    assert body["pending_events"] is False

    store = EventMemoryStore(tmp_path)
    _ingest(store, title="决定 A")
    overview_module.MemoryOverviewService.get().generate("")
    filled = _run(api.event_memory_overview(project_id=""))
    assert filled["state"] == "ready"
    assert "决定 A" in filled["text"]
    assert filled["updated_at"]
    assert filled["version"]
    assert filled["pending_events"] is False


def test_overview_refresh_is_scheduled_not_blocking(api):
    background = BackgroundTasks()
    result = _run(api.refresh_event_memory_overview(background, project_id=""))
    assert result["state"] == "scheduled"
    assert len(background.tasks) == 1


def test_list_endpoint_paginates_filters_and_searches(api, tmp_path):
    store = EventMemoryStore(tmp_path)
    for index in range(3):
        _ingest(store, title=f"决定 {index}", kind="decision")
    _ingest(store, title="需求 X", kind="requirement")

    first = _run(api.list_event_memory(q="", kind="", project_id="", cursor="", limit=2))
    assert len(first["items"]) == 2
    assert first["has_more"] is True
    second = _run(api.list_event_memory(q="", kind="", project_id="", cursor=first["next_cursor"], limit=2))
    assert len(second["items"]) == 2

    only_requirements = _run(api.list_event_memory(q="", kind="requirement", project_id="", cursor="", limit=10))
    assert [item["kind"] for item in only_requirements["items"]] == ["requirement"]

    searched = _run(api.list_event_memory(q="需求 X", kind="", project_id="", cursor="", limit=10))
    assert searched["items"][0]["title"] == "需求 X"

    with pytest.raises(HTTPException) as invalid:
        _run(api.list_event_memory(q="", kind="bogus", project_id="", cursor="", limit=10))
    assert invalid.value.status_code == 400


def test_detail_source_and_delete(api, tmp_path):
    store = EventMemoryStore(tmp_path)
    created = _ingest(store, title="决定 A")
    event_id = created["event_ids"][0]

    detail = _run(api.get_event_memory(event_id, project_id=""))
    assert detail["title"] == "决定 A"
    source = _run(api.get_event_memory_source(event_id, project_id="", offset=0, limit=200))
    # 来源是会话文件，测试数据根下不存在时如实返回不可用
    assert source["state"] in {"ready", "source_unavailable"}

    overview_module.MemoryOverviewService.get().generate("")
    assert _run(api.event_memory_overview(project_id=""))["state"] == "ready"

    deleted = _run(api.delete_event_memory(event_id, project_id=""))
    assert deleted["deleted"] >= 1
    with pytest.raises(HTTPException) as missing:
        _run(api.get_event_memory(event_id, project_id=""))
    assert missing.value.status_code == 404
    assert _run(api.event_memory_overview(project_id=""))["state"] == "invalidated"


def test_retry_endpoint_requeues_failed_sources(api, tmp_path):
    store = EventMemoryStore(tmp_path)
    _ingest(store, title="决定 A")
    service = event_capture.get_capture_service()
    queue = service.queue
    queue.enqueue([])
    source = MemorySource(
        kind="conversation_message",
        locator={"conversation_id": "c1", "message_id": "m-retry"},
        actor="user", text="待重试正文", project_id=None, occurred_at=1_700_000_100.0,
        time_precision="second")
    queue.enqueue([source])
    for _ in range(3):  # 达到重试上限后状态才是 failed
        row = queue.claim(1)[0]
        queue.mark_failed(row["source_kind"], row["source_id"], row["revision"], "boom")
    assert queue.stats()["states"].get("failed") == 1

    background = BackgroundTasks()
    result = _run(api.retry_event_memory_capture(background, source_kind="", source_id=""))
    assert result["retried"] == 1
    assert queue.stats()["states"].get("pending") == 1


def test_status_endpoint_exposes_queue_index_and_overview(api):
    status = _run(api.event_memory_status())
    assert "capture" in status and "index" in status and "overview" in status
    assert status["index"]["state"] in {"ready", "degraded", "unavailable", "error"}
    assert "scopes" in status["overview"]
    assert "states" in status["capture"]["queue"]
