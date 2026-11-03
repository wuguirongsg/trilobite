import pytest

from tlb_agent.core.companion_b import BDecision
from tlb_agent.core.companion_management import ManagerDecision


def decision(**changes):
    return ManagerDecision(**dict(category='self_decided', topic='输入处理', decision='采用支持排队的单行输入',
                                  basis='现有任务支持串行队列', next_step='交A实现并测试', **changes))


@pytest.mark.parametrize('waiting_for', ['none', 'user', 'agent', 'evidence', 'environment', 'schedule'])
def test_wait_is_not_rejected_by_management_classification(waiting_for):
    choice = decision(waiting_for=waiting_for)
    assert BDecision(action='wait', management=choice).action == 'wait'


@pytest.mark.parametrize('changes', [dict(boundary='none', question='选择A还是B？'),
                                     dict(boundary='permissions', question='')])
def test_management_notes_do_not_block_an_answer_due_to_optional_classification(changes):
    data = decision().model_dump()
    data.update(category='needs_user', **changes)
    choice=ManagerDecision(**data)
    assert BDecision(action='reply_user',reply_user='我先核对现有授权并处理可执行部分',management=choice).action=='reply_user'


def test_permission_change_is_recommendation_not_automatic_authority():
    data = decision().model_dump()
    data.update(category='needs_user', boundary='permissions',
                decision='建议保持原审批档位；新增宿主权限另行申请', question='是否增加指定宿主访问权限？')
    choice = ManagerDecision(**data)
    assert BDecision(action='wait',management=choice).action=='wait'
    # These are notes, not a Host approval or an executable policy update.
    assert 'approval' not in choice.model_dump() and 'policy_version' not in choice.model_dump()
