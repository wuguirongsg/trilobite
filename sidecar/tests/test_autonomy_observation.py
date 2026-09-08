from __future__ import annotations

import asyncio
import pytest

from inknote_agent.autonomy.models import GoalBudget, ObservationIntent
from inknote_agent.autonomy.observer import (
    TestDiagnosticObserver,
    whitelist_test_command,
)
from inknote_agent.autonomy.reflex import ReflexConfig
from inknote_agent.autonomy.runtime import AutonomyRuntime
from inknote_agent.autonomy.sensors.test_run import TestRunReport


def _runtime(tmp_path, **kwargs) -> AutonomyRuntime:
    return AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0),
        workspace_dir=tmp_path,
        **kwargs,
    )


def _fail_once(runtime: AutonomyRuntime, command: str = "pytest tests/test_foo.py") -> None:
    runtime.ingest_test_run(
        TestRunReport(
            command=command,
            exit_code=1,
            log_excerpt="FAILED tests/test_foo.py::test_bar - AssertionError",
            observed_at=100.0,
        )
    )


def test_whitelist_accepts_pytest_target_and_rejects_shell() -> None:
    assert whitelist_test_command("pytest tests/test_foo.py") == [
        "pytest",
        "tests/test_foo.py",
    ]
    with pytest.raises(ValueError):
        whitelist_test_command("pytest tests/test_foo.py && rm -rf /")
    with pytest.raises(ValueError):
        whitelist_test_command("curl http://example.com")


def test_budget_counter_stops_after_max_tool_calls() -> None:
    observer = TestDiagnosticObserver(
        workspace_dir="/tmp",
        read_log=lambda _ref: "log",
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": 1, "output": "still failing"},
        clock=lambda: 0.0,
    )
    intent = ObservationIntent(
        question="Why did the test fail?",
        belief_to_update="failure cause",
        acceptable_sources=("log", "git_diff", "whitelist_test"),
        expected_information_gain=0.7,
        budget=GoalBudget(max_tool_calls=1, max_wall_seconds=30, max_tokens=100, max_network_requests=0),
        allowed_actions=("read_log", "read_diff", "run_whitelist_test"),
        stop_conditions=("The goal budget is exhausted.",),
    )

    result = observer.run(intent, log_ref="test-log:abc", source_command="pytest tests/test_foo.py")

    assert result.stop_reason == "budget_exhausted"
    assert result.usage.tool_calls == 1
    assert result.steps[0].action == "read_log"
    assert all(step.action != "run_whitelist_test" for step in result.steps)


def test_observer_runs_log_diff_and_one_whitelisted_test() -> None:
    calls: list[str] = []

    def run_test(command: str) -> dict:
        calls.append(command)
        return {"exit_code": 1, "output": "still failing"}

    observer = TestDiagnosticObserver(
        workspace_dir="/tmp",
        read_log=lambda ref: f"contents of {ref}",
        read_diff=lambda cmd: f"diff for {cmd}",
        run_test=run_test,
        clock=lambda: 0.0,
    )
    intent = ObservationIntent(
        question="Why did the test fail?",
        belief_to_update="failure cause",
        acceptable_sources=("log", "git_diff", "whitelist_test"),
        expected_information_gain=0.7,
        budget=GoalBudget(max_tool_calls=5, max_network_requests=0),
        allowed_actions=("read_log", "read_diff", "run_whitelist_test"),
        stop_conditions=("The smallest reproducible cause is isolated or cannot be reproduced.",),
    )

    result = observer.run(intent, log_ref="test-log:abc", source_command="pytest tests/test_foo.py")

    assert [step.action for step in result.steps] == [
        "read_log",
        "read_diff",
        "run_whitelist_test",
    ]
    assert calls == ["pytest tests/test_foo.py"]
    assert result.stop_reason == "completed"
    assert result.usage.tool_calls == 3
    assert result.usage.network_requests == 0


def test_observer_stops_when_cancelled() -> None:
    observer = TestDiagnosticObserver(
        workspace_dir="/tmp",
        read_log=lambda _ref: "log",
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": 1, "output": "fail"},
        clock=lambda: 0.0,
        should_cancel=lambda: True,
    )
    intent = ObservationIntent(
        question="Why?",
        belief_to_update="cause",
        acceptable_sources=("log",),
        expected_information_gain=0.5,
        budget=GoalBudget(max_tool_calls=5),
        allowed_actions=("read_log", "read_diff", "run_whitelist_test"),
        stop_conditions=("cancelled",),
    )

    result = observer.run(intent, log_ref="test-log:abc", source_command="pytest tests/test_foo.py")

    assert result.stop_reason == "cancelled"
    assert result.steps == []


def test_observer_records_tool_exception_and_stops() -> None:
    observer = TestDiagnosticObserver(
        workspace_dir="/tmp",
        read_log=lambda _ref: (_ for _ in ()).throw(RuntimeError("disk missing")),
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": 0, "output": "ok"},
        clock=lambda: 0.0,
    )
    intent = ObservationIntent(
        question="Why?",
        belief_to_update="cause",
        acceptable_sources=("log", "git_diff"),
        expected_information_gain=0.5,
        budget=GoalBudget(max_tool_calls=5),
        allowed_actions=("read_log", "read_diff", "run_whitelist_test"),
        stop_conditions=("tool error",),
    )

    result = observer.run(intent, log_ref="test-log:abc", source_command="pytest tests/test_foo.py")

    assert result.stop_reason == "tool_error"
    assert result.steps[0].status == "error"
    assert "disk missing" in result.steps[0].summary


def test_queued_test_failure_completes_a_bounded_investigation(tmp_path) -> None:
    runs: list[str] = []
    runtime = _runtime(
        tmp_path,
        observer=TestDiagnosticObserver(
            workspace_dir=str(tmp_path),
            read_log=lambda ref: f"log:{ref}",
            read_diff=lambda cmd: f"diff:{cmd}",
            run_test=lambda cmd: runs.append(cmd) or {"exit_code": 1, "output": "still failing"},
            clock=lambda: 100.0,
        ),
    )
    _fail_once(runtime)

    runtime.tick(now=100.0)
    snapshot = runtime.observe_due(now=100.0)
    goal = snapshot["goals"][0]
    observation = snapshot["observations"][0]

    assert goal["status"] == "waiting"
    assert observation["stop_reason"] in {"completed", "stop_condition"}
    assert [step["action"] for step in observation["steps"]] == [
        "read_log",
        "read_diff",
        "run_whitelist_test",
    ]
    assert observation["usage"]["tool_calls"] == 3
    assert observation["usage"]["network_requests"] == 0
    assert runs == ["pytest tests/test_foo.py"]
    assert snapshot["automatic_execution"] is False


def test_pause_stops_an_in_flight_observation(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _fail_once(runtime)
    runtime.tick(now=100.0)
    goal_id = runtime.snapshot()["goals"][0]["id"]

    def read_log(_ref: str) -> str:
        runtime.transition_goal(goal_id, "pause")
        return "log"

    runtime._observer = TestDiagnosticObserver(
        workspace_dir=str(tmp_path),
        read_log=read_log,
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": 1, "output": "fail"},
        clock=lambda: 100.0,
        should_cancel=lambda: runtime.snapshot()["goals"][0]["status"] == "paused",
    )

    snapshot = runtime.observe_due(now=100.0)

    assert snapshot["goals"][0]["status"] == "paused"
    assert snapshot["observations"][0]["stop_reason"] == "cancelled"
    assert snapshot["observations"][0]["usage"]["tool_calls"] <= 1


def test_scheduler_runs_observation_without_a_chat_message(tmp_path) -> None:
    from inknote_agent.autonomy.scheduler import AutonomyScheduler

    runs: list[str] = []
    runtime = _runtime(
        tmp_path,
        observer=TestDiagnosticObserver(
            workspace_dir=str(tmp_path),
            read_log=lambda _ref: "log",
            read_diff=lambda _cmd: "diff",
            run_test=lambda cmd: runs.append(cmd) or {"exit_code": 0, "output": "ok"},
            clock=lambda: 100.0,
        ),
    )
    _fail_once(runtime)
    scheduler = AutonomyScheduler(runtime, interval_seconds=0.01, clock=lambda: 100.0)

    async def run_and_stop() -> None:
        await scheduler.start()
        await asyncio.sleep(0.03)
        await scheduler.stop()

    asyncio.run(run_and_stop())

    assert runs == ["pytest tests/test_foo.py"]
    assert runtime.snapshot()["observations"]
    assert runtime.snapshot()["goals"][0]["status"] in {"waiting", "completed"}


def test_network_actions_are_refused(tmp_path) -> None:
    observer = TestDiagnosticObserver(
        workspace_dir=str(tmp_path),
        read_log=lambda _ref: "log",
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": 1, "output": "fail"},
        clock=lambda: 0.0,
    )
    intent = ObservationIntent(
        question="Why?",
        belief_to_update="cause",
        acceptable_sources=("log", "network"),
        expected_information_gain=0.5,
        budget=GoalBudget(max_tool_calls=5, max_network_requests=0),
        allowed_actions=("read_log", "fetch_url"),
        stop_conditions=("no network",),
    )

    result = observer.run(intent, log_ref="test-log:abc", source_command="pytest tests/test_foo.py")

    assert all(step.action != "fetch_url" for step in result.steps)
    assert result.usage.network_requests == 0
