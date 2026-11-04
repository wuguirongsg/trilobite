import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from tlb_agent.core import companion_autonomy, companion_goal_runtime, companion_routes, host_client
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.companion_a import CompanionAProcessor
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_capacity import check_read_only, goal_capacity, save_settings, settings
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_procedures import DEFAULT_PROCEDURE


def setup(path, count=8):
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(CompanionDesireStore(path), messages)
    runtime = controller.goal_runtime
    goal = runtime.store.save_user(start_enabled=True, statement='并行核对独立资料', success_signal='各来源有真实证据')
    runtime.procedures.publish(goal['goal_id'], goal['phase_id'], {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'},
        expected_revision=0, reason='测试方法', request_key='method')
    for start in range(0, count, 8):
        runtime.store.add_plan(goal['goal_id'], goal['version'], [{'key': str(i), 'title': f'核对来源{i}',
            'success_signal': f'来源{i}的证据', 'project_id': 'p1', 'access_mode': 'read_only'}
            for i in range(start, min(count, start + 8))], [], '独立来源', set())
    return controller, runtime, goal


def enqueue(runtime, goal, node, index):
    tid, cid = f'task-{index}', conversation_id(goal['goal_id'])
    runtime.store.begin(goal['goal_id'], goal['version'], node['node_id'], f'begin-{index}')
    runtime.controller.messages.create_task(task_id=tid, conversation_id=cid, objective=node['title'],
        success_signal=node['success_signal'], project_id=node['project_id'], binding_version=1,
        origin='desire', desire_id=goal['goal_id'], goal_source='user', access_mode=node['access_mode'])
    runtime.store.link_task(goal, node['node_id'], tid)
    runtime.controller.messages.append_agent(conversation_id=cid, task_id=tid, channel='a_b', sender='agent_b',
        kind='task', content=node['title'], idempotency_key=tid)
    return tid


def claim_any(messages):
    return next((task for tid in messages.pending_a_tasks() if (task := messages.claim_a_task(tid))), None)


@pytest.mark.parametrize('limit', [1, 2, 3, 4, 5, 6, 9])
def test_atomic_capacity_is_per_goal_with_same_workspace_readers(tmp_path, limit):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', limit + 2)
    save_settings(runtime.store, limit)
    for i, node in enumerate(runtime.store.nodes(goal['goal_id'])):
        enqueue(runtime, goal, node, i)
    with ThreadPoolExecutor(max_workers=limit + 2) as pool:
        admitted = list(pool.map(lambda _: claim_any(CompanionMessageStore(ctrl.messages.db_path)), range(limit + 2)))
    assert len([task for task in admitted if task]) == limit
    with runtime.store.connect() as conn:
        capacity = goal_capacity(conn, goal['goal_id'])
    assert capacity['running'] == limit and capacity['queued'] == 2
    assert capacity['available'] == 0 and capacity['waiting_reasons'] == ['capacity']
    assert settings_from_reopen(runtime)['max_parallel_a_per_goal'] == limit


def settings_from_reopen(runtime):
    with type(runtime.store)(runtime.store.db_path).connect() as conn:
        return settings(conn)


def test_default_six_and_lowering_does_not_cancel_or_admit_until_below_limit(tmp_path):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db')
    assert settings_from_reopen(runtime) == {'max_parallel_a_per_goal': 6}
    tids = [enqueue(runtime, goal, node, i) for i, node in enumerate(runtime.store.nodes(goal['goal_id']))]
    assert all(claim_any(ctrl.messages) for _ in range(6))
    save_settings(runtime.store, 3)
    assert claim_any(ctrl.messages) is None
    cid = conversation_id(goal['goal_id'])
    assert all(runtime.task(tid)['status'] == 'running' for tid in tids[:6])
    ctrl.messages.set_task_status(cid, tids[0], 'pausing', allowed=('running',))
    assert claim_any(ctrl.messages) is None  # A stopping worker still owns its slot.
    for tid in tids[:3]:
        ctrl.messages.set_task_status(cid, tid, 'completed', allowed=('running', 'pausing'))
    assert claim_any(ctrl.messages) is None  # Exactly three remain.
    ctrl.messages.set_task_status(cid, tids[3], 'completed', allowed=('running',))
    assert claim_any(ctrl.messages)
    save_settings(runtime.store, 6)
    assert claim_any(ctrl.messages)


def test_other_goal_has_its_own_limit_and_readers_do_not_overlap_a_writer(tmp_path):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 3)
    save_settings(runtime.store, 1)
    first = enqueue(runtime, goal, runtime.store.nodes(goal['goal_id'])[0], 0)
    assert ctrl.messages.claim_a_task(first)
    other = runtime.store.save_user(start_enabled=True, statement='另一目标', success_signal='证据')
    nodes = runtime.store.add_plan(other['goal_id'], other['version'], [
        {'key': 'read', 'title': '只读调查', 'success_signal': '证据', 'project_id': 'p1', 'access_mode': 'read_only'},
        {'key': 'write', 'title': '写入', 'success_signal': '文件', 'project_id': 'p1'}], [], '拆解', set())
    second = enqueue(runtime, other, nodes[0], 9)
    writer = enqueue(runtime, other, nodes[1], 10)
    assert ctrl.messages.claim_a_task(second)  # No hidden global two/one-goal mutex.
    assert ctrl.messages.claim_a_task(writer) is None
    ctrl.messages.set_task_status(conversation_id(other['goal_id']), second, 'completed', allowed=('running',))
    assert ctrl.messages.claim_a_task(writer) is None  # The other goal still reads p1.
    ctrl.messages.set_task_status(conversation_id(goal['goal_id']), first, 'completed', allowed=('running',))
    assert ctrl.messages.claim_a_task(writer)
    assert runtime.store.snapshot()['a_concurrency_scope'] == 'per_goal'


@pytest.mark.parametrize('value', [0, -1, 1.5, True, '6', None])
def test_setting_rejects_invalid_values_without_silently_clamping(tmp_path, value):
    _, runtime, _ = setup(tmp_path / 'runs.db', 0)
    with pytest.raises(ValueError):
        save_settings(runtime.store, value)
    with pytest.raises(ValidationError):
        companion_routes.HostRuntimeSettings(max_parallel_a_per_goal=value)
    assert settings_from_reopen(runtime) == {'max_parallel_a_per_goal': 6}


def test_settings_are_host_only_and_never_resume_a_stopped_goal(tmp_path, monkeypatch):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 0)
    runtime.store.control(goal['goal_id'], goal['version'], 'pause')
    monkeypatch.setenv('TLB_HOST_TOKEN', 'host')
    monkeypatch.setattr(companion_routes, 'get_companion_message_store', lambda: ctrl.messages)
    wakes = []
    monkeypatch.setattr(companion_autonomy, 'get_companion_autonomy_controller', lambda: SimpleNamespace(wake=lambda: wakes.append(1)))
    for token in [None, 'wrong']:
        with pytest.raises(HTTPException) as error:
            companion_routes.get_runtime_settings(token)
        assert error.value.status_code == 403
    assert companion_routes.get_runtime_settings('host')['max_parallel_a_per_goal'] == 6
    asyncio.run(companion_routes.set_runtime_settings(companion_routes.HostRuntimeSettings(max_parallel_a_per_goal=9), 'host'))
    assert settings_from_reopen(runtime)['max_parallel_a_per_goal'] == 9 and wakes == [1]
    assert runtime.store.goal(goal['goal_id'])['status'] == 'paused'


def test_read_only_task_cannot_mutate_or_escape_through_general_tools(tmp_path):
    _, runtime, goal = setup(tmp_path / 'runs.db', 1)
    tid = enqueue(runtime, goal, runtime.store.nodes(goal['goal_id'])[0], 0)
    with runtime.store.connect() as conn:
        check_read_only(conn, tid, 'read_file')
        for tool in ['write_file', 'shell_exec', 'python_exec', 'research_agent', 'browser', 'device_control', 'new_unknown_tool']:
            with pytest.raises(ValueError, match='read_only_task_tool_denied'):
                check_read_only(conn, tid, tool)


def test_restart_preserves_modes_and_never_replays_running_workers(tmp_path, monkeypatch):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 2)
    tids = [enqueue(runtime, goal, node, i) for i, node in enumerate(runtime.store.nodes(goal['goal_id']))]
    assert all(claim_any(ctrl.messages) for _ in tids)
    reopened = CompanionMessageStore(ctrl.messages.db_path)
    processor, kicked = CompanionAProcessor(reopened), []
    monkeypatch.setattr(processor, 'kick', kicked.append)
    processor.recover_pending()
    assert kicked == []
    tasks = [reopened.task_for_conversation(conversation_id(goal['goal_id']), tid) for tid in tids]
    assert all(t['access_mode'] == 'read_only' and t['status'] == 'interrupted' for t in tasks)
    assert runtime.store.goal(goal['goal_id'])['status'] == 'active'
    runtime.reconcile()
    assert all(n['status'] == 'evaluating' for n in runtime.store.nodes(goal['goal_id']))


def test_legacy_mode_migration_is_serialized_and_preserves_history(tmp_path):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 1)
    tid = enqueue(runtime, goal, runtime.store.nodes(goal['goal_id'])[0], 0)
    with runtime.store.connect() as conn:
        conn.execute('ALTER TABLE companion_tasks DROP COLUMN access_mode')
        conn.execute('ALTER TABLE companion_goal_nodes DROP COLUMN access_mode')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: CompanionMessageStore(ctrl.messages.db_path), range(8)))
    assert runtime.task(tid)['access_mode'] == 'exclusive'
    node = runtime.store.nodes(goal['goal_id'])[0]
    assert node['task_id'] == tid and node['access_mode'] == 'exclusive'
    assert settings_from_reopen(runtime)['max_parallel_a_per_goal'] == 6


def test_one_user_paused_branch_does_not_block_independent_work(tmp_path):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 3)
    nodes = runtime.store.nodes(goal['goal_id'])
    tid = enqueue(runtime, goal, nodes[0], 0)
    assert ctrl.messages.claim_a_task(tid)
    ctrl.messages.pause_task(conversation_id(goal['goal_id']), tid)
    assert runtime.user_paused_task(goal, nodes[0])
    assert runtime.user_paused_task(goal, nodes[1]) is None
    assert runtime.store.ready_node(goal['goal_id'])['node_id'] == nodes[1]['node_id']


def test_b_failure_settles_its_own_node_instead_of_another_running_a(tmp_path, monkeypatch):
    _, runtime, goal = setup(tmp_path / 'runs.db', 2)
    nodes = runtime.store.nodes(goal['goal_id'])
    enqueue(runtime, goal, nodes[0], 0)
    assert runtime.store.note_pending_run(goal['goal_id'], goal['version'], 'failed-b')
    runtime.store.begin(goal['goal_id'], goal['version'], nodes[1]['node_id'], 'failed-b')
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: SimpleNamespace(get_run=lambda _: SimpleNamespace(status='failed')))
    runtime.settle_finished_runs()
    current = runtime.store.nodes(goal['goal_id'])
    assert current[0]['status'] == 'running' and current[0]['attempts'] == 0
    assert current[1]['status'] == 'waiting' and current[1]['attempts'] == 1


def test_dependencies_unlock_only_after_b_accepts_each_out_of_order_result(tmp_path):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 2)
    nodes = runtime.store.nodes(goal['goal_id'])
    all_nodes = runtime.store.add_plan(goal['goal_id'], goal['version'], [{'key': 'join', 'title': '汇总结果',
        'success_signal': '两份来源已核验', 'depends_on': [n['node_id'] for n in nodes]}], [], '汇合', set())
    tids = [enqueue(runtime, goal, n, i) for i, n in enumerate(nodes)]
    assert all(claim_any(ctrl.messages) for _ in tids)
    for index in [1, 0]:
        ctrl.messages.set_task_status(conversation_id(goal['goal_id']), tids[index], 'completed', allowed=('running',))
        runtime.reconcile()
        assert all_nodes[-1]['node_id'] not in [n['node_id'] for n in runtime.store.ready_nodes(goal['goal_id'])]
        node = next(n for n in runtime.store.nodes(goal['goal_id']) if n['node_id'] == nodes[index]['node_id'])
        assert node['status'] == 'evaluating'
        req = SimpleNamespace(run_id=f'accept-{index}', session_id=conversation_id(goal['goal_id']))
        evidence = {'evidence_id': f'tool-{index}', 'ok': True, 'name': 'read_file'}
        asyncio.run(runtime.apply(req, runtime.store.goal(goal['goal_id']), node, [],
            {'evidence': [evidence], 'current_tools': []}, GoalCycleDecision(action='complete',
                reason='核对来源通过', public_update='已验收来源', evidence_refs=[evidence['evidence_id']])))
    assert runtime.store.ready_node(goal['goal_id'])['node_id'] == all_nodes[-1]['node_id']


def test_six_a_sessions_overlap_while_b_dispatches_one_independent_node_per_turn(tmp_path, monkeypatch):
    ctrl, runtime, goal = setup(tmp_path / 'runs.db', 6)
    supervisor = ChatRunSupervisor(ctrl.messages.db_path)
    processor = CompanionAProcessor(ctrl.messages)
    monkeypatch.setattr('tlb_agent.core.companion_messages.get_companion_message_store', lambda: ctrl.messages)
    for module in ['tlb_agent.core.chat_run_supervisor', 'tlb_agent.core.companion_a', 'tlb_agent.core.companion_goal_runtime']:
        monkeypatch.setattr(module + '.get_chat_supervisor', lambda: supervisor)
    monkeypatch.setattr('tlb_agent.core.companion_a.get_companion_a_processor', lambda: processor)
    monkeypatch.setattr('tlb_agent.core.companion_b.get_companion_b_processor', lambda: SimpleNamespace(kick=lambda _: None))
    monkeypatch.setattr(host_client, 'ensure_companion_goal_conversation', lambda gid, _: {'id': conversation_id(gid)})
    monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
    monkeypatch.setattr(host_client, 'issue_companion_task_scope', lambda _cid, _tid, pid: {'projectId': pid, 'version': 1})
    monkeypatch.setattr(host_client, 'get_companion_task_scope', lambda tid, _cid: {
        'projectId': 'p1', 'version': 1, 'scopeSessionId': 'task-scope:' + tid})
    monkeypatch.setenv('TLB_CHAT_MAX_CONCURRENCY', '8')  # Test task capacity separately from the provider pool.
    async def config(req):
        req._run_llm_config = {'provider': 'test', 'model': 'test', 'baseUrl': ''}
        return req._run_llm_config
    monkeypatch.setattr('tlb_agent.core.chat_run_supervisor.prepare_run_llm', config)
    calls = []
    async def decide(req):
        import json
        from test_companion_shared_react import invoke
        payload=json.loads(req.messages[0].content)
        calls.append(payload['current_node']['node_id'])
        async for event in invoke(req,'companion_task_dispatch',{'message':'只读核对当前来源并报告证据','project_id':'p1'}):
            yield event
    monkeypatch.setattr(companion_goal_runtime, 'observe_chat', decide)
    async def exercise():
        release, started_all = asyncio.Event(), asyncio.Event()
        started = set()
        async def worker(req):
            started.add(req.run_id)
            if len(started) == 6:
                started_all.set()
            await release.wait()
            yield {'type': 'token', 'content': '已完成测试来源读取'}
            yield {'type': 'done'}
        monkeypatch.setattr('tlb_agent.core.companion_a.observe_chat', worker)
        try:
            for _ in range(6):
                current = runtime.store.goal(goal['goal_id'])
                node = runtime.store.ready_node(goal['goal_id'])
                assert node is not None
                await runtime.cycle(current, node, [])
            await asyncio.wait_for(started_all.wait(), timeout=5)
            tasks = ctrl.messages.recent_tasks(conversation_id(goal['goal_id']))
            assert len(tasks) == 6 and all(t['status'] == 'running' for t in tasks)
            assert len(set(calls)) == 6
            assert runtime.store.ready_node(goal['goal_id']) is None
            before = runtime.context_reviews.snapshot(current, calls[-1])
            current_task = next(n['task_id'] for n in runtime.store.nodes(goal['goal_id']) if n['node_id'] == calls[-1])
            sibling = next(rid for rid in started if supervisor.get_run(rid).task_id != current_task)
            supervisor._store.append_event(sibling, {'type': 'tool_end', 'name': 'read_file', 'ok': True})
            # Separate workers making tool progress must not invalidate this B branch.
            runtime.context_reviews.assert_current(current, before)
        finally:
            release.set()
            await asyncio.gather(*list(processor._workers.values()), return_exceptions=True)
            await asyncio.gather(*list(runtime._settle_tasks), return_exceptions=True)
    chat_admission.reset()
    try:
        asyncio.run(exercise())
    finally:
        chat_admission.reset()
