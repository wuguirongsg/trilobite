import asyncio
import json

import pytest

from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id, bind_speech_phase
from tlb_agent.core.companion_procedures import ProcedureStore, GoalProcedure, DEFAULT_PROCEDURE
from tlb_agent.tools.goal_work import build_goal_work_tools


def research_procedure(**extra):
    return {**DEFAULT_PROCEDURE.model_dump(), 'title': '研究用户指定主题', 'approach': '先定位文献，再委派A核对，最后汇总',
            'information_sources': ['用户提供的资料与可访问文献'], 'deliverables': ['有证据的研究报告'],
            'mode': 'once', 'template_id': None, **extra}


@pytest.fixture
def env(tmp_path):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    goals = CompanionGoalStore(messages.db_path)
    goal = goals.save_user(start_enabled=True, statement='研究指定主题', success_signal='提交可追溯报告')
    return goals, messages, goal, ProcedureStore(goals)


def test_default_template_is_durable_without_model_and_user_goal_is_not_forced_to_use_it(env):
    goals, _, goal, procedures = env
    default = goals.goal(DEFAULT_GOAL_ID)
    assert procedures.current(default['goal_id'], default['phase_id'])['procedure']['mode'] == 'continuous'
    assert procedures.current(goal['goal_id'], goal['phase_id']) is None
    restarted = ProcedureStore(CompanionGoalStore(goals.db_path))
    assert restarted.current(default['goal_id'], default['phase_id'])['revision'] == 1


def test_publication_is_versioned_idempotent_and_announced_exactly_once(env):
    goals, messages, goal, procedures = env
    args = dict(expected_revision=0, reason='根据资料形成方法', request_key='initial')
    value = procedures.publish(goal['goal_id'], goal['phase_id'], research_procedure(), **args)
    assert procedures.publish(goal['goal_id'], goal['phase_id'], research_procedure(), **args)['procedure_id'] == value['procedure_id']
    procedures.announce_pending(messages); procedures.announce_pending(messages)
    notes = messages.goal_context(goal['goal_id'], goal['phase_id'])
    assert len(notes) == 1 and notes[0]['kind'] == 'goal_procedure'
    assert '研究用户指定主题' in notes[0]['content'] and '一次性交付' in notes[0]['content']
    with pytest.raises(ValueError, match='procedure_revision_conflict'):
        procedures.publish(goal['goal_id'], goal['phase_id'], research_procedure(), expected_revision=0, reason='过期', request_key='new')
    with pytest.raises(ValueError, match='procedure_idempotency_conflict'):
        procedures.publish(goal['goal_id'], goal['phase_id'], research_procedure(title='不同内容'), **args)


def test_user_can_refine_method_in_goal_chat_while_paused_without_replacing_goal(env):
    goals, messages, goal, procedures = env
    goals.control(goal['goal_id'], 1, 'pause')
    tool = next(t for t in build_goal_work_tools(conversation_id(goal['goal_id'])) if t.name == 'goal_procedure')
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], goals.db_path):
        tool.invoke({'operation': 'save', 'procedure': research_procedure(), 'expected_revision': 0,
                     'reason': '按用户提出的方法', 'request_key': 'user-v1'})
        result = json.loads(tool.invoke({'operation': 'save', 'procedure': research_procedure(deliverables=['每周摘要']),
                     'expected_revision': 1, 'reason': '用户要求调整成果形式', 'request_key': 'user-v2'}))
    assert result['revision'] == 2
    assert goals.goal(goal['goal_id'])['status'] == 'paused'
    assert goals.goal(goal['goal_id'])['phase_id'] == goal['phase_id']
    assert goals.goal(goal['goal_id'])['statement'] == '研究指定主题'
    assert len(messages.goal_context(goal['goal_id'], goal['phase_id'])) == 2


def test_goal_method_adjustment_reaches_react_instead_of_root_setup_shortcut(env):
    from tlb_agent.core.companion_b import _is_goal_setup
    _, _, goal, _ = env
    assert not _is_goal_setup({'sender': 'user', 'conversation_id': conversation_id(goal['goal_id']),
                               'content': '把这个长期目标的执行流程调整为先核验来源再分析'})
    assert _is_goal_setup({'sender': 'user', 'conversation_id': 'companion:normal', 'content': '设定长期目标：研究指定主题'})


def test_old_phase_does_not_supply_or_modify_new_method(env):
    goals, _, goal, procedures = env
    procedures.publish(goal['goal_id'], goal['phase_id'], research_procedure(), expected_revision=0, reason='初版', request_key='first')
    revised = goals.save_user(statement='另一个方向', success_signal='新的成果', goal_id=goal['goal_id'], version=1)
    assert procedures.current(revised['goal_id'], revised['phase_id']) is None
    with pytest.raises(ValueError, match='goal_phase_inactive'):
        procedures.publish(goal['goal_id'], goal['phase_id'], research_procedure(), expected_revision=1, reason='迟到', request_key='late')


def test_first_autonomous_turn_publishes_method_before_task_execution(env, monkeypatch):
    from tlb_agent.core import companion_goal_runtime, companion_autonomy
    from tlb_agent.core.companion_autonomy import CompanionAutonomyController
    from tlb_agent.core.models import ChatRequest
    goals, messages, goal, procedures = env
    runtime = CompanionAutonomyController(CompanionDesireStore(goals.db_path), messages).goal_runtime
    seen = []
    async def observe(req):
        seen.append(req.session_id)
        yield {'type': 'token', 'content': '先核对可用资料，再按方法研究。'}
        yield {'type': 'done'}
    async def structured(session, config, model, guide, payload):
        assert model is GoalProcedure
        assert payload['react_report'] and payload['goal']['goal_id'] == goal['goal_id']
        return GoalProcedure.model_validate(research_procedure())
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    monkeypatch.setattr(companion_autonomy, '_structured', structured)
    req = ChatRequest(messages=[], session_id=conversation_id(goal['goal_id']), run_id='preparation', turn_id='first')
    req._run_llm_config = {}
    payload = {'goal': goal, 'working_procedure': None, 'evidence': []}
    async def run(): return [e async for e in runtime.run_cycle(req, goal, None, [], payload)]
    events = asyncio.run(run())
    assert any(e['type'] == 'companion_goal_procedure' for e in events)
    assert procedures.current(goal['goal_id'], goal['phase_id'])['procedure']['title'] == '研究用户指定主题'
    assert goals.nodes(goal['goal_id']) == [] and messages.recent_tasks(req.session_id) == []
    assert goals.goal(goal['goal_id'])['stage'] == 'plan'
    assert messages.goal_context(goal['goal_id'], goal['phase_id'])[0]['kind'] == 'goal_procedure'
