from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from tlb_agent.autonomy.models import Drive, GoalStatus, PerceptEvent
from tlb_agent.autonomy.reflex import ReflexConfig
from tlb_agent.autonomy.runtime import AutonomyRuntime, _default_data_dir


def _failure_event(dedupe: str, observed_at: float) -> PerceptEvent:
    return PerceptEvent(
        source="tool",
        kind="tool_failure",
        summary=f"failed {dedupe}",
        salience=1,
        novelty=1,
        confidence=1,
        dedupe_key=f"test-run:{dedupe}",
        observed_at=observed_at,
    )


def _runtime(tmp_path, **kwargs) -> AutonomyRuntime:
    return AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(
            threshold=0.5,
            cooldown_seconds=0,
            half_life_seconds=10,
        ),
        **kwargs,
    )


def _ingest(runtime: AutonomyRuntime, dedupe: str, observed_at: float):
    return runtime.ingest(_failure_event(dedupe, observed_at))


def test_tick_decays_drives_without_a_chat_message(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "decay-case", 100.0)
    runtime.engine.state.drives[Drive.UNCERTAINTY] = 0.8
    runtime.engine.state.last_updated_at = 100.0

    snapshot = runtime.tick(now=110.0)

    assert abs(snapshot["drives"]["uncertainty"] - 0.4) < 0.0001
    assert snapshot["automatic_execution"] is False


def test_tick_queues_due_goal_without_a_chat_message(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)

    snapshot = runtime.tick(now=100.0)
    goal = snapshot["goals"][0]

    assert goal["next_check_at"] == 100.0
    assert goal["status"] == "queued"
    assert snapshot["paused"] is False
    assert snapshot["wait_reason"] is None


def test_tick_does_not_wake_goal_before_next_check(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    runtime._goals[0] = replace(
        runtime._goals[0],
        status=GoalStatus.WAITING,
        next_check_at=150.0,
    )
    runtime._save_state()

    snapshot = runtime.tick(now=120.0)
    goal = snapshot["goals"][0]

    assert goal["status"] == "waiting"
    assert snapshot["next_wake_at"] == 150.0
    assert snapshot["wait_reason"] == "scheduled"


def test_restart_wakes_due_waiting_goal_once(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    runtime._goals[0] = replace(
        runtime._goals[0],
        status=GoalStatus.WAITING,
        next_check_at=150.0,
    )
    runtime._save_state()

    restored = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))
    first = restored.tick(now=150.0)
    second = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5)).tick(now=151.0)

    assert first["goals"][0]["status"] == "queued"
    assert second["goals"][0]["status"] == "queued"
    assert len(second["goals"]) == 1


def test_same_next_check_is_not_woken_twice(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    runtime.tick(now=100.0)
    runtime._goals[0] = replace(
        runtime._goals[0],
        status=GoalStatus.WAITING,
        next_check_at=100.0,
    )
    runtime._save_state()

    snapshot = runtime.tick(now=101.0)

    assert snapshot["goals"][0]["status"] == "waiting"


def test_global_pause_blocks_wake_and_persists(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    runtime.set_scheduler_paused(True)

    blocked = runtime.tick(now=100.0)
    restored = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))
    still_blocked = restored.tick(now=101.0)

    assert blocked["paused"] is True
    assert blocked["wait_reason"] == "paused"
    assert blocked["goals"][0]["status"] == "proposed"
    assert still_blocked["paused"] is True
    assert still_blocked["goals"][0]["status"] == "proposed"

    restored.set_scheduler_paused(False)
    resumed = restored.tick(now=102.0)
    assert resumed["paused"] is False
    assert resumed["goals"][0]["status"] == "queued"


def test_user_paused_goal_is_not_auto_resumed(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    goal_id = runtime.snapshot()["goals"][0]["id"]
    runtime.transition_goal(goal_id, "pause")

    snapshot = runtime.tick(now=200.0)

    assert snapshot["goals"][0]["status"] == "paused"


def test_concurrent_wake_cap_keeps_extra_due_goals_waiting(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _ingest(runtime, "timeout-a", 100.0)
    _ingest(runtime, "timeout-b", 100.0)

    snapshot = runtime.tick(now=100.0)
    statuses = [goal["status"] for goal in snapshot["goals"]]

    assert statuses.count("queued") == 1
    assert statuses.count("proposed") == 1
    assert snapshot["wait_reason"] == "concurrency"
    assert snapshot["next_wake_at"] == 100.0


def test_default_data_dir_does_not_fall_back_to_cwd(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TLB_APP_DATA_DIR", raising=False)
    monkeypatch.delenv("TLB_VAULT_PATH", raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(RuntimeError, match="TLB_APP_DATA_DIR"):
        _default_data_dir()

    assert not (tmp_path / ".trilobite").exists()


def test_scheduler_loop_can_be_stopped(tmp_path) -> None:
    from tlb_agent.autonomy.scheduler import AutonomyScheduler

    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    scheduler = AutonomyScheduler(runtime, interval_seconds=0.01, clock=lambda: 100.0)

    async def run_and_stop() -> None:
        await scheduler.start()
        await asyncio.sleep(0.03)
        await scheduler.stop()

    asyncio.run(run_and_stop())

    snapshot = runtime.snapshot()
    assert snapshot["goals"]
    assert snapshot["goals"][0]["status"] in {"queued", "active", "waiting", "completed"}
    assert scheduler.running is False


def test_scheduler_pause_endpoint_returns_snapshot(tmp_path, monkeypatch) -> None:
    from tlb_agent import server

    runtime = _runtime(tmp_path)
    _ingest(runtime, "browser-timeout", 100.0)
    monkeypatch.setattr(server, "get_autonomy_runtime", lambda: runtime)

    paused = asyncio.run(server.pause_autonomy_scheduler())
    resumed = asyncio.run(server.resume_autonomy_scheduler())

    assert paused["paused"] is True
    assert paused["wait_reason"] == "paused"
    assert resumed["paused"] is False



def test_scheduler_web_poll_does_not_block_event_loop(tmp_path) -> None:
    """回归（REQ-66）：慢速 web 抓取必须卸载到工作线程，不得卡住事件循环。

    事件循环若被同步抓取（requests / Playwright Sync）阻塞，/health 会在
    Host 的健康检查窗口内不可达，表现为 “sidecar not started” 并被 kill 重启。
    """
    import time

    from tlb_agent.autonomy.scheduler import AutonomyScheduler

    class _SlowRuntime:
        def tick(self, now=None):
            return {}

        def poll_web_world(self, now=None):
            time.sleep(0.3)  # 模拟同步网络抓取
            return {}

        def observe_due(self, now=None):
            return {}

    scheduler = AutonomyScheduler(_SlowRuntime(), interval_seconds=0.02, clock=lambda: 100.0)

    async def run() -> list[float]:
        await scheduler.start()
        gaps: list[float] = []
        last = time.monotonic()
        try:
            for _ in range(5):
                await asyncio.sleep(0.05)
                current = time.monotonic()
                gaps.append(current - last)
                last = current
        finally:
            await scheduler.stop()
        return gaps

    gaps = asyncio.run(run())

    # 若 poll 在事件循环内同步执行，某个 0.05s 的 sleep 会被拖到 ~0.3s。
    assert max(gaps) < 0.2, gaps
