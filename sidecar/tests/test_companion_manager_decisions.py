from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from tlb_agent.core.companion_b import BDecision
from tlb_agent.core.companion_management import ManagerDecision, routine_wait


def decision(**changes):
    return ManagerDecision(**dict(category='self_decided', topic='输入处理', decision='采用支持排队的单行输入',
                                  basis='现有任务支持串行队列', next_step='交A实现并测试', **changes))


@pytest.mark.parametrize('waiting_for', ['agent', 'evidence', 'environment', 'schedule'])
def test_legitimate_autonomous_wait_is_preserved(waiting_for):
    choice = decision(waiting_for=waiting_for)
    assert not routine_wait(SimpleNamespace(action='wait', management=choice))
    assert BDecision(action='wait', management=choice).action == 'wait'


@pytest.mark.parametrize('waiting_for', ['none', 'user'])
def test_ordinary_selected_option_cannot_become_user_prerequisite(waiting_for):
    choice = decision(waiting_for=waiting_for)
    assert routine_wait(SimpleNamespace(action='wait', management=choice))
    with pytest.raises(ValidationError, match='requires_reply_or_action'):
        BDecision(action='wait', management=choice)
    assert BDecision(action='reply_user', reply_user='我会实施并验证排队输入', management=choice).reply_user


@pytest.mark.parametrize('changes', [dict(boundary='none', question='选择A还是B？'),
                                     dict(boundary='permissions', question='')])
def test_escalation_requires_explicit_boundary_and_concrete_question(changes):
    data = decision().model_dump()
    data.update(category='needs_user', **changes)
    with pytest.raises(ValidationError, match='requires_real_boundary_and_question'):
        ManagerDecision(**data)


def test_permission_change_is_recommendation_not_automatic_authority():
    data = decision().model_dump()
    data.update(category='needs_user', boundary='permissions',
                decision='建议保持原审批档位；新增宿主权限另行申请', question='是否增加指定宿主访问权限？')
    choice = ManagerDecision(**data)
    assert choice.waiting_for == 'user'
    assert not routine_wait(SimpleNamespace(action='wait', management=choice))
    with pytest.raises(ValidationError, match='must_not_be_a_user_question'):
        ManagerDecision(**{**data, 'category': 'self_decided'})
    with pytest.raises(ValidationError, match='requires_concrete_choice'):
        ManagerDecision(**{**data, 'decision': '   '})
