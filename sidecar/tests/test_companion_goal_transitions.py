import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_types import GoalCycleDecision
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def env(tmp_path):
    messages = CompanionMessageStore(tmp_path / 'transition.db')
    ctrl = CompanionAutonomyController(CompanionDesireStore(messages.db_path), messages)
    runtime = ctrl.goal_runtime
    goal = runtime.store.save_user(start_enabled=True, statement='调查并交付', success_signal='真实证据通过')
    runtime.procedures.publish(goal['goal_id'], goal['phase_id'], DEFAULT_PROCEDURE.model_dump(),
        expected_revision=0, reason='测试流程', request_key='method')
    node = runtime.store.add_plan(goal['goal_id'], goal['version'], [
        {'key': 'work', 'title': '调查', 'success_signal': '有证据'},
    ], [], '计划', set())[0]
    request = ChatRequest(messages=[], session_id=conversation_id(goal['goal_id']), run_id='node-result')
    proof = {'evidence_id': 'proof', 'name': 'read_file', 'ok': True, 'output': '实际结果'}
    data = {'goal': goal, 'evidence': [proof], 'current_tools': []}
    decision = GoalCycleDecision(action='complete', reason='已对照标准核验', public_update='该节点已通过', evidence_refs=['proof'])
    return runtime, goal, node, request, data, decision


def apply(env):
    runtime, goal, node, request, data, decision = env
    return asyncio.run(runtime.apply(request, goal, node, [], data, decision))


def counts(runtime):
    with runtime.store.connect() as conn:
        return tuple(conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
            for table in ('companion_goal_evaluations', 'companion_work_entries', 'companion_messages'))


def test_notice_failure_rolls_back_acceptance_goal_and_receipts_then_retries_once(env):
    runtime, goal, node, _, _, _ = env
    before = runtime.store.goal(goal['goal_id']), runtime.store.nodes(goal['goal_id']), counts(runtime)
    with runtime.store.connect() as conn:
        conn.execute("CREATE TRIGGER reject_notice BEFORE INSERT ON companion_messages "
            "WHEN NEW.idempotency_key='goal-update:node-result' BEGIN SELECT RAISE(ABORT,'injected_notice_failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match='injected_notice_failure'):
        apply(env)
    assert (runtime.store.goal(goal['goal_id']), runtime.store.nodes(goal['goal_id']), counts(runtime)) == before
    with runtime.store.connect() as conn:
        conn.execute('DROP TRIGGER reject_notice')
    apply(env)
    committed = counts(runtime)
    apply(env)
    assert counts(runtime) == committed
    assert runtime.store.nodes(goal['goal_id'])[0]['status'] == 'completed'
    assert runtime.store.goal(goal['goal_id'])['stage'] == 'evaluate'
    assert tuple(a-b for a,b in zip(committed, before[2])) == (1, 1, 1)


def test_concurrent_duplicate_acceptance_has_one_durable_result(env):
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: apply(env), range(2)))
    runtime, goal, _, _, _, _ = env
    with runtime.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM companion_goal_evaluations WHERE kind='completed'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM companion_work_entries WHERE request_key='cycle:node-result'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM companion_messages WHERE idempotency_key='goal-update:node-result'").fetchone()[0] == 1
    assert runtime.store.goal(goal['goal_id'])['status'] == 'active'


def test_same_key_with_different_decision_is_rejected(env):
    apply(env)
    env[-1].reason = '不同决定'
    with pytest.raises(ValueError, match='goal_transition_idempotency_conflict'):
        apply(env)


@pytest.mark.parametrize('change', ['pause', 'contract', 'owner', 'node'])
def test_stale_decision_cannot_change_newer_state(env, change):
    runtime, goal, node, _, _, _ = env
    if change == 'pause':
        runtime.store.control(goal['goal_id'], goal['version'], 'pause')
    elif change == 'contract':
        runtime.store.save_user(goal_id=goal['goal_id'], version=goal['version'], statement='新目标', success_signal='新标准')
    else:
        with runtime.store.connect() as conn:
            if change == 'owner':
                conn.execute("UPDATE companion_goals SET inflight_run_id='another-b' WHERE goal_id=?", (goal['goal_id'],))
            else:
                conn.execute("UPDATE companion_goal_nodes SET success_signal='新标准' WHERE node_id=?", (node['node_id'],))
    before = runtime.store.goal(goal['goal_id']), runtime.store.nodes(goal['goal_id']), counts(runtime)
    with pytest.raises(ValueError, match='goal_control_changed|review_snapshot_changed|goal_phase_inactive'):
        apply(env)
    assert (runtime.store.goal(goal['goal_id']), runtime.store.nodes(goal['goal_id']), counts(runtime)) == before


def test_wait_deadline_and_receipts_are_not_extended_by_retry(env):
    runtime, goal, _, _, _, decision = env
    decision.action, decision.next_check_seconds = 'wait', 300
    apply(env)
    wake = runtime.store.goal(goal['goal_id'])['next_wake_at']
    node_wake = runtime.store.nodes(goal['goal_id'])[0]['next_wake_at']
    apply(env)
    assert runtime.store.goal(goal['goal_id'])['next_wake_at'] == wake
    assert runtime.store.nodes(goal['goal_id'])[0]['next_wake_at'] == node_wake


def test_replaying_committed_receipt_does_not_revive_user_pause(env):
    from tlb_agent.core.companion_goal_state import read_state
    apply(env)
    runtime, goal, _, _, _, _ = env
    assert read_state(runtime.store, goal['goal_id'])['last_transition']['action'] == 'complete'
    paused = runtime.store.control(goal['goal_id'], goal['version'], 'pause')
    before = counts(runtime)
    apply(env)
    assert runtime.store.goal(goal['goal_id']) == paused
    assert counts(runtime) == before
    assert read_state(runtime.store, goal['goal_id'])['last_transition'] is None


def test_task_revision_changed_during_review_rejects_acceptance(env):
    runtime, goal, node, req, data, _ = env
    runtime.controller.messages.create_task(task_id='a', conversation_id=req.session_id, objective='调查',
        success_signal='有证据', project_id=None, binding_version=None)
    with runtime.store.connect() as conn:
        conn.execute("UPDATE companion_goal_nodes SET task_id='a' WHERE node_id=?", (node['node_id'],))
        conn.execute("UPDATE companion_tasks SET status='completed',revision=2 WHERE task_id='a'")
    node['task_id'] = 'a'
    data['runtime_state'] = {'tasks': [{'task_id': 'a', 'revision': 1, 'status': 'completed'}]}
    with pytest.raises(ValueError, match='review_snapshot_changed'):
        apply(env)
    assert runtime.store.nodes(goal['goal_id'])[0]['status'] == 'ready'


@pytest.mark.parametrize('change', ['stop', 'control', 'policy'])
def test_changed_authority_rejects_without_writing(env, change):
    from tlb_agent.core.companion_goal_policy import GoalPolicyStore
    runtime, goal, _, req, data, _ = env
    policies = GoalPolicyStore(runtime.store.db_path)
    data['action_policy'] = policies.get(goal['goal_id'])
    runtime.controller.desires.control('resume')
    req._companion_control_version = runtime.controller.desires.state()['control_version']
    if change == 'policy':
        policies.save(goal['goal_id'], data['action_policy']['version'],
                      {k: v for k, v in data['action_policy'].items() if k != 'version'})
    else:
        runtime.controller.desires.control('pause')
        if change == 'control':
            runtime.controller.desires.control('resume')
    before = counts(runtime)
    with pytest.raises(ValueError, match='goal_autonomy_stopped|goal_control_changed|goal_policy_changed'):
        apply(env)
    assert counts(runtime) == before
