"""Concrete briefs and plan agreement cannot mint execution approval."""
import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from tlb_agent.core.companion_goal_decisions import ChangeProposal, GoalDecisionStore
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_goal_policy import goal_tool_action
from tlb_agent.core import host_client
from tlb_agent.tools.goal_work import build_goal_work_tools

BRIEF = dict(title='纠正空结果说明', problem='读取结果为空时说明不清楚', evidence=['run:r1:tool:2'],
             change='为空结果增加明确说明文字', benefit='用户能区分无结果与工具失败',
             verification='运行现有空结果回归并人工查看输出', rollback='保留旧文件并按原哈希恢复',
             targeted_tests=['sidecar/tests/test_chat_admission.py'])

@pytest.fixture
def ctx(tmp_path):
    goals = CompanionGoalStore(tmp_path/'runs.db')
    goal = goals.save_user(start_enabled=True, statement='改善空结果', success_signal='实际使用清楚')
    scope = GoalExecution(goals.db_path, goal['goal_id'], goal['phase_id'], 'r1')
    store = GoalDecisionStore(goals.db_path)
    receipt = dict(kind='ask', fingerprint='fp', policy_version=1, reason='自身修改先形成方案',
        action=dict(tool='edit_file', args=dict(path='a.py',old_str='a',new_str='b'),
                    supported=False, **{'class':'runtime_change'}))
    return goals, goal, scope, store, receipt


def test_missing_brief_keeps_b_working_and_does_not_request_human(ctx, monkeypatch):
    goals, goal, scope, store, receipt = ctx
    monkeypatch.setattr(host_client,'check_companion_goal_action',lambda _: receipt)
    async def attempt():
        async with goal_tool_action('edit_file',receipt['action']['args']):
            raise AssertionError('must not edit')
    with bind_execution(scope), pytest.raises(ValueError,match='goal_change_proposal'):
        asyncio.run(attempt())
    draft = store.snapshot()[0]
    assert draft['status']=='draft' and not draft['proposal_complete']
    assert goals.goal(goal['goal_id'])['stage']!='awaiting_decision'
    with pytest.raises(ValueError):
        store.decide(draft['decision_id'], draft['version'], 'approve')


def test_tool_submit_then_plan_agreement_survives_restart_without_live_authority(ctx):
    goals, goal, scope, store, receipt = ctx
    draft=store.propose(scope, receipt)
    with bind_execution(scope):
        tool=next(t for t in build_goal_work_tools(conversation_id(goal['goal_id'])) if t.name=='goal_change_proposal')
        args=dict(operation='submit',decision_id=draft['decision_id'],expected_version=draft['version'],proposal=BRIEF)
        ready=json.loads(tool.invoke(args))
        assert json.loads(tool.invoke(args))==ready
    assert ready['status']=='pending' and ready['proposal_complete']
    with pytest.raises(ValueError,match='not_supported'):
        store.decide(ready['decision_id'],ready['version'],'approve')
    accepted=store.decide(ready['decision_id'],ready['version'],'accept_plan')
    assert accepted['status']=='plan_accepted' and accepted['review_kind']=='plan'
    reopened=GoalDecisionStore(goals.db_path)
    assert reopened.snapshot()[0]['status']=='plan_accepted'
    assert reopened.decide(ready['decision_id'],ready['version'],'accept_plan')==accepted
    assert goals.goal(goal['goal_id'])['stage']=='execute'
    assert not any(d['status']=='approved' for d in reopened.snapshot())


def test_incomplete_or_generic_briefs_and_wrong_scope_cannot_reach_inbox(ctx):
    goals, goal, scope, store, receipt=ctx
    draft=store.propose(scope,receipt)
    for patch in [dict(problem=' '),dict(evidence=[]),dict(supported=True)]:
        with pytest.raises(ValidationError):
            store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],1,{**BRIEF,**patch})
    with pytest.raises(ValueError,match='concrete_proposal_required'):
        store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],1,{**BRIEF,'benefit':goal['statement']})
    other=goals.save_user(start_enabled=True, statement='另一目标',success_signal='通过')
    with pytest.raises(ValueError,match='not_found'):
        store.submit(other['goal_id'],other['phase_id'],draft['decision_id'],1,BRIEF)
    assert store.snapshot()[0]['status']=='draft'


def test_legacy_incomplete_pending_returns_to_b_and_adjustment_requires_new_review(ctx):
    goals, goal, scope, store, receipt=ctx
    draft=store.propose(scope,receipt)
    with goals.connect() as conn:
        conn.execute("UPDATE companion_goal_decisions SET status='pending'")
        store._wait(conn,goal['goal_id'],goal['phase_id'],None,draft['decision_id'],'旧提案')
    migrated=store.snapshot()[0]
    assert migrated['status']=='draft' and goals.goal(goal['goal_id'])['stage']=='execute'
    ready=store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],migrated['version'],BRIEF)
    changed=store.decide(ready['decision_id'],ready['version'],'adjust','只修改说明')
    with pytest.raises(ValueError):
        store.decide(changed['decision_id'],changed['version'],'accept_plan')
    revised=store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],changed['version'],{**BRIEF,'change':'只修改说明文本'})
    assert revised['status']=='pending' and revised['version']>changed['version']


def test_source_variant_tool_forwards_only_trusted_control_scope(ctx, monkeypatch):
    _, goal, scope, _, _=ctx
    scope=GoalExecution(scope.db_path,scope.goal_id,scope.phase_id,'r2',policy_version=1,goal_version=1,control_version=7)
    calls=[]
    def host(payload):
        calls.append(payload)
        return dict(generation_id='gen1',status='evaluating',before='private base',after='private candidate')
    monkeypatch.setattr(host_client,'companion_source_variant',host)
    with bind_execution(scope):
        tool=next(t for t in build_goal_work_tools(conversation_id(goal['goal_id'])) if t.name=='goal_source_variant')
        result=json.loads(tool.invoke(dict(operation='prepare',decision_id='plan1')))
        with pytest.raises(ValidationError):
            tool.invoke(dict(operation='publish',decision_id='plan1'))
    assert 'before' not in result and 'after' not in result
    assert calls==[dict(operation='prepare',decision_id='plan1',goal_id=scope.goal_id,phase_id=scope.phase_id,
                        policy_version=1,goal_version=1,control_version=7)]


def test_source_plan_needs_existing_targeted_tests_before_asking_human(ctx):
    goals, goal, scope, store, receipt=ctx
    receipt['action']['preparation']={'kind':'source_variant','available':True}
    receipt['action']['root']=str(scope.db_path.parent)
    draft=store.propose(scope,receipt)
    with pytest.raises(ValueError,match='source_targeted_tests_required'):
        store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],1,{**BRIEF,'targeted_tests':[]})
    with pytest.raises(ValueError,match='test_unavailable'):
        store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],1,BRIEF)
    assert store.snapshot()[0]['status']=='draft'


def test_ordinary_chat_does_not_require_new_proposal_type_from_cached_sidecar(monkeypatch):
    import tlb_agent.core.companion_goal_decisions as module
    monkeypatch.delattr(module,'ChangeProposal')
    assert build_goal_work_tools('main-user-conversation')==[]


def test_user_can_read_host_candidate_progress_without_an_autonomous_turn(ctx, monkeypatch):
    from tlb_agent.core.companion_goal_conversations import bind_speech_phase
    goals, goal, scope, store, receipt=ctx
    draft=store.propose(scope,receipt)
    with goals.connect() as conn:
        conn.execute('CREATE TABLE companion_source_variants(plan_id TEXT,decision_id TEXT,manifest_json TEXT,status TEXT,created_at REAL)')
        conn.execute('INSERT INTO companion_source_variants VALUES (?,NULL,?,?,1)',(draft['decision_id'],json.dumps(dict(generation_id='g1',parent='parent',evaluations={},before='private base',after='private candidate')), 'evaluating'))
    def forbidden(_):
        raise AssertionError('read progress does not start a Host operation')
    monkeypatch.setattr(host_client,'companion_source_variant',forbidden)
    with bind_speech_phase(goal['goal_id'],goal['phase_id'],scope.db_path):
        tool=next(t for t in build_goal_work_tools(conversation_id(goal['goal_id'])) if t.name=='goal_source_variant')
        value=json.loads(tool.invoke(dict(operation='read',decision_id=draft['decision_id'])))
    assert value['status']=='evaluating' and 'before' not in value and 'after' not in value


@pytest.mark.parametrize('status', ['validated', 'failed'])
def test_desire_endpoint_keeps_all_decisions_when_source_evaluations_are_present(ctx, monkeypatch, status):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from tlb_agent.core import companion_routes
    from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID

    goals, goal, scope, store, receipt = ctx
    first = store.propose(scope, receipt)
    second = store.propose(scope, {**receipt, 'fingerprint': 'another-operation'})
    manifest = dict(generation_id='g1', parent='parent', before='private base', after='private candidate',
                    evaluations={'baseline': [{'name': 'fixed', 'ok': True, 'output': 'a' * 5000}],
                                 'candidate': [{'name': 'fixed', 'ok': status == 'validated', 'output': 'b' * 5000}]})
    original = json.dumps(manifest)
    with goals.connect() as conn:
        conn.execute('CREATE TABLE companion_source_variants(plan_id TEXT,decision_id TEXT,manifest_json TEXT,status TEXT,created_at REAL)')
        conn.execute('INSERT INTO companion_source_variants VALUES (?,NULL,?,?,1)',
                     (first['decision_id'], original, status))
    desires = CompanionDesireStore(goals.db_path)
    monkeypatch.setattr(companion_routes, 'get_companion_desire_store', lambda: desires)
    monkeypatch.setenv('TLB_HOST_TOKEN', 'test-host-token')
    app = FastAPI()
    app.include_router(companion_routes.router)
    with TestClient(app, raise_server_exceptions=False) as client:
        for cid in [HOME_CONVERSATION_ID, conversation_id(goal['goal_id'])]:
            response = client.get('/internal/companion/desire', params={'conversation_id': cid},
                                  headers={'x-tlb-host-token': 'test-host-token'})
            assert response.status_code == 200, response.text
            entries = response.json()['state']['goal_agenda']['decisions']
            assert {d['decision_id'] for d in entries} == {first['decision_id'], second['decision_id']}
            variant = next(d['source_variant'] for d in entries if d['decision_id'] == first['decision_id'])
            assert variant['status'] == status
            assert 'before' not in variant and 'after' not in variant
            assert variant['evaluations']['baseline'][0]['output'] == 'a' * 4000
            assert variant['evaluations']['candidate'][0]['output'] == 'b' * 4000
    with goals.connect() as conn:
        assert conn.execute('SELECT manifest_json FROM companion_source_variants').fetchone()[0] == original


def test_newer_drafts_do_not_mask_an_older_real_decision(ctx):
    _, goal, scope, store, receipt=ctx
    draft=store.propose(scope,receipt)
    ready=store.submit(goal['goal_id'],goal['phase_id'],draft['decision_id'],1,BRIEF)
    # A bounded context list cannot accidentally truncate the actual wait away.
    for i in range(26):
        store.propose(scope,{**receipt,'fingerprint':f'unfinished:{i}'})
    assert ready['decision_id'] not in {d['decision_id'] for d in store.for_goal(goal['goal_id'],goal['phase_id'])}
    assert store.waiting_for_goal(goal['goal_id'],goal['phase_id'])[0]['decision_id']==ready['decision_id']



# --------------------------------------------------- 主动发起（create）

def test_empty_list_tells_b_what_to_do_instead_of_letting_it_guess(ctx):
    """list 为空时必须给出下一步。

    真实故障（run 11-16 22:43）：B 拿到 [] 后依次用 ''、以及自编的
    'draft-chat-run-events-json-guard-20261116' 去 read/submit，三次全是
    goal_decision_not_found，最后 goal_finish(wait) 放弃。不提示就只能猜。
    """
    goals, goal, scope, store, receipt = ctx
    with bind_execution(scope):
        tool = next(t for t in build_goal_work_tools(conversation_id(goal['goal_id']))
                    if t.name == 'goal_change_proposal')
        out = json.loads(tool.invoke({'operation': 'list'}))

    assert out['decisions'] == []
    assert 'create' in out['next']
    assert '不要自行编造' in out['next']


def test_create_opens_a_draft_that_can_be_read_and_filled(ctx):
    """create → read → submit 全链路：B 不再需要先被拦截才能发起提案。"""
    goals, goal, scope, store, receipt = ctx
    with bind_execution(scope):
        tool = next(t for t in build_goal_work_tools(conversation_id(goal['goal_id']))
                    if t.name == 'goal_change_proposal')

        created = json.loads(tool.invoke({'operation': 'create'}))
        assert created['status'] == 'draft'
        assert created['decision_id']
        assert created['proposal_complete'] is False

        # read 用同一 decision_id 能取回，版本可直接用于 submit
        read = json.loads(tool.invoke({'operation': 'read',
                                       'decision_id': created['decision_id']}))
        assert read['decision_id'] == created['decision_id']
        assert read['version'] == created['version']

        ready = json.loads(tool.invoke({
            'operation': 'submit', 'decision_id': created['decision_id'],
            'expected_version': created['version'], 'proposal': BRIEF,
        }))

    assert ready['status'] == 'pending' and ready['proposal_complete'] is True


def test_created_draft_can_never_be_approved_for_execution(ctx):
    """create 只解决「无法发起」，不放开执行。

    这是本改动最重要的边界：若 create 能产出一条可 approve 的记录，等于绕开
    工具级拦截拿到执行许可。这里用代码路径钉住——action.supported 为 False，
    approve 必然被拒。
    """
    goals, goal, scope, store, receipt = ctx
    with bind_execution(scope):
        tool = next(t for t in build_goal_work_tools(conversation_id(goal['goal_id']))
                    if t.name == 'goal_change_proposal')
        created = json.loads(tool.invoke({'operation': 'create'}))
        ready = json.loads(tool.invoke({
            'operation': 'submit', 'decision_id': created['decision_id'],
            'expected_version': created['version'], 'proposal': BRIEF,
        }))

    assert ready['action']['supported'] is False
    with pytest.raises(ValueError, match='not_supported'):
        store.decide(ready['decision_id'], ready['version'], 'approve')
    # 方案层决定仍可走（准备隔离候选），但不等于可以改线上代码
    accepted = store.decide(ready['decision_id'], ready['version'], 'accept_plan')
    assert accepted['status'] == 'plan_accepted'
    assert accepted['review_kind'] == 'plan'


def test_create_is_idempotent_within_same_phase(ctx):
    """反复醒来不该把决定队列灌满：同阶段已有未决提案时复用同一条。"""
    goals, goal, scope, store, receipt = ctx
    with bind_execution(scope):
        tool = next(t for t in build_goal_work_tools(conversation_id(goal['goal_id']))
                    if t.name == 'goal_change_proposal')
        first = json.loads(tool.invoke({'operation': 'create'}))
        second = json.loads(tool.invoke({'operation': 'create'}))
        listed = json.loads(tool.invoke({'operation': 'list'}))

    assert first['decision_id'] == second['decision_id']
    assert len(listed['decisions']) == 1


def test_create_requires_active_goal_phase(tmp_path):
    """目标/阶段不活跃时不许开草稿，避免在已结束的目标上堆积无效提案。"""
    goals = CompanionGoalStore(tmp_path / 'runs.db')
    goal = goals.save_user(start_enabled=True, statement='目标', success_signal='标准')
    store = GoalDecisionStore(goals.db_path)
    with goals.connect() as conn:
        conn.execute("UPDATE companion_goals SET status='ended' WHERE goal_id=?",
                     (goal['goal_id'],))

    with pytest.raises(ValueError, match='goal_phase_inactive'):
        store.draft(goal['goal_id'], goal['phase_id'])
