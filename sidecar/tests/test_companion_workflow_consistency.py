import asyncio
import pytest

from test_companion_timely_dispatch import env, plan
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.models import ChatRequest


def channel_for(env, node, turn, tools=None):
    controller, runtime, initial, _ = env
    goal = runtime.store.goal(initial['goal_id'])
    node = next(n for n in runtime.store.nodes(goal['goal_id']) if n['node_id'] == node['node_id'])
    req = ChatRequest(session_id=conversation_id(goal['goal_id']), messages=[], run_id=turn, turn_id=turn)
    goal = runtime.store.begin(goal['goal_id'], goal['version'], node['node_id'], req.run_id)
    payload = runtime.context_payload(goal, node, [])
    channel = runtime.dispatch_channel(req, goal, node, [], payload, tools or [])
    scope = GoalExecution(runtime.store.db_path, goal['goal_id'], goal['phase_id'], req.run_id,
                          node['node_id'], goal_version=goal['version'])
    return channel, scope


def post(channel, scope, **kwargs):
    async def send():
        with bind_execution(scope):
            return await channel.post('执行当前节点并回报证据', 'project-1', **kwargs)
    return asyncio.run(send())


def test_completed_a_requires_persisted_acceptance_before_another_dispatch(env):
    controller, runtime, goal, kicked = env
    node = plan(env, project_id='project-1')
    channel, scope = channel_for(env, node, 'first')
    first = post(channel, scope, recovery_verified=False)
    with runtime.store.connect() as conn:
        conn.execute("UPDATE companion_tasks SET status='completed' WHERE task_id=?", (first['task_id'],))
    runtime.reconcile()
    channel, scope = channel_for(env, node, 'later-turn')
    # A 已交回结果但未核验时不再抛错：先转验收，不重复派 A。
    post(channel, scope, recovery_verified=False)
    assert len(controller.messages.recent_tasks(conversation_id(goal['goal_id']))) == 1
    assert len(kicked) == 1


@pytest.mark.parametrize('legacy', [False, True])
@pytest.mark.parametrize('status', ['blocked', 'interrupted'])
def test_failed_attempt_can_continue_without_a_checkbox_and_records_its_parent(env, legacy, status):
    controller, runtime, goal, _ = env
    node = plan(env, project_id='project-1')
    channel, scope = channel_for(env, node, 'first')
    first = post(channel, scope, recovery_verified=False)
    with runtime.store.connect() as conn:
        conn.execute("UPDATE companion_tasks SET status=? WHERE task_id=?", (status,first['task_id']))
        if legacy:
            conn.execute('DELETE FROM companion_task_attempts')
    runtime.reconcile()
    channel, scope = channel_for(env, node, 'retry', [{'ok': True, 'name': 'read_file', 'evidence_id': 'current-check'}])
    second = post(channel, scope, recovery_verified=False)
    assert post(channel,scope,recovery_verified=False)['task_id']==second['task_id']
    assert first['task_id'] != second['task_id']
    with runtime.store.connect() as conn:
        attempt = conn.execute('SELECT * FROM companion_task_attempts WHERE task_id=?', (second['task_id'],)).fetchone()
    assert attempt['attempt'] == 2 and attempt['previous_task_id'] == first['task_id']


def test_completed_a_can_be_explicitly_rejected_with_current_proof_before_a_repair(env):
    controller, runtime, goal, _ = env
    node = plan(env, project_id='project-1')
    channel, scope = channel_for(env, node, 'first')
    first = post(channel, scope, recovery_verified=False)
    with runtime.store.connect() as conn:
        conn.execute("UPDATE companion_tasks SET status='completed' WHERE task_id=?", (first['task_id'],))
    runtime.reconcile()
    tools = [{'ok': True, 'name': 'read_file', 'evidence_id': 'current-check', 'output': '已核对当前文件'},
             {'ok': False, 'name': 'shell_exec', 'evidence_id': 'failed-test', 'output': 'pytest: 1 failed'}]
    channel, scope = channel_for(env, node, 'explicit-rejection', tools)
    second = post(channel, scope, recovery_verified=False, retry_reason='当前pytest失败，验收未通过，修复该失败后再交回')
    assert second['task_id'] != first['task_id']
    with runtime.store.connect() as conn:
        rejection = conn.execute("SELECT * FROM companion_goal_evaluations WHERE kind='acceptance_rejected'").fetchone()
    assert rejection['run_id'] == 'explicit-rejection' and 'failed-test' in rejection['evidence_json']


def test_instruction_write_failure_rolls_back_task_link_and_attempt_then_retry_reuses_identity(env, monkeypatch):
    controller, runtime, goal, kicked = env
    node = plan(env, project_id='project-1')
    channel, scope = channel_for(env, node, 'atomic')
    original = controller.messages.append_agent
    issued = []
    from tlb_agent.core import host_client
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', lambda cid, tid, pid:
                        issued.append(tid) or {'projectId': pid, 'version': 1})
    def fail_message(**kwargs):
        if kwargs['channel'] == 'a_b':
            raise RuntimeError('injected instruction write failure')
        return original(**kwargs)
    monkeypatch.setattr(controller.messages, 'append_agent', fail_message)
    with pytest.raises(RuntimeError, match='injected'):
        post(channel, scope, recovery_verified=False)
    assert controller.messages.recent_tasks(conversation_id(goal['goal_id'])) == []
    assert runtime.store.nodes(goal['goal_id'])[0]['task_id'] is None and kicked == []
    with runtime.store.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM companion_task_attempts').fetchone()[0] == 0
    monkeypatch.setattr(controller.messages, 'append_agent', original)
    receipt = post(channel, scope, recovery_verified=False)
    assert issued == [receipt['task_id'], receipt['task_id']]
    assert len(kicked) == 1


def test_node_changes_during_host_grant_cannot_publish_a_task(env, monkeypatch):
    controller, runtime, goal, _ = env
    node = plan(env, project_id='project-1')
    channel, scope = channel_for(env, node, 'racing-grant')
    from tlb_agent.core import host_client
    def grant(cid, tid, pid):
        runtime.store.finish_node(node['node_id'], 'completed', '另一路已核验', [])
        return {'projectId': pid, 'version': 1}
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', grant)
    with pytest.raises(ValueError, match='goal_control_changed'):
        post(channel, scope, recovery_verified=False)
    assert controller.messages.recent_tasks(conversation_id(goal['goal_id'])) == []
    assert runtime.store.nodes(goal['goal_id'])[0]['status'] == 'completed'


def test_dispatch_tool_rejects_a_different_node_identity(env):
    from tlb_agent.core.companion_dispatch import bind_dispatch
    from tlb_agent.tools.companion_tasks import build_companion_task_tools
    controller, runtime, goal, _ = env
    node = plan(env, project_id='project-1')
    channel, scope = channel_for(env, node, 'wrong-node')
    async def send():
        with bind_execution(scope), bind_dispatch(channel):
            tool = next(t for t in build_companion_task_tools(conversation_id(goal['goal_id'])) if t.name == 'companion_task_dispatch')
            with pytest.raises(ValueError, match='goal_dispatch_node_mismatch'):
                await tool.ainvoke({'node_id': 'another-step', 'message': '做另一项工作', 'project_id': 'project-1'})
    asyncio.run(send())
    assert controller.messages.recent_tasks(conversation_id(goal['goal_id'])) == []



def test_context_payload_carries_goal_overview(env):
    """自主循环的宏观视野必须真的进 payload。

    ``_context_envelope`` 只服务会话式路径；自主循环走 ``context_payload``。
    只改前者会让「开视野」在真正需要它的地方完全不生效。
    """
    controller, runtime, initial, _ = env
    goal = runtime.store.goal(initial['goal_id'])
    node = next(iter(runtime.store.nodes(goal['goal_id'])), None)
    payload = runtime.context_payload(goal, node, [])

    assert 'goal_overview' in payload
    overview = payload['goal_overview']
    assert overview, "议程不应为空"
    current = [g for g in overview if g['is_current']]
    assert len(current) == 1 and current[0]['goal_id'] == goal['goal_id']
    for item in overview:
        assert "priority" in item and "state" in item and "cost" in item


def test_review_context_drops_goal_overview(env):
    """复审只看当前契约：跨目标全景不进复审上下文。

    这不是遗漏——复审要判断的是「这个节点的证据够不够」，别的目标的优先级
    与成本对它没有信息增益，带进去只会稀释证据窗口。
    """
    from tlb_agent.core.companion_review_context import review_context
    controller, runtime, initial, _ = env
    goal = runtime.store.goal(initial['goal_id'])
    node = next(iter(runtime.store.nodes(goal['goal_id'])), None)
    payload = runtime.context_payload(goal, node, [])

    assert 'goal_overview' in payload
    assert 'goal_overview' not in review_context(payload)
