"""Commit a B node result and its receipts together, without executing tools."""
from __future__ import annotations

import hashlib
import json

from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
from tlb_agent.core.companion_work_ledger import WorkLedger


def commit_node_result(store, messages, req, goal, node, payload, decision, procedure):
    if decision.action not in {'complete', 'wait', 'continue'}:
        raise ValueError('invalid_node_transition')
    if store.db_path.resolve() != messages.db_path.resolve():
        raise ValueError('goal_transition_database_mismatch')
    scope = current_execution()
    if scope and (scope.db_path.resolve() != store.db_path.resolve() or
            (scope.goal_id, scope.phase_id, scope.node_id, scope.run_id) != (
                goal['goal_id'], goal['phase_id'], node['node_id'], req.run_id)):
        raise ValueError('goal_control_changed')
    procedure_id = procedure['procedure_id'] if procedure else None
    command = {'goal_id': goal['goal_id'], 'phase_id': goal['phase_id'], 'version': goal['version'],
               'work_round': goal['work_round'], 'node_id': node['node_id'], 'conversation_id': req.session_id,
               'decision': decision.model_dump(), 'procedure_id': procedure_id}
    fingerprint = hashlib.sha256(json.dumps(command, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    request_key = f'cycle:{req.run_id}'
    with store.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        prior = conn.execute('SELECT entry_id,body_json FROM companion_work_entries '
            'WHERE goal_id=? AND phase_id=? AND request_key=?', (goal['goal_id'], goal['phase_id'], request_key)).fetchone()
        if prior:
            if json.loads(prior['body_json']).get('transition_command_hash') != fingerprint:
                raise ValueError('goal_transition_idempotency_conflict')
            return {'entry_id': prior['entry_id'], 'replayed': True}
        validate_execution(connection=conn)
        live = conn.execute('SELECT g.*,p.status AS phase_status FROM companion_goals g '
            'JOIN companion_goal_phases p ON p.phase_id=g.phase_id WHERE g.goal_id=?', (goal['goal_id'],)).fetchone()
        if live is None or live['status'] != 'active' or live['phase_status'] != 'active' or any(
                live[k] != goal[k] for k in ('version', 'phase_id', 'work_round')):
            raise ValueError('goal_control_changed')
        if live['inflight_run_id'] and live['inflight_run_id'] != req.run_id:
            raise ValueError('goal_control_changed')
        current = conn.execute('SELECT * FROM companion_goal_nodes WHERE node_id=?', (node['node_id'],)).fetchone()
        if current is None or current['status'] in {'completed', 'cancelled', 'awaiting_decision'} or any(
                current[k] != node[k] for k in ('goal_id', 'phase_id', 'work_round', 'task_id', 'title', 'success_signal', 'project_id')):
            raise ValueError('review_snapshot_changed')
        method = conn.execute('SELECT procedure_id FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
            'ORDER BY revision DESC LIMIT 1', (goal['goal_id'], goal['phase_id'])).fetchone()
        if (method[0] if method else None) != procedure_id:
            raise ValueError('goal_procedure_changed')
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'companion_desire_state' in tables:
            control = conn.execute("SELECT enabled,control_version FROM companion_desire_state "
                "WHERE conversation_id='companion:b:home'").fetchone()
            if control and not control['enabled']:
                raise ValueError('goal_autonomy_stopped')
            expected = getattr(req, '_companion_control_version', None)
            if expected is not None and (control['control_version'] if control else 1) != expected:
                raise ValueError('goal_control_changed')
        if 'companion_goal_policies' in tables and payload.get('action_policy'):
            policy = conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?', (goal['goal_id'],)).fetchone()
            if (policy[0] if policy else 1) != payload['action_policy']['version']:
                raise ValueError('goal_policy_changed')
        expected_tasks = list(payload.get('runtime_state', {}).get('tasks', []))
        expected_tasks += [e['task'] for e in payload['evidence'] if e.get('task')]
        if node['task_id']:
            task = conn.execute('SELECT status,revision FROM companion_tasks WHERE task_id=?', (node['task_id'],)).fetchone()
            for old in expected_tasks:
                if old['task_id'] == node['task_id'] and (task is None or
                        (task['revision'], task['status']) != (old['revision'], old['status'])):
                    raise ValueError('review_snapshot_changed')
        method_body = procedure['procedure'] if procedure else {'mode': 'once', 'interval_seconds': 3600}
        observed = max(goal['observation_seq'], payload.get('observed_seq', goal['observation_seq']))
        delay, stage = 0, 'evaluate' if decision.action == 'complete' else 'execute'
        status = 'completed' if decision.action == 'complete' else 'ready'
        if decision.action == 'wait':
            delay = decision.next_check_seconds or (method_body['interval_seconds']
                if method_body['mode'] != 'once' and goal['source'] == 'user' else None)
            stage, status = 'wait', 'waiting'
            valid = {e['evidence_id'] for e in payload['evidence'] + payload['current_tools']}
            store.record_issues(goal['goal_id'], [i.model_dump() for i in decision.issues], valid,
                                phase_id=goal['phase_id'], _conn=conn)
        store.finish_node(node['node_id'], status, decision.reason, decision.evidence_refs,
                          run_id=req.run_id, procedure_id=procedure_id, delay=delay if status == 'waiting' else None, _conn=conn)
        if status == 'waiting':
            available = store.ready_node(goal['goal_id'], _conn=conn)
            if available and available['node_id'] != node['node_id']:
                delay = 0
        store.defer(goal['goal_id'], decision.reason, phase_id=goal['phase_id'], observation_seq=observed,
                    stage=stage, delay=delay, _conn=conn)
        next_wake = conn.execute('SELECT next_wake_at FROM companion_goals WHERE goal_id=?', (goal['goal_id'],)).fetchone()[0]
        entry = WorkLedger(store).append(goal['goal_id'], goal['phase_id'],
            summary=f'本轮处理：{decision.action} · {decision.reason[:260]}',
            data={'action': decision.action, 'reason': decision.reason, 'public_update': decision.public_update,
                  'management': decision.management.model_dump() if decision.management else None,
                  'dispatch_review': payload.get('dispatch_review'), 'evidence_refs': decision.evidence_refs,
                  'procedure_id': procedure_id, 'tool_receipt_refs': [t['evidence_id'] for t in payload['current_tools']],
                  'shared_template_id': None, 'next_wake_at': next_wake, 'work_round': goal['work_round'],
                  'goal_version': goal['version'], 'transition_command_hash': fingerprint},
            request_key=request_key, run_id=req.run_id, node_id=node['node_id'], system=True, _conn=conn)
        messages.append_agent(conversation_id=req.session_id, task_id=None, channel='user_b', sender='agent_b',
            kind='goal_update', content=decision.public_update, idempotency_key=f'goal-update:{req.run_id}', _conn=conn)
        store.event(conn, goal['goal_id'], 'node_transition_committed',
                    {'node_id': node['node_id'], 'action': decision.action, 'run_id': req.run_id, 'entry_id': entry['entry_id']})
        conn.execute('UPDATE companion_goals SET failures=0 WHERE goal_id=?', (goal['goal_id'],))
        return {'entry_id': entry['entry_id'], 'replayed': False}
