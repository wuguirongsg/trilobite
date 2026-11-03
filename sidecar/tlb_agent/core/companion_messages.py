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
from contextlib import contextmanager, nullcontext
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
CREATE TABLE IF NOT EXISTS companion_task_origins (
    task_id TEXT PRIMARY KEY REFERENCES companion_tasks(task_id),
    origin TEXT NOT NULL CHECK(origin IN ('user', 'desire')),
    desire_id TEXT
);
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
CREATE INDEX IF NOT EXISTS idx_companion_messages_task_instruction
    ON companion_messages(task_id, sender, channel, task_revision, seq);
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
CREATE TABLE IF NOT EXISTS companion_a_dispatch (
    task_id TEXT PRIMARY KEY,
    started_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_task_revisions (
    task_id TEXT PRIMARY KEY, revision INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_task_attempts (
    task_id TEXT PRIMARY KEY REFERENCES companion_tasks(task_id),
    node_id TEXT NOT NULL, work_round INTEGER NOT NULL, attempt INTEGER NOT NULL,
    previous_task_id TEXT, reason TEXT NOT NULL,
    UNIQUE(node_id, work_round, attempt)
);
CREATE TABLE IF NOT EXISTS companion_task_titles (
    task_id TEXT PRIMARY KEY REFERENCES companion_tasks(task_id),
    source_hash TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    retry_after REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_task_controls (
    task_id TEXT NOT NULL, revision INTEGER NOT NULL, actor TEXT NOT NULL,
    operation TEXT NOT NULL, reason TEXT NOT NULL, wake_condition TEXT NOT NULL,
    created_at REAL NOT NULL, PRIMARY KEY(task_id, revision)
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
            conn.execute('BEGIN IMMEDIATE')
            if 'access_mode' not in {row[1] for row in conn.execute('PRAGMA table_info(companion_tasks)')}:
                conn.execute("ALTER TABLE companion_tasks ADD COLUMN access_mode TEXT NOT NULL DEFAULT 'exclusive'")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(companion_task_origins)")}
            if "goal_source" not in columns:
                conn.execute("ALTER TABLE companion_task_origins ADD COLUMN goal_source TEXT NOT NULL DEFAULT ''")
        from tlb_agent.core.companion_goals import CompanionGoalStore
        CompanionGoalStore(self.db_path)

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
        origin: Literal["user", "desire"] = "user", desire_id: str | None = None,
        goal_source: str = "", access_mode: str = 'exclusive',
        _conn=None,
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
        if origin == "desire" and not desire_id:
            raise ValueError("desire_id_required")
        if origin == "user" and desire_id is not None:
            raise ValueError("invalid_task_origin")
        if access_mode not in {'read_only', 'exclusive'}:
            raise ValueError('invalid_task_access_mode')
        with (nullcontext(_conn) if _conn is not None else self._connect()) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM companion_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if existing is not None:
                task = dict(existing)
                expected = (conversation_id, objective, success_signal, project_id, binding_version, access_mode)
                actual = tuple(task[k] for k in (
                    "conversation_id", "objective", "success_signal", "project_id", "binding_version", "access_mode"
                ))
                if actual != expected:
                    raise ValueError("task_id_conflict")
                existing_origin = conn.execute("SELECT origin, desire_id FROM companion_task_origins "
                                               "WHERE task_id=?", (task_id,)).fetchone()
                if existing_origin and (existing_origin["origin"], existing_origin["desire_id"]) != (
                    origin, desire_id
                ):
                    raise ValueError("task_id_conflict")
                return task
            conn.execute(
                "INSERT INTO companion_tasks(task_id,conversation_id,project_id,binding_version,objective,success_signal,revision,status,created_at,access_mode) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, 'queued', ?, ?)",
                (task_id, conversation_id, project_id, binding_version,
                 objective, success_signal, time.time(), access_mode),
            )
            conn.execute("INSERT INTO companion_task_origins(task_id,origin,desire_id,goal_source) VALUES (?, ?, ?, ?)",
                         (task_id, origin, desire_id, goal_source))
            return dict(conn.execute(
                "SELECT t.*, o.origin, o.desire_id, o.goal_source FROM companion_tasks t "
                "LEFT JOIN companion_task_origins o ON o.task_id=t.task_id WHERE t.task_id = ?", (task_id,)
            ).fetchone())

    def task_for_conversation(self, conversation_id: str, task_id: str) -> dict[str, Any]:
        conversation_id = _conversation_id(conversation_id)
        task_id = _text(task_id, "task_id", 128)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT t.*, o.origin, o.desire_id, o.goal_source FROM companion_tasks t "
                "LEFT JOIN companion_task_origins o ON o.task_id=t.task_id "
                "WHERE t.task_id = ? AND t.conversation_id = ?",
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
                "SELECT t.*, o.origin, o.desire_id, o.goal_source FROM companion_tasks t "
                "LEFT JOIN companion_task_origins o ON o.task_id=t.task_id "
                "WHERE t.conversation_id = ? ORDER BY t.created_at DESC, t.rowid DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_task_status(
        self, conversation_id: str, task_id: str, status: str,
        *, allowed: tuple[str, ...], bump_revision: bool = False,
    ) -> dict[str, Any]:
        """Compare-and-set a task transition; controls never silently overwrite a new state."""
        conversation_id = _conversation_id(conversation_id)
        task_id = _text(task_id, "task_id", 128)
        if status not in {"queued", "running", "waiting_for_b", "waiting_for_user", "paused", "pausing",
                          "completed", "blocked", "interrupted", "awaiting_auth"}:
            raise ValueError("invalid_task_status")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM companion_tasks WHERE task_id = ? AND conversation_id = ?",
                (task_id, conversation_id),
            ).fetchone()
            if row is None:
                raise ValueError("task_scope_mismatch")
            if row["status"] not in allowed:
                raise ValueError("invalid_task_transition")
            conn.execute(
                "UPDATE companion_tasks SET status = ?, revision = revision + ? WHERE task_id = ?",
                (status, int(bump_revision), task_id),
            )
            return dict(conn.execute("SELECT * FROM companion_tasks WHERE task_id = ?", (task_id,)).fetchone())

    @staticmethod
    def _control_state(conn, task) -> dict:
        row = conn.execute('SELECT * FROM companion_task_controls WHERE task_id=? ORDER BY revision DESC LIMIT 1',
                           (task['task_id'],)).fetchone()
        return dict(row) if row else {'actor': 'user' if task['status'] in {'paused', 'pausing'} else '',
            'operation': 'pause' if task['status'] in {'paused', 'pausing'} else '',
            'revision': task['revision'], 'reason': '历史暂停，须明确继续' if task['status'] in {'paused', 'pausing'} else '', 'wake_condition': ''}

    def task_control(self, task_id: str) -> dict:
        with self._connect() as conn:
            task = conn.execute('SELECT * FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone()
            if task is None:
                raise ValueError('task_not_found')
            return self._control_state(conn, task)

    @staticmethod
    def _check_control_scope(conn, task, actor, scope):
        if actor == 'user':
            return
        if actor != 'b' or scope is None or scope.task_id:
            raise ValueError('b_control_scope_required')
        row = conn.execute('SELECT g.* FROM companion_goal_task_links l JOIN companion_goals g ON g.goal_id=l.goal_id '
            'WHERE l.task_id=? AND l.phase_id=g.phase_id AND g.goal_id=? AND g.phase_id=?',
            (task['task_id'], scope.goal_id, scope.phase_id)).fetchone()
        if row is None or row['status'] != 'active' or (scope.goal_version is not None and row['version'] != scope.goal_version):
            raise ValueError('goal_phase_inactive')
        control = conn.execute("SELECT enabled,control_version FROM companion_desire_state WHERE conversation_id='companion:b:home'").fetchone()
        if control and (not control['enabled'] or (scope.control_version is not None and control['control_version'] != scope.control_version)):
            raise ValueError('goal_control_changed')

    def pause_task(self, conversation_id: str, task_id: str, *, actor='user', reason='用户暂停了 A',
                   wake_condition='', expected_revision=None, scope=None) -> dict[str, Any]:
        reason = _text(reason, 'control_reason', 1000)
        if actor == 'b':
            _text(wake_condition, 'wake_condition', 1000)
        if not isinstance(wake_condition, str) or len(wake_condition) > 1000:
            raise ValueError('invalid_wake_condition')
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            task = conn.execute('SELECT * FROM companion_tasks WHERE task_id=? AND conversation_id=?',
                                (task_id, conversation_id)).fetchone()
            if task is None:
                raise ValueError('task_scope_mismatch')
            self._check_control_scope(conn, task, actor, scope)
            if expected_revision is not None and expected_revision != task['revision']:
                raise ValueError('stale_task_revision')
            if task['status'] not in {'queued', 'running', 'pausing', 'paused', 'waiting_for_b', 'waiting_for_user', 'awaiting_auth'}:
                raise ValueError('invalid_task_transition')
            prior = self._control_state(conn, task)
            revising = conn.execute('SELECT 1 FROM companion_task_revisions WHERE task_id=? AND revision=?',
                                    (task_id, task['revision'])).fetchone()
            if task['status'] in {'paused', 'pausing'} and not revising:
                if actor == 'b' and prior['actor'] != 'b':
                    raise ValueError('user_paused_task_requires_explicit_resume')
                if prior['actor'] == actor:
                    return dict(task)
            status = 'pausing' if task['status'] in {'running', 'pausing', 'awaiting_auth'} else 'paused'
            conn.execute('UPDATE companion_tasks SET status=?,revision=revision+1 WHERE task_id=?', (status, task_id))
            conn.execute('INSERT INTO companion_task_controls VALUES (?,?,?,?,?,?,?)',
                         (task_id, task['revision'] + 1, actor, 'pause', reason, wake_condition, time.time()))
            return dict(conn.execute('SELECT * FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone())

    def revise_task(self, conversation_id: str, task_id: str, revision: int, content: str,
                    request_key: str, goal_scope: tuple[str, str] | None = None) -> dict:
        """Replace pending instructions atomically; an in-flight turn drains first."""
        content, request_key = _text(content, 'content', 16000), _key(request_key)
        conversation_id = _conversation_id(conversation_id)
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            task = conn.execute('SELECT * FROM companion_tasks WHERE task_id=? AND conversation_id=?',
                                (task_id, conversation_id)).fetchone()
            if task is None:
                raise ValueError('task_scope_mismatch')
            link = conn.execute('SELECT goal_id,phase_id FROM companion_goal_task_links WHERE task_id=?', (task_id,)).fetchone()
            if link:
                current = conn.execute('SELECT phase_id FROM companion_goals WHERE goal_id=?', (link[0],)).fetchone()
                if goal_scope != tuple(link) or current[0] != link[1]:
                    raise ValueError('goal_phase_inactive')
            elif goal_scope:
                raise ValueError('task_scope_mismatch')
            prior = conn.execute("SELECT task_id,content FROM companion_messages WHERE conversation_id=? AND channel='a_b' "
                                 "AND sender='agent_b' AND idempotency_key=?", (conversation_id, request_key)).fetchone()
            if prior:
                if tuple(prior) != (task_id, content):
                    raise ValueError('idempotency_conflict')
                return dict(task)
            if task['revision'] != revision:
                raise ValueError('stale_task_revision')
            if task['status'] in {'paused', 'pausing', 'interrupted'}:
                control = self._control_state(conn, task)
                if control['actor'] == 'user' and control['operation'] == 'pause':
                    raise ValueError('user_paused_task_requires_explicit_resume')
            if task['status'] == 'completed':
                raise ValueError('invalid_task_transition')
            status = 'pausing' if task['status'] in {'running', 'pausing', 'awaiting_auth'} else 'queued'
            new_revision = revision + 1
            thread = f'companion-task:{task_id}'
            seq = conn.execute('SELECT COALESCE(MAX(seq),0)+1 FROM companion_messages WHERE thread_id=?', (thread,)).fetchone()[0]
            # Superseded pending B messages must never start after recovery.
            conn.execute("INSERT INTO companion_cursors VALUES (?,'agent_a',?) ON CONFLICT(thread_id,recipient) "
                         'DO UPDATE SET consumed_seq=MAX(consumed_seq,excluded.consumed_seq)', (thread, seq - 1))
            mid = str(uuid.uuid4())
            conn.execute('INSERT INTO companion_messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (mid, conversation_id, task_id, thread, seq, 'a_b', 'agent_b', 'agent_a', 'task', content,
                 new_revision, task['project_id'], task['binding_version'], request_key, time.time()))
            if link:
                conn.execute('INSERT INTO companion_goal_messages VALUES (?,?,?)', (mid, *link))
            conn.execute('UPDATE companion_tasks SET revision=?,status=? WHERE task_id=?', (new_revision, status, task_id))
            if status == 'pausing':
                conn.execute('INSERT INTO companion_task_revisions VALUES (?,?) ON CONFLICT(task_id) DO UPDATE SET revision=excluded.revision',
                             (task_id, new_revision))
            return dict(conn.execute('SELECT * FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone())

    def settle_task_revision(self, task_id: str) -> bool:
        """Only after the old A owner releases its lane may a revision be queued."""
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT t.revision,t.status,c.revision AS requested FROM companion_tasks t '
                'JOIN companion_task_revisions c ON c.task_id=t.task_id WHERE t.task_id=?', (task_id,)).fetchone()
            if row is None:
                return False
            conn.execute('DELETE FROM companion_task_revisions WHERE task_id=?', (task_id,))
            if row['revision'] != row['requested']:
                return False  # A later user stop always wins over a pending revision.
            conn.execute("UPDATE companion_tasks SET status='queued' WHERE task_id=?", (task_id,))
            return True

    def resume_task(self, conversation_id: str, task_id: str, *, actor='user', expected_revision=None, scope=None) -> dict[str, Any]:
        conversation_id = _conversation_id(conversation_id)
        task_id = _text(task_id, "task_id", 128)
        thread_id = f"companion-task:{task_id}"
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            task = conn.execute(
                "SELECT * FROM companion_tasks WHERE task_id = ? AND conversation_id = ?",
                (task_id, conversation_id),
            ).fetchone()
            if task is None:
                raise ValueError("task_scope_mismatch")
            self._check_control_scope(conn, task, actor, scope)
            if expected_revision is not None and expected_revision != task['revision']:
                raise ValueError('stale_task_revision')
            control = self._control_state(conn, task)
            if actor == 'b' and control['operation'] == 'pause' and control['actor'] != 'b':
                raise ValueError('user_paused_task_requires_explicit_resume')
            if task["status"] == "pausing":
                raise ValueError("task_still_stopping")
            if task["status"] not in {"paused", "interrupted", "blocked", "awaiting_auth"}:
                raise ValueError("invalid_task_transition")
            reply = conn.execute(
                "SELECT m.* FROM companion_messages m "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id AND c.recipient = 'agent_b' "
                "WHERE m.thread_id = ? AND m.recipient = 'agent_b' "
                "AND m.seq > COALESCE(c.consumed_seq, 0) ORDER BY m.seq LIMIT 1",
                (thread_id,),
            ).fetchone()
            if reply is not None and reply["idempotency_key"].startswith("a-result:"):
                # A's reply was committed before a crash. Reconcile its input
                # cursor before B can send another message to this task.
                trigger_id = reply["idempotency_key"][len("a-result:"):]
                sent = conn.execute(
                    "SELECT seq FROM companion_messages WHERE message_id = ? "
                    "AND task_id = ? AND sender = 'agent_b' AND recipient = 'agent_a'",
                    (trigger_id, task_id),
                ).fetchone()
                if sent is not None:
                    conn.execute(
                        "INSERT INTO companion_cursors(thread_id, recipient, consumed_seq) VALUES (?, 'agent_a', ?) "
                        "ON CONFLICT(thread_id, recipient) DO UPDATE SET "
                        "consumed_seq = MAX(companion_cursors.consumed_seq, excluded.consumed_seq)",
                        (thread_id, sent["seq"]),
                    )
            pending_a = conn.execute(
                "SELECT m.message_id,m.seq FROM companion_messages m "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id "
                "AND c.recipient = 'agent_a' "
                "WHERE m.thread_id = ? AND m.recipient = 'agent_a' "
                "AND m.seq > COALESCE(c.consumed_seq, 0) ORDER BY m.seq LIMIT 1",
                (thread_id,),
            ).fetchone()
            last_a = conn.execute(
                "SELECT kind FROM companion_messages WHERE thread_id = ? "
                "AND sender = 'agent_a' ORDER BY seq DESC LIMIT 1",
                (thread_id,),
            ).fetchone()
            if reply is None and pending_a is not None and conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='chat_runs'").fetchone():
                prior = conn.execute("SELECT run_id,status FROM chat_runs WHERE task_id=? AND lane_kind='companion_a' "
                    'AND turn_id LIKE ? ORDER BY created_at DESC LIMIT 1',
                    (task_id, f"a:{pending_a['message_id']}:r%")).fetchone()
                if prior and prior['status'] in {'failed', 'cancelled', 'interrupted'}:
                    # Unknown effects after process death must go to B for
                    # reconciliation, never replay the same tool instruction.
                    seq = conn.execute('SELECT COALESCE(MAX(seq),0)+1 FROM companion_messages WHERE thread_id=?', (thread_id,)).fetchone()[0]
                    mid = str(uuid.uuid4())
                    conn.execute('INSERT INTO companion_messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (mid, conversation_id, task_id, thread_id, seq, 'a_b', 'agent_a', 'agent_b', 'blocked',
                         f"上次运行 {prior['run_id']} 中断，可能已有副作用。原指令未重放；请 B 先核对执行记录与实际结果，再发送明确的新消息。",
                         task['revision'] + 1, task['project_id'], task['binding_version'], 'a-recovery:' + prior['run_id'], time.time()))
                    conn.execute("INSERT INTO companion_cursors VALUES (?,'agent_a',?) ON CONFLICT(thread_id,recipient) "
                                 'DO UPDATE SET consumed_seq=MAX(consumed_seq,excluded.consumed_seq)', (thread_id, pending_a['seq']))
                    link = conn.execute('SELECT goal_id,phase_id FROM companion_goal_task_links WHERE task_id=?', (task_id,)).fetchone()
                    if link:
                        conn.execute('INSERT INTO companion_goal_messages VALUES (?,?,?)', (mid, *link))
                    reply = True
            status = ("waiting_for_b" if reply is not None else
                      "waiting_for_user" if pending_a is None and last_a is not None
                      and last_a["kind"] in {"progress", "question"} else "queued")
            conn.execute(
                "UPDATE companion_tasks SET status = ?, revision = revision + 1 WHERE task_id = ?",
                (status, task_id),
            )
            conn.execute('INSERT INTO companion_task_controls VALUES (?,?,?,?,?,?,?)',
                         (task_id, task['revision'] + 1, actor, 'resume', '先核对已有执行结果再继续', '', time.time()))
            # A recovery report must wake the goal even if its old node was waiting.
            conn.execute("UPDATE companion_goal_nodes SET status=?,reason='A已明确恢复，B先核对执行结果',next_wake_at=NULL "
                         "WHERE task_id=? AND status NOT IN ('completed','cancelled') AND phase_id IN "
                         "(SELECT phase_id FROM companion_goals WHERE status='active')", ('running' if status == 'queued' else 'evaluating', task_id))
            conn.execute("UPDATE companion_goals SET stage='reconcile',reason='A已明确恢复，B先核对执行结果',next_wake_at=0 "
                         "WHERE status='active' AND phase_id IN (SELECT phase_id FROM companion_goal_task_links WHERE task_id=?)", (task_id,))
            return dict(conn.execute("SELECT * FROM companion_tasks WHERE task_id = ?", (task_id,)).fetchone())

    def count_a_turns(self, task_id: str) -> int:
        with self._connect() as conn:
            return int(conn.execute(
                "SELECT COUNT(*) FROM companion_messages WHERE task_id = ? "
                "AND channel = 'a_b' AND sender = 'agent_b'",
                (task_id,),
            ).fetchone()[0])

    def latest_a_kind(self, conversation_id: str, task_id: str) -> str | None:
        self.task_for_conversation(conversation_id, task_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT kind FROM companion_messages WHERE conversation_id=? AND task_id=? "
                "AND sender='agent_a' ORDER BY rowid DESC LIMIT 1",
                (conversation_id, task_id),
            ).fetchone()
        return str(row["kind"]) if row else None

    def finish_agent_turn(self, trigger: dict[str, Any], *, recipient: Literal["agent_a", "agent_b"],
                          task_status: str | None = None, allowed: tuple[str, ...] = ()) -> None:
        """Commit inbox cursor and task state together after output is durable."""
        if trigger["recipient"] != recipient or trigger["seq"] < 1:
            raise ValueError("invalid_consumer_cursor")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if task_status is not None:
                task = conn.execute(
                    "SELECT status FROM companion_tasks WHERE task_id = ? AND conversation_id = ?",
                    (trigger["task_id"], trigger["conversation_id"]),
                ).fetchone()
                if task is None:
                    raise ValueError("task_scope_mismatch")
                if task["status"] not in allowed:
                    raise ValueError("invalid_task_transition")
                conn.execute("UPDATE companion_tasks SET status = ? WHERE task_id = ?",
                             (task_status, trigger["task_id"]))
            conn.execute(
                "INSERT INTO companion_cursors(thread_id, recipient, consumed_seq) "
                "VALUES (?, ?, ?) ON CONFLICT(thread_id, recipient) DO UPDATE SET "
                "consumed_seq = MAX(companion_cursors.consumed_seq, excluded.consumed_seq)",
                (trigger["thread_id"], recipient, trigger["seq"]),
            )

    def mark_interrupted_tasks(self) -> int:
        """A run in flight at process death has unknown external effects."""
        with self._connect() as conn:
            from tlb_agent.core import companion_scheduling
            companion_scheduling.recover(conn, 'a')
            result = conn.execute(
                "UPDATE companion_tasks SET status = CASE WHEN EXISTS (SELECT 1 FROM companion_task_controls c "
                "WHERE c.task_id=companion_tasks.task_id AND c.revision=companion_tasks.revision "
                "AND c.actor='user' AND c.operation='pause') OR (status='pausing' AND NOT EXISTS "
                "(SELECT 1 FROM companion_task_revisions r WHERE r.task_id=companion_tasks.task_id AND r.revision=companion_tasks.revision)) "
                "THEN 'paused' ELSE 'interrupted' END "
                "WHERE status IN ('running', 'pausing')"
            )
            return result.rowcount

    def pending_a_tasks(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT t.task_id FROM companion_tasks t "
                "JOIN companion_messages m ON m.task_id = t.task_id "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id AND c.recipient = 'agent_a' "
                "WHERE t.status = 'queued' AND m.recipient = 'agent_a' "
                "AND m.seq > COALESCE(c.consumed_seq, 0)"
            ).fetchall()
        return [row[0] for row in rows]

    def claim_a_task(self, task_id: str) -> dict[str, Any] | None:
        """Atomically enforce each goal's capacity and shared-workspace conflicts."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            running = conn.execute("SELECT t.*,o.desire_id FROM companion_tasks t LEFT JOIN companion_task_origins o "
                                   "ON o.task_id=t.task_id WHERE status IN ('running','pausing','awaiting_auth')").fetchall()
            from tlb_agent.core import companion_capacity as capacity
            limit = capacity.settings(conn)['max_parallel_a_per_goal']
            resources = [*running, *conn.execute("SELECT n.project_id,n.access_mode FROM companion_goal_nodes n "
                "JOIN companion_goals g ON g.goal_id=n.goal_id WHERE n.status='running' AND n.task_id IS NULL "
                "AND n.phase_id=g.phase_id AND n.work_round=g.work_round AND g.status='active'").fetchall()]
            stopped = False
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_desire_state'").fetchone():
                state = conn.execute("SELECT enabled FROM companion_desire_state WHERE conversation_id='companion:b:home'").fetchone()
                stopped = state is not None and not state[0]
            candidates = conn.execute("SELECT t.*,o.origin,o.desire_id,o.goal_source,g.priority,g.status AS goal_status,"
                                      "g.version AS goal_version,l.goal_version AS task_goal_version,n.status AS node_status,g.phase_id AS current_phase,l.phase_id AS task_phase,g.stage AS goal_stage "
                                      "FROM companion_tasks t LEFT JOIN companion_task_origins o ON o.task_id=t.task_id "
                                      "LEFT JOIN companion_goal_task_links l ON l.task_id=t.task_id "
                                      "LEFT JOIN companion_goals g ON g.goal_id=l.goal_id "
                                      "LEFT JOIN companion_goal_nodes n ON n.node_id=l.node_id WHERE t.status='queued' "
                                      "AND EXISTS(SELECT 1 FROM companion_messages m LEFT JOIN companion_cursors c "
                                      "ON c.thread_id=m.thread_id AND c.recipient='agent_a' WHERE m.task_id=t.task_id "
                                      "AND m.recipient='agent_a' AND m.seq>COALESCE(c.consumed_seq,0))").fetchall()
            from tlb_agent.core import companion_scheduling as scheduling
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            locked = {r[0] for r in conn.execute('SELECT project_id FROM companion_goal_write_leases')} \
                if 'companion_goal_write_leases' in tables else set()
            eligible = []
            for candidate in candidates:
                if candidate["origin"] == "desire" and stopped:
                    continue
                if candidate["goal_source"] and (candidate["goal_status"] != "active" or
                        candidate["goal_version"] != candidate["task_goal_version"] or candidate["node_status"] != "running" or
                        candidate["current_phase"] != candidate["task_phase"]):
                    continue
                from tlb_agent.core.companion_procedures import task_procedure_current
                if candidate['goal_source'] and not task_procedure_current(conn, candidate['task_id']):
                    conn.execute("UPDATE companion_tasks SET status='blocked' WHERE task_id=? AND status='queued'", (candidate['task_id'],))
                    continue
                if candidate['goal_source'] and (candidate['goal_stage'] in {'awaiting_decision', 'policy_blocked'} or
                        not scheduling.budget_available(conn, candidate['desire_id'], candidate['current_phase'])):
                    continue
                if candidate['project_id'] in locked:
                    continue
                if sum(capacity.task_bucket(r) == capacity.task_bucket(candidate) for r in running) >= limit:
                    continue
                if any(capacity.resource_conflict(candidate, r) for r in resources):
                    continue
                eligible.append({**dict(candidate), 'schedule_bucket': candidate['desire_id'] or candidate['task_id'],
                    'schedule_source': 'default' if candidate['goal_source'] == 'default' else 'user',
                    'schedule_priority': candidate['priority'] or 0})
            eligible = scheduling.rank(conn, 'a', eligible)
            if not eligible or eligible[0]["task_id"] != task_id:
                return None
            conn.execute("UPDATE companion_tasks SET status='running' WHERE task_id=? AND status='queued'", (task_id,))
            conn.execute("INSERT INTO companion_a_dispatch VALUES (?,?) ON CONFLICT(task_id) DO UPDATE SET started_at=excluded.started_at",
                         (task_id, time.time()))
            result = dict(eligible[0])
            pending_seq = conn.execute("SELECT MIN(m.seq) FROM companion_messages m LEFT JOIN companion_cursors c "
                                       "ON c.thread_id=m.thread_id AND c.recipient='agent_a' WHERE m.task_id=? "
                                       "AND m.recipient='agent_a' AND m.seq>COALESCE(c.consumed_seq,0)", (task_id,)).fetchone()[0]
            receipt_id = f'a:{task_id}:r{result["revision"]}:s{pending_seq}'
            scheduling.admit(conn, 'a', result, receipt_id, phase_id=result['task_phase'])
            result['schedule_receipt_id'] = receipt_id
            result["status"] = "running"
            return result

    def finish_a_dispatch(self, receipt_id: str, status: str, *, run_id=None, tool_calls=0) -> None:
        from tlb_agent.core import companion_scheduling
        with self._connect() as conn:
            companion_scheduling.finish(conn, receipt_id, status, run_id=run_id, tool_calls=tool_calls)

    def next_b_message(self, conversation_id: str) -> dict[str, Any] | None:
        conversation_id = _conversation_id(conversation_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT m.* FROM companion_messages m "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id AND c.recipient = 'agent_b' "
                "LEFT JOIN companion_tasks t ON t.task_id = m.task_id "
                "WHERE m.conversation_id = ? AND m.recipient = 'agent_b' "
                "AND m.seq > COALESCE(c.consumed_seq, 0) "
                "AND (m.channel = 'user_b' OR t.status NOT IN "
                "('paused', 'pausing', 'interrupted', 'running', 'queued')) "
                "ORDER BY m.rowid LIMIT 1",
                (conversation_id,),
            ).fetchone()
        return dict(row) if row else None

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
        produced_revision: int | None = None,
        _conn=None,
    ) -> dict[str, Any]:
        """Internal A/B scheduler entry; not exposed as a client HTTP route."""
        return self._append(
            conversation_id=conversation_id, task_id=task_id, channel=channel,
            sender=sender, kind=kind, content=content,
            idempotency_key=idempotency_key, expected_revision=expected_revision,
            project_id=project_id, binding_version=binding_version,
            produced_revision=produced_revision,
            _conn=_conn,
        )

    def _append(
        self, *, conversation_id: str, task_id: str | None,
        channel: Channel, sender: Sender, kind: str, content: str,
        idempotency_key: str, project_id: str | None = None,
        binding_version: int | None = None, expected_revision: int | None = None,
        produced_revision: int | None = None,
        _conn=None,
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
        with (nullcontext(_conn) if _conn is not None else self._connect()) as conn:
            if not conn.in_transaction:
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
            if produced_revision is not None:
                if sender != 'agent_a' or not task_id or not 1 <= produced_revision <= revision:
                    raise ValueError('invalid_produced_revision')
                revision = produced_revision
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
            from tlb_agent.core.companion_goal_phases import current_execution
            from tlb_agent.core.companion_goal_conversations import conversation_id as goal_conversation, speech_phase
            execution = current_execution()
            owner = conn.execute('SELECT goal_id,phase_id FROM companion_goal_task_links WHERE task_id=?', (task_id,)).fetchone() if task_id else None
            if owner is None and execution:
                owner = (execution.goal_id, execution.phase_id)
            if owner is None:
                owner = speech_phase()
            if owner is None:
                owner = next(((r['goal_id'], r['phase_id']) for r in conn.execute('SELECT goal_id,phase_id FROM companion_goals')
                              if goal_conversation(r['goal_id']) == conversation_id), None)
            if owner:
                conn.execute('INSERT INTO companion_goal_messages VALUES (?,?,?)', (message_id, owner[0], owner[1]))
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

    def a_replies_after(
        self, conversation_id: str, *, after_cursor: int = 0, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Read A→B speech across tasks for the parent conversation's public trace."""
        conversation_id = _conversation_id(conversation_id)
        if after_cursor < 0 or not 1 <= limit <= 500:
            raise ValueError("invalid_message_page")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rowid AS conversation_seq, * FROM companion_messages "
                "WHERE conversation_id = ? AND channel = 'a_b' AND sender = 'agent_a' "
                "AND rowid > ? ORDER BY rowid LIMIT ?",
                (conversation_id, after_cursor, limit),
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
        """Recover messages from both B inboxes after a sidecar restart."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT m.conversation_id FROM companion_messages m "
                "LEFT JOIN companion_cursors c ON c.thread_id = m.thread_id "
                "AND c.recipient = 'agent_b' "
                "LEFT JOIN companion_tasks t ON t.task_id = m.task_id "
                "WHERE m.recipient = 'agent_b' "
                "AND m.seq > COALESCE(c.consumed_seq, 0) "
                "AND (m.channel = 'user_b' OR t.status NOT IN "
                "('paused', 'pausing', 'interrupted', 'running', 'queued'))"
            ).fetchall()
        return [row[0] for row in rows]

    def has_pending_user_turn(self) -> bool:
        """Only runnable user turns reserve B's next autonomous slot.

        Failed turns remain in the audit/inbox until recovery acknowledges
        them, but must not indefinitely block unrelated goals.
        """
        with self._connect() as conn:
            has_runs = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_runs'"
            ).fetchone()
            failed = (
                "AND NOT EXISTS (SELECT 1 FROM chat_runs r "
                "WHERE r.conversation_id=m.conversation_id AND r.turn_id='b:'||m.message_id "
                "AND r.lane_kind='companion_b' AND r.status IN ('failed','cancelled','interrupted')) "
                if has_runs else ""
            )
            return conn.execute(
                "SELECT 1 FROM companion_messages m LEFT JOIN companion_cursors c "
                "ON c.thread_id=m.thread_id AND c.recipient='agent_b' "
                "WHERE m.sender='user' AND m.channel='user_b' AND m.recipient='agent_b' "
                "AND m.seq>COALESCE(c.consumed_seq,0) " + failed + "LIMIT 1"
            ).fetchone() is not None

    def recent_b_context(self, conversation_id: str, *, before: dict[str, Any], limit: int = 24) -> list[dict[str, Any]]:
        """Show processed agent output while hiding later queued user turns."""
        conversation_id = _conversation_id(conversation_id)
        if (before["conversation_id"] != conversation_id or before["recipient"] != "agent_b"
                or not 1 <= limit <= 100):
            raise ValueError("invalid_b_context")
        with self._connect() as conn:
            if before["channel"] == "user_b":
                user_seq = before["seq"]
            else:
                cursor = conn.execute(
                    "SELECT consumed_seq FROM companion_cursors "
                    "WHERE thread_id = ? AND recipient = 'agent_b'",
                    (f"{conversation_id}:user-b",),
                ).fetchone()
                user_seq = int(cursor[0]) if cursor else 0
            rows = conn.execute(
                "SELECT * FROM companion_messages WHERE conversation_id = ? "
                "AND (sender <> 'user' OR (channel = 'user_b' AND seq <= ?)) "
                "ORDER BY rowid DESC LIMIT ?",
                (conversation_id, user_seq, limit),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def goal_context(self, goal_id: str, phase_id: str, *, through_rowid: int | None = None, limit: int = 24) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute('SELECT m.* FROM companion_messages m JOIN companion_goal_messages g ON g.message_id=m.message_id '
                                'WHERE g.goal_id=? AND g.phase_id=? AND m.rowid<=? ORDER BY m.rowid DESC LIMIT ?',
                                (goal_id, phase_id, through_rowid or 9223372036854775807, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def b_decision(self, trigger_message_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT decision_json FROM companion_b_decisions WHERE trigger_message_id = ?",
                (trigger_message_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def record_b_decision(self, trigger: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
        if trigger["recipient"] != "agent_b" or (
            trigger["sender"], trigger["channel"]
        ) not in {("user", "user_b"), ("agent_a", "a_b")}:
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
