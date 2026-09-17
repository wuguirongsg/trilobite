"""Persistent per-conversation discovery cache.

Chat system prompts are rebuilt on every turn and are *not* persisted in the
conversation history. "Inject project rules and repo context once per
conversation" is therefore realized as: emit the full section on the first turn
of a session (or whenever it changes), and a compact stub on later turns so the
runtime neither re-injects nor re-broadcasts unchanged context. Fingerprints are
stored in the chat ledger database so a sidecar restart does not turn an existing
conversation into a first turn again.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import time
from pathlib import Path

from tlb_agent.core.paths import data_root

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversation_context_cache (
  conversation_id TEXT NOT NULL,
  context_key TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  updated_at REAL NOT NULL,
  PRIMARY KEY (conversation_id, context_key)
);
"""


def cache_db_path() -> Path:
    return data_root() / "trilobite-chat" / "runs.db"


class SessionContextCache:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def changed(self, session_id: str | None, key: str, value: str) -> bool:
        """Persist ``value`` and report whether this session/key changed."""
        sid = (session_id or "").strip()
        if not sid:
            return True

        with self._connect() as conn:
            # Serialize the compare-and-upsert so concurrent sidecars cannot both
            # classify the same fingerprint as a first injection.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT fingerprint FROM conversation_context_cache
                WHERE conversation_id = ? AND context_key = ?
                """,
                (sid, key),
            ).fetchone()
            if row is not None and row["fingerprint"] == value:
                return False
            conn.execute(
                """
                INSERT INTO conversation_context_cache (
                    conversation_id, context_key, fingerprint, updated_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(conversation_id, context_key) DO UPDATE SET
                    fingerprint = excluded.fingerprint,
                    updated_at = excluded.updated_at
                """,
                (sid, key, value, time.time()),
            )
        return True


_CACHE: SessionContextCache | None = None
_FALLBACK_STATE: dict[str, dict[str, str]] = {}


def fingerprint(*parts: str) -> str:
    joined = "\x00".join(parts)
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16]


def changed(session_id: str | None, key: str, value: str) -> bool:
    """Record ``value`` for ``(session_id, key)`` and report whether it changed.

    Anonymous sessions (empty ``session_id``) always report ``True`` so the full
    section is injected, matching the pre-cache behavior.
    """
    global _CACHE
    try:
        if _CACHE is None:
            _CACHE = SessionContextCache(cache_db_path())
        return _CACHE.changed(session_id, key, value)
    except sqlite3.Error as exc:
        # Context discovery is best-effort and must never make chat unavailable.
        # Retain the old process-local behavior until SQLite becomes available.
        logger.warning("session context cache unavailable; using memory fallback: %s", exc)
        sid = (session_id or "").strip()
        if not sid:
            return True
        bucket = _FALLBACK_STATE.setdefault(sid, {})
        if bucket.get(key) == value:
            return False
        bucket[key] = value
        return True


def reset() -> None:
    """Drop the process-local handle without deleting persisted fingerprints."""
    global _CACHE
    _CACHE = None
    _FALLBACK_STATE.clear()
