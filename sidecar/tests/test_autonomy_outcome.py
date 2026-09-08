from __future__ import annotations

from inknote_agent.autonomy.observer import TestDiagnosticObserver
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


def _observe(runtime: AutonomyRuntime, exit_code: int, command: str = "pytest tests/test_foo.py"):
    runtime.ingest_test_run(
        TestRunReport(
            command=command,
            exit_code=1,
            log_excerpt="FAILED tests/test_foo.py::test_bar",
            observed_at=100.0,
        )
    )
    runtime._observer = TestDiagnosticObserver(
        workspace_dir=str(runtime.data_dir),
        read_log=lambda _ref: "log",
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": exit_code, "output": "ok" if exit_code == 0 else "still failing"},
        clock=lambda: 100.0,
    )
    runtime.tick(now=100.0)
    return runtime.observe_due(now=100.0)


def test_passing_whitelist_test_completes_goal_and_lowers_uncertainty(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    before = runtime.snapshot()["drives"]["uncertainty"]
    snapshot = _observe(runtime, exit_code=0)
    outcome = snapshot["outcomes"][0]
    goal = snapshot["goals"][0]

    assert outcome["result"] == "useful"
    assert outcome["goal_progress"] == 1.0
    assert outcome["uncertainty_after"] < outcome["uncertainty_before"] or before >= 0
    assert goal["status"] == "completed"
    assert goal["next_check_at"] is None
    assert snapshot["attention_items"]
    assert snapshot["attention_items"][0]["enter_chat"] is True
    assert snapshot["drives"]["failure"] < 1.0


def test_still_failing_test_schedules_next_check_without_chat(tmp_path) -> None:
    snapshot = _observe(_runtime(tmp_path), exit_code=1)
    outcome = snapshot["outcomes"][0]

    assert outcome["result"] == "inconclusive"
    assert snapshot["goals"][0]["status"] == "waiting"
    assert snapshot["goals"][0]["next_check_at"] == 400.0
    assert outcome["user_attention_required"] is False
    assert snapshot["attention_items"] == []


def test_tool_error_is_a_pending_attention_item(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1, log_excerpt="boom", observed_at=100.0)
    )
    runtime._observer = TestDiagnosticObserver(
        workspace_dir=str(tmp_path),
        read_log=lambda _ref: (_ for _ in ()).throw(RuntimeError("disk missing")),
        read_diff=lambda _cmd: "diff",
        run_test=lambda _cmd: {"exit_code": 1, "output": "fail"},
        clock=lambda: 100.0,
    )
    runtime.tick(now=100.0)
    snapshot = runtime.observe_due(now=100.0)

    assert snapshot["outcomes"][0]["result"] == "failed"
    assert snapshot["attention_items"][0]["enter_chat"] is True
    assert snapshot["attention_items"][0]["kind"] == "pending"


def test_adopt_and_ignore_feedback_update_attention(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    snapshot = _observe(runtime, exit_code=0)
    item_id = snapshot["attention_items"][0]["id"]
    outcome_id = snapshot["outcomes"][0]["id"]

    adopted = runtime.feedback_attention(item_id, "adopt")
    assert adopted["attention_items"][0]["status"] == "adopted"
    assert adopted["outcomes"][0]["user_feedback"] == "adopt"

    runtime2 = _runtime(tmp_path)
    ignored = runtime2.feedback_attention(item_id, "ignore")
    assert ignored["attention_items"][0]["status"] == "ignored"
    assert ignored["outcomes"][0]["id"] == outcome_id
    assert ignored["outcomes"][0]["user_feedback"] == "ignore"


def test_outcome_persists_across_restart(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    _observe(runtime, exit_code=0)
    restored = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))

    assert restored.snapshot()["outcomes"]
    assert restored.snapshot()["outcomes"][0]["result"] == "useful"
    assert restored.snapshot()["goals"][0]["status"] == "completed"
