from __future__ import annotations

import json
import os
import time

import pytest

from tlb_agent.autonomy.event_store import EventStore
from tlb_agent.autonomy.models import PerceptEvent
from tlb_agent.autonomy.reflex import ReflexConfig
from tlb_agent.autonomy.runtime import AutonomyRuntime
from tlb_agent.autonomy.sensors.test_run import TestRunReport


def _event(event_id: str, observed_at: float, **overrides) -> dict:
    payload = {
        "id": event_id,
        "source": "web",
        "kind": "new_evidence",
        "summary": f"title {event_id}",
        "salience": 0.5,
        "novelty": 0.5,
        "confidence": 0.8,
        "cost": 0.1,
        "risk": 0.1,
        "dedupe_key": f"web:{event_id}",
        "payload_ref": f"https://example.com/{event_id}",
        "related_goal_ids": [],
        "observed_at": observed_at,
    }
    payload.update(overrides)
    return payload


def test_insert_and_recent_returns_newest_first(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    for index in range(5):
        store.insert(_event(f"e{index}", 100.0 + index))

    recent = store.recent(limit=3)

    assert [item["id"] for item in recent] == ["e4", "e3", "e2"]
    assert store.count() == 5
    assert recent[0]["related_goal_ids"] == []


def test_insert_is_idempotent_on_id(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    store.insert(_event("dup", 100.0))
    store.insert(_event("dup", 200.0))

    assert store.count() == 1


def test_migrate_jsonl_imports_and_archives(tmp_path) -> None:
    jsonl = tmp_path / "events.jsonl"
    jsonl.write_text(
        "\n".join(json.dumps(_event(f"e{index}", 100.0 + index)) for index in range(4)) + "\n",
        encoding="utf-8",
    )
    store = EventStore(tmp_path / "events.db")

    imported = store.migrate_jsonl(jsonl)

    assert imported == 4
    assert store.count() == 4
    assert not jsonl.exists()
    assert list(tmp_path.glob("events.jsonl.migrated-*"))


def test_migrate_is_idempotent_across_restarts(tmp_path) -> None:
    jsonl = tmp_path / "events.jsonl"
    jsonl.write_text(json.dumps(_event("e1", 100.0)) + "\n", encoding="utf-8")

    first = EventStore(tmp_path / "events.db")
    first.migrate_jsonl(jsonl)

    jsonl.write_text(
        json.dumps(_event("e1", 100.0)) + "\n" + json.dumps(_event("e2", 200.0)) + "\n",
        encoding="utf-8",
    )
    second = EventStore(tmp_path / "events.db")
    second.migrate_jsonl(jsonl)

    assert second.count() == 2


def test_runtime_migrates_legacy_jsonl_on_init(tmp_path) -> None:
    jsonl = tmp_path / "events.jsonl"
    jsonl.write_text(json.dumps(_event("legacy", 100.0)) + "\n", encoding="utf-8")

    runtime = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))

    assert runtime.event_store.count() == 1
    assert not jsonl.exists()


def test_runtime_persists_events_to_sqlite(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: 100.0,
    )
    runtime.ingest_test_run(
        TestRunReport(
            command="pytest tests/test_foo.py",
            exit_code=1,
            log_excerpt="fail",
            observed_at=100.0,
        )
    )

    assert runtime.event_store.count() == 1
    assert not (tmp_path / "events.jsonl").exists()
    assert runtime.snapshot()["situation"]["facts"]


def test_prune_drops_events_outside_retention(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    now = 1_000_000_000.0
    store.insert(_event("old", now - 731 * 86_400))
    store.insert(_event("fresh", now))

    deleted = store.prune(now=now)

    assert deleted == 1
    assert [item["id"] for item in store.recent(10)] == ["fresh"]


def test_prune_enforces_max_events_keeping_newest(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    for index in range(6):
        store.insert(_event(f"e{index}", 100.0 + index))

    deleted = store.prune(now=1000.0, max_events=4)

    assert deleted == 2
    assert [item["id"] for item in store.recent(10)] == ["e5", "e4", "e3", "e2"]


def test_runtime_prune_removes_orphan_test_logs(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: 100.0,
    )
    log_dir = tmp_path / "test-logs"
    log_dir.mkdir()
    orphan = log_dir / "orphan.log"
    orphan.write_text("old", encoding="utf-8")
    stale = time.time() - 7200
    os.utime(orphan, (stale, stale))

    runtime._prune_events(100.0)

    assert not orphan.exists()


def test_runtime_prune_keeps_referenced_test_logs(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: 100.0,
    )
    log_dir = tmp_path / "test-logs"
    log_dir.mkdir()
    kept = log_dir / "kept.log"
    kept.write_text("boom", encoding="utf-8")
    stale = time.time() - 7200
    os.utime(kept, (stale, stale))
    runtime.event_store.insert(_event("evt", 100.0, payload_ref="test-log:kept"))

    runtime._prune_events(100.0)

    assert kept.exists()


def test_query_filters_and_paginates(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    store.insert(_event("a", 300.0, source="web"))
    store.insert(_event("b", 200.0, source="web"))
    store.insert(_event("c", 100.0, source="tool"))
    store.insert(_event("d", 50.0, source="web"))

    page1, cursor = store.query(sources=["web"], limit=2)

    assert [item["id"] for item in page1] == ["a", "b"]
    assert cursor

    page2, cursor2 = store.query(sources=["web"], limit=2, cursor=cursor)

    assert [item["id"] for item in page2] == ["d"]
    assert cursor2 is None


def test_query_keyword_search(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    store.insert(_event("a", 300.0, summary="climate summit opens"))
    store.insert(_event("b", 200.0, summary="stock market rally"))

    hits, _ = store.query(q="climate")
    short, _ = store.query(q="AI")

    assert [item["id"] for item in hits] == ["a"]
    assert short == []


def test_query_disposition_filter(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    store.insert(_event("rec", 200.0))
    store.insert(_event("inv", 100.0, dedupe_key="test-run:pytest tests/test_x.py"))

    investigable, _ = store.query(disposition="investigable")
    recorded, _ = store.query(disposition="recorded")

    assert [item["id"] for item in investigable] == ["inv"]
    assert [item["id"] for item in recorded] == ["rec"]


def test_query_rejects_invalid_cursor(tmp_path) -> None:
    store = EventStore(tmp_path / "events.db")
    store.insert(_event("a", 300.0))

    with pytest.raises(ValueError):
        store.query(cursor="not-a-cursor!!")


def test_runtime_query_events_end_to_end(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: 100.0,
    )
    runtime.ingest(
        PerceptEvent(
            source="web",
            kind="new_evidence",
            summary="climate summit opens",
            dedupe_key="web:1",
            observed_at=100.0,
        )
    )
    runtime.ingest(
        PerceptEvent(
            source="tool",
            kind="test_failed",
            summary="pytest failed",
            dedupe_key="tool:1",
            observed_at=99.0,
        )
    )

    items, cursor = runtime.query_events(sources=["web"])

    assert [item["source"] for item in items] == ["web"]
    assert cursor is None


def test_read_test_log_only_allows_existing_run_ids(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: 100.0,
    )
    log_dir = tmp_path / "test-logs"
    log_dir.mkdir()
    (log_dir / "run1.log").write_text("boom", encoding="utf-8")

    assert runtime.read_test_log("run1") == "boom"
    assert runtime.read_test_log("missing") is None
    assert runtime.read_test_log("../run1") is None
