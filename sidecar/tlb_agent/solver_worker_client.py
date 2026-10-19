"""Run isolated solver workers with packages installed in the app-data component directory."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class SolverWorkerCommand:
    args: tuple[str, ...]
    cwd: str | None = None


@dataclass(frozen=True)
class SolverRunResult:
    output: str = ""
    error: str | None = None
    timed_out: bool = False
    unavailable: bool = False


def _creation_flags() -> int:
    return 0x0800_0000 if sys.platform == "win32" else 0


def worker_environment() -> dict[str, str]:
    """Internal JSON pipes are UTF-8 regardless of the sidecar's locale."""
    env = os.environ.copy()
    # Solver/Python workers execute agent-supplied code.
    env.pop("TLB_HOST_TOKEN", None)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def solver_worker_command() -> SolverWorkerCommand:
    root = str(Path(__file__).resolve().parents[1])
    return SolverWorkerCommand(
        (sys.executable, "-X", "utf8", "-m", "tlb_agent.tools.sandbox_worker"),
        root,
    )


def python_worker_command() -> SolverWorkerCommand:
    root = str(Path(__file__).resolve().parents[1])
    return SolverWorkerCommand(
        (sys.executable, "-X", "utf8", "-m", "tlb_agent.tools.sandbox_worker"),
        root,
    )


def _last_json_object(text: str) -> tuple[dict, str]:
    lines = text.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        line = line.strip()
        if not line:
            continue
        value = json.loads(line)
        if isinstance(value, dict):
            prefix = "\n".join(lines[:index]).strip()
            return value, prefix
    raise ValueError("worker did not return JSON")


def run_solver_code(sandbox: str, code: str, timeout_seconds: float) -> SolverRunResult:
    command = solver_worker_command()
    try:
        payload = json.dumps(
            {"sandbox": sandbox, "code": code},
            ensure_ascii=False,
        )
        completed = subprocess.run(
            command.args,
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=worker_environment(),
            timeout=timeout_seconds,
            cwd=command.cwd,
            creationflags=_creation_flags(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return SolverRunResult(timed_out=True)
    except OSError as error:
        return SolverRunResult(error=f"启动推理求解器工作进程失败: {error}", unavailable=True)

    try:
        result, prefix = _last_json_object(completed.stdout)
    except (ValueError, json.JSONDecodeError):
        detail = completed.stderr.strip() or completed.stdout.strip() or "worker 返回了无效结果"
        return SolverRunResult(error=detail)
    return SolverRunResult(
        output="\n".join(
            part for part in (prefix, str(result.get("output") or "").strip()) if part
        ),
        error=str(result["error"]) if result.get("error") else None,
    )


def get_solver_status() -> tuple[dict[str, bool], dict[str, str]]:
    command = solver_worker_command()
    try:
        completed = subprocess.run(
            (sys.executable, "-X", "utf8", "-m", "tlb_agent.solver_probe"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=worker_environment(),
            timeout=30,
            cwd=command.cwd,
            creationflags=_creation_flags(),
            check=False,
        )
        payload, _ = _last_json_object(completed.stdout)
        packages = {
            package: bool(value)
            for package, value in dict(payload.get("packages") or {}).items()
        }
        diagnostics = {
            package: str(value)
            for package, value in dict(payload.get("diagnostics") or {}).items()
        }
        for package in ("z3-solver", "ortools", "open-spiel"):
            packages.setdefault(package, False)
        return packages, diagnostics
    except (OSError, subprocess.TimeoutExpired, ValueError, json.JSONDecodeError) as error:
        packages = {"z3-solver": False, "ortools": False, "open-spiel": False}
        return packages, {package: str(error) for package in packages}
