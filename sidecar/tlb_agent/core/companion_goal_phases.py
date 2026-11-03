"""Durable semantic phases. Control versions never define cognitive history."""
from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path


_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_goal_phases (
 phase_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, revision INTEGER NOT NULL,
 status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', snapshot_json TEXT NOT NULL DEFAULT '{}',
 created_at REAL NOT NULL, archived_at REAL, UNIQUE(goal_id,revision)
);
CREATE TABLE IF NOT EXISTS companion_goal_runs (
 run_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, phase_id TEXT NOT NULL, node_id TEXT
);
"""


def migrate(conn) -> None:
    conn.executescript(_SCHEMA)
    for table, name, definition in [
        ('companion_goals', 'phase_id', "TEXT NOT NULL DEFAULT ''"),
        *[(table, 'phase_id', "TEXT NOT NULL DEFAULT ''") for table in (
            'companion_goal_nodes', 'companion_goal_issues', 'companion_goal_evaluations', 'companion_goal_task_links')],
    ]:
        if name not in {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
    for goal in conn.execute("SELECT * FROM companion_goals WHERE phase_id=''").fetchall():
        phase_id = create(conn, goal['goal_id'], '迁移当前目标')
        conn.execute('UPDATE companion_goals SET phase_id=? WHERE goal_id=?', (phase_id, goal['goal_id']))
        for table in ('companion_goal_nodes', 'companion_goal_issues', 'companion_goal_evaluations', 'companion_goal_task_links'):
            conn.execute(f"UPDATE {table} SET phase_id=? WHERE goal_id=? AND phase_id=''", (phase_id, goal['goal_id']))
        # Cancelled pre-migration nodes belong to historical contracts, never to
        # the new execution context. Preserve them in a separate legacy phase.
        if conn.execute("SELECT 1 FROM companion_goal_nodes WHERE goal_id=? AND status='cancelled'", (goal['goal_id'],)).fetchone():
            legacy = create(conn, goal['goal_id'], '迁移旧版失效计划')
            conn.execute("UPDATE companion_goal_nodes SET phase_id=? WHERE goal_id=? AND status='cancelled'", (legacy, goal['goal_id']))
            conn.execute('UPDATE companion_goal_task_links SET phase_id=? WHERE node_id IN '
                         '(SELECT node_id FROM companion_goal_nodes WHERE phase_id=?)', (legacy, legacy))
            conn.execute('UPDATE companion_goal_evaluations SET phase_id=? WHERE node_id IN '
                         '(SELECT node_id FROM companion_goal_nodes WHERE phase_id=?)', (legacy, legacy))
            conn.execute('UPDATE companion_goal_issues SET phase_id=? WHERE goal_id=?', (legacy, goal['goal_id']))
            archive(conn, legacy, '旧版失效计划')
            conn.execute('UPDATE companion_goals SET last_run_id=NULL WHERE goal_id=?', (goal['goal_id'],))
        if goal['status'] in {'completed', 'ended'}:
            archive(conn, phase_id, '迁移已结束目标')


def create(conn, goal_id: str, reason: str) -> str:
    phase_id = str(uuid.uuid4())
    revision = conn.execute('SELECT COALESCE(MAX(revision),0)+1 FROM companion_goal_phases WHERE goal_id=?', (goal_id,)).fetchone()[0]
    conn.execute('INSERT INTO companion_goal_phases(phase_id,goal_id,revision,status,reason,created_at) VALUES (?,?,?,\'active\',?,?)',
                 (phase_id, goal_id, revision, reason, time.time()))
    return phase_id


def archive(conn, phase_id: str, reason: str) -> None:
    phase = conn.execute('SELECT * FROM companion_goal_phases WHERE phase_id=?', (phase_id,)).fetchone()
    if phase is None or phase['status'] == 'archived':
        return
    goal = dict(conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (phase['goal_id'],)).fetchone())
    data = {'goal': goal, 'nodes': [dict(r) for r in conn.execute('SELECT * FROM companion_goal_nodes WHERE phase_id=?', (phase_id,))],
            'issues': [dict(r) for r in conn.execute('SELECT * FROM companion_goal_issues WHERE phase_id=?', (phase_id,))],
            'evaluations': [dict(r) for r in conn.execute('SELECT * FROM companion_goal_evaluations WHERE phase_id=?', (phase_id,))],
            'runs': [dict(r) for r in conn.execute('SELECT * FROM companion_goal_runs WHERE phase_id=?', (phase_id,))]}
    if reason == '旧版失效计划':
        data['goal']['statement'] = '旧版失效计划（旧目标原文未单独保存）'
    conn.execute("UPDATE companion_goal_phases SET status='archived',reason=?,snapshot_json=?,archived_at=? WHERE phase_id=?",
                 (reason, json.dumps(data, ensure_ascii=False), time.time(), phase_id))


@dataclass(frozen=True)
class GoalExecution:
    db_path: Path
    goal_id: str
    phase_id: str
    run_id: str
    node_id: str | None = None
    task_id: str | None = None
    policy_version: int = 0
    procedure_id: str | None = None
    goal_version: int | None = None
    control_version: int | None = None
    task_revision: int | None = None


_current: ContextVar[GoalExecution | None] = ContextVar('companion_goal_execution', default=None)


def current_execution() -> GoalExecution | None:
    return _current.get()


@contextmanager
def bind_execution(execution: GoalExecution):
    token = _current.set(execution)
    try:
        yield
    finally:
        _current.reset(token)


def validate_execution(*, connection=None) -> None:
    from tlb_agent.core.companion_execution import validate_task_execution
    validate_task_execution()
    from tlb_agent.core.companion_goal_conversations import validate_speech_phase
    validate_speech_phase()
    scope = _current.get()
    if scope is None:
        return
    from tlb_agent.core.companion_goals import CompanionGoalStore
    with (nullcontext(connection) if connection is not None else CompanionGoalStore(scope.db_path).connect()) as conn:
        goal = conn.execute('SELECT g.*,p.status AS phase_status FROM companion_goals g '
                            'JOIN companion_goal_phases p ON p.phase_id=g.phase_id WHERE g.goal_id=?', (scope.goal_id,)).fetchone()
        if goal is None or goal['phase_id'] != scope.phase_id or goal['status'] != 'active' or goal['phase_status'] != 'active':
            raise ValueError('goal_phase_inactive')
        if scope.goal_version is not None and goal['version'] != scope.goal_version:
            raise ValueError('goal_control_changed')
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_desire_state'").fetchone():
            state = conn.execute("SELECT enabled FROM companion_desire_state WHERE conversation_id='companion:b:home'").fetchone()
            if state and not state[0]:
                raise ValueError('goal_autonomy_stopped')
            if scope.control_version is not None:
                control = conn.execute("SELECT control_version FROM companion_desire_state WHERE conversation_id='companion:b:home'").fetchone()
                if (control[0] if control else 1) != scope.control_version:
                    raise ValueError('goal_control_changed')
        if scope.policy_version and conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_policies'").fetchone():
            row = conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?', (scope.goal_id,)).fetchone()
            if (row[0] if row else 1) != scope.policy_version:
                raise ValueError('goal_policy_changed')
        if scope.procedure_id:
            current = conn.execute('SELECT procedure_id FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
                                   'ORDER BY revision DESC LIMIT 1', (scope.goal_id, scope.phase_id)).fetchone()
            if current is None or current[0] != scope.procedure_id:
                raise ValueError('goal_procedure_changed')
        if scope.task_id:
            task = conn.execute('SELECT status,revision FROM companion_tasks WHERE task_id=?', (scope.task_id,)).fetchone()
            if task is None or task['status'] not in {'running', 'awaiting_auth'}:
                raise ValueError('goal_task_not_running')
            if scope.task_revision is not None and task['revision'] != scope.task_revision:
                raise ValueError('companion_task_control_changed')
