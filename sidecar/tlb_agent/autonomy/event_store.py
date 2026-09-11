"""SQLite persistence for autonomy percept events.

Replaces the previous append-only ``events.jsonl`` file whose compaction
rewrote the whole file. Events are keyed by their ``id`` so re-importing the
legacy log is idempotent.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

EVENTS_DB_NAME = "events.db"

RETENTION_DAYS = 730
MAX_EVENTS = 100_000
MAX_QUERY_LIMIT = 1000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS percept_events (
    id               TEXT PRIMARY KEY,
    source           TEXT NOT NULL,
    kind             TEXT NOT NULL,
    summary          TEXT NOT NULL DEFAULT '',
    salience         REAL NOT NULL DEFAULT 0,
    novelty          REAL NOT NULL DEFAULT 0,
    confidence       REAL NOT NULL DEFAULT 0,
    cost             REAL NOT NULL DEFAULT 0,
    risk             REAL NOT NULL DEFAULT 0,
    dedupe_key       TEXT NOT NULL DEFAULT '',
    payload_ref      TEXT NOT NULL DEFAULT '',
    related_goal_ids TEXT NOT NULL DEFAULT '[]',
    observed_at      REAL NOT NULL,
    ingested_at      REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_observed
    ON percept_events(observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_source_observed
    ON percept_events(source, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_dedupe
    ON percept_events(dedupe_key, observed_at DESC);
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS percept_events_fts
    USING fts5(summary, content='percept_events', content_rowid='rowid',
               tokenize='trigram');

CREATE TRIGGER IF NOT EXISTS percept_events_fts_ai
    AFTER INSERT ON percept_events BEGIN
        INSERT INTO percept_events_fts(rowid, summary) VALUES (new.rowid, new.summary);
    END;

CREATE TRIGGER IF NOT EXISTS percept_events_fts_ad
    AFTER DELETE ON percept_events BEGIN
        INSERT INTO percept_events_fts(percept_events_fts, rowid, summary)
            VALUES ('delete', old.rowid, old.summary);
    END;

CREATE TRIGGER IF NOT EXISTS percept_events_fts_au
    AFTER UPDATE ON percept_events BEGIN
        INSERT INTO percept_events_fts(percept_events_fts, rowid, summary)
            VALUES ('delete', old.rowid, old.summary);
        INSERT INTO percept_events_fts(rowid, summary) VALUES (new.rowid, new.summary);
    END;
"""


class EventStore:
    """Single-process SQLite store for ``PerceptEvent`` rows."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._fts_enabled = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            self._fts_enabled = self._ensure_fts(conn)

    @staticmethod
    def _ensure_fts(conn: sqlite3.Connection) -> bool:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='percept_events_fts'"
        ).fetchone()
        if exists:
            return True
        try:
            conn.executescript(_FTS_SCHEMA)
        except sqlite3.OperationalError:
            return False
        conn.execute("INSERT INTO percept_events_fts(percept_events_fts) VALUES('rebuild')")
        return True

    def insert(self, event: dict[str, Any]) -> None:
        with self._connect() as conn:
            self._insert(conn, event)

    @staticmethod
    def _insert(conn: sqlite3.Connection, event: dict[str, Any]) -> int:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO percept_events (
                id, source, kind, summary, salience, novelty, confidence,
                cost, risk, dedupe_key, payload_ref, related_goal_ids,
                observed_at, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(event.get("id") or ""),
                str(event.get("source") or "unknown"),
                str(event.get("kind") or "unknown"),
                str(event.get("summary") or ""),
                float(event.get("salience") or 0.0),
                float(event.get("novelty") or 0.0),
                float(event.get("confidence") or 0.0),
                float(event.get("cost") or 0.0),
                float(event.get("risk") or 0.0),
                str(event.get("dedupe_key") or ""),
                str(event.get("payload_ref") or ""),
                json.dumps(list(event.get("related_goal_ids") or ()), ensure_ascii=False),
                float(event.get("observed_at") or 0.0),
                float(event.get("ingested_at") or time.time()),
            ),
        )
        return int(cursor.rowcount or 0)

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return the newest events first, bounded by ``limit``."""
        bounded = max(1, int(limit))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM percept_events
                ORDER BY observed_at DESC, id DESC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
        return [self._row_to_event(row) for row in rows]

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM percept_events").fetchone()[0])

    def prune(
        self,
        *,
        now: float,
        retention_days: int = RETENTION_DAYS,
        max_events: int = MAX_EVENTS,
    ) -> int:
        """Drop events older than the window or beyond the newest ``max_events``."""
        cutoff = float(now) - max(0, int(retention_days)) * 86_400.0
        with self._connect() as conn:
            deleted = int(
                conn.execute(
                    "DELETE FROM percept_events WHERE observed_at < ?",
                    (cutoff,),
                ).rowcount
                or 0
            )
            total = int(
                conn.execute("SELECT COUNT(*) FROM percept_events").fetchone()[0]
            )
            excess = total - max(1, int(max_events))
            if excess > 0:
                deleted += int(
                    conn.execute(
                        """
                        DELETE FROM percept_events WHERE id IN (
                            SELECT id FROM percept_events
                            ORDER BY observed_at ASC, id ASC
                            LIMIT ?
                        )
                        """,
                        (excess,),
                    ).rowcount
                    or 0
                )
        return deleted

    def referenced_test_log_ids(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_ref FROM percept_events WHERE payload_ref LIKE 'test-log:%'"
            ).fetchall()
        return {str(row["payload_ref"]).removeprefix("test-log:") for row in rows}

    def query(
        self,
        *,
        from_ts: float | None = None,
        to_ts: float | None = None,
        sources: Iterable[str] | None = None,
        kinds: Iterable[str] | None = None,
        disposition: str | None = None,
        q: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Filtered, keyset-paginated read ordered newest first."""
        bounded = max(1, min(MAX_QUERY_LIMIT, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if from_ts is not None:
            clauses.append("observed_at >= ?")
            params.append(float(from_ts))
        if to_ts is not None:
            clauses.append("observed_at <= ?")
            params.append(float(to_ts))
        source_list = self._clean_values(sources)
        if source_list:
            clauses.append(f"source IN ({self._placeholders(source_list)})")
            params.extend(source_list)
        kind_list = self._clean_values(kinds)
        if kind_list:
            clauses.append(f"kind IN ({self._placeholders(kind_list)})")
            params.extend(kind_list)
        if disposition == "investigable":
            clauses.append("dedupe_key LIKE 'test-run:%'")
        elif disposition == "recorded":
            clauses.append("dedupe_key NOT LIKE 'test-run:%'")
        keyword = (q or "").strip()
        if keyword:
            if self._fts_enabled and len(keyword) >= 3:
                clauses.append(
                    "rowid IN (SELECT rowid FROM percept_events_fts "
                    "WHERE percept_events_fts MATCH ?)"
                )
                params.append('"' + keyword.replace('"', '""') + '"')
            else:
                clauses.append("summary LIKE ?")
                params.append(f"%{keyword}%")
        if cursor:
            at, last_id = self._decode_cursor(cursor)
            clauses.append("(observed_at < ? OR (observed_at = ? AND id < ?))")
            params.extend([at, at, last_id])

        sql = "SELECT * FROM percept_events"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY observed_at DESC, id DESC LIMIT ?"
        params.append(bounded + 1)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        has_more = len(rows) > bounded
        page = rows[:bounded]
        next_cursor = None
        if has_more and page:
            last = page[-1]
            next_cursor = self._encode_cursor(last["observed_at"], last["id"])
        return [self._row_to_event(row) for row in page], next_cursor

    @staticmethod
    def _clean_values(values: Iterable[str] | None) -> list[str]:
        if not values:
            return []
        return [str(value).strip() for value in values if str(value).strip()]

    @staticmethod
    def _placeholders(values: list[str]) -> str:
        return ", ".join("?" for _ in values)

    @staticmethod
    def _encode_cursor(observed_at: float, event_id: str) -> str:
        raw = json.dumps(
            {"t": float(observed_at), "i": str(event_id)},
            separators=(",", ":"),
        )
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")

    @staticmethod
    def _decode_cursor(cursor: str) -> tuple[float, str]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
            data = json.loads(raw)
            return float(data["t"]), str(data["i"])
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid cursor") from exc

    def migrate_jsonl(self, jsonl_path: Path) -> int:
        """Import a legacy ``events.jsonl`` once, then archive it.

        The source file is renamed only after every line has been offered to
        the primary-key-guarded insert, so a failure keeps the original file
        and a later retry stays idempotent.
        """
        source = Path(jsonl_path)
        if not source.exists():
            return 0
        imported = 0
        with self._connect() as conn:
            with source.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    imported += self._insert(conn, item)
        stamp = time.time_ns()
        source.rename(source.with_name(f"{source.name}.migrated-{stamp}"))
        return imported

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
        try:
            related = json.loads(row["related_goal_ids"] or "[]")
        except json.JSONDecodeError:
            related = []
        return {
            "id": row["id"],
            "source": row["source"],
            "kind": row["kind"],
            "summary": row["summary"],
            "salience": row["salience"],
            "novelty": row["novelty"],
            "confidence": row["confidence"],
            "cost": row["cost"],
            "risk": row["risk"],
            "dedupe_key": row["dedupe_key"],
            "payload_ref": row["payload_ref"],
            "related_goal_ids": related,
            "observed_at": row["observed_at"],
        }
