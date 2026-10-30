import asyncio
import pytest

from tlb_agent.core import host_client
from tlb_agent.core.companion_action_receipts import acknowledge, reconcile_receipts
from tlb_agent.core.companion_goal_policy import GoalPolicyStore, goal_tool_action
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goals import CompanionGoalStore


@pytest.fixture
def env(tmp_path):
    store = CompanionGoalStore(tmp_path / 'runs.db')
    goal = store.save_user(start_enabled=True, statement='修改授权内文件', success_signal='真实文件与回执')
    GoalPolicyStore(store.db_path)
    with store.connect() as conn:
        conn.execute('CREATE TABLE companion_goal_broker_actions (action_id TEXT PRIMARY KEY,status TEXT)')
    return store, goal


def test_transient_finish_failure_does_not_repeat_effect_or_report_write_failed(env, monkeypatch):
    store, goal = env
    checks, finishes, effects = [], [], []
    monkeypatch.setattr(host_client, 'check_companion_goal_action', lambda p: checks.append(p['action_id']) or {'kind': 'allow'})
    def finish(aid, ok):
        finishes.append((aid, ok))
        if len(finishes) < 3:
            raise RuntimeError('HTTP 409: database is locked')
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', finish)
    async def run():
        with bind_execution(GoalExecution(store.db_path, goal['goal_id'], goal['phase_id'], 'run')):
            async with goal_tool_action('edit_file', {'path': 'a.py'}):
                effects.append('written')
    asyncio.run(run())
    assert len(checks) == len(effects) == 1
    assert finishes == [(checks[0], True)] * 3
    with store.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM companion_action_receipts').fetchone()[0] == 0


def test_restart_drains_durable_pending_and_legacy_written_but_not_executing(env, monkeypatch):
    store, goal = env
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *_: (_ for _ in ()).throw(RuntimeError('offline')))
    assert not asyncio.run(acknowledge(store.db_path, 'pending', True))
    with store.connect() as conn:
        for aid, status, pid in [('written', 'written', 'p1'), ('running', 'executing', 'p2')]:
            conn.execute('INSERT INTO companion_goal_broker_actions VALUES (?,?)', (aid, status))
            conn.execute('INSERT INTO companion_goal_write_leases VALUES (?,?,?,?,?)', (pid, aid, goal['goal_id'], goal['phase_id'], 1))
    seen = []
    def recovered(aid, ok):
        seen.append((aid, ok))
        with store.connect() as conn:
            conn.execute('DELETE FROM companion_goal_write_leases WHERE action_id=?', (aid,))
            conn.execute("UPDATE companion_goal_broker_actions SET status='completed' WHERE action_id=?", (aid,))
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', recovered)
    asyncio.run(reconcile_receipts(store.db_path))
    assert set(seen) == {('pending', True), ('written', True)}
    with store.connect() as conn:
        assert [r[0] for r in conn.execute('SELECT action_id FROM companion_goal_write_leases')] == ['running']
    asyncio.run(reconcile_receipts(store.db_path))
    assert len(seen) == 2


def test_cancel_during_finish_keeps_receipt_for_recovery(env, monkeypatch):
    store, _ = env
    async def run():
        from threading import Event
        entered, release = Event(), Event()
        def finish(*_):
            entered.set()
            assert release.wait(3)
        monkeypatch.setattr(host_client, 'finish_companion_goal_action', finish)
        task = asyncio.create_task(acknowledge(store.db_path, 'cancelled', True))
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    seen = []
    monkeypatch.setattr(host_client, 'finish_companion_goal_action', lambda *a: seen.append(a))
    asyncio.run(reconcile_receipts(store.db_path))
    assert seen == [('cancelled', True)]
