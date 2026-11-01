"""历史回填（M06）测试：盘点、幂等续跑、暂停、部分完成、删除不复活。"""
from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

from tlb_agent.memory.backfill import BackfillService
from tlb_agent.memory.event_capture import MemoryEventExtractor
from tlb_agent.memory.event_index import EventMemoryIndex
from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import EventDraft, MemoryScope
from tlb_agent.memory.overview import MemoryOverviewService


class StubExtractor(MemoryEventExtractor):
    """不调用模型的抽取器；``fail=True`` 用于验证失败被如实记录。"""

    def __init__(self, *, fail: bool = False):
        super().__init__()
        self.fail = fail
        self.digests = 0
        self.extracts = 0

    async def digest(self, transcript, **kwargs):
        self.digests += 1
        if self.fail:
            raise RuntimeError("model unavailable")
        return [EventDraft(key="d1", title="会话主线", description="一段会话的主线。",
                           kind="requirement", evidence_state="reported")], "stub"

    async def extract(self, source):
        self.extracts += 1
        if self.fail:
            raise RuntimeError("model unavailable")
        return [EventDraft(key="e1", title=f"来源 {source.kind}",
                           description=source.text[:80] or "（空）",
                           kind="result", evidence_state="reported")], "stub"


def _write_conversations(root, count=1, messages=3):
    base = root / "conversations"
    base.mkdir(parents=True, exist_ok=True)
    index = []
    for ordinal in range(count):
        conversation_id = f"c{ordinal}"
        index.append({"id": conversation_id, "updatedAt": 1_700_000_000_000 + ordinal})
        payload = [
            {"messageId": f"m{ordinal}-{i}", "role": "user" if i % 2 == 0 else "assistant",
             "content": f"第 {i} 条消息", "createdAt": 1_700_000_000_000 + i * 1000}
            for i in range(messages)
        ]
        (base / f"{conversation_id}.json").write_text(json.dumps(payload), encoding="utf-8")
    (base / "_index.json").write_text(json.dumps(index), encoding="utf-8")


def _write_ledger(root):
    conn = sqlite3.connect(str(root / "trilobite.db"))
    conn.execute("CREATE TABLE requirements(id TEXT PRIMARY KEY, project_id TEXT, title TEXT, "
                 "description TEXT, acceptance_criteria TEXT, status TEXT, created_at TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO requirements VALUES('r1','p1','需求一','描述一','验收一','ready',"
                 "'2026-01-01','2026-01-01')")
    conn.commit()
    conn.close()


def _write_runs(root):
    path = root / "trilobite-chat"
    path.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path / "runs.db"))
    conn.execute("CREATE TABLE companion_messages(message_id TEXT PRIMARY KEY, sender TEXT, content TEXT, "
                 "project_id TEXT, created_at REAL)")
    conn.execute("INSERT INTO companion_messages VALUES('cm1','agent_b','伙伴结论',NULL,1.0)")
    conn.commit()
    conn.close()


@pytest.fixture()
def service(tmp_path):
    _write_conversations(tmp_path, count=1, messages=3)
    _write_ledger(tmp_path)
    _write_runs(tmp_path)
    EventMemoryIndex.reset()
    MemoryOverviewService.reset()
    yield BackfillService(tmp_path, store=EventMemoryStore(tmp_path), extractor=StubExtractor(),
                          finish_side_effects=False)
    EventMemoryIndex.reset()
    MemoryOverviewService.reset()


def test_inventory_covers_all_sources(service):
    sources = service.inventory()["sources"]
    assert set(sources) == {"conversation_message", "companion_message", "project_record",
                            "run_event", "legacy_user", "voice_turn"}
    assert sources["conversation_message"]["sessions"] == 1
    assert sources["conversation_message"]["units"] == 1
    assert sources["companion_message"]["units"] == 1
    assert sources["project_record"]["requirements"] == 1
    assert sources["legacy_user"]["state"] == "removed"


def test_dry_run_does_not_touch_ledger(service, tmp_path):
    assert service.start(dry_run=True)["state"] == "dry_run"
    assert EventMemoryStore(tmp_path).list(scope=MemoryScope(all_projects=True))["items"] == []


def test_backfill_is_idempotent(service, tmp_path):
    assert service.start()["state"] == "started"
    first = asyncio.run(service.run_until_stop())
    store = EventMemoryStore(tmp_path)
    assert first["status"] == "done"
    assert first["processed"] >= 2
    after_first = len(store.list(scope=MemoryScope(all_projects=True))["items"])
    assert after_first >= 2

    service.start()
    second = asyncio.run(service.run_until_stop())
    assert second["status"] == "done"
    assert second["skipped"] >= 1
    assert len(store.list(scope=MemoryScope(all_projects=True))["items"]) == after_first


def test_pause_keeps_cursor_and_resumes(service):
    service.start()
    asyncio.run(service.run_chunk(budget=1))
    paused = service.pause()
    assert paused["status"] == "paused"
    assert paused["cursor"] >= 1
    assert asyncio.run(service.run_chunk(budget=4))["state"] == "idle"
    resumed = service.resume()
    assert resumed["status"] == "running"
    assert resumed["cursor"] == paused["cursor"]


def test_failures_are_reported_as_partial(tmp_path):
    _write_conversations(tmp_path)
    failing = BackfillService(tmp_path, store=EventMemoryStore(tmp_path),
                              extractor=StubExtractor(fail=True), finish_side_effects=False)
    failing.start()
    status = asyncio.run(failing.run_until_stop())
    assert status["status"] == "done"
    assert status["failed"] >= 1
    assert status["partial"] is True
    assert status["failures"]


def test_deleted_sources_are_not_resurrected(service, tmp_path):
    service.start()
    asyncio.run(service.run_until_stop())
    store = EventMemoryStore(tmp_path)
    items = store.list(scope=MemoryScope(all_projects=True))["items"]
    assert items
    assert store.forget(items[0]["event_id"], scope=MemoryScope(all_projects=True)) >= 1

    service.start()
    again = asyncio.run(service.run_until_stop())
    assert again["status"] == "done"
    assert len(store.list(scope=MemoryScope(all_projects=True))["items"]) == len(items) - 1
