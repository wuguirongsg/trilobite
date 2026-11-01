"""M01: real SQLite, original-source reads and adversarial lifecycle cases."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from tlb_agent.memory.event_sources import MemorySourceReader, SourceUnavailable, legacy_event
from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import EventDraft, MemoryScope, MemorySource

ALL = MemoryScope(all_projects=True)
P1 = MemoryScope(frozenset({"p1"}), include_global=False)
P2 = MemoryScope(frozenset({"p2"}), include_global=False)


def source(key="m1", *, text="用户要求在离线环境运行。", project="p1", when=100):
    return MemorySource("voice_turn", {"turn_id": key}, "user", text, project, when,
                        "second" if when is not None else "unknown")


def draft(key="requirement", text="用户提出系统必须支持离线运行。"):
    return EventDraft(key, "离线运行要求", text, kind="requirement", evidence_state="stated")


def save(store, item=None, events=None, **kwargs):
    return store.ingest(item or source(), [draft()] if events is None else events, **kwargs)


def conversation(root, *, content="用户原话：必须支持离线运行。", role="user", project="p1", when=1700000000000):
    directory = root / "conversations"
    directory.mkdir(parents=True, exist_ok=True)
    meta = {"id": "c1", "projectBinding": {"projectId": project}} if project else {"id": "c1"}
    (directory / "_index.json").write_text(json.dumps([meta]))
    (directory / "c1.json").write_text(json.dumps([
        {"messageId": "m1", "role": role, "content": content, "createdAt": when},
        {"messageId": "thought", "role": "thought", "content": "internal"},
    ]))
    return MemorySourceReader(root).conversation("c1", "m1")


def test_restart_identity_unknown_time_and_no_raw_copy(tmp_path):
    store = EventMemoryStore(tmp_path)
    original = source(text="原始长对话证据不应整篇复制到事件账本", when=None)
    result = save(store, original)
    event = EventMemoryStore(tmp_path).get(result["event_ids"][0], scope=P1)
    assert event["occurred_at"] is None and event["time_precision"] == "unknown"
    assert event["recorded_at"] > 0 and event["actor"] == "user" and event["project_id"] == "p1"
    assert event["description"] == draft().description
    assert event["source_refs"][0]["revision"] == original.descriptor()["revision"]
    assert "仅供参考" in event["reference_notice"]
    with sqlite3.connect(store.path) as conn:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(memory_batches)")]
        stored = str(conn.execute("SELECT * FROM memory_batches").fetchall())
    assert "text" not in columns and original.text not in stored


def test_atomic_batch_idempotency_and_conflict(tmp_path):
    store = EventMemoryStore(tmp_path)
    result = save(store, events=[draft("a"), draft("b")])
    again = save(store, events=[draft("b"), draft("a")])
    assert again["state"] == "unchanged" and again["event_ids"] == result["event_ids"]
    with pytest.raises(ValueError, match="idempotency_conflict"):
        save(store)
    assert len(store.list(scope=ALL)["items"]) == 2
    with pytest.raises(ValueError, match="description_invalid"):
        save(store, source("m2"), [draft("ok"), draft("bad", "x" * 301)])
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT count(*) FROM memory_batches").fetchone()[0] == 1


def test_mid_transaction_failure_keeps_prior_head_and_all_events(tmp_path):
    store = EventMemoryStore(tmp_path)
    original = save(store)
    with sqlite3.connect(store.path) as conn:
        conn.execute("CREATE TRIGGER simulate_disk_error BEFORE INSERT ON memory_events "
                     "WHEN NEW.event_key='z-fails' BEGIN SELECT RAISE(ABORT,'simulated failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        save(store, replace(source(), text="新的原文"), [draft("a-ok"), draft("z-fails")],
             expected_head=original["batch_id"])
    assert [e["event_id"] for e in store.list(scope=P1)["items"]] == original["event_ids"]
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT count(*) FROM memory_batches").fetchone()[0] == 1
        assert conn.execute("SELECT batch_id FROM memory_heads").fetchone()[0] == original["batch_id"]


def test_concurrent_revisions_require_fresh_head(tmp_path):
    store = EventMemoryStore(tmp_path)
    original = save(store)
    def revise(n):
        try:
            return save(EventMemoryStore(tmp_path), replace(source(), text=f"第{n}个并发修订"),
                        expected_head=original["batch_id"])["state"]
        except ValueError as exc:
            return str(exc)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(revise, [1, 2]))
    assert sorted(outcomes) == ["memory_source_revision_conflict", "saved"]
    assert len(store.list(scope=P1)["items"]) == 1
    assert len(store.list(scope=P1, include_superseded=True)["items"]) == 2


def test_concurrent_same_batch_is_one_write(tmp_path):
    EventMemoryStore(tmp_path)
    def ingest(_):
        return save(EventMemoryStore(tmp_path))
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(ingest, range(12)))
    assert sum(r["state"] == "saved" for r in results) == 1
    assert len(EventMemoryStore(tmp_path).list(scope=ALL)["items"]) == 1


def test_revision_cas_retains_history_and_late_retry_cannot_reactivate(tmp_path):
    store = EventMemoryStore(tmp_path)
    a = save(store)
    updated = replace(source(), text="用户撤销了离线运行要求。")
    with pytest.raises(ValueError, match="revision_conflict"):
        save(store, updated)
    b = save(store, updated, [draft(text="用户撤销先前离线运行要求。")], expected_head=a["batch_id"])
    assert len(store.list(scope=P1)["items"]) == 1
    old = store.get(a["event_ids"][0], scope=P1)
    new = store.get(b["event_ids"][0], scope=P1)
    assert old["status"] == "superseded" and new["supersedes_id"] == old["event_id"]
    assert save(store)["state"] == "unchanged"
    assert store.get(old["event_id"], scope=P1)["status"] == "superseded"
    assert len(store.list(scope=P1, include_superseded=True)["items"]) == 2
    with pytest.raises(ValueError, match="scope_changed"):
        save(store, replace(updated, project_id="p2"), expected_head=b["batch_id"])


def test_empty_extraction_retires_old_events(tmp_path):
    store = EventMemoryStore(tmp_path)
    first = save(store)
    empty = save(store, events=[], extractor_version="event-v2", expected_head=first["batch_id"])
    assert empty["event_ids"] == [] and store.list(scope=P1)["items"] == []
    assert store.get(first["event_ids"][0], scope=P1)["status"] == "superseded"


def test_scope_filters_before_pagination_and_related_sources(tmp_path):
    store = EventMemoryStore(tmp_path)
    p1 = save(store)
    for i in range(5):
        save(store, source(f"other-{i}", project="p2", when=200 + i))
    save(store, source("global", project=None))
    assert store.list(scope=P1, limit=1)["items"][0]["event_id"] == p1["event_ids"][0]
    assert store.get(p1["event_ids"][0], scope=P2) is None
    assert store.forget(p1["event_ids"][0], scope=P2) == 0
    assert len(store.list(scope=MemoryScope())["items"]) == 1
    assert len(store.list(scope=MemoryScope(include_global=False))["items"]) == 0
    related = replace(draft(), related_event_ids=tuple(p1["event_ids"]))
    with pytest.raises(ValueError, match="scope_mismatch"):
        save(store, source("bad", project="p2"), [related])
    with pytest.raises(ValueError, match="trusted_memory_scope"):
        store.list(scope=None)


def test_occurrence_time_pagination_does_not_use_import_order(tmp_path):
    store = EventMemoryStore(tmp_path)
    for key, when in (("new", 200), ("old", 20), ("same", 200), ("unknown", None)):
        save(store, source(key, when=when))
    items, cursor = [], None
    while True:
        page = store.list(scope=P1, limit=1, cursor=cursor)
        items.extend(page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert [e["occurred_at"] for e in items] == [200, 200, 20, None]
    assert len({e["event_id"] for e in items}) == 4
    assert len(store.list(scope=P1, time_from=20, time_to=200, kind="requirement")["items"]) == 3


@pytest.mark.parametrize("value", ["invalid!", "A" * 2000, "WzEsIDAsIDJd", "WzEsIHRydWVd"])
def test_bad_cursor_fails_explicitly(tmp_path, value):
    with pytest.raises(ValueError, match="cursor_invalid"):
        EventMemoryStore(tmp_path).list(scope=P1, cursor=value)


def test_forget_removes_all_versions_and_blocks_renamed_extraction(tmp_path):
    store = EventMemoryStore(tmp_path)
    a = save(store, events=[draft("one"), draft("two")])
    b = save(store, replace(source(), text="新的原文"), expected_head=a["batch_id"])
    assert store.forget(a["event_ids"][0], scope=P1) == 3
    assert store.forget(a["event_ids"][0], scope=P1) == 0
    assert store.list(scope=ALL, include_superseded=True)["items"] == []
    assert store.get(b["event_ids"][0], scope=P1) is None
    result = save(EventMemoryStore(tmp_path), replace(source(), text="第三个版本"), [draft("renamed")],
                  extractor_version="v3", expected_head=b["batch_id"])
    assert result["state"] == "suppressed"
    with sqlite3.connect(store.path) as conn:
        assert all(row[0] == "" for row in conn.execute("SELECT description FROM memory_events"))


def test_conversation_read_window_redaction_and_changed_source(tmp_path):
    original = conversation(tmp_path, content="abcdef password=hiddenvalue 后续内容")
    store = EventMemoryStore(tmp_path)
    eid = save(store, original)["event_ids"][0]
    assert original.occurred_at == 1700000000
    first = store.read_source(eid, scope=P1, limit=3)
    second = store.read_source(eid, scope=P1, offset=first["next_offset"], limit=3)
    assert first["text"] + second["text"] == "abcdef" and first["truncated"]
    assert "hiddenvalue" not in store.read_source(eid, scope=P1)["text"]
    conversation(tmp_path, content="修改后的原文")
    changed = store.read_source(eid, scope=P1)
    assert changed["state"] == "source_changed" and "text" not in changed
    (tmp_path / "conversations" / "c1.json").unlink()
    assert store.read_source(eid, scope=P1)["state"] == "source_unavailable"


def test_source_rebound_or_forgotten_never_returns_body(tmp_path):
    original = conversation(tmp_path)
    store = EventMemoryStore(tmp_path)
    eid = save(store, original)["event_ids"][0]
    conversation(tmp_path, project="p2")
    assert store.read_source(eid, scope=P1)["state"] == "not_found"
    assert store.read_source(eid, scope=ALL)["state"] == "not_found"
    conversation(tmp_path)
    store.forget(eid, scope=P1)
    assert store.read_source(eid, scope=ALL)["state"] == "not_found"
    assert (tmp_path / "conversations" / "c1.json").exists()


def test_hidden_role_unknown_scope_and_legacy_ids(tmp_path):
    conversation(tmp_path)
    reader = MemorySourceReader(tmp_path)
    with pytest.raises(SourceUnavailable):
        reader.conversation("c1", "thought")
    (tmp_path / "conversations" / "_index.json").write_text("[]")
    with pytest.raises(SourceUnavailable, match="scope_unavailable"):
        reader.conversation("c1", "m1")
    conversation(tmp_path, when=None)
    body = [{"role": "user", "content": "old text"}]
    (tmp_path / "conversations" / "c1.json").write_text(json.dumps(body))
    identity = "legacy-c1-0-" + hashlib.sha1(b"old text").hexdigest()[:12]
    old = reader.conversation("c1", identity)
    assert old.occurred_at is None and old.text == "old text"


def test_companion_uses_readonly_authoritative_message(tmp_path):
    path = tmp_path / "trilobite-chat" / "runs.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE companion_messages(message_id TEXT,sender TEXT,content TEXT,project_id TEXT,created_at REAL)")
        conn.execute("INSERT INTO companion_messages VALUES ('b1','agent_b','报告完成但未核验','p1',123)")
    before = path.read_bytes()
    original = MemorySourceReader(tmp_path).companion("b1")
    store = EventMemoryStore(tmp_path)
    event = store.get(save(store, original)["event_ids"][0], scope=P1)
    assert event["actor"] == "agent_b" and original.occurred_at == 123
    assert store.read_source(event["event_id"], scope=P1)["text"] == original.text
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="receipt_required"):
        save(store, original, [replace(draft(), evidence_state="verified")], extractor_version="forged")


@pytest.mark.parametrize("kind,filename,field", [("legacy_user", "user_memory.jsonl", "content"),
                                               ("legacy_experience", "agent_experience.jsonl", "candidate_rule")])
def test_legacy_migration_retains_provenance_without_touch(tmp_path, kind, filename, field):
    path = tmp_path / "projects" / "p1" / "scratch" / "memory" / filename
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"id": "old", field: "旧记录声称某做法有效", "confidence": 1,
                               "status": "trusted", "last_used_at": 5}) + "\n")
    before, mtime = path.read_bytes(), path.stat().st_mtime_ns
    original = MemorySourceReader(tmp_path).legacy(kind, "p1", "old")
    store = EventMemoryStore(tmp_path)
    result = save(store, original, [legacy_event(original)])
    event = store.get(result["event_ids"][0], scope=P1)
    assert event["evidence_state"] == "reported" and event["actor"] == "legacy_agent"
    assert event["occurred_at"] is None
    assert store.read_source(event["event_id"], scope=P1)["state"] == "ready"
    assert path.read_bytes() == before and path.stat().st_mtime_ns == mtime


def test_large_legacy_requires_extraction_not_silent_truncation():
    with pytest.raises(ValueError, match="requires_extraction"):
        legacy_event(MemorySource("legacy_user", {"project_id": "p1", "entry_id": "old"},
                                  "user", "长" * 251, "p1"))


def test_path_traversal_symlink_and_unknown_adapter_are_rejected(tmp_path):
    reader = MemorySourceReader(tmp_path)
    with pytest.raises(SourceUnavailable):
        reader.conversation("../elsewhere", "m1")
    with pytest.raises(SourceUnavailable, match="adapter_unavailable"):
        reader.load("conversation_message", {"path": "/etc/passwd"})
    with pytest.raises(ValueError, match="absolute"):
        EventMemoryStore(Path("relative"))
    with pytest.raises(ValueError, match="absolute"):
        MemorySourceReader(Path("relative"))
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir()
    (tmp_path / "memory").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="outside_data_root"):
        EventMemoryStore(tmp_path)
    (tmp_path / "conversations").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SourceUnavailable, match="outside_data_root"):
        reader.conversation("c1", "m1")
    assert list(outside.iterdir()) == []


def test_source_and_scope_are_immutable_snapshots():
    locator = {"turn_id": "one"}
    original = MemorySource("voice_turn", locator, "user", "public content")
    locator["turn_id"] = "changed"
    assert original.locator["turn_id"] == "one"
    with pytest.raises(TypeError):
        original.locator["turn_id"] = "mutated"
    with pytest.raises(ValueError):
        MemoryScope(include_global="yes")
    with pytest.raises(ValueError):
        MemoryScope(project_ids="p1")
    assert replace(source(), occurred_at=100.0).descriptor() == source().descriptor()


def test_secrets_are_redacted_at_event_boundary_and_never_silently_truncated(tmp_path):
    store = EventMemoryStore(tmp_path)
    secret = "sk-abcdef1234567890"
    raw = "-----BEGIN RSA PRIVATE KEY-----\nprivate-data\n-----END RSA PRIVATE KEY-----"
    result = save(store, source(text=raw), [draft(text=f"用户提及密钥 {secret}")])
    event = store.get(result["event_ids"][0], scope=P1)
    assert secret not in event["description"] and "REDACTED" in event["description"]
    assert "private-data" not in source(text=raw).text
    embedded = source(text='正文 {"api_key":"json-key-value","password":"secret-with-\\\"-quote"} 尾部')
    assert "json-key-value" not in embedded.text and "secret-with" not in embedded.text
    with pytest.raises(ValueError, match="redacted_event_too_long"):
        save(store, source("long"), [draft(text="x" * 290 + " token=z")])
    with pytest.raises(ValueError, match="key_invalid"):
        save(store, source("bad-key"), [draft(key="secret content with spaces")])


@pytest.mark.parametrize("when", [float("nan"), float("inf"), -1, True, "today"])
def test_invalid_time_is_not_silently_replaced_by_now(when):
    with pytest.raises(ValueError, match="timestamp"):
        source(when=when)
