"""Durable, source-stamped messages for the new companion conversation.

Run events remain in chat_run_events. These tables store dialogue and delivery
state in the same SQLite database, without treating token/tool events as speech.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from tlb_agent.core.chat_run_supervisor import supervisor_db_path

Channel = Literal["user_b", "a_b"]
Sender = Literal["user", "agent_b", "agent_a"]

_ROUTES: dict[tuple[Channel, Sender], str] = {
    ("user_b", "user"): "agent_b",
    ("user_b", "agent_b"): "user",
    ("a_b", "agent_b"): "agent_a",
    ("a_b", "agent_a"): "agent_b",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_tasks (
    task_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    project_id TEXT,
    binding_version INTEGER,
    objective TEXT NOT NULL,
    success_signal TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision >= 1),
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_companion_tasks_conversation
    ON companion_tasks(conversation_id, created_at);
CREATE TABLE IF NOT EXISTS companion_messages (
    message_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    task_id TEXT,
    thread_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    channel TEXT NOT NULL CHECK(channel IN ('user_b', 'a_b')),
    sender TEXT NOT NULL CHECK(sender IN ('user', 'agent_b', 'agent_a')),
    recipient TEXT NOT NULL CHECK(recipient IN ('user', 'agent_b', 'agent_a')),
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    task_revision INTEGER NOT NULL,
    project_id TEXT,
    binding_version INTEGER,
    idempotency_key TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(thread_id, seq),
    UNIQUE(conversation_id, channel, sender, idempotency_key),
    FOREIGN KEY(task_id) REFERENCES companion_tasks(task_id)
);
CREATE INDEX IF NOT EXISTS idx_companion_messages_stream
    ON companion_messages(conversation_id, thread_id, seq);
CREATE TABLE IF NOT EXISTS companion_cursors (
    thread_id TEXT NOT NULL,
    recipient TEXT NOT NULL,
    consumed_seq INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(thread_id, recipient)
);
CREATE TABLE IF NOT EXISTS companion_b_decisions (
    trigger_message_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    decision_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    FOREIGN KEY(trigger_message_id) REFERENCES companion_messages(message_id)
);
"""


def _conversation_id(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("companion:") or len(value) > 256:
        raise ValueError("companion_conversation_required")
    return value


def _text(value: str, name: str, limit: int = 65536) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"invalid_{name}")
    return value


def _key(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or not value.strip():
        raise ValueError("invalid_idempotency_key")
    return value


class CompanionMessageStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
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

    def create_task(
        self, *, task_id: str, conversation_id: str, objective: str,
        success_signal: str, project_id: str | None, binding_version: int | None,
    ) -> dict[str, Any]:
        """Called by the future B scheduler, never from a public request body."""
        conversation_id = _conversation_id(conversation_id)
        task_id = _text(task_id, "task_id", 128)
        objective = _text(objective, "objective", 4000)
        success_signal = _text(success_signal, "success_signal", 4000)
        if binding_version is not None and binding_version < 1:
            raise ValueError("invalid_binding_version")
        if (project_id is None) != (binding_version is None):
            raise ValueError("invalid_project_scope")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM companion_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if existing is not None:
                task = dict(existing)
                expected = (conversation_id, objective, success_signal, project_id, binding_version)
                actual = tuple(task[k] for k in (
                    "conversation_id", "objective", "success_signal", "project_id", "binding_version"
                ))
                if actual != expected:
                    raise ValueError("task_id_conflict")
                return task
            conn.execute(
                "INSERT INTO companion_tasks VALUES (?, ?, ?, ?, ?, ?, 1, 'queued', ?)",
                (task_id, conversation_id, project_id, binding_version,
                 objective, success_signal, time.time()),
            )
            return dict(conn.execute(
                "SELECT * FROM companion_tasks WHERE task_id = ?", (task_id,)
            ).fetchone())

    def task_for_conversation(self, conversation_id: str, task_id: str) -> dict[str, Any]:
        conversation_id = _conversation_id(conversation_id)
        task_id = _text(task_id, "task_id", 128)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM companion_tasks WHERE task_id = ? AND conversation_id = ?",
                (task_id, conversation_id),
            ).fetchone()
        if row is None:
            raise ValueError("task_scope_mismatch")
        return dict(row)

    def recent_tasks(self, conversation_id: str, *, limit: int = 8) -> list[dict[str, Any]]:
        conversation_id = _conversation_id(conversation_id)
        if not 1 <= limit <= 50:
            raise ValueError("invalid_task_page")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM companion_tasks WHERE conversation_id = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def append_user(
        self, *, conversation_id: str, content: str, idempotency_key: str,
        project_id: str | None, binding_version: int | None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Only the Host-authenticated ingress calls this method."""
        return self._append(
            conversation_id=conversation_id, task_id=task_id,
            channel="user_b", sender="user", kind="message", content=content,
            idempotency_key=idempotency_key, project_id=project_id,
            binding_version=binding_version,
        )

    def append_agent(
        self, *, conversation_id: str, task_id: str | None, channel: Channel,
        sender: Literal["agent_a", "agent_b"], kind: str, content: str,
        idempotency_key: str, expected_revision: int | None = None,
        project_id: str | None = None, binding_version: int | None = None,
    ) -> dict[str, Any]:
        """Internal A/B scheduler entry; not exposed as a client HTTP route."""
        return self._append(
            conversation_id=conversation_id, task_id=task_id, channel=channel,
            sender=sender, kind=kind, content=content,
            idempotency_key=idempotency_key, expected_revision=expected_revision,
            project_id=project_id, binding_version=binding_version,
        )

    def _append(
        self, *, conversation_id: str, task_id: str | None,
        channel: Channel, sender: Sender, kind: str, content: str,
        idempotency_key: str, project_id: str | None = None,
        binding_version: int | None = None, expected_revision: int | None = None,
    ) -> dict[str, Any]:
        conversation_id = _conversation_id(conversation_id)
        content = _text(content, "content")
        kind = _text(kind, "kind", 64)
        idempotency_key = _key(idempotency_key)
        recipient = _ROUTES.get((channel, sender))
        if recipient is None or (channel == "a_b" and not task_id):
            raise ValueError("invalid_message_route")
        if binding_version is not None and binding_version < 1:
            raise ValueError("invalid_binding_version")
        if (project_id is None) != (binding_version is None):
            raise ValueError("invalid_project_scope")
        thread_id = (
            f"{conversation_id}:user-b" if channel == "user_b"
            else f"companion-task:{task_id}"
        )
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM companion_messages WHERE conversation_id = ? "
                "AND channel = ? AND sender = ? AND idempotency_key = ?",
                (conversation_id, channel, sender, idempotency_key),
            ).fetchone()
            if existing is not None:
                message = dict(existing)
                if any((message[k] != v) for k, v in (
                    ("task_id", task_id), ("channel", channel), ("kind", kind),
                    ("content", content),
                )):
                    raise ValueError("idempotency_conflict")
                if sender == "user" and (
                    message["project_id"] != project_id
                    or message["binding_version"] != binding_version
                ):
                    raise ValueError("idempotency_conflict")
                return message
            revision = 0
            if task_id is not None:
                task = conn.execute(
                    "SELECT * FROM companion_tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                if task is None or task["conversation_id"] != conversation_id:
                    raise ValueError("task_scope_mismatch")
                revision = int(task["revision"])
                if expected_revision is not None and expected_revision != revision:
                    raise ValueError("stale_task_revision")
                if sender == "user" and (
                    task["project_id"] != project_id
                    or task["binding_version"] != binding_version
                ):
                    raise ValueError("task_scope_mismatch")
                if sender != "user" and (project_id is not None or binding_version is not None) and (
                    task["project_id"] != project_id
                    or task["binding_version"] != binding_version
                ):
                    raise ValueError("task_scope_mismatch")
                project_id = task["project_id"]
                binding_version = task["binding_version"]
            elif expected_revision is not None:
                raise ValueError("task_required_for_revision")
            seq = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM companion_messages WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()[0]
            message_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO companion_messages VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (message_id, conversation_id, task_id, thread_id, seq, channel,
                 sender, recipient, kind, content, revision, project_id,
                 binding_version, idempotency_key, time.time()),
            )
            return dict(conn.execute(
                "SELECT * FROM companion_messages WHERE message_id = ?", (message_id,)
            ).fetchone())

    def messages_after(
        self, conversation_id: str, *, thread_id: str, after_seq: int = 0,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        conversation_id = _conversation_id(conversation_id)
        if after_seq < 0 or not 1 <= limit <= 500:
            raise ValueError("invalid_message_page")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM companion_messages WHERE conversation_id = ? "
                "AND thread_id = ? AND seq > ? ORDER BY seq LIMIT ?",
                (conversation_id, thread_id, after_seq, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def consume(self, *, thread_id: str, recipient: str, through_seq: int) -> int:
        if recipient not in {"user", "agent_a", "agent_b"} or through_seq < 1:
            raise ValueError("invalid_consumer_cursor")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT MAX(seq) FROM companion_messages "
                "WHERE thread_id = ? AND recipient = ? AND seq <= ?",
                (thread_id, recipient, through_seq),
            ).fetchone()
            if row[0] is None:
                raise ValueError("message_not_found")
            maximum = conn.execute(
                "SELECT MAX(seq) FROM companion_messages WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()[0]
            if through_seq > maximum:
                raise ValueError("cursor_beyond_thread")
            conn.execute(
                "INSERT INTO companion_cursors(thread_id, recipient, consumed_seq) "
                "VALUES (?, ?, ?) ON CONFLICT(thread_id, recipient) DO UPDATE SET "
                "consumed_seq = MAX(companion_cursors.consumed_seq, excluded.consumed_seq)",
                (thread_id, recipient, through_seq),
            )
            return conn.execute(
                "SELECT consumed_seq FROM companion_cursors WHERE thread_id = ? AND recipient = ?",
                (thread_id, recipient),
            ).fetchone()[0]

    def unconsumed(self, *, thread_id: str, recipient: str, limit: int = 100) -> list[dict[str, Any]]:
        if recipient not in {"user", "agent_a", "agent_b"} or not 1 <= limit <= 500:
            raise ValueError("invalid_consumer_cursor")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT m.* FROM companion_messages m "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id AND c.recipient = ? "
                "WHERE m.thread_id = ? AND m.recipient = ? "
                "AND m.seq > COALESCE(c.consumed_seq, 0) ORDER BY m.seq LIMIT ?",
                (recipient, thread_id, recipient, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def pending_b_conversations(self) -> list[str]:
        """Recover user messages left in B's inbox after a sidecar restart."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT m.conversation_id FROM companion_messages m "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id "
                "AND c.recipient = 'agent_b' "
                "WHERE m.channel = 'user_b' AND m.recipient = 'agent_b' "
                "AND m.seq > COALESCE(c.consumed_seq, 0)"
            ).fetchall()
        return [row[0] for row in rows]

    def recent_b_context(self, conversation_id: str, *, before: dict[str, Any], limit: int = 24) -> list[dict[str, Any]]:
        """Show processed agent output while hiding later queued user turns."""
        conversation_id = _conversation_id(conversation_id)
        if (before["conversation_id"] != conversation_id or before["channel"] != "user_b"
                or before["sender"] != "user" or not 1 <= limit <= 100):
            raise ValueError("invalid_b_context")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM companion_messages WHERE conversation_id = ? "
                "AND (sender <> 'user' OR (channel = 'user_b' AND seq <= ?)) "
                "ORDER BY rowid DESC LIMIT ?",
                (conversation_id, before["seq"], limit),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def b_decision(self, trigger_message_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT decision_json FROM companion_b_decisions WHERE trigger_message_id = ?",
                (trigger_message_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def record_b_decision(self, trigger: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
        if trigger["sender"] != "user" or trigger["recipient"] != "agent_b" or trigger["channel"] != "user_b":
            raise ValueError("invalid_b_trigger")
        payload = json.dumps(decision, ensure_ascii=False, sort_keys=True)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT decision_json FROM companion_b_decisions WHERE trigger_message_id = ?",
                (trigger["message_id"],),
            ).fetchone()
            if row is not None:
                return json.loads(row[0])
            conn.execute(
                "INSERT INTO companion_b_decisions VALUES (?, ?, ?, ?)",
                (trigger["message_id"], trigger["conversation_id"], payload, time.time()),
            )
        return decision


_store: CompanionMessageStore | None = None
_store_lock = threading.Lock()


def get_companion_message_store() -> CompanionMessageStore:
    global _store
    path = supervisor_db_path()
    with _store_lock:
        if _store is None or _store.db_path != path:
            _store = CompanionMessageStore(path)
    return _store
