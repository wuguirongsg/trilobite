"""Per-goal activation must survive restarts and never reopen other goals."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core import companion_routes as routes
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_conversations import conversation_id, bind_speech_phase
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution, validate_execution
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.chat_run_supervisor import ChatRunStore, ChatRunRecord


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / 'runs.db'
    messages, desires = CompanionMessageStore(path), CompanionDesireStore(path)
    controller = CompanionAutonomyController(desires, messages)
    store = controller.goal_runtime.store
    cancelled, wakes = [], []
    async def cancel(run_id):
        cancelled.append(run_id)
    monkeypatch.setenv('TLB_HOST_TOKEN', 'test')
    monkeypatch.setattr(routes, 'get_companion_message_store', lambda: messages)
    monkeypatch.setattr(routes, 'get_companion_desire_store', lambda: desires)
    monkeypatch.setattr(routes, 'get_chat_supervisor', lambda: SimpleNamespace(cancel=cancel))
    monkeypatch.setattr('tlb_agent.core.companion_autonomy.get_companion_autonomy_controller',
                        lambda: SimpleNamespace(wake=lambda: wakes.append(True)))
    app = FastAPI(); app.include_router(routes.router)
    return store, desires, messages, controller, TestClient(app, headers={'x-tlb-host-token': 'test'}), cancelled, wakes


def control(client, goal, action):
    result = client.post('/internal/companion/goals', json={
        'operation': action, 'goal_id': goal['goal_id'], 'version': goal['version']})
    assert result.status_code == 200, result.text
    return result.json()['state']


def test_create_is_stopped_and_starting_one_preserves_other_stops_and_restart(env, monkeypatch):
    store, desires, _, ctrl, client, _, wakes = env
    assert store.goal(DEFAULT_GOAL_ID)['status'] == 'paused'
    for title in ['研究一', '研究二']:
        assert client.post('/internal/companion/goals', json={
            'operation': 'create', 'statement': title, 'success_signal': '有可追溯成果'}).status_code == 200
    roots = [g for g in store.snapshot()['goals'] if g['source'] == 'user']
    assert all(g['status'] == 'paused' for g in roots) and not store.due_goals()
    desires.control('pause')  # An existing installation may still have this old master stop.
    control(client, roots[0], 'resume')
    assert wakes == [True] and desires.state()['enabled']
    seen = []
    async def cycle(goal, node, observations):
        seen.append(goal['goal_id'])
    monkeypatch.setattr(ctrl.goal_runtime, 'submit_cycle', cycle)
    for _ in range(3): asyncio.run(ctrl.tick())
    assert seen == [roots[0]['goal_id']] * 3
    restarted = CompanionGoalStore(store.db_path)
    assert [g['goal_id'] for g in restarted.due_goals()] == [roots[0]['goal_id']]
    for goal in roots:
        state = client.get('/internal/companion/desire', params={
            'conversation_id': conversation_id(goal['goal_id'])}).json()['state']
        assert state['enabled'] == (goal['goal_id'] == roots[0]['goal_id'])
    assert store.goal(DEFAULT_GOAL_ID)['status'] == 'paused'


def test_stop_cancels_only_owned_b_a_runs_and_revokes_old_tools_but_keeps_chat(env):
    store, desires, messages, _, client, cancelled, _ = env
    first = store.save_user(start_enabled=True, statement='一', success_signal='通过')
    second = store.save_user(start_enabled=True, statement='二', success_signal='通过')
    ledger = ChatRunStore(store.db_path)
    for goal in [first, second]:
        gid = goal['goal_id']; cid = conversation_id(gid)
        node = store.add_plan(gid, 1, [{'key': 'one', 'title': '工作', 'success_signal': '验证'}], [], '调查', set())[0]
        messages.create_task(task_id=gid, conversation_id=cid, objective='工作', success_signal='验证',
                             project_id=None, binding_version=None, origin='desire', desire_id=gid)
        store.link_task(goal, node['node_id'], gid)
        for lane in ['b', 'a']:
            rid = f'{gid}:{lane}'
            ledger.create_run(ChatRunRecord(rid, cid, 'b-goal:test' if lane == 'b' else 'a:test', 'running', 1,
                lane_kind=f'companion_{lane}', lane_id=cid if lane == 'b' else gid, task_id=gid if lane == 'a' else None))
            if lane == 'b':
                with store.connect() as conn:
                    conn.execute('INSERT INTO companion_goal_runs VALUES (?,?,?,?)', (rid, gid, goal['phase_id'], node['node_id']))
    scope = GoalExecution(store.db_path, first['goal_id'], first['phase_id'], 'tools',
                          goal_version=first['version'], control_version=desires.state()['control_version'])
    with bind_execution(scope):
        validate_execution()
        control(client, first, 'pause')
        with pytest.raises(ValueError, match='goal_phase_inactive'): validate_execution()
        control(client, store.goal(first['goal_id']), 'resume')
        with pytest.raises(ValueError, match='goal_control_changed'): validate_execution()
    assert set(cancelled) == {f"{first['goal_id']}:b", f"{first['goal_id']}:a"}
    assert store.goal(second['goal_id'])['version'] == second['version']
    assert store.goal(second['goal_id'])['status'] == 'active'
    control(client, store.goal(first['goal_id']), 'pause')
    with bind_speech_phase(first['goal_id'], first['phase_id'], store.db_path): validate_execution()
    from tlb_agent.core.companion_b import CompanionBProcessor
    trigger = messages.append_user(conversation_id=conversation_id(first['goal_id']), content='当前目标启用了吗？',
        idempotency_key='status-question', project_id=None, binding_version=None)
    context = CompanionBProcessor(messages)._context_envelope(trigger['conversation_id'], trigger)
    assert context['b_long_term_desire']['enabled'] is False
    assert desires.state()['enabled']  # The other enabled goal may keep running.


def test_legacy_activation_migrates_once_without_losing_phases_or_reactivating(env):
    store, desires, _, _, client, _, _ = env
    roots = [store.save_user(start_enabled=True, statement=s, success_signal='通过') for s in ['一', '二']]
    with store.connect() as conn:
        conn.execute("UPDATE companion_goals SET status='active' WHERE goal_id=?", (DEFAULT_GOAL_ID,))
        conn.execute("DELETE FROM companion_goal_migrations WHERE name='per_goal_activation'")
    migrated = CompanionGoalStore(store.db_path)
    assert not migrated.due_goals()
    for old in roots:
        new = migrated.goal(old['goal_id'])
        assert new['phase_id'] == old['phase_id'] and new['version'] == old['version'] + 1
    active = migrated.control(roots[0]['goal_id'], 2, 'resume')
    assert CompanionGoalStore(store.db_path).goal(active['goal_id']) == active
    assert migrated.goal(roots[1]['goal_id'])['status'] == 'paused'
    desires.control('pause')
    response = client.post('/internal/companion/goals', json={
        'operation': 'resume', 'goal_id': active['goal_id'], 'version': 1})
    assert response.status_code == 409 and not desires.state()['enabled']


def test_start_after_old_global_stop_does_not_revive_other_previously_active_goals(env):
    store, desires, _, _, client, _, _ = env
    roots = [store.save_user(start_enabled=True, statement=s, success_signal='通过') for s in ['一', '二']]
    desires.control('pause')
    control(client, roots[0], 'resume')
    assert store.goal(roots[0]['goal_id'])['status'] == 'active'
    assert store.goal(roots[1]['goal_id'])['status'] == 'paused'
    assert [g['goal_id'] for g in store.due_goals()] == [roots[0]['goal_id']]
