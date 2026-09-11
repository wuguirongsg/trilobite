from __future__ import annotations

import shlex
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .models import GoalBudget, ObservationIntent

_TEST_BINARIES = {
    "pytest",
    "python",
    "python3",
    "cargo",
    "npm",
    "pnpm",
    "vitest",
    "npx",
}
_SHELL_METACHAR = set(";&|`$><")
_MAX_OUTPUT = 8192


class BudgetExhausted(RuntimeError):
    """Raised when a hard observation budget is exceeded."""


@dataclass
class BudgetUsage:
    wall_seconds: float = 0.0
    tokens: int = 0
    tool_calls: int = 0
    network_requests: int = 0

    def as_dict(self) -> dict[str, int | float]:
        return asdict(self)


@dataclass(frozen=True)
class ObservationStep:
    action: str
    status: str
    summary: str
    evidence_ref: str = ""

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class ObservationResult:
    intent_id: str
    steps: list[ObservationStep] = field(default_factory=list)
    usage: BudgetUsage = field(default_factory=BudgetUsage)
    stop_reason: str = "completed"
    status: str = "completed"

    def as_dict(self) -> dict[str, Any]:
        return {
            "intent_id": self.intent_id,
            "steps": [step.as_dict() for step in self.steps],
            "usage": self.usage.as_dict(),
            "stop_reason": self.stop_reason,
            "status": self.status,
        }


def whitelist_test_command(command: str) -> list[str]:
    text = " ".join((command or "").split())
    if not text:
        raise ValueError("test command is required")
    if any(char in text for char in _SHELL_METACHAR):
        raise ValueError("test command contains shell metacharacters")
    try:
        argv = shlex.split(text, posix=True)
    except ValueError as exc:
        raise ValueError("test command is not a safe argv list") from exc
    if not argv or argv[0] not in _TEST_BINARIES:
        raise ValueError(f"test command is not on the whitelist: {argv[:1]}")
    if argv[0] in {"python", "python3"} and argv[1:2] != ["-m"]:
        raise ValueError("python test command must use -m pytest")
    if argv[0] == "npx" and argv[1:2] != ["vitest"]:
        raise ValueError("npx test command must invoke vitest")
    return argv


class TestDiagnosticObserver:
    """Read-only test diagnosis: log → diff → one whitelist target test."""

    __test__ = False

    def __init__(
        self,
        workspace_dir: str | Path,
        *,
        read_log: Callable[[str], str] | None = None,
        read_diff: Callable[[str], str] | None = None,
        run_test: Callable[[str], dict[str, Any]] | None = None,
        clock: Callable[[], float] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self.workspace_dir = Path(workspace_dir)
        self._read_log = read_log or self._default_read_log
        self._read_diff = read_diff or self._default_read_diff
        self._run_test = run_test or self._default_run_test
        self._clock = clock
        self._should_cancel = should_cancel or (lambda: False)

    def run(
        self,
        intent: ObservationIntent,
        *,
        log_ref: str,
        source_command: str,
        started_at: float | None = None,
    ) -> ObservationResult:
        started = float(started_at if started_at is not None else self._now())
        result = ObservationResult(intent_id=intent.id, status="running")
        pipeline = [
            action
            for action in ("read_log", "read_diff", "run_whitelist_test")
            if action in intent.allowed_actions
        ]
        for action in pipeline:
            if self._should_cancel():
                return self._finish(result, "cancelled", started)
            exhausted = self._budget_stop(intent.budget, result.usage, started)
            if exhausted:
                return self._finish(result, exhausted, started)
            try:
                step = self._execute(action, log_ref, source_command)
            except Exception as exc:  # noqa: BLE001 — observer must stop, not crash the scheduler
                result.usage.tool_calls += 1
                result.steps.append(
                    ObservationStep(
                        action=action,
                        status="error",
                        summary=str(exc)[:1000],
                    )
                )
                return self._finish(result, "tool_error", started)
            result.usage.tool_calls += 1
            result.steps.append(step)
        return self._finish(result, "completed", started)

    def _execute(self, action: str, log_ref: str, source_command: str) -> ObservationStep:
        if action == "read_log":
            text = self._read_log(log_ref)[:_MAX_OUTPUT]
            return ObservationStep(
                action=action,
                status="ok",
                summary=text[:500] or "(empty log)",
                evidence_ref=log_ref,
            )
        if action == "read_diff":
            text = self._read_diff(source_command)[:_MAX_OUTPUT]
            return ObservationStep(
                action=action,
                status="ok",
                summary=text[:500] or "(empty diff)",
                evidence_ref=f"git-diff:{source_command[:120]}",
            )
        argv = whitelist_test_command(source_command)
        payload = self._run_test(source_command)
        output = str(payload.get("output", ""))[:_MAX_OUTPUT]
        exit_code = int(payload.get("exit_code", 1))
        return ObservationStep(
            action=action,
            status="ok" if exit_code == 0 else "failed",
            summary=f"{' '.join(argv)} exited {exit_code}: {output[:400]}",
            evidence_ref=f"whitelist-test:{source_command[:120]}",
        )

    def _budget_stop(
        self,
        budget: GoalBudget,
        usage: BudgetUsage,
        started: float,
    ) -> str | None:
        usage.wall_seconds = max(0.0, self._now() - started)
        if usage.tool_calls >= budget.max_tool_calls:
            return "budget_exhausted"
        if usage.wall_seconds >= budget.max_wall_seconds:
            return "budget_exhausted"
        if usage.tokens >= budget.max_tokens > 0 and usage.tokens > 0:
            return "budget_exhausted"
        if usage.network_requests >= budget.max_network_requests and usage.network_requests > 0:
            return "budget_exhausted"
        return None

    def _finish(
        self,
        result: ObservationResult,
        stop_reason: str,
        started: float,
    ) -> ObservationResult:
        result.stop_reason = stop_reason
        result.status = "cancelled" if stop_reason == "cancelled" else (
            "failed" if stop_reason == "tool_error" else "completed"
        )
        result.usage.wall_seconds = max(0.0, self._now() - started)
        return result

    def _now(self) -> float:
        if self._clock is not None:
            return float(self._clock())
        import time

        return time.time()

    def _default_read_log(self, log_ref: str) -> str:
        if not log_ref.startswith("test-log:"):
            return ""
        run_id = log_ref.removeprefix("test-log:")
        path = self.workspace_dir / "test-logs" / f"{run_id}.log"
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")[:_MAX_OUTPUT]

    def _default_read_diff(self, command: str) -> str:
        paths = [token for token in command.split() if "/" in token or token.endswith(".py")]
        args = ["git", "diff", "--stat", "--"]
        args.extend(paths or ["."])
        try:
            completed = subprocess.run(
                args,
                cwd=self.workspace_dir,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"git diff failed: {exc}") from exc
        return (completed.stdout or completed.stderr or "")[:_MAX_OUTPUT]

    def _default_run_test(self, command: str) -> dict[str, Any]:
        argv = whitelist_test_command(command)
        try:
            completed = subprocess.run(
                argv,
                cwd=self.workspace_dir,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return {"exit_code": 1, "output": f"timeout: {exc}"}
        except OSError as exc:
            raise RuntimeError(f"whitelist test failed to start: {exc}") from exc
        output = ((completed.stdout or "") + (completed.stderr or ""))[:_MAX_OUTPUT]
        return {"exit_code": int(completed.returncode), "output": output}
