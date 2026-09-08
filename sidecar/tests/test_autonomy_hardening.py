from __future__ import annotations

import json

from inknote_agent.autonomy.observer import TestDiagnosticObserver
from inknote_agent.autonomy.reflex import ReflexConfig
from inknote_agent.autonomy.runtime import AutonomyRuntime
from inknote_agent.autonomy.sensors.test_run import TestRunReport


def _runtime(tmp_path, clock=lambda: 100.0, **kwargs) -> AutonomyRuntime:
    return AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0, max_candidates=20),
        workspace_dir=tmp_path,
        clock=clock,
        **kwargs,
    )


def _observer(exit_code: int = 1, clock=lambda: 100.0) -> TestDiagnosticObserver:
    return TestDiagnosticObserver(
        workspace_dir="/tmp",
        read_log=lambda _ref: "log",
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": exit_code, "output": "still failing"},
        clock=clock,
    )


def test_corrupt_state_is_quarantined_and_healthy_snapshot_restored(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1, log_excerpt="boom", observed_at=100.0)
    )
    healthy = (tmp_path / "reflex-state.json").read_text(encoding="utf-8")
    (tmp_path / "reflex-state.json").write_text("{not-json", encoding="utf-8")

    restored = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))
    snapshot = restored.snapshot()

    corrupt_files = list(tmp_path.glob("reflex-state.corrupt-*.json"))
    assert corrupt_files, "corrupt state must be retained"
    assert json.loads(healthy)["goals"]
    assert len(snapshot["goals"]) == 1
    assert snapshot["health_alerts"]
    assert snapshot["health_alerts"][0]["kind"] == "state_corrupt"


def test_event_log_and_finished_goals_are_retained_not_unbounded(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    for index in range(30):
        runtime.ingest_test_run(
            TestRunReport(
                command=f"pytest tests/test_{index}.py",
                exit_code=1,
                log_excerpt="fail",
                observed_at=100.0 + index,
            )
        )
    runtime._compact_history(now=100.0 + 86_400)

    snapshot = runtime.snapshot()
    lines = (tmp_path / "events.jsonl").read_text(encoding="utf-8").count("\n")
    assert lines <= 200
    assert snapshot["seen_event_keys"] <= 200
    assert len(snapshot["goals"]) <= 20


def test_repeated_identical_observation_is_loop_detected(tmp_path) -> None:
    clock = {"now": 100.0}
    runtime = _runtime(tmp_path, clock=lambda: clock["now"], observer=_observer(clock=lambda: clock["now"]))
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1, log_excerpt="fail", observed_at=100.0)
    )
    runtime.tick(now=100.0)
    first = runtime.observe_due(now=100.0)
    clock["now"] = 500.0
    runtime.tick(now=500.0)
    second = runtime.observe_due(now=500.0)

    assert first["outcomes"][0]["result"] == "inconclusive"
    assert second["observations"][0]["stop_reason"] == "loop_detected"
    assert len(second["observations"]) == 1
    assert second["metrics"]["tool_calls"] == first["metrics"]["tool_calls"]


def test_virtual_day_replay_survives_restart_and_duplicate_events(tmp_path) -> None:
    clock = {"now": 0.0}

    def now() -> float:
        return clock["now"]

    runtime = _runtime(tmp_path, clock=now, observer=_observer(clock=now))
    for hour in range(0, 25, 2):
        clock["now"] = hour * 3600.0
        runtime.ingest_test_run(
            TestRunReport(
                command="pytest tests/test_foo.py",
                exit_code=1,
                log_excerpt="fail",
                observed_at=clock["now"],
            )
        )
        runtime.tick(now=clock["now"])
        runtime.observe_due(now=clock["now"])

    restored = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0),
        clock=now,
        observer=_observer(clock=now),
    )
    clock["now"] = 25 * 3600.0
    restored.tick(now=clock["now"])
    restored.observe_due(now=clock["now"])
    snapshot = restored.snapshot()

    assert len(snapshot["goals"]) == 1
    assert snapshot["metrics"]["tool_calls"] <= 9
    assert snapshot["metrics"]["useful_outcome_rate"] >= 0.0
    assert len(snapshot["attention_items"]) <= 1
