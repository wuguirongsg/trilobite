"""异步沙箱任务：start_z3_job / start_python_job / check_job / kill_job。

在真实 OS 子进程中执行代码（可 process.kill() 强制终止），解决 Thread+join
超时后线程仍裸奔、互相拖累的问题。求解器任务统一交给隔离工作进程。
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.tools import tool
from tlb_agent.solver_worker_client import (
    python_worker_command,
    solver_worker_command,
    worker_environment,
)

SandboxKind = Literal["z3", "python", "ortools", "openspiel"]
JobStatus = Literal["queued", "running", "completed", "failed", "killed", "timeout"]

_HARD_TIMEOUT_SECONDS = 300
_CHECK_POLL_SECONDS = 6.0
_CHECK_INTERVAL_SECONDS = 0.4

@dataclass
class JobRecord:
    id: str
    sandbox: SandboxKind
    status: JobStatus = "queued"
    output: str = ""
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    proc: asyncio.subprocess.Process | None = None
    _task: asyncio.Task | None = field(default=None, repr=False)


_JOBS: dict[str, JobRecord] = {}
_JOBS_LOCK = asyncio.Lock()


def _worker_command(sandbox: SandboxKind):
    if sandbox == "python":
        return python_worker_command()
    command = solver_worker_command()
    return command


def _format_job(job: JobRecord) -> str:
    payload = {
        "ok": True,
        "job_id": job.id,
        "sandbox": job.sandbox,
        "status": job.status,
        "output": job.output,
        "error": job.error,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "elapsed_s": round((job.finished_at or time.time()) - job.started_at, 2),
    }
    return json.dumps(payload, ensure_ascii=False)


async def _supervise(job: JobRecord, code: str) -> None:
    job.status = "running"
    try:
        worker = _worker_command(job.sandbox)
        creationflags = 0x0800_0000 if sys.platform == "win32" else 0
        proc = await asyncio.create_subprocess_exec(
            *worker.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=worker.cwd,
            creationflags=creationflags,
            env=worker_environment(),
        )
        job.proc = proc
        payload = json.dumps(
            {"sandbox": job.sandbox, "code": code},
            ensure_ascii=False,
        ).encode("utf-8")
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=payload),
                timeout=_HARD_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            if job.status == "killed":
                return
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
            job.status = "timeout"
            job.error = f"硬超时（{_HARD_TIMEOUT_SECONDS}s），进程已终止"
            job.finished_at = time.time()
            return

        if job.status == "killed":
            return

        text = (stdout or b"").decode("utf-8", errors="replace").strip()
        err_text = (stderr or b"").decode("utf-8", errors="replace").strip()
        try:
            lines = text.splitlines()
            result = json.loads(lines[-1]) if lines else {}
            prefix = "\n".join(lines[:-1]).strip()
        except (json.JSONDecodeError, IndexError):
            job.status = "failed"
            job.output = text
            job.error = err_text or "worker 返回了非 JSON 输出"
            job.finished_at = time.time()
            return

        job.output = "\n".join(
            part
            for part in (prefix, (result.get("output") or "").strip())
            if part
        )
        job.error = result.get("error")
        if err_text and not job.error:
            job.error = err_text
        job.status = "failed" if job.error else "completed"
        job.finished_at = time.time()
    except Exception as e:  # noqa: BLE001
        if job.status != "killed":
            job.status = "failed"
            job.error = str(e)
            job.finished_at = time.time()


async def _spawn(sandbox: SandboxKind, code: str) -> JobRecord:
    job_id = str(uuid.uuid4())
    job = JobRecord(id=job_id, sandbox=sandbox)
    async with _JOBS_LOCK:
        _JOBS[job_id] = job
    job._task = asyncio.create_task(_supervise(job, code), name=f"sandbox-job:{job_id}")
    return job


def reset_jobs_for_tests() -> None:
    """测试用：清空注册表（不杀进程）。"""
    _JOBS.clear()


@tool
async def start_z3_job(code: str, purpose: str = "") -> str:
    """启动后台 Z3 沙箱任务（子进程，硬超时 300s，可 check_job / kill_job）。

    适用长耗时约束求解/出题生成；短任务（≤30s）优先用同步的 solve_with_z3。
    沙箱规则同 solve_with_z3：仅允许 import z3，代码按「翻译表→求解→复核」三段式。
    立即返回 job_id，不要声称已完成；用 check_job 轮询，必要时 kill_job 终止。
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    """
    job = await _spawn("z3", code)
    return json.dumps(
        {"ok": True, "job_id": job.id, "status": job.status, "sandbox": "z3"},
        ensure_ascii=False,
    )


@tool
async def start_ortools_job(code: str, purpose: str = "") -> str:
    """启动后台 OR-Tools 沙箱任务（子进程，硬超时 300s，可 check_job / kill_job）。

    适用大规模 MIP/CP-SAT 问题；短任务（≤60s）优先用同步的 solve_with_ortools。
    沙箱规则同 solve_with_ortools：仅允许 import ortools / math，代码按「建模→求解→解读」三段式。
    立即返回 job_id，不要声称已完成；用 check_job 轮询，必要时 kill_job 终止。
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    """
    job = await _spawn("ortools", code)
    return json.dumps(
        {"ok": True, "job_id": job.id, "status": job.status, "sandbox": "ortools"},
        ensure_ascii=False,
    )


@tool
async def start_openspiel_job(code: str, purpose: str = "") -> str:
    """启动后台 OpenSpiel 沙箱任务（子进程，硬超时 300s，可 check_job / kill_job）。

    适用大规模/长耗时博弈模拟或复杂 CFR/MCTS 迭代；短任务（≤60s）优先用同步的 solve_with_openspiel。
    沙箱规则同 solve_with_openspiel：仅允许 import pyspiel / open_spiel / math / numpy，代码按「建模→求解→解读」三段式。
    立即返回 job_id，不要声称已完成；用 check_job 轮询，必要时 kill_job 终止。
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    """
    job = await _spawn("openspiel", code)
    return json.dumps(
        {"ok": True, "job_id": job.id, "status": job.status, "sandbox": "openspiel"},
        ensure_ascii=False,
    )


@tool
async def start_python_job(code: str, purpose: str = "") -> str:
    """启动后台 Python 沙箱任务（子进程，硬超时 300s，可 check_job / kill_job）。

    适用长耗时 Python 脚本；短任务（≤10s）优先用同步的 python_repl。
    立即返回 job_id，不要声称已完成；用 check_job 轮询，必要时 kill_job 终止。
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    """
    job = await _spawn("python", code)
    return json.dumps(
        {"ok": True, "job_id": job.id, "status": job.status, "sandbox": "python"},
        ensure_ascii=False,
    )


@tool
async def check_job(job_id: str) -> str:
    """查询后台沙箱任务状态；若仍在跑，内部最多等待约 6 秒再返回（减少空转轮询）。

    返回 JSON：status（queued/running/completed/failed/killed/timeout）、output、error。
    completed 时 output 为 print() 捕获内容；failed/timeout/killed 时看 error。
    """
    job = _JOBS.get(job_id)
    if job is None:
        return json.dumps({"ok": False, "error": f"未知 job_id: {job_id}"}, ensure_ascii=False)

    deadline = time.monotonic() + _CHECK_POLL_SECONDS
    while job.status in ("queued", "running") and time.monotonic() < deadline:
        await asyncio.sleep(_CHECK_INTERVAL_SECONDS)

    return _format_job(job)


@tool
async def kill_job(job_id: str) -> str:
    """强制终止后台沙箱任务（OS 级 kill，不是假超时）。

    已结束的任务返回当前状态，不重复杀。终止后 status=killed。
    """
    job = _JOBS.get(job_id)
    if job is None:
        return json.dumps({"ok": False, "error": f"未知 job_id: {job_id}"}, ensure_ascii=False)

    if job.status not in ("queued", "running"):
        return _format_job(job)

    job.status = "killed"
    job.error = "已被 kill_job 终止"
    job.finished_at = time.time()
    proc = job.proc
    if proc is not None and proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        try:
            await proc.wait()
        except Exception:  # noqa: BLE001
            pass
    return _format_job(job)


ASYNC_Z3_JOB_TOOLS: list = [start_z3_job, check_job, kill_job]
ASYNC_ORTOOLS_JOB_TOOLS: list = [start_ortools_job, check_job, kill_job]
GAME_THEORY_ASYNC_TOOLS: tuple = (start_openspiel_job,)
ASYNC_PYTHON_JOB_TOOLS: list = [start_python_job, check_job, kill_job]
