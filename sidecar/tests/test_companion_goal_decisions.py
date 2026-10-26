import asyncio
import hashlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core import companion_routes, companion_a, companion_goal_runtime, host_client
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_policy import GoalActionPending, goal_tool_action
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / 'runs.db'
    goals = CompanionGoalStore(path)
    goal = goals.save_user(start_enabled=True, statement='修复问题', success_signal='回归通过')
    node = goals.add_plan(goal['goal_id'], 1, [{'key':'a','title':'调查修复','success_signal':'实际测试通过'}], [], '拆解', set())[0]
    goals.begin(goal['goal_id'], 1, node['node_id'], 'run-b')
    decisions = GoalDecisionStore(path)
    scope = GoalExecution(path, goal['goal_id'], goal['phase_id'], 'run-b', node['node_id'])
    target = tmp_path / 'data.txt'
    target.write_text('base')
    receipt = {'kind':'ask', 'reason':'需要你同意', 'fingerprint':'fp-one', 'policy_version':1,
               'action': {'tool':'edit_file', 'args':{'path':'data.txt','old_str':'base','new_str':'fixed'},
                          'path':str(target), 'base_hash':hashlib.sha256(b'base').hexdigest(),
                          'project_id':'p1','supported':True,'class':'file_write'}}
    return goals, goal, node, decisions, scope, target, receipt


BRIEF = dict(title='修复错误输出', problem='读到base而不是fixed，见本轮读取记录',
    evidence=['data.txt:1 base（本轮只读核对）'], change='将指定base替换为fixed',
    benefit='输出与该输入的预期一致', verification='重新读取data.txt并对照fixed，运行相关用例',
    rollback='恢复保存的原始base内容，若文件被外部更改先核对')


def submit_proposal(store, scope, receipt):
    draft = store.propose(scope, receipt)
    if draft['status'] == 'draft':
        return store.submit(scope.goal_id, scope.phase_id, draft['decision_id'], draft['version'], BRIEF)
    return draft


def test_restart_dedup_approve_replay_and_restore_original_node(setup):
    goals, goal, node, store, scope, _, receipt = setup
    proposal = submit_proposal(store, scope, receipt)
    assert goals.goal(goal['goal_id'])['stage'] == 'awaiting_decision'
    assert goals.nodes(goal['goal_id'])[0]['status'] == 'awaiting_decision'
    reopened = GoalDecisionStore(scope.db_path)
    assert reopened.propose(scope, receipt)['decision_id'] == proposal['decision_id']
    assert len(reopened.snapshot()) == 1
    approved = reopened.decide(proposal['decision_id'], proposal['version'], 'approve')
    assert approved['status'] == 'approved'
    assert reopened.decide(proposal['decision_id'], proposal['version'], 'approve') == approved
    assert goals.ready_node(goal['goal_id'])['node_id'] == node['node_id']
    assert goals.goal(goal['goal_id'])['stage'] == 'execute'
    assert len(approved['action']['args']) == 3


@pytest.mark.parametrize('action', ['reject','defer'])
def test_rejection_and_deferral_do_not_create_repeat_prompts(setup, action):
    goals, goal, _, store, scope, _, receipt = setup
    proposal = submit_proposal(store, scope, receipt)
    answer = store.decide(proposal['decision_id'], proposal['version'], action)
    assert store.propose(scope, receipt)['status'] == answer['status']
    assert len(store.snapshot()) == 1 and goals.ready_node(goal['goal_id']) is None
    reconsider = store.decide(proposal['decision_id'], answer['version'], 'reconsider')
    assert reconsider['status'] == 'pending'


@pytest.mark.parametrize('change', ['phase','policy','file','expiry'])
def test_old_approval_becomes_visible_stale_and_cannot_execute(setup, change):
    goals, goal, _, store, scope, target, receipt = setup
    proposal = submit_proposal(store, scope, receipt)
    store.decide(proposal['decision_id'], proposal['version'], 'approve')
    if change == 'phase':
        goals.save_user(goal_id=goal['goal_id'], version=1, statement='新目标', success_signal='新标准')
    elif change == 'policy':
        p = store.policies.get(goal['goal_id']); version = p.pop('version')
        store.policies.save(goal['goal_id'], version, {**p,'file_write':'deny'})
    elif change == 'file':
        target.write_text('someone else changed it')
    else:
        with goals.connect() as conn:
            conn.execute('UPDATE companion_goal_decisions SET expires_at=1')
    stale = store.snapshot()[0]
    assert stale['status'] == 'stale' and stale['note']
    with pytest.raises(ValueError, match='conflict'):
        store.decide(proposal['decision_id'], stale['version'], 'approve')


def test_adjustment_is_explicit_and_unknown_executor_cannot_be_approved(setup):
    goals, goal, _, store, scope, _, receipt = setup
    receipt['action']['supported'] = False
    proposal = submit_proposal(store, scope, receipt)
    with pytest.raises(ValueError, match='not_supported'):
        store.decide(proposal['decision_id'], proposal['version'], 'approve')
    with pytest.raises(ValueError, match='adjustment_required'):
        store.decide(proposal['decision_id'], proposal['version'], 'adjust')
    adjusted = store.decide(proposal['decision_id'], proposal['version'], 'adjust', '先给出文本方案')
    assert adjusted['status'] == 'superseded'
    assert '先给出文本方案' in goals.ready_node(goal['goal_id'])['reason']


def test_root_proposal_does_not_claim_the_goal_is_a_concrete_change_brief(setup):
    goals, goal, _, store, scope, target, receipt = setup
    scope = GoalExecution(scope.db_path, goal['goal_id'], goal['phase_id'], 'root-run')
    receipt['action']['supported'] = False
    receipt['action']['class'] = 'runtime_change'
    proposal = store.propose(scope, receipt)
    assert proposal['status'] == 'draft'
    assert goals.goal(goal['goal_id'])['stage'] == 'running'
    assert proposal['benefit'] == '' and proposal['verification'] == ''
    assert proposal['evidence'] == []
    assert '未执行' in proposal['rollback']
    assert target.read_text() == 'base'
    adjusted = store.decide(proposal['decision_id'], proposal['version'], 'adjust', '请说明具体问题、收益、验证与回退；仅补充方案，不批准写入')
    assert adjusted['status'] == 'superseded'
    assert goals.goal(goal['goal_id'])['stage'] == 'running'
    assert target.read_text() == 'base'
    with pytest.raises(ValueError, match='state_conflict'):
        store.decide(proposal['decision_id'], adjusted['version'], 'approve')


def test_policy_scope_budget_validation_and_version_conflict(setup):
    goals, goal, _, store, _, _, _ = setup
    p = store.policies.get(goal['goal_id']); version = p.pop('version')
    for invalid in ({**p,'path_prefixes':['../escape']}, {**p,'max_tool_calls':0}, {**p,'sources':['credentials']}, {**p,'expires_at':1}):
        with pytest.raises(ValueError):
            store.policies.save(goal['goal_id'], version, invalid)
    changed = store.policies.save(goal['goal_id'], version, {**p,'file_write':'deny'})
    assert changed['version'] == 2
    with pytest.raises(ValueError, match='version_conflict'):
        store.policies.save(goal['goal_id'], version, p)


def test_no_scope_normal_chat_unchanged_and_scoped_pending_never_calls_tool(setup, monkeypatch):
    goals, goal, _, store, scope, target, receipt = setup
    calls = []
    submit_proposal(store, scope, receipt)
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda payload: receipt)
    async def call():
        async with goal_tool_action('edit_file', receipt['action']['args']):
            calls.append('executed')
    asyncio.run(call())
    assert calls == ['executed']  # Existing normal chat tool path remains available.
    calls.clear()
    with bind_execution(scope):
        with pytest.raises(GoalActionPending):
            asyncio.run(call())
    assert calls == [] and target.read_text() == 'base'
    assert store.snapshot()[0]['status'] == 'pending'
    assert goals.goal(goal['goal_id'])['stage'] == 'awaiting_decision'


def test_nested_invoker_uses_durable_gate_before_transient_or_model_approval(setup, monkeypatch):
    from tlb_agent.agents import research_agent
    _, _, _, store, scope, _, receipt = setup
    invoked = []
    async def forbidden(*a, **kw):
        invoked.append('bad')
        raise AssertionError('must not run')
    submit_proposal(store, scope, receipt)
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda payload: receipt)
    monkeypatch.setattr(research_agent.approval_policy, 'decide', forbidden)
    tool = SimpleNamespace(name='shell_exec', ainvoke=forbidden)
    with bind_execution(scope):
        with pytest.raises(GoalActionPending):
            asyncio.run(research_agent._invoke_tool_with_parent_policy(tool, {}, session_id='companion:b:home'))
    assert invoked == [] and store.snapshot()[0]['status'] == 'pending'


@pytest.mark.parametrize('human_answer', [None, 'defer', 'reject'])
def test_technical_adapter_wait_is_archived_but_explicit_human_decisions_are_preserved(setup, human_answer):
    goals, goal, node, store, scope, _, receipt = setup
    receipt.update(reason='当前没有该工具的目标级受限执行适配；可记录方案，不能直接执行')
    receipt['action'] = {'tool': 'read_logs', 'args': {'level': 'ERROR'}, 'project_id': 'default',
                         'class': 'unsupported', 'supported': False}
    decision = store.propose(scope, receipt)
    with goals.connect() as conn:
        conn.execute("UPDATE companion_goal_decisions SET status='pending' WHERE decision_id=?", (decision['decision_id'],))
        store._wait(conn, goal['goal_id'], goal['phase_id'], node['node_id'], decision['decision_id'], '旧版待办')
    if human_answer:
        # A choice saved by the previous release, before this migration existed.
        with goals.connect() as conn:
            conn.execute('UPDATE companion_goal_decisions SET status=?,version=2 WHERE decision_id=?',
                         ({'defer': 'deferred', 'reject': 'rejected'}[human_answer], decision['decision_id']))
            store._event(conn, decision['decision_id'], human_answer, {'note': 'previous human choice'})
    state = store.snapshot()[0]
    if human_answer:
        assert state['status'] == {'defer': 'deferred', 'reject': 'rejected'}[human_answer]
        assert goals.goal(goal['goal_id'])['stage'] == 'awaiting_decision'
    else:
        assert state['status'] == 'superseded'
        assert state['history'][-1]['action'] == 'routine_tool_gate_removed'
        assert goals.goal(goal['goal_id'])['stage'] == 'execute'
        assert goals.ready_node(goal['goal_id'])['node_id'] == node['node_id']
        assert len(store.snapshot()[0]['history']) == 2  # Migration is idempotent.


@pytest.mark.parametrize('approved', [True, False])
def test_routine_nested_tools_keep_normal_approval_policy_and_do_not_create_goal_waits(setup, monkeypatch, approved):
    from tlb_agent.agents import research_agent
    from tlb_agent.core.approval import ApprovalDecision
    _, _, _, store, scope, _, _ = setup
    calls = []
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda p: {'kind': 'allow'})
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *a: None)
    monkeypatch.setattr(research_agent, '_tool_needs_auth', lambda *a: True)
    async def review(*a, **kw):
        calls.append('normal_review')
        return ApprovalDecision('allow' if approved else 'deny', 'normal policy', 'test')
    async def invoke(args):
        calls.append('invoked')
        return 'diagnostic result'
    monkeypatch.setattr(research_agent.approval_policy, 'decide', review)
    with bind_execution(scope):
        result = asyncio.run(research_agent._invoke_tool_with_parent_policy(
            SimpleNamespace(name='shell_exec', ainvoke=invoke), {'command': 'git status'}, session_id='companion:b:home'))
    assert calls == (['normal_review', 'invoked'] if approved else ['normal_review'])
    assert result == ('diagnostic result' if approved else 'normal policy')
    assert store.snapshot() == []


def test_routine_log_tool_runs_in_goal_scope_without_approval_or_user_decision(setup, monkeypatch):
    from tlb_agent.agents import research_agent
    _, _, _, store, scope, _, _ = setup
    calls = []
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda p: {'kind': 'allow'})
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *a: None)
    async def review(*a, **kw):
        raise AssertionError('read_logs must not request approval')
    async def invoke(args):
        calls.append(args)
        return 'no matching logs'
    monkeypatch.setattr(research_agent.approval_policy, 'decide', review)
    with bind_execution(scope):
        result = asyncio.run(research_agent._invoke_tool_with_parent_policy(
            SimpleNamespace(name='read_logs', ainvoke=invoke), {'level': 'ERROR'}, session_id='companion:b:home'))
    assert calls == [{'level': 'ERROR'}] and result == 'no matching logs'
    assert store.snapshot() == []


def test_host_only_decision_events_and_rule_updates(setup, monkeypatch):
    goals, goal, _, store, scope, _, receipt = setup
    proposal = submit_proposal(store, scope, receipt)
    monkeypatch.setenv('TLB_HOST_TOKEN','host-secret')
    monkeypatch.setattr(companion_routes, 'get_companion_desire_store', lambda: SimpleNamespace(db_path=scope.db_path))
    monkeypatch.setattr(companion_routes, 'goal_state', lambda: {})
    app = FastAPI(); app.include_router(companion_routes.router)
    client = TestClient(app)
    body = {'operation':'decision','decision_id':proposal['decision_id'],'version':proposal['version'],'action':'approve'}
    assert client.post('/internal/companion/goals',json=body).status_code == 403
    assert client.post('/internal/companion/goals',json={**body,'sender':'human'},headers={'x-tlb-host-token':'host-secret'}).status_code == 422
    assert client.post('/internal/companion/goals',json=body,headers={'x-tlb-host-token':'host-secret'}).status_code == 200
    assert store.snapshot()[0]['status'] == 'approved'
    p = store.policies.get(goal['goal_id']); v = p.pop('version')
    assert client.post('/internal/companion/goals',json={'operation':'policy','goal_id':goal['goal_id'],'version':v,'policy':p},headers={'x-tlb-host-token':'host-secret'}).status_code == 200
    assert store.snapshot()[0]['status'] == 'stale'


@pytest.mark.parametrize("swallowed", [False, True])
def test_a_round_stops_at_pending_and_does_not_hold_execution_slot(setup, monkeypatch, swallowed):
    goals, goal, node, store, scope, _, receipt = setup
    scope = GoalExecution(scope.db_path, goal["goal_id"], goal["phase_id"], "a-run", node["node_id"], "a-task")
    messages = CompanionMessageStore(scope.db_path)
    messages.create_task(task_id='a-task', conversation_id='companion:b:home', objective='调查',success_signal='通过',project_id='p1',binding_version=1,origin='desire',desire_id=goal['goal_id'],goal_source='user')
    goals.link_task(goal, node['node_id'], 'a-task')
    async def chat(req):
        try:
            async with goal_tool_action('edit_file', receipt['action']['args']):
                raise AssertionError('must not run')
        except GoalActionPending:
            if not swallowed:
                raise
        yield {'type':'done'}
    monkeypatch.setattr(companion_a,'observe_chat',chat)
    submit_proposal(store, scope, receipt)
    monkeypatch.setattr(host_client,'check_companion_goal_action',lambda payload: receipt)
    async def collect():
        return [e async for e in companion_a.CompanionAProcessor(messages)._run_scoped(ChatRequest(session_id='companion:b:home',run_id='a-run',messages=[]),'a-task')]
    # Scope validator independently checks the actual A task state.
    messages.set_task_status('companion:b:home','a-task','running',allowed=('queued',))
    events = asyncio.run(collect())
    trigger = messages.append_agent(conversation_id='companion:b:home',task_id='a-task',channel='a_b',sender='agent_b',kind='task',content='执行子目标',idempotency_key='b-task')
    monkeypatch.setattr(companion_a,'get_chat_supervisor',lambda: SimpleNamespace(events_after=lambda _: events))
    companion_a.CompanionAProcessor(messages)._finalize(trigger,'a-run')
    assert messages.task_for_conversation('companion:b:home','a-task')['status'] == 'waiting_for_user'
    assert not messages.unconsumed(thread_id=trigger['thread_id'],recipient='agent_a')
    assert [e['type'] for e in events] == ['companion_decision_required','done']
    assert goals.nodes(goal['goal_id'])[0]['status'] == 'awaiting_decision'
    assert store.snapshot()[0]['task_id'] == 'a-task'


def test_b_pending_releases_round_and_other_goals_still_run(setup, monkeypatch):
    from tlb_agent.core.companion_autonomy import CompanionAutonomyController
    goals, goal, node, store, scope, _, receipt = setup
    controller = CompanionAutonomyController(CompanionDesireStore(scope.db_path), CompanionMessageStore(scope.db_path))
    controller.desires.control('resume')
    # The fixture began this node; put it back at the admission boundary.
    goals.finish_node(node['node_id'],'ready','可执行',[])
    async def chat(req):
        async with goal_tool_action('edit_file',receipt['action']['args']):
            raise AssertionError('unapproved action executed')
        yield {'type':'done'}
    monkeypatch.setattr(companion_goal_runtime,'observe_chat',chat)
    monkeypatch.setattr(host_client,'mark_companion_home_started',lambda: None)
    def checked(payload):
        submit_proposal(store, scope, receipt)
        return receipt
    monkeypatch.setattr(host_client,'check_companion_goal_action',checked)
    req = ChatRequest(session_id='companion:b:home',messages=[])
    async def run():
        return [e async for e in controller.goal_runtime.run_cycle(req,goal,node,[],{'goal':goal,'evidence':[]})]
    events = asyncio.run(run())
    assert [e['type'] for e in events] == ['companion_decision_required','done']
    assert goals.ready_node(goal['goal_id']) is None
    other = goals.save_user(start_enabled=True, statement='另一个目标',success_signal='通过')
    executed = []
    async def cycle(g,n,obs):
        executed.append(g['goal_id'])
    monkeypatch.setattr(controller.goal_runtime,'cycle',cycle)
    asyncio.run(controller.goal_runtime.tick())
    assert executed == [other['goal_id']]


def test_search_does_not_read_secret_descendants_or_aliases(setup, monkeypatch):
    from tlb_agent.core import workspace_context
    from tlb_agent.tools.files import search_files
    _, _, _, _, scope, target, _ = setup
    root = target.parent
    (root / '.env').write_text('secret-marker=credential')
    (root / 'visible.txt').write_text('secret-marker=public')
    (root / 'alias.txt').symlink_to(root / '.env')
    token = workspace_context.set_run_workspace(root=root, project_id='p1', bound=True)
    try:
        with bind_execution(scope):
            output = search_files.invoke({'query':'secret-marker'})
        assert 'public' in output and 'credential' not in output and 'alias.txt' not in output
    finally:
        workspace_context.reset_run_workspace(token)


def test_ordinary_a_does_not_inherit_a_different_autonomous_parent_scope(setup, monkeypatch):
    from tlb_agent.core.companion_goal_phases import current_execution
    _, _, _, _, scope, _, _ = setup
    store = CompanionMessageStore(scope.db_path)
    seen = []
    async def chat(req):
        seen.append(current_execution())
        yield {'type':'done'}
    monkeypatch.setattr(companion_a,'observe_chat',chat)
    store.create_task(task_id='ordinary-task', conversation_id='companion:ordinary', objective='调查',
                      success_signal='有证据', project_id=None, binding_version=None)
    store.set_task_status('companion:ordinary', 'ordinary-task', 'running', allowed=('queued',))
    async def run():
        return [e async for e in companion_a.CompanionAProcessor(store)._run_scoped(ChatRequest(messages=[],session_id='companion:ordinary'),'ordinary-task')]
    with bind_execution(scope):
        assert asyncio.run(run()) == [{'type':'done'}]
    assert seen == [None]


def test_ordinary_b_user_turn_does_not_inherit_scheduler_goal(setup, monkeypatch):
    from tlb_agent.core import companion_b
    from tlb_agent.core.companion_goal_phases import current_execution
    _, _, _, _, scope, _, _ = setup
    messages = CompanionMessageStore(scope.db_path)
    trigger = messages.append_user(conversation_id='companion:b:home',content='你好',idempotency_key='hello',project_id=None,binding_version=None)
    processor = companion_b.CompanionBProcessor(messages)
    seen = []
    async def chat(req):
        seen.append(current_execution())
        yield {'type':'token','content':'你好'}
        yield {'type':'done'}
    async def decide(*args):
        return companion_b.BDecision(action='reply_user',reply_user='你好')
    monkeypatch.setattr(companion_b,'observe_chat',chat)
    monkeypatch.setattr(processor,'decide',decide)
    async def run():
        return [e async for e in processor._run_turn(ChatRequest(session_id='companion:b:home',messages=[]),trigger)]
    with bind_execution(scope):
        asyncio.run(run())
    assert seen == [None]
    assert messages.messages_after('companion:b:home',thread_id='companion:b:home:user-b')[-1]['content'] == '你好'
