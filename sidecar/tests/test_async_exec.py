"""异步沙箱任务 start_*_job / check_job / kill_job 回归测试。"""

from __future__ import annotations

import asyncio
import json

import pytest

from tlb_agent.tools import async_exec as async_mod


def _clean():
    async_mod.reset_jobs_for_tests()


async def _wait_terminal(job_id: str, timeout_s: float = 30.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout_s
    while asyncio.get_running_loop().time() < deadline:
        raw = await async_mod.check_job.ainvoke({"job_id": job_id})
        data = json.loads(raw)
        if data.get("status") not in ("queued", "running"):
            return data
        await asyncio.sleep(0.1)
    raise TimeoutError(f"job {job_id} did not finish within {timeout_s}s")


def test_start_z3_job_completes():
    _clean()

    async def scenario():
        start = await async_mod.start_z3_job.ainvoke({
            "code": (
                "from z3 import *\n"
                "x = Int('x')\n"
                "s = Solver()\n"
                "s.add(x > 0, x < 2)\n"
                "print(s.check(), s.model())\n"
            ),
        })
        meta = json.loads(start)
        assert meta["ok"] is True
        assert meta["status"] in ("queued", "running")
        result = await _wait_terminal(meta["job_id"])
        assert result["status"] == "completed"
        assert "sat" in result["output"]
        assert result["error"] is None

    asyncio.run(scenario())
    _clean()


def test_kill_python_job_stops_process():
    _clean()

    async def scenario():
        start = await async_mod.start_python_job.ainvoke({
            "code": (
                "import time\n"
                "while True:\n"
                "    time.sleep(0.2)\n"
            ),
        })
        job_id = json.loads(start)["job_id"]

        for _ in range(50):
            job = async_mod._JOBS[job_id]
            if job.proc is not None and job.status == "running":
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("subprocess did not start")

        pid = job.proc.pid
        killed = await async_mod.kill_job.ainvoke({"job_id": job_id})
        data = json.loads(killed)
        assert data["status"] == "killed"

        await asyncio.sleep(0.3)
        assert job.proc.returncode is not None

        checked = json.loads(await async_mod.check_job.ainvoke({"job_id": job_id}))
        assert checked["status"] == "killed"
        assert pid > 0

    asyncio.run(scenario())
    _clean()


def test_hard_timeout_kills_job(monkeypatch):
    _clean()
    monkeypatch.setattr(async_mod, "_HARD_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(async_mod, "_CHECK_POLL_SECONDS", 0.5)

    async def scenario():
        start = await async_mod.start_python_job.ainvoke({
            "code": (
                "import time\n"
                "time.sleep(30)\n"
                "print('should not reach')\n"
            ),
        })
        job_id = json.loads(start)["job_id"]
        result = await _wait_terminal(job_id, timeout_s=10.0)
        assert result["status"] == "timeout"
        assert "硬超时" in (result.get("error") or "")

    asyncio.run(scenario())
    _clean()


def test_check_unknown_job():
    _clean()

    async def scenario():
        raw = await async_mod.check_job.ainvoke({"job_id": "does-not-exist"})
        data = json.loads(raw)
        assert data["ok"] is False

    asyncio.run(scenario())
    _clean()


@pytest.mark.parametrize("code, expected, status", [
    ("print('中文🙂')", "中文🙂", "completed"),
    ("int('中文错误🙂')", "中文错误🙂", "failed"),
])
def test_async_worker_unicode_roundtrip(monkeypatch, code, expected, status):
    _clean()
    monkeypatch.setenv("PYTHONIOENCODING", "cp936")
    monkeypatch.setenv("PYTHONUTF8", "0")

    async def scenario():
        start = json.loads(await async_mod.start_python_job.ainvoke({"code": code}))
        result = await _wait_terminal(start["job_id"], timeout_s=20)
        assert result["status"] == status
        text = result["error"] if status == "failed" else result["output"]
        assert expected in text
        assert "�" not in text

    asyncio.run(scenario())
    _clean()
