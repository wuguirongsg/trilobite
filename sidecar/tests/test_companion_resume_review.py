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
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision, GoalStep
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


def test_user_pause_wakes_b_once_without_restarting_or_replacing_a(env, monkeypatch):
    active(env)
    env.messages.pause_task(env.cid, 'a')
    env.messages.set_task_status(env.cid, 'a', 'paused', allowed=('pausing',))
    env.runtime.reconcile()
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'evaluating'
    async def malicious(*_):
        return TaskReview(action='resume', reason='模型想恢复', public_update='建议下一步核对产物')
    monkeypatch.setattr(companion_autonomy, '_structured', malicious)
    events = run(env)
    assert events[-1]['type'] == 'done'
    assert env.runtime.task('a')['status'] == 'paused' and env.kicks == []
    assert len(env.messages.recent_tasks(env.cid)) == 1
    assert env.runtime.store.goal(env.goal['goal_id'])['stage'] == 'user_paused'
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'waiting'
    monkeypatch.setattr(companion_routes, 'get_companion_desire_store', lambda: env.controller.desires)
    assert companion_routes.goal_state(env.cid)['execution_state'] == 'paused_a'
    async def forbidden(*_):
        raise AssertionError('user pause must not poll the model every tick')
    monkeypatch.setattr(companion_autonomy, '_structured', forbidden)
    asyncio.run(env.runtime.tick())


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


def test_dispatch_review_can_reject_old_plan_before_any_a_work(env, monkeypatch):
    async def changed(_sid, _cfg, schema, _guide, payload):
        assert schema is DispatchReview and payload['resume_brief']['wake_reason']
        return DispatchReview(action='wait', reason='用户信息待核实', public_update='旧计划先不执行', next_check_seconds=120)
    monkeypatch.setattr(companion_autonomy, '_structured', changed)
    run(env)
    assert env.kicks == [] and env.messages.recent_tasks(env.cid) == []
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'waiting'


def test_changed_conditions_trigger_react_and_replan_instead_of_blind_dispatch(env, monkeypatch):
    calls = []
    async def model(_sid, _cfg, schema, _guide, payload):
        calls.append(schema)
        if schema is DispatchReview:
            return DispatchReview(action='investigate', reason='新约束需先核对', public_update='先核对新增条件，再调整子计划')
        return GoalCycleDecision(action='replan', reason='事实表明需增加验证步骤', public_update='已调整子计划',
            evidence_refs=[payload['current_tools'][0]['evidence_id']],
            steps=[GoalStep(key='check', title='先验证新增约束', success_signal='真实验证结果', project_id='p1')])
    async def observe(req):
        assert any('新约束需先核对' in p for p in req.plugin_prompts)
        yield {'type': 'tool_end', 'name': 'read_file', 'ok': True, 'output': '发现新增约束'}
        yield {'type': 'done'}
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    run(env)
    nodes = env.runtime.store.nodes(env.goal['goal_id'])
    assert nodes[0]['status'] == 'cancelled' and nodes[1]['title'] == '先验证新增约束'
    assert calls == [DispatchReview, GoalCycleDecision] and env.kicks == []


def test_b_monitor_can_pause_then_resume_its_own_task(env, monkeypatch):
    active(env)
    async def pause(*_):
        return TaskReview(action='pause', reason='需要核对状态', public_update='先暂停核对', wake_condition='当前检查结束')
    monkeypatch.setattr(companion_autonomy, '_structured', pause)
    run(env)
    assert env.runtime.task('a')['status'] == 'pausing'
    assert env.messages.task_control('a')['actor'] == 'b'
    env.messages.set_task_status(env.cid, 'a', 'paused', allowed=('pausing',))
    env.runtime.reconcile()
    async def resume(*_):
        return TaskReview(action='resume', reason='当前检查结束', public_update='按既有任务继续')
    monkeypatch.setattr(companion_autonomy, '_structured', resume)
    run(env)
    assert env.runtime.task('a')['status'] == 'queued' and env.kicks == ['a']


def test_running_a_is_reviewed_without_taking_over_and_progress_checks_are_paced(env):
    active(env)
    run(env)
    assert env.reviews[0][0] is TaskReview
    assert env.runtime.store.nodes(env.goal['goal_id'])[0]['status'] == 'running'
    assert env.runtime.task('a')['status'] == 'running' and env.kicks == []
    task = env.runtime.reviews.task_state('a')
    assert not env.runtime.reviews.due(env.goal, task)
    assert env.runtime.reviews.due(env.goal, {**task, 'revision': 2, 'status': 'paused'})
    snapshot = env.runtime.reviews.brief(env.goal, env.runtime.store.nodes(env.goal['goal_id'])[0])
    assert snapshot['previous_reviews'][0]['summary']
    assert all('content' not in g for g in snapshot['other_goals'])


def test_new_dispatch_waits_through_healthy_start_without_another_model_review(env, monkeypatch):
    run(env)
    assert len(env.reviews) == 1 and env.reviews[0][0] is DispatchReview
    task_id = env.kicks[0]
    task = env.runtime.reviews.task_state(task_id)
    assert not env.runtime.reviews.due(env.goal, task)
    env.messages.set_task_status(env.cid, task_id, 'running', allowed=('queued',))
    env.supervisor._store.create_run(ChatRunRecord('healthy-a', env.cid, 'a:initial:r1', 'running', time.time(),
        lane_kind='companion_a', lane_id=task_id, task_id=task_id))
    env.supervisor._store.append_event('healthy-a', {'type':'tool_end','name':'read_file','ok':True})
    from tlb_agent.core.companion_review import ReviewStore
    reviews = ReviewStore(env.runtime.store, env.messages)
    assert not reviews.due(env.goal, reviews.task_state(task_id))
    assert not reviews.notify_wait(env.goal, reviews.task_state(task_id))
    async def forbidden(*_):
        raise AssertionError('healthy A start must not spend another model call')
    monkeypatch.setattr(companion_autonomy, '_structured', forbidden)
    asyncio.run(env.runtime.tick())
    assert len(env.reviews) == 1
    with env.runtime.store.connect() as conn:
        deadline = conn.execute('SELECT next_at FROM companion_goal_review_state WHERE task_id=?', (task_id,)).fetchone()[0]
    monkeypatch.setattr('tlb_agent.core.companion_review.time.time', lambda: deadline + 1)
    assert reviews.due(env.goal, reviews.task_state(task_id))


@pytest.mark.parametrize('change', ['user', 'policy', 'procedure', 'revision', 'error', 'completed', 'auth'])
def test_dispatch_wait_does_not_hide_relevant_changes(env, change):
    run(env)
    tid = env.kicks[0]
    assert not env.runtime.reviews.due(env.goal, env.runtime.reviews.task_state(tid))
    if change == 'user':
        env.messages.append_user(conversation_id=env.cid, content='新增要求', idempotency_key='new',
            project_id=None,binding_version=None)
    elif change == 'policy':
        from tlb_agent.core.companion_goal_policy import GoalPolicyStore
        policies=GoalPolicyStore(env.messages.db_path); policy=policies.get(env.goal['goal_id']); version=policy.pop('version')
        policies.save(env.goal['goal_id'],version,{**policy,'file_write':'deny'})
    elif change == 'procedure':
        env.runtime.procedures.publish(env.goal['goal_id'],env.goal['phase_id'],
            {**DEFAULT_PROCEDURE.model_dump(),'approach':'改变工作方法'},expected_revision=1,
            reason='新方法',request_key='changed-method')
    elif change == 'revision':
        with env.messages._connect() as conn:
            conn.execute('UPDATE companion_tasks SET revision=revision+1 WHERE task_id=?',(tid,))
    else:
        env.messages.set_task_status(env.cid,tid,'running',allowed=('queued',))
        env.supervisor._store.create_run(ChatRunRecord('a-change',env.cid,'a:initial:r1','running',time.time(),
            lane_kind='companion_a',lane_id=tid,task_id=tid))
        if change == 'error':
            env.supervisor._store.append_event('a-change',{'type':'tool_end','name':'shell_exec','ok':False})
        else:
            with env.messages._connect() as conn:
                conn.execute('UPDATE companion_tasks SET status=? WHERE task_id=?',
                    ('completed' if change=='completed' else 'awaiting_auth',tid))
    assert env.runtime.reviews.due(env.goal, env.runtime.reviews.task_state(tid))


def test_user_message_during_host_grant_is_not_absorbed_by_dispatch_wait(env, monkeypatch):
    def grant(*_):
        env.messages.append_user(conversation_id=env.cid,content='签发期间的新要求',idempotency_key='during-grant',
            project_id=None,binding_version=None)
        return {'projectId':'p1','version':1}
    monkeypatch.setattr(host_client,'issue_companion_task_scope',grant)
    run(env)
    task=env.runtime.reviews.task_state(env.kicks[0])
    assert env.runtime.reviews.due(env.goal, task)


def test_wait_does_not_hide_a_replacement_run_or_a_backwards_state_change(env):
    active(env)
    env.supervisor._store.create_run(ChatRunRecord('first-run',env.cid,'a:initial:r1','running',time.time(),
        lane_kind='companion_a',lane_id='a',task_id='a'))
    task=env.runtime.reviews.task_state('a')
    env.runtime.reviews.record(env.goal,task,'等待A真实结果',300)
    assert env.runtime.reviews.due(env.goal,{**task,'status':'queued'})
    assert env.runtime.reviews.due(env.goal,{**task,'latest_run':{**task['latest_run'],'run_id':'replacement'}})


def test_tool_progress_does_not_override_review_interval_or_emit_waiting_messages(env, monkeypatch):
    active(env)
    events = run(env)
    assert not any(e['type'] == 'token' for e in events)
    thread = f'{env.cid}:user-b'
    assert env.messages.messages_after(env.cid, thread_id=thread) == []
    task = env.runtime.reviews.task_state('a')
    with env.runtime.store.connect() as conn:
        recorded = dict(conn.execute('SELECT * FROM companion_goal_review_state WHERE task_id=?', ('a',)).fetchone())
    monkeypatch.setattr('tlb_agent.core.companion_review.time.time', lambda: recorded['reviewed_at'] + 75)
    progress = {**task, 'last_tool_seq': task['last_tool_seq'] + 100}
    assert not env.runtime.reviews.due(env.goal, progress)
    assert not env.runtime.reviews.notify_wait(env.goal, progress)
    # Restart reuses the persisted deadline instead of treating tool activity as a new trigger.
    from tlb_agent.core.companion_review import ReviewStore
    restored = ReviewStore(env.runtime.store, env.messages)
    assert not restored.due(env.goal, progress)
    monkeypatch.setattr('tlb_agent.core.companion_review.time.time', lambda: recorded['next_at'] + 1)
    assert restored.due(env.goal, progress)
    events = run(env)
    assert len(env.reviews) == 2
    assert not any(e['type'] == 'token' for e in events)
    assert env.messages.messages_after(env.cid, thread_id=thread) == []
    with env.runtime.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM companion_work_entries WHERE request_key LIKE 'review:%'").fetchone()[0] == 2


def test_control_and_user_changes_wake_review_and_notify_once(env):
    active(env)
    run(env)
    task = env.runtime.reviews.task_state('a')
    changed = {**task, 'status': 'awaiting_auth'}
    assert env.runtime.reviews.due(env.goal, changed)
    assert env.runtime.reviews.notify_wait(env.goal, changed)
    env.messages.set_task_status(env.cid, 'a', 'awaiting_auth', allowed=('running',))
    events = run(env)
    assert any(e['type'] == 'token' for e in events)
    assert not env.runtime.reviews.notify_wait(env.goal, env.runtime.reviews.task_state('a'))
    env.messages.append_user(conversation_id=env.cid, content='补充：保留现有接口',
        idempotency_key='new-user-requirement', project_id=None, binding_version=None)
    task = env.runtime.reviews.task_state('a')
    assert env.runtime.reviews.due(env.goal, task)
    assert env.runtime.reviews.notify_wait(env.goal, task)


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


def test_user_stop_during_b_monitor_inference_cannot_be_overridden(env, monkeypatch):
    active(env)
    async def race(*_):
        env.messages.pause_task(env.cid, 'a')
        return TaskReview(action='revise', reason='旧决定', public_update='不能采用旧决定', message='继续执行')
    monkeypatch.setattr(companion_autonomy, '_structured', race)
    run(env)
    assert env.runtime.task('a')['status'] == 'pausing'
    assert env.runtime.task('a')['revision'] == 2
    assert env.kicks == [] and len(env.messages.recent_tasks(env.cid)) == 1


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


def test_selected_routine_option_enters_react_and_delegates_instead_of_asking_user(env, monkeypatch):
    from tlb_agent.core.companion_management import management_context
    calls = []
    async def model(_sid, _cfg, schema, _guide, payload):
        calls.append(schema)
        if schema is DispatchReview:
            return DispatchReview(action='wait', reason='已选实现方式', public_update='采用现有接口',
                                  management=manager_choice())
        assert payload['current_tools'][0]['ok']
        return GoalCycleDecision(action='delegate_a', reason='接口可用，已决定执行', public_update='交A实现',
                                 message_a='复用接口实现并补边界测试', management=manager_choice())
    async def observe(req):
        assert any('不再等待用户批准普通细节' in p for p in req.plugin_prompts)
        yield {'type': 'tool_end', 'name': 'read_file', 'ok': True, 'output': '接口核对通过'}
        yield {'type': 'done'}
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    events = run(env)
    assert calls == [DispatchReview, GoalCycleDecision]
    assert events[-1]['type'] == 'done'
    assert len(env.kicks) == 1 and len(env.messages.recent_tasks(env.cid)) == 1
    choices = management_context(env.runtime.store, env.goal)['recent_b_decisions']
    assert choices[0]['management']['category'] == 'self_decided'


@pytest.mark.parametrize('corrected', [True, False])
def test_ordinary_wait_gets_one_bounded_correction_not_repeated_questions(env, monkeypatch, corrected):
    calls = []
    async def model(_sid, _cfg, schema, _guide, payload):
        calls.append(schema)
        if schema is DispatchReview:
            return DispatchReview(action='investigate', reason='核对后选择', public_update='先核对接口')
        if len(calls) == 3:
            assert 'management_correction' in payload and payload['current_tools'][0]['ok']
            if corrected:
                return GoalCycleDecision(action='delegate_a', reason='已选择并落实', public_update='交A执行',
                                         message_a='复用接口并测试', management=manager_choice())
        return GoalCycleDecision(action='wait', reason='等用户确认普通选择', public_update='等确认',
                                 management=manager_choice(waiting_for='user'))
    async def observe(_req):
        yield {'type': 'tool_end', 'name': 'read_file', 'ok': True, 'output': '真实接口'}
        yield {'type': 'done'}
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    if corrected:
        run(env)
    else:
        with pytest.raises(ValueError, match='manager_decision_requires_execution'):
            run(env)
    assert calls == [DispatchReview, GoalCycleDecision, GoalCycleDecision]
    assert len(env.kicks) == int(corrected)
    if not corrected:
        assert env.messages.recent_tasks(env.cid) == []


def test_signal_wait_remains_scheduled_without_fabricating_a_work(env, monkeypatch):
    from tlb_agent.core.companion_management import management_context
    async def model(_sid, _cfg, schema, _guide, _payload):
        assert schema is DispatchReview
        return DispatchReview(action='wait', reason='等待下一个市场时段', public_update='下个时段复核',
            next_check_seconds=600, management=manager_choice(waiting_for='schedule', next_step='下一时段检查信号'))
    monkeypatch.setattr(companion_autonomy, '_structured', model)
    before = time.time()
    run(env)
    goal = env.runtime.store.goal(env.goal['goal_id'])
    assert 590 <= goal['next_wake_at'] - before <= 610
    assert env.runtime.store.nodes(goal['goal_id'])[0]['status'] == 'waiting'
    assert env.messages.recent_tasks(env.cid) == [] and env.kicks == []
    recorded = management_context(env.runtime.store, env.goal)['recent_b_decisions']
    assert recorded[0]['management']['waiting_for'] == 'schedule'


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


def test_pause_of_a_waiting_node_is_reviewed_once_even_after_timer_passes(env):
    active(env)
    env.runtime.store.finish_node(env.node['node_id'], 'waiting', '原先等待新资料', [])
    env.messages.pause_task(env.cid, 'a')
    env.messages.set_task_status(env.cid, 'a', 'paused', allowed=('pausing',))
    env.runtime.reconcile()
    assert env.runtime.store.ready_node(env.goal['goal_id'])['status'] == 'evaluating'
    run(env)
    with env.runtime.store.connect() as conn:
        conn.execute('UPDATE companion_goal_review_state SET next_at=0')
    env.runtime.reconcile()
    assert env.runtime.store.ready_node(env.goal['goal_id']) is None


def test_scheduler_monitors_own_busy_project_once_and_then_waits(env, monkeypatch):
    active(env)
    async def cycle(goal, node, observations):
        req = ChatRequest(session_id=env.cid, messages=[], origin='inner_b')
        req.turn_id = req.run_id
        req._run_llm_config = {'provider': 'test', 'model': 'test'}
        payload = {'goal': goal, 'current_node': node, 'evidence': env.runtime.evidence(goal, node, [])}
        return [e async for e in env.runtime.run_cycle(req, goal, node, [], payload)]
    monkeypatch.setattr(env.runtime, 'submit_cycle', cycle)
    async def ticks():
        await env.runtime.tick()
        assert len(env.reviews) == 1
        await env.runtime.tick()
        assert len(env.reviews) == 1
    asyncio.run(ticks())
    assert env.runtime.task('a')['status'] == 'running'
