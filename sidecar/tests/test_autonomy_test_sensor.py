from __future__ import annotations

import asyncio

import pytest

from inknote_agent.autonomy.reflex import ReflexConfig
from inknote_agent.autonomy.runtime import AutonomyRuntime
from inknote_agent.autonomy.sensors.test_run import TestRunReport, adapt_test_run


def _runtime(tmp_path) -> AutonomyRuntime:
    return AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0),
    )


def test_nonzero_exit_is_failure_without_reading_log_text() -> None:
    event = adapt_test_run(
        TestRunReport(
            command="pytest tests/test_foo.py",
            exit_code=1,
            log_excerpt="this log mentions ERROR but must not be classified by text",
        )
    )

    assert event.source == "process"
    assert event.kind == "tool_failure"
    assert event.dedupe_key == "test-run:pytest tests/test_foo.py"
    assert "ERROR" not in event.summary
    assert event.payload_ref == ""


def test_zero_exit_is_success_even_if_log_contains_failed() -> None:
    event = adapt_test_run(
        TestRunReport(
            command="pytest tests/test_foo.py",
            exit_code=0,
            log_excerpt="FAILED test_foo.py::test_bar",
        )
    )

    assert event.kind == "task_completed"
    assert "FAILED" not in event.summary


def test_timeout_flag_uses_structured_error_type_not_log_text() -> None:
    event = adapt_test_run(
        TestRunReport(
            command="pytest tests/test_foo.py",
            exit_code=1,
            error_type="timeout",
            log_excerpt="AssertionError: expected 1",
        )
    )

    assert event.kind == "tool_failure"
    assert "timeout" in event.summary
    assert "AssertionError" not in event.summary


def test_unknown_error_type_is_rejected() -> None:
    with pytest.raises(ValueError, match="error_type"):
        adapt_test_run(
            TestRunReport(
                command="pytest",
                exit_code=1,
                error_type="looks_like_an_assertion_from_logs",
            )
        )


def test_failure_enters_agenda_without_a_chat_message(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(
            command="pytest tests/test_foo.py",
            exit_code=1,
            log_excerpt="short failing output",
            observed_at=100.0,
        )
    )

    snapshot = runtime.snapshot()
    goal = snapshot["goals"][0]
    event = snapshot["recent_events"][0]

    assert len(snapshot["goals"]) == 1
    assert goal["drive"] == "failure"
    assert event["source"] == "process"
    assert event["payload_ref"].startswith("test-log:")
    assert "short failing output" not in event["summary"]
    log_path = tmp_path / "test-logs" / f"{event['payload_ref'].removeprefix('test-log:')}.log"
    assert log_path.read_text(encoding="utf-8") == "short failing output"


def test_identical_failures_merge_into_one_goal(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1, log_excerpt="a")
    )
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1, log_excerpt="b")
    )

    snapshot = runtime.snapshot()
    assert len(snapshot["goals"]) == 1
    assert len(snapshot["goals"][0]["evidence_refs"]) == 2


def test_success_after_failure_does_not_create_another_goal(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1, log_excerpt="fail")
    )
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=0, log_excerpt="ok")
    )

    snapshot = runtime.snapshot()
    assert len(snapshot["goals"]) == 1
    kinds = [item["kind"] for item in snapshot["recent_events"]]
    assert "task_completed" in kinds
    assert "tool_failure" in kinds


def test_missing_log_still_records_failure(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(command="pytest tests/test_foo.py", exit_code=1)
    )

    snapshot = runtime.snapshot()
    assert len(snapshot["goals"]) == 1
    assert snapshot["recent_events"][0]["payload_ref"] == ""


def test_log_excerpt_is_truncated_to_a_reference(tmp_path) -> None:
    runtime = _runtime(tmp_path)
    runtime.ingest_test_run(
        TestRunReport(
            command="pytest tests/test_foo.py",
            exit_code=1,
            log_excerpt="x" * 20_000,
        )
    )

    event = runtime.snapshot()["recent_events"][0]
    log_path = tmp_path / "test-logs" / f"{event['payload_ref'].removeprefix('test-log:')}.log"
    assert len(log_path.read_text(encoding="utf-8")) <= 8192
    assert len(event["summary"]) < 200


def test_test_run_endpoint_ingests_without_chat(tmp_path, monkeypatch) -> None:
    from inknote_agent import server

    runtime = _runtime(tmp_path)
    monkeypatch.setattr(server, "get_autonomy_runtime", lambda: runtime)

    result = asyncio.run(
        server.ingest_test_run_sensor(
            server.TestRunRequest(
                command="pytest tests/test_foo.py",
                exit_code=1,
                log_excerpt="boom",
            )
        )
    )

    assert result["accepted"] is True
    assert len(result["state"]["goals"]) == 1
    assert result["state"]["goals"][0]["drive"] == "failure"
