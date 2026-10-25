"""Goal policy contracts. Human edits enter through the companion Host command.

No model-supplied origin, tool argument or historical chat can install a policy.
The Rust broker classifies the actual call and consumes single-use approvals.
"""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar

from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
from tlb_agent.core.companion_goals import CompanionGoalStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_goal_policies (
 goal_id TEXT PRIMARY KEY, version INTEGER NOT NULL, policy_json TEXT NOT NULL,
 updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_action_usage (
 action_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, phase_id TEXT NOT NULL,
 policy_version INTEGER NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_write_leases (
 project_id TEXT PRIMARY KEY, action_id TEXT NOT NULL, goal_id TEXT NOT NULL,
 phase_id TEXT NOT NULL, created_at REAL NOT NULL
);
"""
DEFAULT_POLICY = {"project_ids": [], "path_prefixes": [], "sources": ["project", "files", "main_runs"],
                  "file_write": "allow", "max_tool_calls": 500, "expires_at": None}


_active_action: ContextVar[str | None] = ContextVar("goal_action_id", default=None)


def current_action_id() -> str | None:
    return _active_action.get()


class GoalActionPending(Exception):
    def __init__(self, decision: dict):
        self.decision = decision
        super().__init__(decision.get('reason', '等待用户决定'))


class GoalPolicyStore:
    def __init__(self, db_path):
        self.goals = CompanionGoalStore(db_path)
        with self.goals.connect() as conn:
            conn.executescript(_SCHEMA)

    def get(self, goal_id: str) -> dict:
        self.goals.goal(goal_id)
        with self.goals.connect() as conn:
            row = conn.execute('SELECT * FROM companion_goal_policies WHERE goal_id=?', (goal_id,)).fetchone()
        return {"version": row['version'] if row else 1,
                **(json.loads(row['policy_json']) if row else json.loads(json.dumps(DEFAULT_POLICY)))}

    def save(self, goal_id: str, version: int, policy: dict) -> dict:
        expected = set(DEFAULT_POLICY)
        if set(policy) != expected or policy['file_write'] not in {'allow', 'ask', 'deny'}:
            raise ValueError('invalid_goal_policy')
        for key in ('project_ids', 'path_prefixes', 'sources'):
            if not isinstance(policy[key], list) or len(policy[key]) > 32 or any(not isinstance(x, str) or not x.strip() or len(x) > 256 for x in policy[key]):
                raise ValueError('invalid_goal_policy_scope')
        if not set(policy['sources']) <= {'project', 'files', 'main_runs'}:
            raise ValueError('invalid_goal_policy_source')
        if any(x.startswith(('/', '~')) or '..' in x.split('/') or '\\' in x for x in policy['path_prefixes']):
            raise ValueError('policy_paths_must_be_relative')
        if type(policy['max_tool_calls']) is not int or not 1 <= policy['max_tool_calls'] <= 10000:
            raise ValueError('invalid_goal_policy_budget')
        expiry = policy['expires_at']
        if expiry is not None and (type(expiry) not in (int, float) or expiry <= time.time()):
            raise ValueError('invalid_goal_policy_expiry')
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?', (goal_id,)).fetchone()
            if (current[0] if current else 1) != version:
                raise ValueError('policy_version_conflict')
            conn.execute('INSERT INTO companion_goal_policies VALUES (?,?,?,?) ON CONFLICT(goal_id) DO UPDATE SET '
                         'version=excluded.version,policy_json=excluded.policy_json,updated_at=excluded.updated_at',
                         (goal_id, version + 1, json.dumps(policy, ensure_ascii=False), time.time()))
            self.goals.event(conn, goal_id, 'policy_changed', {'version': version + 1})
            conn.execute("UPDATE companion_goals SET stage='execute',reason='用户更新了行动规则',next_wake_at=NULL WHERE goal_id=? AND stage='policy_blocked'", (goal_id,))
        return self.get(goal_id)


@asynccontextmanager
async def goal_tool_action(name: str, args: dict):
    """All parent/nested B/A tool invocations use the same trusted scope."""
    scope = current_execution()
    if scope is None:
        yield
        return
    import uuid
    from tlb_agent.core.async_io import run_sync_write
    from tlb_agent.core import host_client, workspace_context
    from tlb_agent.core.companion_goal_decisions import GoalDecisionStore

    validate_execution()
    from tlb_agent.core.approval import hard_boundary_reason
    boundary = hard_boundary_reason(name, args)
    if boundary:
        raise ValueError('goal_action_denied: ' + boundary)
    GoalPolicyStore(scope.db_path)
    decisions = GoalDecisionStore(scope.db_path)
    if decisions.goals.goal(scope.goal_id)["stage"] == "awaiting_decision":
        waiting = decisions.waiting_for_goal(scope.goal_id, scope.phase_id)
        if waiting:
            raise GoalActionPending(waiting[0])
    action_id = str(uuid.uuid4())
    payload = {'goal_id': scope.goal_id, 'phase_id': scope.phase_id, 'node_id': scope.node_id,
               'run_id': scope.run_id, 'task_id': scope.task_id, 'policy_version': scope.policy_version,
               'workspace_root': str(workspace_context.workspace_root_or_none() or ''),
               'project_id': workspace_context.workspace_project_id(), 'tool': name, 'args': args,
               'action_id': action_id}
    payload.update({key: value for key in ('goal_version', 'control_version', 'task_revision')
                    if (value := getattr(scope, key)) is not None})
    try:
        receipt = await run_sync_write(host_client.check_companion_goal_action, payload)
    except BaseException:
        # The broker may have reserved a write just as the coroutine stopped.
        # Drain that reservation before releasing the run, including cancellation.
        await run_sync_write(host_client.finish_companion_goal_action, action_id, False)
        raise
    if receipt['kind'] == 'ask':
        decision = decisions.propose(scope, receipt)
        if decision['status'] in {'draft', 'superseded', 'plan_accepted'}:
            raise ValueError('concrete_proposal_required: 本次操作未执行。使用 goal_change_proposal list/read，'
                             f"补齐决定 {decision['decision_id']} 的问题、证据、改动、收益、验证与回退后 submit；"
                             '方案同意只允许准备候选，不授权直接修改。不要重试原工具或换工具绕过。')
        raise GoalActionPending(decision)
    if receipt['kind'] != 'allow':
        raise ValueError('goal_action_denied: ' + receipt['reason'])
    token = _active_action.set(action_id)
    try:
        validate_execution()  # stop/edit may arrive during the broker round trip
        yield
    except BaseException as exc:
        # A synchronous mutation can finish while its owner is being stopped.
        # Release its reservation with the actual result, then propagate stop.
        await run_sync_write(host_client.finish_companion_goal_action, action_id,
                             bool(getattr(exc, 'effect_completed', False)))
        raise
    else:
        await run_sync_write(host_client.finish_companion_goal_action, action_id, True)
    finally:
        _active_action.reset(token)
