"""Read one goal's durable facts together; authored checkpoints stay advisory.

This is a view over existing ledgers, not another state store. Admission and
acceptance still belong to their existing write boundaries.
"""
from __future__ import annotations

import json


def read_state(store, goal_id: str) -> dict:
    with store.connect() as conn:
        conn.execute('BEGIN')
        row = conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (goal_id,)).fetchone()
        if row is None:
            raise ValueError('goal_not_found')
        goal = dict(row)
        scope = (goal_id, goal['phase_id'], goal['work_round'])
        nodes = [{**dict(r), 'dependencies': json.loads(r['dependencies_json']),
                  'evidence': json.loads(r['evidence_json'])} for r in conn.execute(
            'SELECT * FROM companion_goal_nodes WHERE goal_id=? AND phase_id=? AND work_round=? '
            'ORDER BY created_at,rowid', scope)]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        tasks = [dict(r) for r in conn.execute(
            'SELECT t.task_id,t.status,t.revision,t.project_id,t.access_mode,n.node_id FROM companion_tasks t '
            'JOIN companion_goal_nodes n ON n.task_id=t.task_id '
            'WHERE n.goal_id=? AND n.phase_id=? AND n.work_round=? ORDER BY n.created_at,n.rowid', scope)
        ] if 'companion_tasks' in tables else []
        from tlb_agent.core.companion_capacity import goal_capacity
        capacity = goal_capacity(conn, goal_id)
        checkpoint = conn.execute(
            'SELECT c.revision,e.entry_id,e.summary FROM companion_work_checkpoints c '
            'JOIN companion_work_entries e ON e.entry_id=c.entry_id AND e.goal_id=c.goal_id AND e.phase_id=c.phase_id '
            'WHERE c.goal_id=? AND c.phase_id=?', scope[:2]).fetchone()
        policy = conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?', (goal_id,)).fetchone() \
            if 'companion_goal_policies' in tables else None
        procedure = conn.execute('SELECT procedure_id,revision FROM companion_goal_procedures '
            'WHERE goal_id=? AND phase_id=? ORDER BY revision DESC LIMIT 1', scope[:2]).fetchone()
        control = conn.execute("SELECT enabled,control_version FROM companion_desire_state "
            "WHERE conversation_id='companion:b:home'").fetchone() if 'companion_desire_state' in tables else None
        messages = conn.execute('SELECT COALESCE(MAX(m.rowid),0) FROM companion_messages m '
            'JOIN companion_goal_messages g ON g.message_id=m.message_id WHERE g.goal_id=? AND g.phase_id=?',
            scope[:2]).fetchone()[0] if 'companion_messages' in tables else 0
        work = conn.execute('SELECT COALESCE(MAX(seq),0) FROM companion_work_entries '
            'WHERE goal_id=? AND phase_id=?', scope[:2]).fetchone()[0]
        transition = conn.execute('SELECT entry_id,node_id,body_json FROM companion_work_entries '
            "WHERE goal_id=? AND phase_id=? AND origin='runtime' "
            "AND json_extract(body_json,'$.transition_command_hash') IS NOT NULL "
            "AND json_extract(body_json,'$.work_round')=? AND json_extract(body_json,'$.goal_version')=? "
            'ORDER BY seq DESC LIMIT 1', (*scope, goal['version'])).fetchone()
        events = conn.execute('SELECT COALESCE(MAX(seq),0) FROM companion_goal_events WHERE goal_id=?',
            (goal_id,)).fetchone()[0]
    done = {n['node_id'] for n in nodes if n['status'] == 'completed'}
    return {
        'goal': goal, 'nodes': nodes, 'tasks': tasks, 'a_capacity': capacity,
        'contract': {'goal_id': goal_id, 'phase_id': goal['phase_id'], 'work_round': goal['work_round'],
                     'version': goal['version'], 'policy_version': policy[0] if policy else 1,
                     'procedure': dict(procedure) if procedure else None,
                     'control': {'enabled': bool(control['enabled']), 'control_version': control['control_version']}
                                if control else {'enabled': True, 'control_version': 1}},
        'dependency_ready_node_ids': [n['node_id'] for n in nodes
            if n['status'] in {'ready', 'evaluating'} and set(n['dependencies']) <= done],
        'checkpoint': {'reference': 'work:' + checkpoint['entry_id'], 'revision': checkpoint['revision'],
                       'summary': checkpoint['summary'], 'meaning': 'phase_note_not_execution_or_authority'} if checkpoint else None,
        'last_transition': {'reference': 'work:' + transition['entry_id'], 'node_id': transition['node_id'],
                            'action': json.loads(transition['body_json'])['action'], 'meaning': 'committed_result_not_next_command'}
                           if transition else None,
        'watermarks': {'messages': messages, 'work': work, 'events': events,
                       'observations_processed': goal['observation_seq']},
    }


def summary(state: dict) -> dict:
    """Compact facts for B and observers; no extra copy of the goal or plan."""
    goal, nodes = state['goal'], state['nodes']
    return {
        'contract': state['contract'], 'b_run_id': goal['inflight_run_id'],
        'node_states': {kind: [n['node_id'] for n in nodes if n['status'] == kind]
                        for kind in sorted({n['status'] for n in nodes})},
        'tasks': state['tasks'], 'a_capacity': state['a_capacity'],
        'dependency_ready_node_ids': state['dependency_ready_node_ids'],
        'waiting': {'stage': goal['stage'], 'reason': goal['reason'], 'next_check_at': goal['next_wake_at']},
        'advisory_checkpoint': state['checkpoint'], 'last_transition': state['last_transition'], 'watermarks': state['watermarks'],
        'meaning': 'durable_facts; dependency_ready_is_not_admission; checkpoint_is_not_a_command',
    }
