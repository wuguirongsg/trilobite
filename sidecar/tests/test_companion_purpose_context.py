from copy import deepcopy

import pytest

from tlb_agent.core.companion_goal_prompts import (
    CHANGE_GUIDE, DEFAULT_IMPROVEMENT_GUIDE, GOAL_GUIDE, goal_guide, purpose_for,
)
from tlb_agent.core.companion_goal_types import GoalCycleDecision
from tlb_agent.core.companion_review_payload import ReviewPayload


def sample():
    current = {'node_id': 'current', 'title': '实现当前任务', 'status': 'ready', 'task_id': None,
               'success_signal': '完整验收标准，不能截断', 'dependencies': ['accepted'], 'executor': 'a'}
    return {
        'goal': {'goal_id': 'goal', 'source': 'user', 'statement': '当前用户目标', 'success_signal': '最终交付标准',
                 'version': 3, 'phase_id': 'phase', 'work_round': 1, 'stage': 'execute',
                 'last_run_id': 'previous', 'cycle_no': 100, 'unknown_contract_field': 'must survive'},
        'current_node': current, 'plan': [current,
            {'node_id': 'accepted', 'title': '前置已验收', 'status': 'completed', 'dependencies': []},
            *[{'node_id': f'old-{i}', 'title': '背景任务' * 80, 'status': 'completed', 'dependencies': []} for i in range(20)]],
        'action_policy': {'version': 4, 'file_write': 'deny', 'path_prefixes': ['allowed']},
        'human_decisions': [{'status': 'rejected', 'reason': '不得发布'}],
        'management_context': {'user_requirements': [{'source': 'user', 'content': '保留键盘取消，不得联网'}]},
        'runtime_state': {'contract': {'version': 3}, 'tasks': []},
        'goal_conversation': [{'content': '旧讨论' * 1000, 'sender': 'agent_b'}],
        'procedure_templates': [{'description': '历史模板' * 1000}],
        'resume_brief': {'current_task': None, 'other_goals': [{'statement': '其他目标' * 1000}],
                         'previous_reviews': [{'summary': '以前的判断' * 1000}]},
        'read_results': [{'reference': 'original', 'offset': 0, 'content': 'NEEDED_ORIGINAL' * 200,
                          'total_chars': 3000, 'next_offset': None}],
        'unfamiliar_top_level': {'actual_constraint': 'must survive'},
    }


@pytest.mark.parametrize('purpose', ['dispatch', 'task_status', 'acceptance', 'decision', 'reconcile'])
def test_focused_input_keeps_authority_and_requested_originals_with_recoverable_background(purpose):
    payload = sample()
    before = deepcopy(payload)
    builder = ReviewPayload('review')
    result = builder.pack({**payload, 'work_purpose': purpose}, 'guide', GoalCycleDecision)
    for key in ('action_policy', 'human_decisions', 'runtime_state', 'read_results', 'unfamiliar_top_level'):
        assert result[key] == payload[key]
    assert result['management_context']['user_requirements'] == payload['management_context']['user_requirements']
    assert result['goal']['success_signal'] == payload['goal']['success_signal']
    assert result['goal']['unknown_contract_field'] == 'must survive'
    assert result['current_node']['success_signal'] == payload['current_node']['success_signal']
    assert [n['node_id'] for n in result['plan']] == ['current', 'accepted']
    assert builder.sources[result['background_plan']['reference']] == payload['plan']
    assert builder.sources[result['background_goal_conversation']['reference']] == payload['goal_conversation']
    assert builder.sources[result['background_procedure_templates']['reference']] == payload['procedure_templates']
    assert payload == before


def test_planning_keeps_template_and_complete_plan_indexes():
    payload = sample()
    result = ReviewPayload('planning').pack({**payload, 'work_purpose': 'plan'}, 'guide', GoalCycleDecision)
    assert len(result['plan']) == len(payload['plan'])
    assert result['procedure_templates'] == payload['procedure_templates']


def test_phase_guide_loads_only_applicable_topics():
    user = goal_guide({'source': 'user'}, 'dispatch')
    assert DEFAULT_IMPROVEMENT_GUIDE not in user and CHANGE_GUIDE not in user
    assert DEFAULT_IMPROVEMENT_GUIDE in goal_guide({'source': 'default'}, 'plan')
    assert CHANGE_GUIDE in goal_guide({'source': 'user'}, 'execute', {'human_decisions': [{'status': 'accepted'}]})
    assert '自主决定授权内' in user and '用户暂停' in user and '不能自行扩大' in user
    assert len(GOAL_GUIDE) < 1000  # Keep the common contract concise, rather than repeating the old 4,287 chars.


def test_purpose_follows_typed_state_instead_of_task_text():
    payload = sample()
    payload['goal']['statement'] = '字符串里包含中断、完成、恢复，不应改变职责'
    assert purpose_for(payload) == 'execute'
    assert purpose_for({**payload, 'dispatch_ready': True}) == 'dispatch'
    assert purpose_for({**payload, 'resume_brief': {'current_task': {'status': 'completed'}}}) == 'acceptance'
    assert purpose_for({**payload, 'goal': {**payload['goal'], 'stage': 'reconcile'}}) == 'reconcile'
    assert purpose_for({**payload, 'current_node': None}) == 'plan'
    assert purpose_for({**payload, 'current_node': None, 'plan': [{'status': 'completed'}]}) == 'goal_acceptance'
