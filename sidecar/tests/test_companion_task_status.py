import json
import time

import pytest

from tlb_agent.core import companion_messages
from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunStore
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_goal_conversations import bind_speech_phase, conversation_id
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatRequest
from tlb_agent.tools.companion_tasks import build_companion_task_tools


@pytest.fixture
def env(tmp_path, monkeypatch):
    messages = CompanionMessageStore(tmp_path / 'runs.db')
    goals = CompanionGoalStore(messages.db_path)
    runs = ChatRunStore(messages.db_path)
    monkeypatch.setattr(companion_messages, 'get_companion_message_store', lambda: messages)
    return messages, goals, runs


def task(env, tid, cid='companion:one', goal=None):
    messages, goals, runs = env
    node = None
    if goal:
        node = goals.add_plan(goal['goal_id'], goal['version'], [{'key': tid, 'title': tid,
            'success_signal': '实测通过'}], [], '依据', set())[0]
    result = messages.create_task(task_id=tid, conversation_id=cid, objective=tid, success_signal='实测通过',
        project_id=None, binding_version=None, origin='desire' if goal else 'user',
        desire_id=goal['goal_id'] if goal else None)
    if goal:
        goals.link_task(goal, node['node_id'], tid)
        goals.snapshot()  # Register the public goal conversation, as the Host view does.
    messages.set_task_status(cid, tid, 'running', allowed=('queued',))
    runs.create_run(ChatRunRecord('run-' + tid, cid, 'a:msg:r1', 'running', time.time(),
        lane_kind='companion_a', lane_id=tid, task_id=tid))
    return result


def test_query_is_readonly_bounded_and_keeps_public_fact_sources(env):
    messages, _, runs = env
    task(env, 'one')
    task(env, 'other', 'companion:two')
    for i in range(12):
        runs.append_event('run-one', {'type': 'tool_end', 'name': 'read_file', 'ok': i != 11,
            'input': 'SECRET_ARGS', 'output': 'SECRET_OUTPUT', 'reasoning': 'PRIVATE'})
    runs.append_event('run-one', {'type': 'thought', 'content': 'PRIVATE_THOUGHT'})
    for i in range(6):
        messages.append_agent(conversation_id='companion:one', task_id='one', channel='a_b', sender='agent_a',
            kind='progress', content=str(i) * 4000, idempotency_key=str(i))
    observer = build_companion_task_tools('companion:one')[0]
    before = messages.task_for_conversation('companion:one', 'one')
    raw = observer.invoke({'task_id': 'one'})
    result = json.loads(raw)['tasks'][0]
    assert result['status'] == result['latest_run']['status'] == 'running'
    assert result['latest_run']['last_event_seq'] == 13
    assert len(result['recent_events']) == 8
    assert result['recent_events'][-1]['ok'] == 0
    assert len(result['public_replies']) == 3
    assert len(result['public_replies'][-1]['content']) == 2000
    assert all(x not in raw for x in ('SECRET', 'PRIVATE', 'other'))
    assert messages.task_for_conversation('companion:one', 'one') == before
    assert runs.get_run('run-one').cancel_requested is False
    with pytest.raises(ValueError, match='task_scope_mismatch'):
        observer.invoke({'task_id': 'other'})
    with pytest.raises(ValueError, match='invalid_task_page'):
        observer.invoke({'limit': 6})


def test_goal_scope_includes_linked_legacy_parent_but_hides_other_goals_and_old_phases(env):
    messages, goals, _ = env
    first = goals.save_user(start_enabled=True, statement='研究一', success_signal='可核验')
    second = goals.save_user(start_enabled=True, statement='研究二', success_signal='可核验')
    task(env, 'legacy', HOME_CONVERSATION_ID, first)
    task(env, 'second', HOME_CONVERSATION_ID, second)
    task(env, 'ordinary')
    cid = conversation_id(first['goal_id'])
    observer = build_companion_task_tools(cid)[0]
    assert [t['task_id'] for t in json.loads(observer.invoke({}))['tasks']] == ['legacy']
    assert json.loads(observer.invoke({'task_id': 'legacy'}))['tasks'][0]['latest_run']['run_id'] == 'run-legacy'
    with pytest.raises(ValueError, match='task_scope_mismatch'):
        observer.invoke({'task_id': 'second'})
    assert json.loads(build_companion_task_tools(HOME_CONVERSATION_ID)[0].invoke({}))['tasks'] == []
    revised = goals.save_user(statement='新方向', success_signal='新标准', goal_id=first['goal_id'], version=1)
    with pytest.raises(ValueError, match='goal_phase_inactive'):
        observer.invoke({})
    fresh = build_companion_task_tools(cid)[0]
    assert json.loads(fresh.invoke({}))['tasks'] == []
    with pytest.raises(ValueError, match='task_scope_mismatch'):
        fresh.invoke({'task_id': 'legacy'})
    assert revised['phase_id'] != first['phase_id']


def test_b_only_tool_mount_survives_rebuild_and_applies_allowlist(env):
    from tlb_agent.agents.research_agent import _request_tools
    for origin in ('user', 'inner_a'):
        assert _request_tools(ChatRequest(session_id='companion:one', origin=origin, messages=[]), []) == []
    req = ChatRequest(session_id='companion:one', origin='inner_b', messages=[])
    # B 的常驻集合 = 任务状态/修订 + 两个只读感知工具（REQ-235 把应用控制
    # 拆成按需包后，B 仍需要知道用户在哪、配置是否就绪）。断言的意图是
    # 「B 不多拿执行类工具」，不是「B 永远只有两个工具」。
    b_tools = [t.name for t in _request_tools(req, [])]
    assert b_tools == ['companion_task_status', 'companion_task_revise',
                       'get_app_state', 'get_app_config']
    # 只读感知可以挂，执行类（导航/打开文件/切设置）一律不得出现。
    assert not {'open_view', 'open_workspace_file', 'open_settings_tab'} & set(b_tools)
    req.tool_allowlist = ['calculator']
    assert _request_tools(req, []) == []


def test_stopped_autonomy_allows_user_status_but_rejects_old_execution(env):
    messages, goals, _ = env
    goal = goals.save_user(start_enabled=True, statement='研究', success_signal='可核验')
    task(env, 'one', goal=goal)
    cid = conversation_id(goal['goal_id'])
    CompanionDesireStore(messages.db_path).control('pause')
    with bind_speech_phase(goal['goal_id'], goal['phase_id'], messages.db_path):
        assert json.loads(build_companion_task_tools(cid)[0].invoke({}))['tasks'][0]['task_id'] == 'one'
    with bind_execution(GoalExecution(messages.db_path, goal['goal_id'], goal['phase_id'], 'b-run')):
        with pytest.raises(ValueError, match='goal_autonomy_stopped'):
            build_companion_task_tools(cid)[0].invoke({})
    with bind_execution(GoalExecution(messages.db_path, goal['goal_id'], goal['phase_id'], 'a-run', task_id='one')):
        assert build_companion_task_tools(cid) == []


def test_restored_store_observes_persisted_run_without_replaying_messages(env, monkeypatch):
    messages, goals, runs = env
    task(env, 'one')
    runs.append_event('run-one', {'type': 'auth_required', 'name': 'shell_exec'})
    runs.update_run('run-one', status='awaiting_auth')
    restored = CompanionMessageStore(messages.db_path)
    monkeypatch.setattr(companion_messages, 'get_companion_message_store', lambda: restored)
    result = json.loads(build_companion_task_tools('companion:one')[0].invoke({'task_id': 'one'}))['tasks'][0]
    assert result['latest_run']['status'] == 'awaiting_auth'
    assert result['recent_events'][-1]['kind'] == 'auth_required'
    assert result['public_replies'] == []
    assert restored.pending_b_conversations() == []
