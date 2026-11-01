"""Transactional event-memory foundation; no automatic collection or LLM calls.

The ledger stores short event descriptions and source identities, not copies of
whole conversations. All reads require an explicit, trusted MemoryScope.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .event_sources import MemorySourceReader, SourceUnavailable, absolute_root
from .events import EventDraft, MemoryScope, MemorySource, REFERENCE_NOTICE, canonical, digest, timestamp

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_batches (
 batch_id TEXT PRIMARY KEY, source_kind TEXT NOT NULL, source_id TEXT NOT NULL,
 source_revision TEXT NOT NULL, source_json TEXT NOT NULL, project_id TEXT,
 extractor_version TEXT NOT NULL, fingerprint TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_heads (
 source_kind TEXT NOT NULL, source_id TEXT NOT NULL, batch_id TEXT NOT NULL,
 project_id TEXT, PRIMARY KEY(source_kind,source_id)
);
CREATE TABLE IF NOT EXISTS memory_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
 batch_id TEXT NOT NULL REFERENCES memory_batches(batch_id), event_key TEXT NOT NULL,
 project_id TEXT, actor TEXT NOT NULL, occurred_at REAL, time_precision TEXT NOT NULL,
 recorded_at REAL NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
 kind TEXT NOT NULL, evidence_state TEXT NOT NULL, related_json TEXT NOT NULL,
 supersedes_id TEXT, status TEXT NOT NULL CHECK(status IN ('active','superseded','deleted')),
 UNIQUE(batch_id,event_key)
);
CREATE INDEX IF NOT EXISTS memory_events_scope_time ON memory_events(project_id,occurred_at,seq);
CREATE INDEX IF NOT EXISTS memory_events_batch ON memory_events(batch_id);
CREATE TABLE IF NOT EXISTS memory_tombstones (
 source_kind TEXT NOT NULL, source_id TEXT NOT NULL, project_id TEXT,
 deleted_at REAL NOT NULL, PRIMARY KEY(source_kind,source_id)
);
CREATE TABLE IF NOT EXISTS memory_overview_invalidations (
 scope_key TEXT NOT NULL, at REAL NOT NULL
);
"""


class EventMemoryStore:
    def __init__(self, root: Path | None = None):
        if root is None:
            from tlb_agent.core.paths import data_root
            root = data_root()
        self.root = absolute_root(root)
        self.path = (self.root / "memory" / "events-v1" / "events.db").resolve()
        if not self.path.is_relative_to(self.root):
            raise ValueError("memory_storage_outside_data_root")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _scope(scope: MemoryScope) -> tuple[str, list]:
        if not isinstance(scope, MemoryScope):
            raise ValueError("trusted_memory_scope_required")
        parts, args = [], []
        if scope.include_global:
            parts.append("e.project_id IS NULL")
        if scope.all_projects:
            parts.append("e.project_id IS NOT NULL")
        elif scope.project_ids:
            parts.append("e.project_id IN (" + ",".join("?" for _ in scope.project_ids) + ")")
            args.extend(sorted(scope.project_ids))
        return "(" + " OR ".join(parts or ["0"]) + ")", args

    def ingest(self, source: MemorySource, events: list[EventDraft], *, extractor_version: str = "event-v1",
               expected_head: str | None = None) -> dict:
        """Atomic replacement of a source's extraction, with CAS and idempotency.

        The trusted source adapter owns source metadata. This is not a model tool
        or public HTTP writer. An empty successful batch retires old events.
        """
        if not isinstance(extractor_version, str) or not extractor_version or len(extractor_version) > 128:
            raise ValueError("memory_extractor_version_invalid")
        if len(events) > 64:
            raise ValueError("memory_batch_too_large")
        drafts = sorted((event.normalized() for event in events), key=lambda row: row["key"])
        if any(row["evidence_state"] == "verified" for row in drafts) and (
                source.kind != "run_event" or source.actor != "runtime"):
            raise ValueError("memory_verification_receipt_required")
        if len({row["key"] for row in drafts}) != len(drafts):
            raise ValueError("memory_duplicate_event_key")
        descriptor = source.descriptor()
        source_id = descriptor["source_id"]
        batch_id = digest([source.kind, source_id, descriptor["revision"], extractor_version])
        fingerprint = digest([descriptor, drafts])
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM memory_tombstones WHERE source_kind=? AND source_id=?",
                            (source.kind, source_id)).fetchone():
                return {"batch_id": None, "event_ids": [], "state": "suppressed"}
            previous = conn.execute("SELECT fingerprint FROM memory_batches WHERE batch_id=?", (batch_id,)).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise ValueError("memory_idempotency_conflict")
                ids = [r[0] for r in conn.execute("SELECT event_id FROM memory_events WHERE batch_id=? ORDER BY event_key",
                                                  (batch_id,)).fetchall()]
                return {"batch_id": batch_id, "event_ids": ids, "state": "unchanged"}
            head = conn.execute("SELECT batch_id,project_id FROM memory_heads WHERE source_kind=? AND source_id=?",
                                (source.kind, source_id)).fetchone()
            if (head["batch_id"] if head else None) != expected_head:
                raise ValueError("memory_source_revision_conflict")
            if head and head["project_id"] != source.project_id:
                raise ValueError("memory_source_scope_changed")
            for draft in drafts:
                for related in draft["related_event_ids"]:
                    row = conn.execute("SELECT project_id FROM memory_events WHERE event_id=? AND status!='deleted'",
                                       (related,)).fetchone()
                    if row is None or row["project_id"] != source.project_id:
                        raise ValueError("memory_related_event_scope_mismatch")
            prior = {}
            if head:
                prior = {r["event_key"]: r["event_id"] for r in conn.execute(
                    "SELECT event_key,event_id FROM memory_events WHERE batch_id=?", (head["batch_id"],)).fetchall()}
                conn.execute("UPDATE memory_events SET status='superseded' WHERE batch_id=? AND status='active'",
                             (head["batch_id"],))
            conn.execute("INSERT INTO memory_batches VALUES (?,?,?,?,?,?,?,?,?)",
                         (batch_id, source.kind, source_id, descriptor["revision"], canonical(descriptor),
                          source.project_id, extractor_version, fingerprint, now))
            ids = []
            for draft in drafts:
                event_id = digest([batch_id, draft["key"]])
                conn.execute("INSERT INTO memory_events(event_id,batch_id,event_key,project_id,actor,occurred_at,"
                             "time_precision,recorded_at,title,description,kind,evidence_state,related_json,"
                             "supersedes_id,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'active')",
                             (event_id, batch_id, draft["key"], source.project_id, source.actor, source.occurred_at,
                              source.time_precision, now, draft["title"], draft["description"], draft["kind"],
                              draft["evidence_state"], canonical(draft["related_event_ids"]), prior.get(draft["key"])))
                ids.append(event_id)
            conn.execute("INSERT INTO memory_heads VALUES (?,?,?,?) ON CONFLICT(source_kind,source_id) "
                         "DO UPDATE SET batch_id=excluded.batch_id", (source.kind, source_id, batch_id, source.project_id))
        return {"batch_id": batch_id, "event_ids": ids, "state": "saved"}

    @staticmethod
    def _event(row) -> dict:
        result = dict(row)
        result["related_event_ids"] = json.loads(result.pop("related_json"))
        result["source_refs"] = [json.loads(result.pop("source_json"))]
        result["reference_notice"] = REFERENCE_NOTICE
        return result

    def head(self, source_kind: str, source_id: str) -> str | None:
        """当前来源版本头；连续修订以此为 CAS 期望值。"""
        with self._connect() as conn:
            row = conn.execute("SELECT batch_id FROM memory_heads WHERE source_kind=? AND source_id=?",
                               (source_kind, source_id)).fetchone()
        return row["batch_id"] if row else None

    def get(self, event_id: str, *, scope: MemoryScope) -> dict | None:
        clause, args = self._scope(scope)
        with self._connect() as conn:
            row = conn.execute("SELECT e.*,b.source_json,b.extractor_version FROM memory_events e "
                               "JOIN memory_batches b USING(batch_id) WHERE e.event_id=? AND e.status!='deleted' AND "
                               + clause, [event_id, *args]).fetchone()
        return self._event(row) if row else None

    def list(self, *, scope: MemoryScope, limit: int = 30, cursor: str | None = None,
             time_from: float | None = None, time_to: float | None = None, kind: str | None = None,
             include_superseded: bool = False) -> dict:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("memory_page_limit_invalid")
        clause, args = self._scope(scope)
        clauses = [clause, "e.status!='deleted'" if include_superseded else "e.status='active'"]
        if time_from is not None:
            clauses.append("e.occurred_at>=?")
            args.append(timestamp(time_from))
        if time_to is not None:
            clauses.append("e.occurred_at<=?")
            args.append(timestamp(time_to))
        if time_from is not None and time_to is not None and time_from > time_to:
            raise ValueError("memory_time_range_invalid")
        if kind is not None:
            clauses.append("e.kind=?")
            args.append(kind)
        if cursor:
            try:
                if len(cursor) > 1024:
                    raise ValueError
                stamp, seq = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if stamp != -1:
                    timestamp(stamp)
                if type(seq) is not int or seq < 1:
                    raise ValueError
            except (ValueError, TypeError, UnicodeError) as exc:
                raise ValueError("memory_cursor_invalid") from exc
            clauses.append("(COALESCE(e.occurred_at,-1),e.seq)<(?,?)")
            args.extend([stamp, seq])
        with self._connect() as conn:
            rows = conn.execute("SELECT e.*,b.source_json,b.extractor_version FROM memory_events e "
                                "JOIN memory_batches b USING(batch_id) WHERE " + " AND ".join(clauses) +
                                " ORDER BY COALESCE(e.occurred_at,-1) DESC,e.seq DESC LIMIT ?", [*args, limit + 1]).fetchall()
        selected = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = selected[-1]
            next_cursor = base64.urlsafe_b64encode(canonical(
                [last["occurred_at"] if last["occurred_at"] is not None else -1, last["seq"]]).encode()).decode()
        return {"items": [self._event(r) for r in selected], "next_cursor": next_cursor, "has_more": len(rows) > limit}

    def clear(self, *, scope: MemoryScope) -> int:
        """按可信范围清空事件账本：写墓碑并让总体记忆立即失效。

        墓碑保证被清掉的来源不会被后续回填或重放复活；清空后同一会话的新消息
        是新来源，仍会正常记录。
        """
        if not isinstance(scope, MemoryScope):
            raise ValueError("trusted_memory_scope_required")
        clause, args = self._scope(scope)
        now = time.time()
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT e.event_id,e.project_id,b.source_kind,b.source_id FROM memory_events e "
                f"JOIN memory_batches b USING(batch_id) WHERE {clause} AND e.status!='deleted'",
                args).fetchall()
            for row in rows:
                conn.execute(
                    "INSERT OR IGNORE INTO memory_tombstones VALUES (?,?,?,?)",
                    (row["source_kind"], row["source_id"], row["project_id"], now))
            if rows:
                conn.execute(
                    f"UPDATE memory_events SET status='deleted' WHERE event_id IN "
                    f"({','.join('?' * len(rows))})", [row["event_id"] for row in rows])
            for project_id in {row["project_id"] or "" for row in rows} | {""}:
                conn.execute("INSERT INTO memory_overview_invalidations VALUES (?,?)", (project_id, now))
        return len(rows)

    def forget(self, event_id: str, *, scope: MemoryScope) -> int:
        """Forget the entire source, including revisions; preserve its original."""
        clause, args = self._scope(scope)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT b.source_kind,b.source_id,e.project_id FROM memory_events e "
                               "JOIN memory_batches b USING(batch_id) WHERE e.event_id=? AND " + clause,
                               [event_id, *args]).fetchone()
            if row is None:
                return 0
            conn.execute("INSERT OR IGNORE INTO memory_tombstones VALUES (?,?,?,?)",
                         (row["source_kind"], row["source_id"], row["project_id"], time.time()))
            count = conn.execute("UPDATE memory_events SET status='deleted',title='',description='',related_json='[]' "
                                 "WHERE status!='deleted' AND batch_id IN "
                                 "(SELECT batch_id FROM memory_batches WHERE source_kind=? AND source_id=?)",
                                 (row["source_kind"], row["source_id"])).rowcount
            # 删除后总体记忆立即失效：概览不得继续包含已删除内容。
            conn.execute("INSERT INTO memory_overview_invalidations VALUES (?,?)",
                         (row["project_id"] or "", time.time()))
        return count

    def read_source(self, event_id: str, *, scope: MemoryScope, offset: int = 0, limit: int = 4000) -> dict:
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 8000:
            raise ValueError("memory_source_window_invalid")
        event = self.get(event_id, scope=scope)
        if event is None:
            return {"state": "not_found", "reference_notice": REFERENCE_NOTICE}
        expected = event["source_refs"][0]
        result = {"event_id": event_id, "source": expected, "reference_notice": REFERENCE_NOTICE}
        try:
            current = MemorySourceReader(self.root).load(expected["kind"], expected["locator"])
        except (SourceUnavailable, ValueError):
            return {**result, "state": "source_unavailable"}
        if not scope.allows(current.project_id) or current.project_id != event["project_id"]:
            return {"state": "not_found", "reference_notice": REFERENCE_NOTICE}
        if current.descriptor()["revision"] != expected["revision"]:
            return {**result, "state": "source_changed"}
        # Check a concurrent forget before returning an already-read body.
        if self.get(event_id, scope=scope) is None:
            return {"state": "not_found", "reference_notice": REFERENCE_NOTICE}
        body = current.text[offset:offset + limit]
        next_offset = offset + len(body) if offset + len(body) < len(current.text) else None
        return {**result, "state": "ready", "text": body, "total_chars": len(current.text),
                "next_offset": next_offset, "truncated": next_offset is not None}
