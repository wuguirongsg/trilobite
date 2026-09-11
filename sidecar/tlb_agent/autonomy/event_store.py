"""SQLite persistence for autonomy percept events.

Replaces the previous append-only ``events.jsonl`` file whose compaction
rewrote the whole file. Events are keyed by their ``id`` so re-importing the
legacy log is idempotent.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

EVENTS_DB_NAME = "events.db"

RETENTION_DAYS = 730
MAX_EVENTS = 100_000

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


class EventStore:
    """Single-process SQLite store for ``PerceptEvent`` rows."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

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
