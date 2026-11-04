import asyncio
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_autonomy, companion_goal_runtime, companion_routes, host_client
from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunStore, ChatRunSupervisor
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE
from tlb_agent.core.companion_review import DispatchReview, TaskReview
from tlb_agent.core.companion_task_control import control_a_task
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / 'runs.db'
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(CompanionDesireStore(path), messages)
    runtime = controller.goal_runtime
    goal = runtime.store.save_user(start_enabled=True, statement='实现并验证小功能', success_signal='文件和实际验证')
    runtime.procedures.publish(goal['goal_id'], goal['phase_id'], {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'},
                               expected_revision=0, reason='测试流程', request_key='method')
    node = runtime.store.add_plan(goal['goal_id'], goal['version'],
        [{'key': 'one', 'title': '实现功能', 'success_signal': '有真实测试结果', 'project_id': 'p1'}], [], '拆解', set())[0]
    cid = conversation_id(goal['goal_id'])
    supervisor = ChatRunSupervisor(path)
    kicks, reviews = [], []
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: supervisor)
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.get_chat_supervisor', lambda: supervisor)
    monkeypatch.setattr('tlb_agent.core.companion_a.get_companion_a_processor', lambda: SimpleNamespace(kick=kicks.append))
    monkeypatch.setattr('tlb_agent.core.companion_b.get_companion_b_processor', lambda: SimpleNamespace(kick=lambda *_: None))
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', lambda *_: {'projectId': 'p1', 'version': 1})
    async def model(_sid, _cfg, schema, _guide, payload):
        reviews.append((schema, payload))
        if schema is DispatchReview:
            return DispatchReview(action='dispatch', reason='计划仍有效', public_update='复审后交A')
        return TaskReview(action='wait', reason='等待明确变化', public_update='已核对当前任务状态')
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    return SimpleNamespace(controller=controller, runtime=runtime, messages=messages, goal=goal, node=node,
                           cid=cid, supervisor=supervisor, kicks=kicks, reviews=reviews)


def run(env, node=None):
    goal = env.runtime.store.goal(env.goal['goal_id'])
    node = node or env.runtime.store.nodes(goal['goal_id'])[0]
    req = ChatRequest(session_id=env.cid, messages=[], origin='inner_b')
    req.turn_id = req.run_id
    req._run_llm_config = {'provider': 'test', 'model': 'test'}
    payload = {'goal': goal, 'current_node': node, 'evidence': env.runtime.evidence(goal, node, [])}
    async def collect():
        return [e async for e in env.runtime.run_cycle(req, goal, node, [], payload)]
    return asyncio.run(collect())


def active(env):
    env.runtime.store.begin(env.goal['goal_id'], env.goal['version'], env.node['node_id'], 'old-b')
    env.messages.create_task(task_id='a', conversation_id=env.cid, objective='实现功能', success_signal='真实验证',
                            project_id='p1', binding_version=1, origin='desire', desire_id=env.goal['goal_id'], goal_source='user')
    env.runtime.store.link_task(env.goal, env.node['node_id'], 'a')
    msg = env.messages.append_agent(conversation_id=env.cid, task_id='a', channel='a_b', sender='agent_b',
                                    kind='task', content='执行并提交证据', idempotency_key='initial')
    env.messages.set_task_status(env.cid, 'a', 'running', allowed=('queued',))
    return msg


def scope(env):
    return GoalExecution(env.messages.db_path, env.goal['goal_id'], env.goal['phase_id'], 'b', env.node['node_id'],
                         goal_version=env.goal['version'])


def test_explicit_resume_surfaces_uncertain_receipt_to_b_without_replaying_a(env, monkeypatch):
    msg = active(env)
    ChatRunStore(env.messages.db_path).create_run(ChatRunRecord('old-a', env.cid, f"a:{msg['message_id']}:r1", 'cancelled',
        time.time(), lane_kind='companion_a', lane_id='a', task_id='a'))
    env.messages.pause_task(env.cid, 'a')
    env.messages.set_task_status(env.cid, 'a', 'paused', allowed=('pausing',))
    env.runtime.reconcile()
    monkeypatch.setattr(companion_routes, 'get_companion_message_store', lambda: env.messages)
    monkeypatch.setattr(companion_routes, 'get_chat_supervisor', lambda: env.supervisor)
    monkeypatch.setenv('TLB_HOST_TOKEN', 'test')
    result = asyncio.run(companion_routes.resume_task(companion_routes.HostTaskControl(
        conversation_id=env.cid, task_id='a', project_id=None, binding_version=None), 'test'))
    assert result['task']['status'] == 'waiting_for_b'
    assert env.runtime.store.ready_node(env.goal['goal_id'])['status'] == 'evaluating'
    assert env.messages.unconsumed(thread_id=msg['thread_id'], recipient='agent_a') == []
    assert env.kicks == []
    brief = env.runtime.reviews.brief(env.runtime.store.goal(env.goal['goal_id']), env.runtime.store.ready_node(env.goal['goal_id']))
    assert brief['current_task']['control']['operation'] == 'resume'
    assert brief['current_task']['latest_run']['status'] == 'cancelled'


def test_b_control_round_trip_and_later_user_pause_wins(env):
    active(env)
    async def exercise():
        with bind_execution(scope(env)):
            result = await control_a_task(env.messages, scope(env), 'a', 1, 'pause', '检查结果异常', '核对完成后')
            assert result['status'] == 'pausing' and result['control']['actor'] == 'b'
            env.messages.set_task_status(env.cid, 'a', 'paused', allowed=('pausing',))
            result = await control_a_task(env.messages, scope(env), 'a', 2, 'resume', '已核对')
            assert result['status'] == 'queued' and env.kicks == ['a']
            env.messages.pause_task(env.cid, 'a')
            revision = env.runtime.task('a')['revision']
            with pytest.raises(ValueError, match='user_paused'):
                await control_a_task(env.messages, scope(env), 'a', revision, 'resume', '不能覆盖用户停止')
    asyncio.run(exercise())
    assert env.messages.task_control('a')['actor'] == 'user'
    with pytest.raises(ValueError, match='user_paused'):
        env.messages.revise_task(env.cid, 'a', env.runtime.task('a')['revision'], '绕过暂停', 'replacement',
                                 (env.goal['goal_id'], env.goal['phase_id']))


def test_b_cannot_control_another_goal_or_stale_task_revision(env):
    active(env)
    async def exercise():
        for s, revision, match in [(replace(scope(env), goal_id='other'), 1, 'scope'),
                                   (scope(env), 99, 'revision')]:
            with bind_execution(scope(env)), pytest.raises(ValueError, match=match):
                await control_a_task(env.messages, s, 'a', revision, 'pause', '检查', '核对后')
    asyncio.run(exercise())
    assert env.runtime.task('a')['revision'] == 1


def test_user_pause_survives_restart_during_drain_and_legacy_pause_is_user_owned(env):
    active(env)
    env.messages.pause_task(env.cid, 'a')
    restored = CompanionMessageStore(env.messages.db_path)
    restored.mark_interrupted_tasks()
    assert restored.task_for_conversation(env.cid, 'a')['status'] == 'paused'
    assert restored.task_control('a')['actor'] == 'user'
    with restored._connect() as conn:
        conn.execute('DELETE FROM companion_task_controls')
    assert restored.task_control('a')['actor'] == 'user'


def test_wait_does_not_hide_a_replacement_run_or_a_backwards_state_change(env):
    active(env)
    env.supervisor._store.create_run(ChatRunRecord('first-run',env.cid,'a:initial:r1','running',time.time(),
        lane_kind='companion_a',lane_id='a',task_id='a'))
    task=env.runtime.reviews.task_state('a')
    env.runtime.reviews.record(env.goal,task,'等待A真实结果',300)
    assert env.runtime.reviews.due(env.goal,{**task,'status':'queued'})
    assert env.runtime.reviews.due(env.goal,{**task,'latest_run':{**task['latest_run'],'run_id':'replacement'}})


@pytest.mark.parametrize('kind, status, obsolete', [
    ('result', 'completed', None), ('question', 'waiting_for_user', None), ('blocked', 'blocked', None),
    ('result', 'waiting_for_b', 'revision'), ('result', 'blocked', 'phase'),
])
def test_project_a_report_reaches_goal_evaluation_through_real_b_admission(env, monkeypatch, kind, status, obsolete):
    from tlb_agent.core import companion_b
    from tlb_agent.core.chat_admission import chat_admission
    active(env)
    env.messages.set_task_status(env.cid, 'a', 'waiting_for_b', allowed=('running',))
    report = env.messages.append_agent(conversation_id=env.cid, task_id='a', channel='a_b', sender='agent_a',
        kind=kind, content='实际产物与验证记录', idempotency_key='a-report')
    if obsolete == 'revision':
        with env.messages._connect() as conn:
            conn.execute('UPDATE companion_tasks SET revision=2 WHERE task_id=?', ('a',))
        env.messages.append_agent(conversation_id=env.cid, task_id='a', channel='a_b', sender='agent_b',
            kind='task', content='新版本指令', idempotency_key='new-instruction')
    elif obsolete == 'phase':
        env.runtime.store.save_user(goal_id=env.goal['goal_id'], version=env.goal['version'],
            statement='新的目标方向', success_signal='新的验收标准')
    monkeypatch.setattr(companion_b, 'get_chat_supervisor', lambda: env.supervisor)
    monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
    async def prepare(req):
        assert req.project_id is None
        req._run_llm_config = {'provider': 'openai', 'model': 'test', 'baseUrl': ''}
        return req._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm', prepare)
    monkeypatch.setattr(companion_b, 'observe_chat', lambda _: pytest.fail('goal reports go to evaluation, not chat ReAct'))
    processor = companion_b.CompanionBProcessor(env.messages)
    async def exercise():
        chat_admission.reset()
        await processor._drain(env.cid)
        assert env.runtime.task('a')['status'] == status
        assert env.messages.unconsumed(thread_id=report['thread_id'], recipient='agent_b') == []
        assert env.messages.messages_after(env.cid, thread_id=f'{env.cid}:user-b') == []
        if obsolete is None:
            env.runtime.reconcile()
            node = env.runtime.store.nodes(env.goal['goal_id'])[0]
            assert node['status'] == 'evaluating'  # A delivery does not itself pass acceptance.
            assert node['attempts'] == (1 if kind == 'blocked' else 0)
        elif obsolete == 'phase':
            assert env.runtime.store.nodes(env.goal['goal_id']) == []
        await processor._drain(env.cid)
        assert len(env.supervisor.companion_runs(env.cid, 'b')) == 1
        assert len(env.messages.recent_tasks(env.cid)) == 1 and env.kicks == []
    asyncio.run(exercise())


def test_user_pause_cannot_be_bypassed_by_replan_or_new_delegate(env):
    active(env)
    env.messages.pause_task(env.cid, 'a')
    async def exercise():
        for action in ['delegate_a', 'continue']:
            decision = GoalCycleDecision(action=action, reason='想继续', public_update='不能绕过暂停', message_a='重新实现')
            with pytest.raises(ValueError, match='user_paused'):
                await env.runtime.apply(SimpleNamespace(), env.goal, env.node, [], {}, decision)
    asyncio.run(exercise())


def test_late_wait_write_cannot_overwrite_an_explicit_user_resume(env):
    active(env)
    env.messages.pause_task(env.cid, 'a')
    env.messages.set_task_status(env.cid, 'a', 'paused', allowed=('pausing',))
    env.runtime.reconcile()
    stale = env.runtime.reviews.task_state('a')
    env.messages.resume_task(env.cid, 'a')
    assert not env.runtime.reviews.settle(env.goal, env.node, stale, '过期的等待结论', 300, True, 'old-review')
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'running'
    assert env.runtime.store.goal(env.goal['goal_id'])['stage'] == 'reconcile'


def manager_choice(**changes):
    from tlb_agent.core.companion_management import ManagerDecision
    return ManagerDecision(**{'category': 'self_decided', 'topic': '实现与验证顺序',
        'decision': '复用现有接口并补充边界测试', 'basis': '当前接口可支持要求',
        'next_step': '交A实现并回传证据', **changes})


def test_verified_node_completion_schedules_next_dependency_without_user_continue(env):
    second = env.runtime.store.add_plan(env.goal['goal_id'], env.goal['version'],
        [{'key': 'two', 'title': '下一步验证', 'success_signal': '验证结果',
          'depends_on': [env.node['node_id']]}], [], '后续依赖', set())[-1]
    evidence = {'evidence_id': 'tool:proof', 'ok': True, 'name': 'shell_exec', 'output': '测试通过'}
    payload = {'evidence': [evidence], 'current_tools': []}
    selected = GoalCycleDecision(action='complete', reason='已核验第一步', public_update='开始下一步',
                                 evidence_refs=['tool:proof'], management=manager_choice())
    req = SimpleNamespace(run_id='node-complete', session_id=env.cid)
    asyncio.run(env.runtime.apply(req, env.goal, env.node, [], payload, selected))
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at'] <= time.time()
    assert env.runtime.store.ready_node(env.goal['goal_id'])['node_id'] == second['node_id']
    assert env.runtime.store.goal(env.goal['goal_id'])['status'] == 'active'


def test_waiting_branch_does_not_delay_an_independent_ready_node(env):
    second = env.runtime.store.add_plan(env.goal['goal_id'], env.goal['version'],
        [{'key': 'other', 'title': '独立验证', 'success_signal': '测试结果'}], [], '独立分支', set())[-1]
    selected = GoalCycleDecision(action='wait', reason='等待外部资料', public_update='先推进独立分支',
        next_check_seconds=600, management=manager_choice(waiting_for='evidence'))
    req = SimpleNamespace(run_id='branch-wait', session_id=env.cid)
    asyncio.run(env.runtime.apply(req, env.goal, env.node, [], {'evidence': [], 'current_tools': []}, selected))
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'waiting'
    assert env.runtime.store.goal(env.goal['goal_id'])['next_wake_at'] <= time.time()
    assert env.runtime.store.ready_node(env.goal['goal_id'])['node_id'] == second['node_id']
