import pytest

from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution, validate_execution


def test_semantic_revision_archives_contract_but_control_preserves_it(tmp_path):
    path = tmp_path / 'goals.db'
    store = CompanionGoalStore(path)
    goal = store.save_user(start_enabled=True, statement='旧方向', success_signal='旧标准')
    gid, phase = goal['goal_id'], goal['phase_id']
    node = store.add_plan(gid, 1, [{'key': 'x', 'title': '旧步骤', 'success_signal': '旧验证'}], [], '调查', set())[0]
    store.begin(gid, 1, node['node_id'], 'old-run')
    store.link_task(goal, node['node_id'], 'old-task')
    paused = store.control(gid, 1, 'pause')
    resumed = store.control(gid, paused['version'], 'resume')
    same = store.save_user(statement='旧方向', success_signal='旧标准', goal_id=gid, version=resumed['version'], priority=5)
    assert same['phase_id'] == phase
    changed = store.save_user(statement='新方向', success_signal='新标准', goal_id=gid, version=same['version'])
    assert changed['phase_id'] != phase and changed['last_run_id'] is None and changed['cycle_no'] == 0
    store.finish_node(node['node_id'], 'completed', '迟到的旧结果', ['old-tool'])
    store.defer(gid, '迟到的失败', phase_id=phase)
    assert store.goal(gid)['reason'] == '' and store.nodes(gid) == []
    assert not store.task_is_current('old-task')
    reopened = CompanionGoalStore(path)
    reopened.recover()
    saved = next(g for g in reopened.snapshot()['goals'] if g['goal_id'] == gid)
    assert saved['phase_history'][0]['snapshot']['goal']['statement'] == '旧方向'
    assert saved['phase_history'][0]['snapshot']['nodes'][0]['task_id'] == 'old-task'
    assert len(saved['phase_history']) == 1
    with bind_execution(GoalExecution(path, gid, phase, 'old-run')):
        with pytest.raises(ValueError, match='goal_phase_inactive'):
            validate_execution()


def test_terminal_goal_cannot_resume_and_its_late_receipts_do_not_change_nodes(tmp_path):
    store = CompanionGoalStore(tmp_path / 'goals.db')
    goal = store.save_user(start_enabled=True, statement='一个目标', success_signal='完成')
    node = store.add_plan(goal['goal_id'], 1, [{'key':'x','title':'调查','success_signal':'验证'}], [], '拆解', set())[0]
    store.control(goal['goal_id'], 1, 'end')
    store.finish_node(node['node_id'], 'completed', '迟到', [])
    assert store.nodes(goal['goal_id'])[0]['status'] == 'ready'
    with pytest.raises(ValueError, match='goal_is_terminal'):
        store.control(goal['goal_id'], 2, 'resume')
