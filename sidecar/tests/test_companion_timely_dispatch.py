import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_autonomy, companion_goal_runtime, host_client
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision, GoalStep
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE
from tlb_agent.core.models import ChatRequest
from tlb_agent.tools.companion_tasks import build_companion_task_tools


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / 'runs.db'
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    runtime = controller.goal_runtime
    goal = runtime.store.save_user(start_enabled=True, statement='实现终端客户端', success_signal='独立执行并验证')
    runtime.procedures.publish(goal['goal_id'], goal['phase_id'], {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'},
        expected_revision=0, reason='明确B分析、A执行、B验收', request_key='fixture')
    kicked = []
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', lambda _cid, _tid, pid: {'projectId': pid, 'version': 1})
    monkeypatch.setattr('tlb_agent.core.companion_a.get_companion_a_processor', lambda: SimpleNamespace(kick=kicked.append))
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: SimpleNamespace(companion_runs=lambda *_: [], events_after=lambda _: []))
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda _: {'kind': 'allow'})
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *_: None)
    from tlb_agent.core.companion_review import DispatchReview
    async def review(*_):
        return DispatchReview(action='dispatch', reason='已核对计划仍有效', public_update='复审后交A执行')
    monkeypatch.setattr(companion_autonomy, '_structured', review)
    return controller, runtime, goal, kicked


def plan(env, **extra):
    _, runtime, goal, _ = env
    return runtime.store.add_plan(goal['goal_id'], goal['version'],
        [{'key': 'client', 'title': '实现代码并运行测试', 'success_signal': '文件和测试证据完整', **extra}], [], '拆解', set())[0]


def cycle(env, node):
    _, runtime, goal, _ = env
    req = ChatRequest(session_id=conversation_id(goal['goal_id']), messages=[], origin='inner_b',
                      llm_override={'provider': 'ollama', 'model': 'test', 'baseUrl': 'http://localhost:11434/v1'})
    req.turn_id = req.run_id
    payload = {'goal': goal, 'current_node': node, 'evidence': runtime.evidence(goal, node, [])}
    async def run():
        return [e async for e in runtime.run_cycle(req, goal, node, [], payload)]
    return req, asyncio.run(run())


def test_ready_a_task_is_reviewed_once_then_sent_before_any_b_implementation(env, monkeypatch):
    controller, runtime, goal, kicked = env
    node = plan(env, project_id='project-1')
    async def forbidden(*_):
        raise AssertionError('A-owned execution must be handed off before B starts implementing')
        yield
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', forbidden)
    calls = []
    from tlb_agent.core.companion_review import DispatchReview
    async def review(*args):
        calls.append(args[2])
        assert args[4]['resume_brief']['current_task'] is None
        return DispatchReview(action='dispatch', reason='最新状态与计划一致', public_update='先复审再派发')
    monkeypatch.setattr(companion_autonomy, '_structured', review)
    _, events = cycle(env, node)
    owned = runtime.store.nodes(goal['goal_id'])[0]
    assert owned['task_id'] and owned['status'] == 'running'
    task = controller.messages.task_for_conversation(conversation_id(goal['goal_id']), owned['task_id'])
    assert task['status'] == 'queued' and task['project_id'] == 'project-1'
    assert kicked == [owned['task_id']]
    assert any(e.get('action') == 'delegate_a' for e in events)
    assert events[-1]['type'] == 'done'
    assert runtime.store.goal(goal['goal_id'])['status'] == 'active'
    assert calls == [DispatchReview]


def test_b_can_investigate_then_send_during_react_and_never_reaches_late_edits(env, monkeypatch):
    from tlb_agent.agents.research_agent import _invoke_tool_with_parent_policy
    from tlb_agent.core.companion_dispatch import current_dispatch
    controller, runtime, goal, kicked = env
    node = plan(env)  # Project must first be confirmed in B's investigation.
    calls = []
    async def observe(req):
        try:
            calls.append('investigate')
            yield {'type': 'tool_end', 'name': 'inspect_project', 'ok': True, 'output': '已确认项目'}
            tool = next(t for t in build_companion_task_tools(req.session_id) if t.name == 'companion_task_dispatch')
            output = await _invoke_tool_with_parent_policy(tool,
                {'message': '实现当前客户端；回报文件与测试结果', 'project_id': 'project-1'}, session_id=req.session_id)
            receipt = json.loads(output)
            assert receipt['task_id'] in kicked
            assert current_dispatch().receipt
            yield {'type': 'tool_end', 'name': tool.name, 'ok': True, 'output': output}
            calls.append('late_b_edit')
            raise AssertionError('The round must end after the durable message handoff')
        finally:
            calls.append('closed')
    async def no_second_decision(*_):
        raise AssertionError('Already sent: do not dispatch or replan a second time at round end')
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    monkeypatch.setattr(companion_autonomy, '_structured', no_second_decision)
    req, events = cycle(env, node)
    assert calls == ['investigate', 'closed']
    assert req._companion_handoff_completed
    assert len(kicked) == 1
    assert any(e.get('name') == 'companion_task_dispatch' for e in events)
    assert len(controller.messages.recent_tasks(req.session_id)) == 1
    assert runtime.store.nodes(goal['goal_id'])[0]['task_id'] == kicked[0]


def test_b_owned_work_retains_react_and_requires_an_explanation(env, monkeypatch):
    _, runtime, goal, kicked = env
    with pytest.raises(ValueError):
        GoalStep(key='b', title='核验', success_signal='真实证据', executor='b')
    with pytest.raises(ValueError):
        plan(env, executor='b')
    node = plan(env, project_id='project-1', executor='b', executor_reason='B核对验收证据')
    seen = []
    async def observe(req):
        seen.append(req)
        yield {'type': 'tool_end', 'name': 'read_file', 'ok': True, 'output': '实际证据'}
        yield {'type': 'done'}
    async def decide(_sid, _cfg, _schema, _guide, payload):
        return GoalCycleDecision(action='complete', reason='核验通过', public_update='已核验',
                                 evidence_refs=[payload['current_tools'][0]['evidence_id']])
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe)
    monkeypatch.setattr(companion_autonomy, '_structured', decide)
    cycle(env, node)
    assert seen and kicked == []
    assert runtime.store.nodes(goal['goal_id'])[0]['status'] == 'completed'


def test_stop_during_host_scope_issue_never_creates_or_kicks_a(env, monkeypatch):
    controller, runtime, goal, kicked = env
    node = plan(env, project_id='project-1')
    def issue(*_):
        runtime.store.control(goal['goal_id'], goal['version'], 'pause')
        return {'projectId': 'project-1', 'version': 1}
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', issue)
    _, events = cycle(env, node)
    assert kicked == [] and controller.messages.recent_tasks(conversation_id(goal['goal_id'])) == []
    assert events[-1]['type'] == 'done'
    assert runtime.store.goal(goal['goal_id'])['status'] == 'paused'


@pytest.mark.parametrize('change', ['policy', 'procedure', 'phase'])
def test_changed_contract_during_scope_issue_prevents_a_dispatch(env, monkeypatch, change):
    from tlb_agent.core.companion_goal_policy import GoalPolicyStore
    controller, runtime, goal, kicked = env
    node = plan(env, project_id='project-1')
    def issue(*_):
        if change == 'policy':
            policies = GoalPolicyStore(runtime.store.db_path)
            policy = policies.get(goal['goal_id'])
            version = policy.pop('version')
            policies.save(goal['goal_id'], version, {**policy, 'file_write': 'deny'})
        elif change == 'procedure':
            method = runtime.procedures.current(goal['goal_id'], goal['phase_id'])
            runtime.procedures.publish(goal['goal_id'], goal['phase_id'],
                {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once', 'approach': '用户改为先核对来源再执行'},
                expected_revision=method['revision'], reason='用户调整流程', request_key='updated')
        else:
            runtime.store.save_user(goal_id=goal['goal_id'], version=goal['version'],
                statement='替换后的目标', success_signal='新的完成标准')
        return {'projectId': 'project-1', 'version': 1}
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', issue)
    _, events = cycle(env, node)
    assert kicked == [] and controller.messages.recent_tasks(conversation_id(goal['goal_id'])) == []
    assert events[-1]['type'] == 'done'


def test_dispatch_channel_cannot_be_used_by_chat_a_or_a_different_phase(env):
    from tlb_agent.core.companion_dispatch import DispatchChannel, bind_dispatch
    _, runtime, goal, _ = env
    node = plan(env)
    sent = []
    async def send(*args):
        sent.append(args)
        return {'task_id': 'one'}
    channel = DispatchChannel(goal['goal_id'], goal['phase_id'], node['node_id'], 'run', runtime.store.db_path, send)
    scope = GoalExecution(runtime.store.db_path, goal['goal_id'], goal['phase_id'], 'run', node['node_id'])
    with bind_dispatch(channel), bind_execution(None):
        assert 'companion_task_dispatch' not in {t.name for t in build_companion_task_tools(conversation_id(goal['goal_id']))}
        with pytest.raises(ValueError, match='scope_required'):
            asyncio.run(channel.post('execute', None, False))
    with bind_execution(scope):
        assert asyncio.run(channel.post('execute', None, False)) == {'task_id': 'one'}
        assert asyncio.run(channel.post('execute', None, False)) == {'task_id': 'one'}
        with pytest.raises(ValueError, match='already_handed_off'):
            asyncio.run(channel.post('different', None, False))
    assert len(sent) == 1
    with bind_execution(replace(scope, phase_id='another')):
        with pytest.raises(ValueError):
            asyncio.run(channel.post('execute', None, False))
    with bind_execution(replace(scope, run_id='new-run')):
        with pytest.raises(ValueError, match='scope_required'):
            asyncio.run(channel.post('execute', None, False))
    with bind_dispatch(channel), bind_execution(replace(scope, task_id='a')):
        assert build_companion_task_tools(conversation_id(goal['goal_id'])) == []


def test_real_react_dispatch_is_a_single_message_boundary_before_later_b_writes(env, monkeypatch, tmp_path):
    from langchain_core.messages import AIMessage
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core.chat_observer import observe_chat
    from tlb_agent.tools.files import write_file
    _, runtime, goal, kicked = env
    node = plan(env)
    monkeypatch.setenv('TLB_REFLECTION_BEFORE_SAVE', 'false')
    monkeypatch.setattr(agent, '_get_model_tier', lambda: 'full')
    monkeypatch.setattr(agent, '_memory_prompt_blocks', lambda *a: '')
    def resolve(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), 'default', False, ''
    monkeypatch.setattr(agent, '_resolve_run_workspace', resolve)
    monkeypatch.setattr(agent, '_build_tools', lambda session_id, *a, **kw: [write_file, *build_companion_task_tools(session_id)])
    class Model:
        def bind_tools(self, tools, **kwargs):
            assert {'write_file', 'companion_task_dispatch'} <= {t.name for t in tools}
            return self
        async def astream(self, *_):
            raise AssertionError('handoff must close the loop before another model/final inference')
            yield
    monkeypatch.setattr(agent, 'get_llm', lambda *a, **kw: Model())
    selected = []
    async def choose(*_):
        count = len(selected)
        selected.append(count)
        dispatch = {'name': 'companion_task_dispatch', 'args': {'message': '独立实现并测试当前任务', 'project_id': 'project-1'}, 'id': f'send-{count}'}
        calls = [dispatch]
        if count == 0:
            calls.append({'name': 'write_file', 'args': {'path': 'must-not-write.py', 'content': 'wrong'}, 'id': 'wrong-write'})
        assert count < 2, 'no follow-up B tool loop after handoff'
        yield {'type': '__message__', 'message': AIMessage(content='', tool_calls=calls)}
    monkeypatch.setattr(agent, '_astream_message_with_thought', choose)
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', observe_chat)
    async def no_second_decision(*_):
        raise AssertionError('do not make another end-of-round delegation decision')
    monkeypatch.setattr(companion_autonomy, '_structured', no_second_decision)
    _, events = cycle(env, node)
    assert len(selected) == 2 and len(kicked) == 1
    assert not (tmp_path / 'must-not-write.py').exists()
    assert any(e.get('name') == 'companion_task_dispatch' and e.get('ok') is True for e in events)
    assert any(e.get('name') == 'write_file' and e.get('ok') is False for e in events)


def test_old_node_schema_migrates_once_and_preserves_goal_control_and_history(env):
    from concurrent.futures import ThreadPoolExecutor
    from tlb_agent.core.companion_goals import CompanionGoalStore
    _, runtime, goal, _ = env
    node = plan(env, project_id='project-1')
    with runtime.store.connect() as conn:
        conn.execute('ALTER TABLE companion_goal_nodes DROP COLUMN executor')
        conn.execute('ALTER TABLE companion_goal_nodes DROP COLUMN executor_reason')
    def reopen(_):
        store = CompanionGoalStore(runtime.store.db_path)
        return store.goal(goal['goal_id']), store.nodes(goal['goal_id'])[0]
    with ThreadPoolExecutor(max_workers=4) as pool:
        values = list(pool.map(reopen, range(8)))
    for actual_goal, actual_node in values:
        assert actual_goal['status'] == goal['status'] and actual_goal['phase_id'] == goal['phase_id']
        assert actual_node['node_id'] == node['node_id'] and actual_node['executor'] == 'a'
        assert actual_node['executor_reason'] == ''


def test_concurrent_message_retries_share_one_dispatch_receipt(env):
    from tlb_agent.core.companion_dispatch import DispatchChannel
    _, runtime, goal, _ = env
    node = plan(env)
    sent = []
    async def send(*args):
        sent.append(args)
        await asyncio.sleep(0)
        return {'task_id': 'one'}
    channel = DispatchChannel(goal['goal_id'], goal['phase_id'], node['node_id'], 'run', runtime.store.db_path, send)
    scope = GoalExecution(runtime.store.db_path, goal['goal_id'], goal['phase_id'], 'run', node['node_id'])
    async def run():
        with bind_execution(scope):
            return await asyncio.gather(*(channel.post('execute', None, False) for _ in range(4)))
    assert asyncio.run(run()) == [{'task_id': 'one'}] * 4
    assert len(sent) == 1
