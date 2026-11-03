import asyncio
import json
import time
from types import SimpleNamespace

from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunStore
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_observation import import_recent_main_runs


def add_run(ledger, run_id, finished_at, *, conversation="main", lane="chat", status="completed"):
    ledger.create_run(ChatRunRecord(run_id, conversation, run_id, status, finished_at - 1,
                                   finished_at=finished_at, lane_kind=lane))
    ledger.append_event(run_id, {"type": "thought", "content": "private reasoning"})
    ledger.append_event(run_id, {"type": "token", "content": "private browser or conversation body"})
    ledger.append_event(run_id, {"type": "auth_required", "detail": "password=private"})
    for _ in range(3):
        ledger.append_event(run_id, {"type": "tool_end", "name": "read_file", "ok": False,
                                     "args": {"path": "private input"}, "output": "secret output"})


def test_bootstrap_is_recent_bounded_and_restarts_without_replaying_content(tmp_path):
    path = tmp_path / "runs.db"
    store, ledger = CompanionGoalStore(path), ChatRunStore(path)
    now = time.time()
    for i in range(20):
        add_run(ledger, f"r{i:02}", now - 100 + i)
    add_run(ledger, "old", now - 8 * 86400)
    add_run(ledger, "a", now - 2, conversation=HOME_CONVERSATION_ID, lane="companion_a")
    add_run(ledger, "legacy-b", now - 2, conversation="companion:legacy")
    add_run(ledger, "active", now - 2, status="running")
    assert import_recent_main_runs(store) == 16
    observations = store.observations()
    assert {o["run_id"] for o in observations} == {f"r{i:02}" for i in range(4, 20)}
    raw = json.dumps(observations)
    assert all(text not in raw for text in ("private", "secret output", "auth_required", "thought"))
    assert observations[0]["payload"]["repeated_tools"] == {"read_file": 3}
    assert observations[0]["payload"]["failed_tools"][0]["count"] == 3
    assert observations[0]["payload"]["context_available"] is False
    assert import_recent_main_runs(CompanionGoalStore(path)) == 0
    # Completion cursor, not start time: a previously running turn can finish later.
    ledger.update_run("active", status="completed", finished_at=now - 1)
    assert import_recent_main_runs(store) == 1
    assert import_recent_main_runs(store) == 0


def test_backfill_does_not_replace_a_richer_live_observation_and_handles_timestamp_ties(tmp_path):
    path = tmp_path / "runs.db"
    store, ledger = CompanionGoalStore(path), ChatRunStore(path)
    stamp = time.time() - 10
    add_run(ledger, "a", stamp)
    store.observe(evidence_id="main-run:a", run_id="a", conversation_id="main", project_id="p1",
                  payload={"assistant_reply": "existing redacted public summary"})
    assert import_recent_main_runs(store) == 0
    add_run(ledger, "b", stamp)
    assert import_recent_main_runs(store) == 1
    assert store.observations()[0]["project_id"] == "p1"
    assert store.observations()[0]["payload"]["assistant_reply"] == "existing redacted public summary"
    metadata_seq = store.observations()[1]["seq"]
    store.observe(evidence_id="main-run:b", run_id="b", conversation_id="main", project_id="p2",
                  payload={"assistant_reply": "live observer arrived after metadata"})
    refreshed = store.observations(after_seq=metadata_seq)
    assert len(refreshed) == 1 and refreshed[0]["run_id"] == "b"
    assert refreshed[0]["project_id"] == "p2"
    assert refreshed[0]["payload"]["assistant_reply"] == "live observer arrived after metadata"
    assert import_recent_main_runs(store) == 0


def test_enabled_default_gets_past_empty_evidence_gate_without_waiting_for_new_chat(tmp_path, monkeypatch):
    path = tmp_path / "runs.db"
    ledger = ChatRunStore(path)
    add_run(ledger, "main-run-before-enable", time.time() - 10)
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    controller.desires.control("pause")
    seen = []
    async def cycle(goal, node, observations):
        seen.append(observations)
        controller.goal_runtime.store.defer(goal["goal_id"], "已审查，等待新证据", phase_id=goal["phase_id"],
                                           observation_seq=observations[-1]["seq"])
    monkeypatch.setattr(controller.goal_runtime, "submit_cycle", cycle)
    async def exercise():
        await controller.tick()
        assert not seen and not controller.goal_runtime.store.observations()
        controller.goal_runtime.store.control(DEFAULT_GOAL_ID, 1, "resume")
        await controller.tick()
        assert len(seen) == 1 and seen[0][0]["run_id"] == "main-run-before-enable"
        await controller.tick()
        assert len(seen) == 1  # No empty model polling or repeated historical review.
    asyncio.run(exercise())


def test_default_disabled_main_run_source_prevents_backfill(tmp_path):
    from tlb_agent.core.companion_goal_policy import GoalPolicyStore
    path = tmp_path / "runs.db"
    add_run(ChatRunStore(path), "unread", time.time() - 10)
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    policies = GoalPolicyStore(path)
    policy = policies.get(DEFAULT_GOAL_ID)
    version = policy.pop("version")
    policies.save(DEFAULT_GOAL_ID, version, {**policy, "sources": ["project"]})
    asyncio.run(controller.tick())
    assert not controller.goal_runtime.store.observations()


def test_resume_wakes_single_controller_loop_from_another_thread(tmp_path, monkeypatch):
    path = tmp_path / "runs.db"
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    async def exercise():
        first, second = asyncio.Event(), asyncio.Event()
        calls = 0
        async def tick():
            nonlocal calls
            calls += 1
            (first if calls == 1 else second).set()
        monkeypatch.setattr(controller, "tick", tick)
        controller.start()
        original = controller._loop_task
        try:
            await asyncio.wait_for(first.wait(), 1)
            await asyncio.to_thread(controller.wake)
            await asyncio.wait_for(second.wait(), 1)
            controller.start()
            assert controller._loop_task is original
        finally:
            await controller.stop()
    asyncio.run(exercise())


def test_status_distinguishes_empty_evidence_from_root_analysis_and_resume_signals_controller(tmp_path, monkeypatch):
    from tlb_agent.core import companion_routes
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    store = CompanionGoalStore(path)
    monkeypatch.setattr(companion_routes, "get_companion_desire_store", lambda: desires)
    # Old databases have the fixed default in stage=plan with an empty reason.
    with store.connect() as conn:
        conn.execute("UPDATE companion_goals SET status='active',stage='plan',reason='' WHERE goal_id=?", (DEFAULT_GOAL_ID,))
    state = companion_routes.goal_state()
    assert state["execution_state"] == "waiting_evidence" and state["status"] == "paused"
    assert "运行证据" in state["pause_reason"]
    store.begin(DEFAULT_GOAL_ID, 1, None, "root-analysis")
    assert companion_routes.goal_state()["status"] == "running"
    assert companion_routes.goal_state()["execution_state"] == "running"
    desires.control("pause")
    assert companion_routes.goal_state()["execution_state"] == "stopped"
    wake = []
    monkeypatch.setenv("TLB_HOST_TOKEN", "test-host")
    monkeypatch.setattr("tlb_agent.core.companion_autonomy.get_companion_autonomy_controller",
                        lambda: SimpleNamespace(wake=lambda: wake.append(True)))
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: SimpleNamespace(pending_a_tasks=lambda: []))
    asyncio.run(companion_routes.control_desire(companion_routes.HostDesireControl(conversation_id=HOME_CONVERSATION_ID, action="resume"), "test-host"))
    assert wake == [True]


def test_status_explains_first_dispatch_user_priority_and_timed_wait(tmp_path, monkeypatch):
    from tlb_agent.core import companion_routes
    from tlb_agent.core.companion_goal_conversations import conversation_id
    path = tmp_path / 'runs.db'
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    goals = CompanionGoalStore(path)
    monkeypatch.setattr(companion_routes, 'get_companion_desire_store', lambda: desires)
    goal = goals.save_user(start_enabled=True, statement='实现终端界面', success_signal='终端可运行')
    cid = conversation_id(goal['goal_id'])
    state = companion_routes.goal_state(cid)
    assert state['execution_state'] == 'ready' and state['cycle_no'] == 0
    assert '首轮分析' in state['pause_reason']
    trigger = messages.append_user(conversation_id='companion:b:old', content='用户消息',
        idempotency_key='old', project_id=None, binding_version=None)
    assert companion_routes.goal_state(cid)['execution_state'] == 'waiting_user'
    ledger = ChatRunStore(path)
    ledger.create_run(ChatRunRecord('failed', trigger['conversation_id'], f"b:{trigger['message_id']}",
        'failed', 1, lane_kind='companion_b', error='invalid_task_transition'))
    assert companion_routes.goal_state(cid)['execution_state'] == 'ready'
    goals.defer(goal['goal_id'], '明日再查', delay=3600, stage='scheduled_wait')
    state = companion_routes.goal_state(cid)
    assert state['execution_state'] == 'scheduled' and state['next_wake_at'] > time.time()
    assert '定时检查' in state['pause_reason']
    goals.defer(goal['goal_id'], '等待外部条件', stage='wait')
    assert companion_routes.goal_state(cid)['execution_state'] == 'waiting_condition'
    # Only an explicitly enabled default can become runnable on new evidence.
    goals.control(DEFAULT_GOAL_ID, 1, "resume")
    goals.observe(evidence_id='main-run:new', run_id='new', conversation_id='main', project_id=None,
                  payload={'failed_tools': [{'tool': 'read_file'}]})
    state = companion_routes.goal_state(conversation_id(DEFAULT_GOAL_ID))
    assert state['execution_state'] == 'ready' and state['status'] == 'active'
