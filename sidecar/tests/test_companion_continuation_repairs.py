import asyncio
import time
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_goal_runtime, companion_autonomy
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision, ProcedurePlanReview, GoalStep
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def env(tmp_path):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    ctrl = CompanionAutonomyController(CompanionDesireStore(messages.db_path), messages)
    runtime = ctrl.goal_runtime
    goal = runtime.store.save_user(start_enabled=True, statement='完成终端客户端', success_signal='独立启动可用')
    method = runtime.procedures.publish(goal['goal_id'], goal['phase_id'],
        {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'}, expected_revision=0, reason='初版方法', request_key='v1')
    nodes = runtime.store.add_plan(goal['goal_id'], goal['version'], [
        {'key': 'base', 'title': '已有客户端', 'success_signal': '客户端验证通过'},
        {'key': 'host', 'title': '旧Host前置', 'success_signal': 'Host补丁完成', 'depends_on': ['base']}], [], '初版路线', set())
    runtime.store.finish_node(nodes[0]['node_id'], 'completed', '已验收', ['goal-run:verified:tool:1'], procedure_id=method['procedure_id'])
    return SimpleNamespace(ctrl=ctrl, runtime=runtime, goal=goal, method=method, nodes=nodes, messages=messages)


def revise(env, key='v2'):
    return env.runtime.procedures.publish(env.goal['goal_id'], env.goal['phase_id'],
        {**env.method['procedure'], 'approach': '独立启动器优先，Host改可选'},
        expected_revision=1, reason='新路线', request_key=key)


def test_identical_save_preserves_completed_task_and_replays_noop_after_later_change(env):
    saved = env.runtime.procedures.publish(env.goal['goal_id'], env.goal['phase_id'], env.method['procedure'],
        expected_revision=1, reason='再次保存相同方法', request_key='same')
    assert saved['procedure_id'] == env.method['procedure_id'] and saved['revision'] == 1
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'completed'
    assert not env.runtime.procedures.needs_plan_review(env.goal)
    revise(env)
    retry = env.runtime.procedures.publish(env.goal['goal_id'], env.goal['phase_id'], env.method['procedure'],
        expected_revision=1, reason='再次保存相同方法', request_key='same')
    assert retry['procedure_id'] == saved['procedure_id']
    with pytest.raises(ValueError, match='idempotency_conflict'):
        env.runtime.procedures.publish(env.goal['goal_id'], env.goal['phase_id'], env.method['procedure'],
            expected_revision=1, reason='改变已完成请求', request_key='same')


def test_changed_method_reviews_and_replaces_obsolete_route_without_retesting_completed_node(env, monkeypatch):
    revise(env)
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'completed'
    old = env.nodes[1]
    calls = []
    async def model(_sid, _cfg, schema, guide, payload):
        calls.append(schema)
        assert payload['plan'][0]['status'] == 'completed'
        return ProcedurePlanReview(reason='保留客户端成果，取消过时Host必经步骤', public_update='已同步独立启动器路线',
            retire_node_ids=[old['node_id']], steps=[GoalStep(key='launcher', title='独立启动器',
                success_signal='一条命令启动并退出清理', depends_on=[env.nodes[0]['node_id']])])
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', lambda _: pytest.fail('plan review must not rerun verification'))
    req = ChatRequest(messages=[], session_id=conversation_id(env.goal['goal_id']), run_id='review', turn_id='review')
    req._run_llm_config = {}
    async def run():
        return [e async for e in env.runtime.run_cycle(req, env.goal, old, [],
            {'goal': env.goal, 'current_node': old, 'evidence': env.runtime.evidence(env.goal, old, [])})]
    events = asyncio.run(run())
    assert calls == [ProcedurePlanReview] and events[-1]['type'] == 'done'
    nodes = env.runtime.store.nodes(env.goal['goal_id'])
    assert nodes[0]['status'] == 'completed' and nodes[1]['status'] == 'cancelled'
    assert nodes[2]['title'] == '独立启动器' and nodes[2]['dependencies'] == [nodes[0]['node_id']]
    assert env.runtime.store.ready_node(env.goal['goal_id'])['node_id'] == nodes[2]['node_id']
    assert not env.runtime.procedures.needs_plan_review(env.goal)
    assert env.messages.recent_tasks(conversation_id(env.goal['goal_id'])) == []


@pytest.mark.parametrize('state', ['paused', 'interrupted'])
def test_plan_review_invalid_nodes_roll_back_and_cannot_retire_a_user_paused_task(env, state):
    method = revise(env)
    old = env.nodes[1]
    for invalid in ['other-goal-node', env.nodes[0]['node_id']]:
        with pytest.raises(ValueError, match='plan_review_node'):
            env.runtime.store.add_plan(env.goal['goal_id'], 1, [], [], '错误重排', set(),
                procedure_id=method['procedure_id'], retire_node_ids=(invalid,))
    env.messages.create_task(task_id='paused', conversation_id=conversation_id(env.goal['goal_id']),
        objective='旧Host步骤', success_signal='实际验证', project_id=None, binding_version=None)
    env.runtime.store.begin(env.goal['goal_id'], 1, old['node_id'])
    env.runtime.store.link_task(env.goal, old['node_id'], 'paused')
    env.messages.pause_task(conversation_id(env.goal['goal_id']), 'paused')
    if state == 'interrupted':
        env.messages.set_task_status(conversation_id(env.goal['goal_id']), 'paused', 'interrupted', allowed=('paused',))
    with pytest.raises(ValueError, match='task_not_settled'):
        env.runtime.store.add_plan(env.goal['goal_id'], 1, [], [], '不能绕过暂停', set(),
            procedure_id=method['procedure_id'], retire_node_ids=(old['node_id'],))
    assert env.runtime.procedures.needs_plan_review(env.goal)
    assert env.runtime.store.nodes(env.goal['goal_id'])[1]['status'] != 'cancelled'


def test_invalid_replacement_dependency_is_atomic_and_only_named_criteria_reopen(env):
    method = revise(env)
    old = env.nodes[1]
    with pytest.raises(ValueError, match='dependency_retired'):
        env.runtime.store.add_plan(env.goal['goal_id'], 1,
            [{'key': 'new', 'title': '新步骤', 'success_signal': '新标准', 'depends_on': [old['node_id']]}], [], '错误依赖', set(),
            procedure_id=method['procedure_id'], retire_node_ids=(old['node_id'],))
    assert env.runtime.store.nodes(env.goal['goal_id'])[1]['status'] == 'ready'
    env.runtime.store.add_plan(env.goal['goal_id'], 1, [], [], '只复审变更标准', set(),
        procedure_id=method['procedure_id'], revalidate_node_ids=(env.nodes[0]['node_id'],))
    nodes = env.runtime.store.nodes(env.goal['goal_id'])
    assert nodes[0]['status'] == 'evaluating' and nodes[1]['status'] == 'ready'
    assert nodes[0]['evidence'] == ['goal-run:verified:tool:1']


def test_monitoring_turn_does_not_evict_previous_b_validation_but_history_alone_cannot_complete(env, monkeypatch):
    from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunStore, ChatRunSupervisor
    store = ChatRunStore(env.runtime.store.db_path)
    cid = conversation_id(env.goal['goal_id'])
    for rid in ['validation', 'monitor']:
        store.create_run(ChatRunRecord(rid, cid, rid, 'completed', time.time(), lane_kind='companion_b', lane_id=cid))
        env.runtime.store.begin(env.goal['goal_id'], 1, None, rid)
    store.append_event('validation', {'type': 'tool_start', 'name': 'shell_exec', 'input': {'command': 'pytest relevant-tests'}})
    store.append_event('validation', {'type': 'tool_end', 'name': 'shell_exec', 'ok': True, 'output': '48 passed'})
    store.append_event('monitor', {'type': 'token', 'content': 'A运行中'})
    sup = ChatRunSupervisor(env.runtime.store.db_path)
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: sup)
    goal = env.runtime.store.goal(env.goal['goal_id'])
    evidence = env.runtime.evidence(goal, env.nodes[1], [])
    prior = next(e for e in evidence if e['evidence_id'] == 'goal-run:validation:tool:1')
    assert prior['historical'] and prior['input']['command'] == 'pytest relevant-tests'
    req = ChatRequest(messages=[], session_id=cid, run_id='accept')
    asyncio.run(env.runtime.apply(req, goal, env.nodes[1], [], {'evidence': evidence, 'current_tools': []},
        GoalCycleDecision(action='complete', reason='旧结果不代表新标准已验证', public_update='核验', evidence_refs=[prior['evidence_id']])))
    # 完成证据线不再终止整轮：节点不会被标完成。
    assert env.runtime.store.nodes(env.goal['goal_id'])[1]['status'] != 'completed'


def test_parallel_same_name_tools_do_not_misattribute_validation_commands():
    receipts = companion_goal_runtime._tool_receipts([
        {'type': 'tool_start', 'name': 'shell_exec', 'input': {'command': 'test-a'}},
        {'type': 'tool_start', 'name': 'shell_exec', 'input': {'command': 'test-b'}},
        {'type': 'tool_end', 'name': 'shell_exec', 'output': 'test-b finished first'},
        {'type': 'tool_end', 'name': 'shell_exec', 'output': 'test-a finished last'},
    ])
    assert all(r['input'] == {} for r in receipts)


@pytest.mark.parametrize('revision', [1, 2])
def test_long_a_response_keeps_bounded_tool_receipts_and_rejects_old_revision_acceptance(env, monkeypatch, revision):
    node = env.nodes[1]
    cid = conversation_id(env.goal['goal_id'])
    env.messages.create_task(task_id='a', conversation_id=cid, objective=node['title'], success_signal=node['success_signal'],
        project_id=None, binding_version=None)
    env.runtime.store.begin(env.goal['goal_id'], 1, node['node_id'])
    env.runtime.store.link_task(env.goal, node['node_id'], 'a')
    node = env.runtime.store.nodes(env.goal['goal_id'])[1]
    with env.messages._connect() as conn:
        conn.execute('UPDATE companion_tasks SET revision=? WHERE task_id=?', (revision, 'a'))
    events = []
    for i in range(40):
        events += [{'seq': i*2+1, 'type': 'tool_start', 'name': 'shell_exec', 'input': {'command': f'pytest suite-{i}'}},
                   {'seq': i*2+2, 'type': 'tool_end', 'name': 'shell_exec', 'ok': True,
                    'output': 'header\n' + 'x' * 2000 + '\n48 passed'}]
    events += [{'seq': 81+i, 'type': 'token', 'content': '长篇报告'} for i in range(500)]
    sup = SimpleNamespace(companion_runs=lambda *_: [SimpleNamespace(run_id='actual-a', turn_id='a:message:r1')],
                          events_after=lambda _: events)
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: sup)
    evidence = env.runtime.evidence(env.goal, node, [])
    tools = [e for e in evidence if e['evidence_id'].startswith('a-run:')]
    assert len(tools) == 32 and tools[-1]['evidence_id'] == 'a-run:actual-a:tool:80'
    assert tools[-1]['input']['command'] == 'pytest suite-39'
    assert tools[-1]['output'].endswith('48 passed')
    req = ChatRequest(messages=[], session_id=cid, run_id='accept')
    decision = GoalCycleDecision(action='complete', reason='核验已通过', public_update='完成', evidence_refs=[tools[-1]['evidence_id']])
    if revision == 2:
        asyncio.run(env.runtime.apply(req, env.goal, node, [], {'evidence': evidence, 'current_tools': []}, decision))
        assert env.runtime.store.nodes(env.goal['goal_id'])[1]['status'] != 'completed'
    else:
        asyncio.run(env.runtime.apply(req, env.goal, node, [], {'evidence': evidence, 'current_tools': []}, decision))
        assert env.runtime.store.nodes(env.goal['goal_id'])[1]['status'] == 'completed'
