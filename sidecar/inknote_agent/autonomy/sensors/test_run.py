from __future__ import annotations

from dataclasses import dataclass

from inknote_agent.autonomy.models import PerceptEvent

_ALLOWED_ERROR_TYPES = {"test_failure", "timeout", "crash", "cancelled"}
_MAX_SUMMARY_COMMAND = 120


@dataclass(frozen=True)
class TestRunReport:
    __test__ = False
    command: str
    exit_code: int
    error_type: str | None = None
    log_excerpt: str | None = None
    log_ref: str | None = None
    observed_at: float | None = None


def adapt_test_run(
    report: TestRunReport,
    *,
    payload_ref: str = "",
) -> PerceptEvent:
    command = " ".join((report.command or "").split())
    if not command:
        raise ValueError("test run command is required")

    error_type = _resolve_error_type(report.exit_code, report.error_type)
    if error_type == "success":
        kind = "task_completed"
        summary = f"{command[:_MAX_SUMMARY_COMMAND]} completed (exit 0)"
        salience = 0.35
        novelty = 0.2
    else:
        kind = "tool_failure"
        summary = (
            f"{command[:_MAX_SUMMARY_COMMAND]} failed "
            f"(exit {int(report.exit_code)}, {error_type})"
        )
        salience = 1.0
        novelty = 1.0

    kwargs: dict = {
        "source": "process",
        "kind": kind,
        "summary": summary,
        "salience": salience,
        "novelty": novelty,
        "confidence": 1.0,
        "cost": 0.1,
        "risk": 0.0,
        "dedupe_key": f"test-run:{command}",
        "payload_ref": payload_ref,
    }
    if report.observed_at is not None:
        kwargs["observed_at"] = float(report.observed_at)
    return PerceptEvent(**kwargs)


def _resolve_error_type(exit_code: int, error_type: str | None) -> str:
    if int(exit_code) == 0:
        return "success"
    if error_type is None or error_type == "":
        return "test_failure"
    normalized = str(error_type).strip().lower()
    if normalized not in _ALLOWED_ERROR_TYPES:
        raise ValueError(f"unsupported test-run error_type: {error_type}")
    return normalized
