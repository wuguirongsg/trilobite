import asyncio
import json

import pytest
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core import companion_routes as routes, companion_b, host_client
from tlb_agent.core.companion_goal_conversations import conversation_id, goal_for_conversation, bind_speech_phase
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_b import CompanionBProcessor, BDecision
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor, ChatRunRecord
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def env(tmp_path, monkeypatch):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    goals = CompanionGoalStore(messages.db_path)
    desires = CompanionDesireStore(messages.db_path)
    supervisor = ChatRunSupervisor(messages.db_path)
    monkeypatch.setenv('TLB_HOST_TOKEN', 'test-host')
    monkeypatch.setattr(routes, 'get_companion_message_store', lambda: messages)
    monkeypatch.setattr(routes, 'get_companion_desire_store', lambda: desires)
    monkeypatch.setattr(routes, 'get_chat_supervisor', lambda: supervisor)
    app = FastAPI(); app.include_router(routes.router)
    client = TestClient(app, headers={'x-tlb-host-token': 'test-host'})
    roots = [goals.save_user(start_enabled=True, statement=f'目标{i}', success_signal='验证通过') for i in range(2)]
    return messages, goals, supervisor, client, roots


def append(messages, goal, content='当前目标要求'):
    return messages.append_user(conversation_id=conversation_id(goal['goal_id']), content=content,
                                idempotency_key=content, project_id=None, binding_version=None)


def test_user_requirements_are_pinned_apart_from_repeated_b_questions_and_future_turns(env):
    messages, goals, _, _, roots = env
    goal = roots[0]
    first = append(messages, goal, '请改成单行滚动输入')
    for i in range(30):
        messages.append_agent(conversation_id=first['conversation_id'], task_id=None, channel='user_b',
            sender='agent_b', kind='goal_update', content='等你选择禁用还是排队', idempotency_key=f'old-choice:{i}')
    now = append(messages, goal, '进度如何')
    append(messages, goal, '稍后新增的需求')
    append(messages, roots[1], '另一个目标的需求')
    context = CompanionBProcessor(messages)._context_envelope(now['conversation_id'], now)
    assert '请改成单行滚动输入' not in str(context['messages'])
    requirements = context['management_context']['user_requirements']
    assert [(r['source'], r['content']) for r in requirements] == [
        ('user', '请改成单行滚动输入'), ('user', '进度如何')]
    # A new root revision starts a clean phase, not a new authorization from old chat.
    current = goals.save_user(goal_id=goal['goal_id'], version=goal['version'],
                              statement='新方向', success_signal='新验证')
    fresh = append(messages, current, '新阶段要求')
    new_context = CompanionBProcessor(messages)._context_envelope(fresh['conversation_id'], fresh)
    assert [r['content'] for r in new_context['management_context']['user_requirements']] == ['新阶段要求']


def test_manager_choice_survives_goal_queue_ack_and_is_idempotent_while_paused(env):
    from tlb_agent.core.companion_management import ManagerDecision, management_context
    from tlb_agent.core.companion_work_ledger import WorkLedger
    messages, goals, _, _, roots = env
    goal = goals.control(roots[0]['goal_id'], roots[0]['version'], 'pause')
    trigger = append(messages, goal, '按要求改输入区')
    choice = ManagerDecision(category='self_decided', topic='输入方式', decision='采用单行排队输入',
        basis='现有串行队列可复用', next_step='目标恢复后核对并交A')
    selected = BDecision(action='both', reply_user='采用单行排队输入并验证边界情况', objective='输入区实现',
                         success_signal='交互测试通过', message_a='实现输入区', management=choice)
    processor = CompanionBProcessor(messages)
    with bind_speech_phase(goal['goal_id'], goal['phase_id']):
        processor._apply(trigger, selected)
        processor._apply(trigger, selected)
    replies = messages.goal_context(goal['goal_id'], goal['phase_id'])
    assert '采用单行排队输入并验证边界情况' in replies[-1]['content']
    assert messages.recent_tasks(trigger['conversation_id']) == []
    assert goals.goal(goal['goal_id'])['status'] == 'paused'
    ledger = WorkLedger(goals).index(goal['goal_id'], goal['phase_id'])['entries']
    records = [e for e in ledger if e['summary'].startswith('B决策：')]
    assert len(records) == 1
    assert management_context(goals, goal)['recent_b_decisions'][0]['management']['decision'] == choice.decision


def linked_task(messages, goals, goal, parent=HOME_CONVERSATION_ID):
    node = goals.add_plan(goal['goal_id'], goal['version'], [{'key': 'step', 'title': goal['statement'],
        'success_signal': '验证通过', 'project_id': 'p'}], [], '计划', set())[0]
    tid = f'companion-task:{goal["goal_id"]}'
    messages.create_task(task_id=tid, conversation_id=parent, objective=node['title'], success_signal='验证通过',
                         project_id='p', binding_version=1, origin='desire', desire_id=goal['goal_id'], goal_source='user')
    goals.link_task(goal, node['node_id'], tid)
    return tid


def test_stable_mapping_survives_revisions_and_drafts_do_not_create_extra_conversations(env):
    messages, goals, _, _, roots = env
    first, second = roots
    mapping = {g['goal_id']: g['conversation_id'] for g in goals.snapshot()['goals']}
    assert mapping[first['goal_id']] != mapping[second['goal_id']]
    assert mapping[DEFAULT_GOAL_ID]
    paused = goals.control(first['goal_id'], 1, 'pause')
    assert goal_for_conversation(goals, mapping[first['goal_id']])['status'] == 'paused'
    goals.control(first['goal_id'], paused['version'], 'resume')
    revised = goals.save_user(statement='新方向', success_signal='新验收', goal_id=first['goal_id'], version=3)
    assert revised['phase_id'] != first['phase_id']
    draft = goals.save_user(statement='建议修订', success_signal='确认后执行', goal_id=second['goal_id'], version=1,
                            proposal_message_id='proposal')
    goals.control(draft['goal_id'], 1, 'confirm')
    restarted = CompanionGoalStore(goals.db_path)
    new = {g['goal_id']: g['conversation_id'] for g in restarted.snapshot()['goals']}
    assert new[first['goal_id']] == mapping[first['goal_id']]
    assert new[second['goal_id']] == mapping[second['goal_id']]
    assert new[draft['goal_id']] is None


def test_goal_context_and_pending_user_message_are_phase_isolated(env):
    messages, goals, _, _, roots = env
    old = append(messages, roots[0], '旧阶段秘密')
    append(messages, roots[1], '另一个目标秘密')
    current = goals.save_user(statement='修订后', success_signal='新标准', goal_id=roots[0]['goal_id'], version=1)
    fresh = append(messages, current, '当前消息')
    processor = CompanionBProcessor(messages)
    context = processor._context_envelope(fresh['conversation_id'], fresh)
    assert '旧阶段秘密' not in json.dumps(context, ensure_ascii=False)
    assert '另一个目标秘密' not in json.dumps(context, ensure_ascii=False)
    assert '当前消息' in json.dumps(context, ensure_ascii=False)
    async def exercise():
        return [e async for e in processor._run_turn(ChatRequest(messages=[], session_id=old['conversation_id'], run_id='old-run'), old)]
    events = asyncio.run(exercise())
    assert events[0]['type'] == 'goal_phase_archived'
    assert messages.unconsumed(thread_id=old['thread_id'], recipient='agent_b')[0]['message_id'] == fresh['message_id']


def test_interactive_tools_recheck_phase_without_treating_global_stop_as_no_chat(env):
    from tlb_agent.core.companion_goal_phases import validate_execution
    messages, goals, _, _, roots = env
    goal = roots[0]
    CompanionDesireStore(messages.db_path).control('pause')
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], messages.db_path):
        validate_execution()  # Human conversation remains usable while autonomy is stopped.
        goals.save_user(statement='新方向', success_signal='新标准', goal_id=goal['goal_id'], version=1)
        with pytest.raises(ValueError, match='goal_phase_inactive'):
            validate_execution()


def test_restart_drops_old_phase_user_turn_before_replaying_failed_run(env, monkeypatch):
    messages, goals, _, _, roots = env
    old = append(messages, roots[0], '旧轮次的要求')
    goals.save_user(statement='新阶段', success_signal='新的标准', goal_id=roots[0]['goal_id'], version=1)
    def forbidden(): raise AssertionError('stale turn must be consumed before supervisor/replay')
    monkeypatch.setattr(companion_b, 'get_chat_supervisor', forbidden)
    processor = CompanionBProcessor(messages)
    asyncio.run(processor._drain(old['conversation_id']))
    assert messages.unconsumed(thread_id=old['thread_id'], recipient='agent_b') == []
    assert goals.goal(roots[0]['goal_id'])['cycle_no'] == 0
    assert not messages.goal_context(roots[0]['goal_id'], goals.goal(roots[0]['goal_id'])['phase_id'])


def test_legacy_linked_records_project_to_one_goal_without_reparenting_or_guessing(env):
    messages, goals, supervisor, client, roots = env
    tid = linked_task(messages, goals, roots[0])
    report = messages.append_agent(conversation_id=HOME_CONVERSATION_ID, task_id=tid, channel='a_b',
        sender='agent_a', kind='result', content='A历史结果', idempotency_key='a-result')
    messages.append_agent(conversation_id=HOME_CONVERSATION_ID, task_id=None, channel='user_b',
        sender='agent_b', kind='goal_update', content='无法确定的旧消息', idempotency_key='unowned')
    supervisor._store.create_run(ChatRunRecord('old-b', HOME_CONVERSATION_ID, 'old-turn', 'completed', 1,
                                               lane_kind='companion_b', lane_id=HOME_CONVERSATION_ID))
    with goals.connect() as conn:
        conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,NULL)', ('old-b', roots[0]['goal_id'], roots[0]['phase_id']))
    messages.append_agent(conversation_id=HOME_CONVERSATION_ID, task_id=None, channel='user_b', sender='agent_b',
        kind='goal_update', content='可确认的旧更新', idempotency_key='goal-update:old-b')
    supervisor._store.append_event('old-b', {'type': 'tool_end', 'name': 'read_file', 'ok': True})
    cid, other = [conversation_id(g['goal_id']) for g in roots]
    params = {'conversation_id': cid, 'thread_id': f'{cid}:user-b'}
    rows = client.get('/internal/companion/messages', params=params).json()['messages']
    assert [r['content'] for r in rows] == ['可确认的旧更新']
    replies = client.get('/internal/companion/messages/a-replies', params={'conversation_id': cid}).json()['messages']
    assert [r['message_id'] for r in replies] == [report['message_id']]
    tasks = client.get('/internal/companion/tasks', params={'conversation_id': cid}).json()['tasks']
    assert tasks[0]['conversation_id'] == HOME_CONVERSATION_ID
    assert client.get('/internal/companion/tasks', params={'conversation_id': other}).json()['tasks'] == []
    assert client.get('/internal/companion/runs/old-b/events', params={'conversation_id': other}).status_code == 404
    assert client.get('/internal/companion/runs/old-b/events', params={'conversation_id': cid}).json()['events']
    assert client.get('/internal/companion/runs', params={'conversation_id': cid, 'lane': 'b'}).json()['runs'][0]['run_id'] == 'old-b'
    foreign = client.get('/internal/companion/messages', params={'conversation_id': other, 'thread_id': f'companion-task:{tid}'})
    assert foreign.status_code == 400
    assert messages.task_for_conversation(HOME_CONVERSATION_ID, tid)['project_id'] == 'p'


def test_user_goal_followup_keeps_planning_in_goal_queue_and_never_creates_unlinked_a(env):
    messages, goals, _, _, roots = env
    processor = CompanionBProcessor(messages)
    node = goals.add_plan(roots[0]['goal_id'], 1, [{'key': 'one', 'title': '等待用户说明', 'success_signal': '验证'}], [], '计划', set())[0]
    goals.finish_node(node['node_id'], 'waiting', '需要说明', [])
    trigger = append(messages, roots[0], '说明补齐了，请继续')
    decision = BDecision(action='both', reply_user='继续当前目标', objective='执行', success_signal='验证', message_a='执行')
    with bind_speech_phase(roots[0]['goal_id'], roots[0]['phase_id']):
        processor._apply(trigger, decision)
    assert messages.recent_tasks(trigger['conversation_id']) == []
    assert goals.nodes(roots[0]['goal_id'])[0]['status'] == 'evaluating'
    assert goals.goal(roots[0]['goal_id'])['stage'] == 'reconcile'
    assert goals.goal(roots[1]['goal_id'])['stage'] == 'plan'


def test_goal_chat_react_and_model_config_use_goal_session_while_stopped(env, monkeypatch):
    messages, goals, supervisor, _, roots = env
    processor = CompanionBProcessor(messages)
    CompanionDesireStore(messages.db_path).control('pause')
    trigger = append(messages, roots[0], '进度如何')
    cid = trigger['conversation_id']
    seen = []
    async def react(req):
        seen.append((req.session_id, req._run_llm_config, json.loads(req.messages[0].content)))
        yield {'type': 'tool_end', 'name': 'list_projects', 'ok': True, 'output': '[]'}
        yield {'type': 'token', 'content': '当前进度'}
        yield {'type': 'done'}
    async def decide(*args): return BDecision(action='reply_user', reply_user='目前已停止自主推进，可以继续沟通')
    monkeypatch.setattr(companion_b, 'observe_chat', react)
    monkeypatch.setattr(processor, 'decide', decide)
    req = ChatRequest(messages=[], session_id=cid, run_id='interactive')
    req._run_llm_config = {'provider': 'fixture', 'model': 'goal-model'}
    async def exercise(): return [e async for e in processor._run_turn(req, trigger)]
    assert any(e['type'] == 'tool_end' for e in asyncio.run(exercise()))
    assert seen[0][0] == cid and seen[0][1]['model'] == 'goal-model'
    assert [g['goal_id'] for g in seen[0][2]['goal_agenda']] == [roots[0]['goal_id']]
    assert messages.goal_context(roots[0]['goal_id'], roots[0]['phase_id'])[-1]['sender'] == 'agent_b'
    with goals.connect() as conn:
        assert conn.execute('SELECT goal_id FROM companion_goal_runs WHERE run_id=?', ('interactive',)).fetchone()[0] == roots[0]['goal_id']


def test_goal_state_pause_and_resume_are_local_and_home_is_readonly(env):
    messages, goals, _, client, roots = env
    goals.control(roots[0]['goal_id'], 1, 'pause')
    cid = conversation_id(roots[0]['goal_id'])
    state = client.get('/internal/companion/desire', params={'conversation_id': cid}).json()['state']
    assert state['desire_id'] == roots[0]['goal_id'] and state['execution_state'] == 'stopped'
    assert not state['enabled'] and state['scheduler_enabled']  # Only this goal stopped.
    default = goals.goal(DEFAULT_GOAL_ID)
    goals.control(DEFAULT_GOAL_ID, default['version'], 'pause')
    assert goals.goal(roots[1]['goal_id'])['status'] == 'active'
    assert client.post('/internal/companion/messages/user', json={'conversation_id': HOME_CONVERSATION_ID,
        'content': '旧入口', 'idempotency_key': 'old'}).status_code == 409
    assert client.get('/internal/companion/desire', params={'conversation_id': 'companion:b:goal:' + '0'*32}).status_code == 404


def test_goal_project_switch_keeps_own_parent_and_a_scope_remains_independent(env, monkeypatch):
    from tlb_agent.core.companion_project_selection import bind_b_project_switch, prepare_b_project_switch
    cid = conversation_id(env[-1][0]['goal_id']); calls = []
    def grant(parent, task, project):
        calls.append((parent, project)); return {'projectId': project, 'scopeSessionId': 'scope'}
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', grant)
    monkeypatch.setattr(host_client, 'get_project_snapshot', lambda *args: {'project': {'title': 'P'}})
    with bind_b_project_switch(cid, 'inner_b', 'run'):
        assert prepare_b_project_switch('p')['project_id'] == 'p'
    assert calls == [(cid, 'p')]


def test_different_goal_b_sessions_share_one_b_slot_without_blocking_a():
    from tlb_agent.core.chat_admission import ChatAdmissionController
    admission = ChatAdmissionController()
    async def exercise():
        args = {'turn_id': 'turn', 'provider': 'test', 'base_url': ''}
        assert (await admission.reserve(run_id='b1', conversation_id='one', lane=('companion_b', 'one'), **args)).status != 'busy'
        assert (await admission.reserve(run_id='b2', conversation_id='two', lane=('companion_b', 'two'), **args)).status == 'busy'
        assert (await admission.reserve(run_id='a', conversation_id='one', lane=('companion_a', 'task'), **args)).status != 'busy'
        await admission.release('b1', completed=True)
        assert (await admission.reserve(run_id='b2', conversation_id='two', lane=('companion_b', 'two'), **args)).status != 'busy'
        await admission.release('a', completed=True); await admission.release('b2', completed=True)
    asyncio.run(exercise())


def test_real_b_delegation_and_a_admission_use_goal_parent_and_own_host_grant(env, monkeypatch):
    from tlb_agent.core import companion_goal_runtime, companion_autonomy, companion_messages, companion_a
    from tlb_agent.core.companion_autonomy import CompanionAutonomyController
    from tlb_agent.core.companion_goal_runtime import GoalCycleDecision
    from tlb_agent.core.chat_admission import chat_admission
    messages, goals, supervisor, _, roots = env
    goal = roots[0]; cid = conversation_id(goal['goal_id'])
    from tlb_agent.core.companion_procedures import ProcedureStore, DEFAULT_PROCEDURE
    ProcedureStore(goals).publish(goal['goal_id'], goal['phase_id'],
        {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'}, expected_revision=0,
        reason='测试执行阶段的既有流程', request_key='fixture')
    node = goals.add_plan(goal['goal_id'], 1, [{'key': 'one', 'title': '执行验证', 'success_signal': '通过', 'project_id': 'p'}], [], '计划', set())[0]
    ctrl = CompanionAutonomyController(CompanionDesireStore(messages.db_path), messages)
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: supervisor)
    monkeypatch.setattr(companion_messages, 'get_companion_message_store', lambda: messages)
    monkeypatch.setattr(host_client, 'ensure_companion_goal_conversation', lambda *args: {'id': cid})
    monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
    calls = []
    def grant(parent, task, project):
        calls.append((parent, task, project)); return {'projectId': project, 'version': 1}
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', grant)
    monkeypatch.setattr(host_client, 'get_companion_task_scope', lambda task, parent:
                        {'projectId': 'p', 'version': 1, 'scopeSessionId': 'frozen-a-scope'} if parent == cid else {})
    async def config(req):
        req._run_llm_config = {'provider': 'test', 'model': 'goal-model', 'baseUrl': ''}
        return req._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm', config)
    async def observe(req):
        assert req.session_id == cid
        yield {'type': 'tool_end', 'name': 'list_projects', 'ok': True, 'output': 'p'}
        yield {'type': 'done'}
    async def decide(*args):
        from tlb_agent.core.companion_review import DispatchReview
        if args[2] is DispatchReview:
            return DispatchReview(action='dispatch', reason='核对任务仍有效', public_update='复审后交A执行')
        return GoalCycleDecision(action='delegate_a', reason='按计划执行', public_update='已派给A', message_a='执行验证', project_id='p')
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    monkeypatch.setattr(companion_autonomy, '_structured', decide)
    monkeypatch.setattr(companion_a, 'get_companion_a_processor', lambda: SimpleNamespace(kick=lambda *_: None))
    async def exercise():
        chat_admission.reset()
        await ctrl.goal_runtime.cycle(goal, node, [])
        task = messages.recent_tasks(cid)[0]
        assert calls == [(cid, task['task_id'], 'p')]
        assert goals.task_link(task['task_id'])['goal_id'] == goal['goal_id']
        async def run_a(req):
            assert req.session_id == cid and req._project_scope_session_id == 'frozen-a-scope'
            assert req._run_llm_config['model'] == 'goal-model'
            yield {'type': 'done'}
        result = await supervisor.start_companion_lane(ChatRequest(messages=[], session_id=cid, run_id='a-real', turn_id='a-turn'),
            role='a', task_id=task['task_id'], expected_scope=('p', 1), runner=run_a)
        finished = await supervisor.wait_for_run(result.run.run_id)
        assert finished.status == 'completed' and supervisor.active_runs() == []
        chat_admission.reset()
    asyncio.run(exercise())


def test_pending_user_in_paused_goal_has_priority_over_other_ready_goals(env, monkeypatch):
    from tlb_agent.core.companion_autonomy import CompanionAutonomyController
    messages, goals, _, _, roots = env
    goals.control(roots[0]['goal_id'], 1, 'pause')
    append(messages, roots[0], '暂停期间询问进度')
    ctrl = CompanionAutonomyController(CompanionDesireStore(messages.db_path), messages)
    async def forbidden(*args): raise AssertionError('user message must have the next B slot')
    monkeypatch.setattr(ctrl.goal_runtime, 'cycle', forbidden)
    asyncio.run(ctrl.goal_runtime.tick())


def test_review_trace_is_owned_bounded_and_independent_of_business_events(env):
    from types import SimpleNamespace
    from tlb_agent.core.companion_review_context import ContextReviewStore
    messages, goals, supervisor, client, roots = env
    goal = roots[0]
    cid = conversation_id(goal['goal_id'])
    supervisor._store.create_run(ChatRunRecord('trace-b',cid,'trace-turn','completed',1,
        lane_kind='companion_b',lane_id=cid))
    with goals.connect() as conn:
        conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,NULL)',('trace-b',goal['goal_id'],goal['phase_id']))
    reviews=ContextReviewStore(goals)
    rid=reviews.start(SimpleNamespace(run_id='trace-b'),goal,'next_task',{})
    reviews.event(rid,'model_request',{'prompt':'PRIVATE_PROMPT'})
    reviews.event(rid,'context_sources',{'sources':{'private':'PRIVATE_SNAPSHOT'}})
    reviews.event(rid,'model_progress',{'event':'llm.thought','content':'PRIVATE_THOUGHT'})
    reviews.event(rid,'model_progress',{'event':'llm.attempt.start','mode':'stream','prompt':'PRIVATE_PROMPT'})
    reviews.event(rid,'read_request',{'reference':'a-run:proof:tool:1','offset':0})
    reviews.event(rid,'read_result',{'reference':'a-run:proof:tool:1','offset':0,'content':'x'*5000+'PRIVATE_TAIL','next_offset':5000})
    params={'conversation_id':cid}
    before=client.get('/internal/companion/runs',params={**params,'lane':'b'}).json()['runs'][0]
    reviews.finish(rid,'failed',{'error':'review_snapshot_changed'})
    after=client.get('/internal/companion/runs',params={**params,'lane':'b'}).json()['runs'][0]
    assert before['last_event_seq']==after['last_event_seq']==0
    assert before['review_revision']!=after['review_revision']
    response=client.get('/internal/companion/runs/trace-b/events',params=params)
    assert response.status_code==200
    page=response.json()
    assert page['events']==[]
    review=page['reviews'][0]
    assert review['error']=='review_snapshot_changed'
    assert len(review['entries'])==3
    read=review['entries'][-1]
    assert read['chars']==5012 and len(read['preview'])==1200
    assert not review['earlier_entries_omitted']
    for secret in ['PRIVATE_PROMPT','PRIVATE_SNAPSHOT','PRIVATE_THOUGHT','PRIVATE_TAIL']:
        assert secret not in response.text
    assert client.get('/internal/companion/runs/trace-b/events',params={
        'conversation_id':conversation_id(roots[1]['goal_id'])}).status_code==404
    # Read-only projection never adds these records to business/model events.
    assert supervisor.events_after('trace-b')==[]
    for i in range(205):
        supervisor._store.append_event('trace-b',{'type':'commentary','content':str(i)})
    first=client.get('/internal/companion/runs/trace-b/events',params=params).json()
    assert len(first['events'])==200 and first['has_more']
    tail=client.get('/internal/companion/runs/trace-b/events',params={**params,'after_seq':200}).json()
    assert len(tail['events'])==5 and not tail['has_more']
    assert len(supervisor.events_after('trace-b'))==205
