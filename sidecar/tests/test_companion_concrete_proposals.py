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
    goal = goals.save_user(statement='改善空结果', success_signal='实际使用清楚')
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
    other=goals.save_user(statement='另一目标',success_signal='通过')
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
