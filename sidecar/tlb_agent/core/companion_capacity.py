"""One user capacity setting and task resource facts, shared by readers/admission."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_MAX_PARALLEL_A = 6
ACTIVE_STATUSES = ('running', 'pausing', 'awaiting_auth')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS companion_runtime_settings (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 max_parallel_a_per_goal INTEGER NOT NULL CHECK(max_parallel_a_per_goal>0)
);
'''

# A read-only task has no general shell, Python, browser/device, installation,
# mutation or nested-agent escape hatch. Unknown/new tools fail closed.
READ_ONLY_TOOLS = frozenset(json.loads(Path(__file__).with_name('companion_readonly_tools.json').read_text()))
B_MANAGEMENT_TOOLS = frozenset(json.loads(Path(__file__).with_name('companion_management_tools.json').read_text()))


def settings(conn) -> dict:
    row = conn.execute('SELECT max_parallel_a_per_goal FROM companion_runtime_settings WHERE singleton=1').fetchone()
    return {'max_parallel_a_per_goal': row[0] if row else DEFAULT_MAX_PARALLEL_A}


def save_settings(store, value: int) -> dict:
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValueError('max_parallel_a_per_goal_must_be_positive_integer')
    with store.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('INSERT INTO companion_runtime_settings VALUES (1,?) ON CONFLICT(singleton) '
                     'DO UPDATE SET max_parallel_a_per_goal=excluded.max_parallel_a_per_goal', (value,))
        return settings(conn)


def task_bucket(task) -> str:
    return task['desire_id'] or task['conversation_id']


def resource_conflict(left, right) -> bool:
    return (left['project_id'] is not None and left['project_id'] == right['project_id']
            and (left['access_mode'] != 'read_only' or right['access_mode'] != 'read_only'))


def goal_capacity(conn, goal_id: str) -> dict:
    limit = settings(conn)['max_parallel_a_per_goal']
    tasks = [dict(r) for r in conn.execute(
        'SELECT t.task_id,t.status,t.project_id,t.access_mode FROM companion_tasks t JOIN companion_task_origins o ON o.task_id=t.task_id '
        'WHERE o.desire_id=?', (goal_id,))] if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='companion_tasks'").fetchone() else []
    running = sum(t['status'] in ACTIVE_STATUSES for t in tasks)
    queued = sum(t['status'] == 'queued' for t in tasks)
    model_waiting = conn.execute("SELECT COUNT(DISTINCT r.task_id) FROM chat_runs r JOIN companion_task_origins o "
        "ON o.task_id=r.task_id JOIN companion_tasks t ON t.task_id=r.task_id "
        "WHERE o.desire_id=? AND t.status IN ('running','pausing','awaiting_auth') AND r.status='queued'",
        (goal_id,)).fetchone()[0] if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='chat_runs'").fetchone() else 0
    reasons = []
    if queued:
        if running >= limit:
            reasons.append('capacity')
        active = [dict(r) for r in conn.execute("SELECT project_id,access_mode FROM companion_tasks "
                                               "WHERE status IN ('running','pausing','awaiting_auth')")]
        if any(resource_conflict(t, other) for t in tasks if t['status'] == 'queued' for other in active):
            reasons.append('workspace')
        if not reasons:
            reasons.append('scheduler')
    return {'limit': limit, 'running': running, 'queued': queued,
            'available': max(0, limit - running), 'dispatch_slots': max(0, limit - running - queued),
            'waiting_reasons': reasons, 'model_waiting': model_waiting}


def check_read_only(conn, task_id, tool: str, *, node_id=None) -> None:
    if tool in B_MANAGEMENT_TOOLS:
        if task_id:
            raise ValueError('b_management_tool_requires_b')
        return  # B's goal records do not widen an A worker's read-only tools.
    if (task_id or node_id) and tool not in READ_ONLY_TOOLS:
        row = conn.execute('SELECT access_mode FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone() if task_id else \
            conn.execute('SELECT access_mode FROM companion_goal_nodes WHERE node_id=?', (node_id,)).fetchone()
        if row and row[0] == 'read_only':
            raise ValueError('read_only_task_tool_denied: ' + tool)
