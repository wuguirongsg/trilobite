"""日程脚本执行器：把模型生成的脚本落盘后跑一次，捕获输出并判定成败。

边界：
- 只负责执行与记录，不做安全审查（安全约束由脚本自身与提示词约定）。
- 超时按进程组终止，避免留下孤儿进程。
- 脚本内容按哈希落盘，同内容复用同一文件，便于追溯与比对。
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

from tlb_agent.core.paths import data_root

DEFAULT_TIMEOUT_SECONDS = 300
MAX_OUTPUT_CHARS = 8000
_EXT = {"python": ".py", "shell": ".sh"}


def _base_dir() -> Path:
    return data_root() / "trilobite-schedule"


def write_script(schedule_id: str, body: str, lang: str) -> tuple[Path, str]:
    """落盘脚本，返回（路径, 内容哈希）。同内容复用同一文件。"""
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    ext = _EXT.get(lang, ".py")
    path = _base_dir() / "scripts" / schedule_id / f"{digest[:16]}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(body, encoding="utf-8")
    return path, digest


def _command(path: Path, lang: str) -> list[str]:
    if lang == "shell":
        return ["/bin/sh", str(path)]
    return [sys.executable, str(path)]


async def run_script(
    *,
    schedule_id: str,
    body: str,
    lang: str = "python",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    dry_run: bool = False,
) -> dict[str, Any]:
    """执行脚本并返回结构化结果。除取消失常外不抛异常。"""
    path, digest = write_script(schedule_id, body, lang)
    workdir = _base_dir() / "work" / schedule_id
    workdir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["TLB_SCHEDULE_ID"] = schedule_id
    env["TLB_SCHEDULE_SCRIPT"] = str(path)
    if dry_run:
        env["TLB_SCHEDULE_DRY_RUN"] = "1"
    else:
        env.pop("TLB_SCHEDULE_DRY_RUN", None)

    started = time.time()
    proc = await asyncio.create_subprocess_exec(
        *_command(path, lang),
        cwd=str(workdir),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )

    timed_out = False
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(), timeout=max(1, timeout_seconds)
        )
    except asyncio.TimeoutError:
        timed_out = True
        _kill_group(proc)
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=10)
        except asyncio.TimeoutError:
            stdout_b, stderr_b = b"", b""

    duration_ms = int((time.time() - started) * 1000)
    stdout = (stdout_b or b"").decode("utf-8", "replace")[:MAX_OUTPUT_CHARS]
    stderr = (stderr_b or b"").decode("utf-8", "replace")[:MAX_OUTPUT_CHARS]
    exit_code = proc.returncode if proc.returncode is not None else -1
    ok = (not timed_out) and exit_code == 0

    return {
        "ok": ok,
        "timed_out": timed_out,
        "exit_code": exit_code,
        "duration_ms": duration_ms,
        "stdout": stdout,
        "stderr": stderr,
        "script_path": str(path),
        "script_hash": digest,
        "lang": lang,
        "dry_run": dry_run,
    }


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """按进程组终止，避免子进程留下孤儿。"""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
