import asyncio
from dataclasses import replace
import threading
import time
from types import SimpleNamespace

import pytest
from langchain_core.tools import tool

from tlb_agent.core import host_client, companion_routes, companion_a
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunStore, ChatRunRecord, ChatRunSupervisor
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_execution import TaskExecution, bind_task_execution, invoke_owned_tool, cancel_goal_runs
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution, validate_execution
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatRequest


@pytest.fixture
def env(tmp_path):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    goals = CompanionGoalStore(messages.db_path)
    desires = CompanionDesireStore(messages.db_path)
    desires.control('resume')
    messages.create_task(task_id='a', conversation_id='companion:one', objective='调查', success_signal='实测',
        project_id=None, binding_version=None)
    messages.set_task_status('companion:one', 'a', 'running', allowed=('queued',))
    runs = ChatRunStore(messages.db_path)
    runs.create_run(ChatRunRecord('run-a', 'companion:one', 'a:message:r1', 'running', time.time(),
        lane_kind='companion_a', lane_id='a', task_id='a'))
    return messages, goals, desires, runs


def task_scope(env):
    return TaskExecution(env[0].db_path, 'companion:one', 'a', 1, 'run-a')


def test_pause_resume_and_restart_cannot_reactivate_old_a_tool_context(env):
    messages, _, _, _ = env
    with bind_task_execution(task_scope(env)):
        validate_execution()
        paused = messages.pause_task('companion:one', 'a')
        assert paused['revision'] == 2 and paused['status'] == 'pausing'
        messages.set_task_status('companion:one', 'a', 'paused', allowed=('pausing',))
        CompanionMessageStore(messages.db_path).resume_task('companion:one', 'a')
        messages.set_task_status('companion:one', 'a', 'running', allowed=('queued',))
        with pytest.raises(ValueError, match='companion_task_control_changed'):
            validate_execution()


def test_global_and_goal_controls_revoke_old_scope_even_after_quick_resume(env):
    messages, goals, desires, _ = env
    goal = goals.save_user(start_enabled=True, statement='研究', success_signal='实测')
    scope = GoalExecution(messages.db_path, goal['goal_id'], goal['phase_id'], 'b',
        goal_version=goal['version'], control_version=desires.state()['control_version'])
    with bind_execution(scope):
        validate_execution()
        desires.control('pause')
        desires.control('resume')
        with pytest.raises(ValueError, match='goal_control_changed'):
            validate_execution()
    scope = replace(scope, control_version=desires.state()['control_version'])
    with bind_execution(scope):
        validate_execution()
        paused = goals.control(goal['goal_id'], goal['version'], 'pause')
        goals.control(goal['goal_id'], paused['version'], 'resume')
        with pytest.raises(ValueError, match='goal_control_changed'):
            validate_execution()


def test_approval_return_after_pause_does_not_execute_tool(env, monkeypatch):
    from tlb_agent.agents import research_agent
    from tlb_agent.core.approval import ApprovalDecision
    messages, _, _, _ = env
    calls = []
    @tool
    def local_write(value: str) -> str:
        """Write a local test value."""
        calls.append(value)
        return value
    monkeypatch.setattr(research_agent, '_tool_needs_auth', lambda *args: True)
    monkeypatch.setattr(research_agent, '_register_approved_tool_scope', lambda *args: None)
    async def review(*args, **kwargs):
        messages.pause_task('companion:one', 'a')
        return ApprovalDecision('allow', 'approved late', 'user')
    monkeypatch.setattr(research_agent.approval_policy, 'decide', review)
    with bind_task_execution(task_scope(env)):
        with pytest.raises(ValueError, match='companion_task_control_changed'):
            asyncio.run(research_agent._invoke_tool_with_parent_policy(local_write, {'value': 'no'}, session_id='companion:one'))
    assert calls == []


def test_stop_drains_real_sync_write_and_records_result_before_releasing_owner(env, tmp_path):
    messages, _, _, runs = env
    entered, release = threading.Event(), threading.Event()
    target = tmp_path / 'effect.txt'
    @tool
    def controlled_write() -> str:
        """A controlled synchronous file mutation for cancellation testing."""
        entered.set()
        assert release.wait(3)
        target.write_text('committed')
        return 'wrote effect.txt'
    async def exercise():
        with bind_task_execution(task_scope(env)):
            operation = asyncio.create_task(invoke_owned_tool(controlled_write, {}))
            assert await asyncio.to_thread(entered.wait, 2)
            messages.pause_task('companion:one', 'a')
            operation.cancel()
            await asyncio.sleep(.03)
            assert not operation.done() and not target.exists()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await operation
    asyncio.run(exercise())
    assert target.read_text() == 'committed'
    event = runs.events_after('run-a')[-1]
    assert event['control_reconciliation'] == 'completed_after_stop'
    assert event['ok'] and event['output'] == 'wrote effect.txt'


def test_lost_async_receipt_is_unknown_and_never_reported_as_no_effect(env):
    messages, _, _, runs = env
    async def exercise():
        entered = asyncio.Event()
        @tool
        async def external_action() -> str:
            """An asynchronous action whose final receipt is unavailable."""
            entered.set()
            await asyncio.Event().wait()
            return 'unreachable'
        with bind_task_execution(task_scope(env)):
            operation = asyncio.create_task(invoke_owned_tool(external_action, {}))
            await entered.wait()
            messages.pause_task('companion:one', 'a')
            operation.cancel()
            with pytest.raises(asyncio.CancelledError):
                await operation
    asyncio.run(exercise())
    event = runs.events_after('run-a')[-1]
    assert event['control_reconciliation'] == 'unknown' and not event['ok']
    assert '核对' in event['output']


def test_global_stop_cancels_only_goal_work_not_user_b_or_other_chat(env):
    messages, goals, _, runs = env
    first = goals.save_user(start_enabled=True, statement='目标一', success_signal='实测')
    second = goals.save_user(start_enabled=True, statement='目标二', success_signal='实测')
    for gid, rid in [(first['goal_id'], 'goal-1'), (second['goal_id'], 'goal-2')]:
        runs.create_run(ChatRunRecord(rid, 'companion:one', 'b-goal:' + gid, 'running', time.time(), lane_kind='companion_b'))
        with goals.connect() as conn:
            conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,NULL)', (rid, gid, first['phase_id']))
    runs.create_run(ChatRunRecord('human-b', 'companion:one', 'b:message', 'running', time.time(), lane_kind='companion_b'))
    seen = []
    class Supervisor:
        async def cancel(self, rid):
            seen.append(rid)
    asyncio.run(cancel_goal_runs(messages, Supervisor(), first['goal_id']))
    assert seen == ['goal-1']
    seen.clear()
    asyncio.run(cancel_goal_runs(messages, Supervisor()))
    assert set(seen) == {'goal-1', 'goal-2'}


def test_pause_route_cancels_active_a_and_requires_resume_not_automatic_retry(env, monkeypatch):
    async def exercise():
        chat_admission.reset()
        messages, _, _, _ = env
        supervisor = ChatRunSupervisor(messages.db_path)
        monkeypatch.setattr(companion_routes, 'get_companion_message_store', lambda: messages)
        monkeypatch.setattr(companion_routes, 'get_chat_supervisor', lambda: supervisor)
        monkeypatch.setenv('TLB_HOST_TOKEN', 'test-host')
        monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
        monkeypatch.setattr('tlb_agent.core.companion_messages.get_companion_message_store', lambda: messages)
        entered = asyncio.Event()
        async def runner(req):
            entered.set()
            await asyncio.Event().wait()
            yield {'type': 'done'}
        req = ChatRequest(messages=[], session_id='companion:one', run_id='active-a', turn_id='a:new:r1')
        await supervisor.start_companion_lane(req, role='a', task_id='a', expected_scope=(None, None), runner=runner)
        await entered.wait()
        result = await companion_routes.pause_task(companion_routes.HostTaskControl(
            conversation_id='companion:one', task_id='a', project_id=None, binding_version=None), 'test-host')
        assert result['task']['status'] == 'pausing'
        finished = await supervisor.wait_for_run('active-a')
        assert finished.status == 'cancelled'
        assert messages.pending_a_tasks() == []
    asyncio.run(exercise())


def test_pending_revision_is_atomic_and_a_later_user_stop_wins(env):
    messages, _, _, _ = env
    original = messages.append_agent(conversation_id='companion:one', task_id='a', channel='a_b', sender='agent_b',
        kind='task', content='old instruction', idempotency_key='initial')
    revised = messages.revise_task('companion:one', 'a', 1, 'new instruction', 'new')
    assert revised['revision'] == 2 and revised['status'] == 'pausing'
    pending = messages.unconsumed(thread_id=original['thread_id'], recipient='agent_a')
    assert [m['content'] for m in pending] == ['new instruction']
    assert messages.revise_task('companion:one', 'a', 1, 'new instruction', 'new')['revision'] == 2
    with pytest.raises(ValueError, match='stale_task_revision'):
        messages.revise_task('companion:one', 'a', 1, 'other', 'another')
    messages.pause_task('companion:one', 'a')
    assert not messages.settle_task_revision('a')
    assert messages.task_for_conversation('companion:one', 'a')['status'] == 'pausing'


def test_uncertain_run_after_restart_goes_to_b_without_replaying_original_instruction(env):
    messages, _, _, runs = env
    trigger = messages.append_agent(conversation_id='companion:one', task_id='a', channel='a_b', sender='agent_b',
        kind='task', content='could submit externally', idempotency_key='pending')
    runs.create_run(ChatRunRecord('uncertain', 'companion:one', f"a:{trigger['message_id']}:r1", 'interrupted', time.time()+1,
        lane_kind='companion_a', lane_id='a', task_id='a'))
    messages.mark_interrupted_tasks()
    restored = CompanionMessageStore(messages.db_path)
    resumed = restored.resume_task('companion:one', 'a')
    assert resumed['status'] == 'waiting_for_b'
    assert restored.unconsumed(thread_id=trigger['thread_id'], recipient='agent_a') == []
    report = restored.unconsumed(thread_id=trigger['thread_id'], recipient='agent_b')[-1]
    assert report['kind'] == 'blocked' and '原指令未重放' in report['content']
    assert report['task_revision'] == resumed['revision']


def test_revision_cannot_cross_goal_or_phase(env):
    messages, goals, _, _ = env
    goal = goals.save_user(start_enabled=True, statement='目标', success_signal='实测')
    node = goals.add_plan(goal['goal_id'], 1, [{'key': 'one', 'title': '调查', 'success_signal': '实测'}], [], '理由', set())[0]
    goals.link_task(goal, node['node_id'], 'a')
    with pytest.raises(ValueError, match='goal_phase_inactive'):
        messages.revise_task('companion:one', 'a', 1, 'new', 'key', ('other', goal['phase_id']))
    goals.save_user(goal_id=goal['goal_id'], version=1, statement='新方向', success_signal='新标准')
    with pytest.raises(ValueError, match='goal_phase_inactive'):
        messages.revise_task('companion:one', 'a', 1, 'new', 'key', (goal['goal_id'], goal['phase_id']))


def test_cancel_before_runner_starts_still_releases_lane_and_records_stop(env, monkeypatch):
    async def exercise():
        chat_admission.reset()
        messages, _, _, _ = env
        monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
        seen = []
        async def runner(req):
            seen.append(req.run_id)
            yield {'type': 'done'}
        supervisor = ChatRunSupervisor(messages.db_path, runner)
        first = SimpleNamespace(run_id='early', turn_id='one', session_id='companion:early', project_id=None)
        await supervisor.start_companion_lane(first, role='b', provider='openai')
        assert await supervisor.cancel(first.run_id)
        assert (await supervisor.wait_for_run(first.run_id)).status == 'cancelled'
        second = SimpleNamespace(run_id='next', turn_id='two', session_id='companion:early', project_id=None)
        result = await supervisor.start_companion_lane(second, role='b', provider='openai')
        assert result.kind == 'started'
        assert (await supervisor.wait_for_run(second.run_id)).status == 'completed'
        assert seen == ['next']
    asyncio.run(exercise())


def test_reconciled_tool_result_is_sent_to_live_subscribers_before_cancelled(env, monkeypatch):
    async def exercise():
        chat_admission.reset()
        messages, _, _, _ = env
        entered, release = threading.Event(), threading.Event()
        @tool
        def bounded_write() -> str:
            """A bounded synchronous action."""
            entered.set()
            assert release.wait(3)
            return 'actual result'
        async def runner(req):
            with bind_task_execution(TaskExecution(messages.db_path, req.session_id, 'a', 1, req.run_id)):
                await invoke_owned_tool(bounded_write, {})
            yield {'type': 'done'}
        monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
        monkeypatch.setattr('tlb_agent.core.companion_messages.get_companion_message_store', lambda: messages)
        supervisor = ChatRunSupervisor(messages.db_path, runner)
        req = ChatRequest(messages=[], session_id='companion:one', run_id='live', turn_id='a:live:r1')
        await supervisor.start_companion_lane(req, role='a', task_id='a', expected_scope=(None, None), provider='openai')
        queue = supervisor.subscribe(req.run_id)
        assert await asyncio.to_thread(entered.wait, 2)
        messages.pause_task('companion:one', 'a')
        await supervisor.cancel(req.run_id)
        release.set()
        assert (await supervisor.wait_for_run(req.run_id)).status == 'cancelled'
        events = []
        while (event := await queue.get()) is not None:
            events.append(event)
        assert [e['type'] for e in events] == ['tool_end', 'cancelled']
        assert events[0]['control_reconciliation'] == 'completed_after_stop'
        assert events[0]['seq'] + 1 == events[1]['seq']
    asyncio.run(exercise())


def test_completed_sync_effect_is_settled_as_completed_even_when_owner_stops(env, monkeypatch):
    from tlb_agent.core.companion_goal_policy import goal_tool_action
    messages, goals, _, _ = env
    goal = goals.save_user(start_enabled=True, statement='研究', success_signal='实测')
    entered, release = threading.Event(), threading.Event()
    finishes = []
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda _: {'kind': 'allow'})
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda aid, ok: finishes.append(ok))
    @tool
    def local_action() -> str:
        """A bounded local operation."""
        entered.set()
        assert release.wait(3)
        return 'completed'
    async def exercise():
        with bind_execution(GoalExecution(messages.db_path, goal['goal_id'], goal['phase_id'], 'run-a')):
            async def operation():
                async with goal_tool_action(local_action.name, {}):
                    await invoke_owned_tool(local_action, {})
            pending = asyncio.create_task(operation())
            assert await asyncio.to_thread(entered.wait, 2)
            pending.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await pending
    asyncio.run(exercise())
    assert finishes == [True]
