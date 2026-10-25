"""Stable goal conversation identities and phase-stamped speech ownership.

Legacy records keep their original parent and tool grants. Views project only
records with a durable goal link; migration never guesses from message text.
"""
from __future__ import annotations

import hashlib
import sqlite3
from contextvars import ContextVar
from contextlib import contextmanager

_speech_phase: ContextVar[tuple[str, str] | None] = ContextVar('goal_conversation_phase', default=None)
_speech_db: ContextVar[object | None] = ContextVar('goal_conversation_db', default=None)


@contextmanager
def bind_speech_phase(goal_id: str, phase_id: str, db_path=None):
    token = _speech_phase.set((goal_id, phase_id))
    db_token = _speech_db.set(db_path)
    try:
        yield
    finally:
        _speech_phase.reset(token)
        _speech_db.reset(db_token)


def speech_phase():
    return _speech_phase.get()


def speech_database():
    return _speech_db.get()


def validate_speech_phase() -> None:
    scope, path = _speech_phase.get(), _speech_db.get()
    if scope and path:
        with sqlite3.connect(path) as conn:
            row = conn.execute('SELECT phase_id FROM companion_goals WHERE goal_id=?', (scope[0],)).fetchone()
        if row is None or row[0] != scope[1]:
            raise ValueError('goal_phase_inactive')

PREFIX = 'companion:b:goal:'
HOME = 'companion:b:home'


def conversation_id(goal_id: str) -> str:
    return PREFIX + hashlib.sha256(goal_id.encode()).hexdigest()[:32]


def is_global_b(session_id: str | None) -> bool:
    return session_id == HOME or bool(session_id and session_id.startswith(PREFIX) and len(session_id) == len(PREFIX) + 32
                                  and all(c in '0123456789abcdef' for c in session_id[len(PREFIX):]))


def migrate(conn) -> None:
    conn.executescript('''CREATE TABLE IF NOT EXISTS companion_goal_conversations (
        goal_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL UNIQUE
    ); CREATE TABLE IF NOT EXISTS companion_goal_messages (
        message_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, phase_id TEXT NOT NULL
    ); CREATE INDEX IF NOT EXISTS companion_goal_messages_goal ON companion_goal_messages(goal_id,phase_id);''')
    ensure_mappings(conn)
    # A task's original parent (and Host-issued grant) is immutable.
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_messages'").fetchone():
        conn.execute('INSERT OR IGNORE INTO companion_goal_messages SELECT m.message_id,l.goal_id,l.phase_id '
                     'FROM companion_messages m JOIN companion_goal_task_links l ON l.task_id=m.task_id')
        conn.execute("INSERT OR IGNORE INTO companion_goal_messages SELECT m.message_id,r.goal_id,r.phase_id "
                     "FROM companion_messages m JOIN companion_goal_runs r ON m.idempotency_key IN "
                     "('goal-update:'||r.run_id,'goal-failure:'||r.run_id,'goal-decision:'||r.run_id)")

        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_decisions'").fetchone():
            conn.execute("INSERT OR IGNORE INTO companion_goal_messages SELECT m.message_id,d.goal_id,d.phase_id "
                         "FROM companion_messages m JOIN companion_goal_decisions d ON m.idempotency_key='goal-pending:'||d.decision_id")


def ensure_mappings(conn) -> None:
    rows = conn.execute("SELECT goal_id FROM companion_goals WHERE replaces_goal_id IS NULL AND "
                        "(status IN ('active','paused','completed') OR (status='ended' AND source_message_id IS NULL)) "
                        "AND NOT EXISTS(SELECT 1 FROM companion_goal_conversations c WHERE c.goal_id=companion_goals.goal_id)").fetchall()
    for goal in rows:
        conn.execute('INSERT OR IGNORE INTO companion_goal_conversations VALUES (?,?)', (goal[0], conversation_id(goal[0])))


def goal_for_conversation(store, cid: str) -> dict | None:
    if not cid.startswith(PREFIX):
        return None
    with store.connect() as conn:
        ensure_mappings(conn)
        row = conn.execute('SELECT g.* FROM companion_goals g JOIN companion_goal_conversations c ON c.goal_id=g.goal_id '
                           'WHERE c.conversation_id=?', (cid,)).fetchone()
        if row:
            return dict(row)
    raise ValueError('goal_conversation_not_found')


def task_parent(messages, goal_store, cid: str, task_id: str) -> str:
    goal = goal_for_conversation(goal_store, cid)
    if goal:
        link = goal_store.task_link(task_id)
        if not link or link['goal_id'] != goal['goal_id']:
            raise ValueError('task_scope_mismatch')
        with messages._connect() as conn:
            row = conn.execute('SELECT conversation_id FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone()
        if row:
            return row[0]
        raise ValueError('task_not_found')
    return cid
