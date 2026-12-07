"""日程脚本执行器：把模型生成的脚本落盘后跑一次，捕获输出并判定成败。

边界：
- 只负责执行与记录，不做安全审查（安全约束由脚本自身与提示词约定）。
- 超时按进程组终止，避免留下孤儿进程。
- 脚本内容按哈希落盘，同内容复用同一文件，便于追溯与比对。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tlb_agent.core.paths import data_root

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 300
MAX_OUTPUT_CHARS = 8000


def _script_ext(lang: str) -> str:
    """脚本扩展名按平台给。

    Windows 的 shell 路径由 ``cmd.exe`` 执行，文件必须是 ``.cmd``/``.bat``；
    沿用 ``.sh`` 会让 cmd 直接报「不是内部或外部命令」。Python 脚本两边一致。
    """
    if lang == "shell":
        return ".cmd" if sys.platform == "win32" else ".sh"
    return ".py"


def _base_dir() -> Path:
    return data_root() / "trilobite-schedule"


def write_script(schedule_id: str, body: str, lang: str) -> tuple[Path, str]:
    """落盘脚本，返回（路径, 内容哈希）。同内容复用同一文件。"""
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    path = _base_dir() / "scripts" / schedule_id / f"{digest[:16]}{_script_ext(lang)}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(body, encoding="utf-8")
    return path, digest


def _command(path: Path, lang: str) -> list[str]:
    """构造执行命令：shell 按平台选解释器，python 始终用当前解释器。"""
    if lang == "shell":
        if sys.platform == "win32":
            # /s + 单个带引号参数：由 cmd 自己剥掉外层引号，路径含空格也能执行。
            comspec = os.environ.get("COMSPEC") or "cmd.exe"
            return [comspec, "/d", "/s", "/c", str(path)]
        return ["/bin/sh", str(path)]
    return [sys.executable, str(path)]


def _decode(raw: bytes | None) -> str:
    """解码脚本文本输出。

    Windows 上 ``cmd.exe`` 输出走控制台代码页（中文系统是 cp936），按 UTF-8 硬解
    会把中文变成替换字符、日志里看不出脚本到底打印了什么。这里复用 shell 执行器
    已有的解码策略（BOM / UTF-16LE / UTF-8 / 系统 ANSI 代码页），避免两套规则。
    """
    data = raw or b""
    if not data:
        return ""
    if sys.platform == "win32":
        from tlb_agent.tools.shell_runtime import _decode_output

        return _decode_output(data)[0]
    return data.decode("utf-8", "replace")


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
    job = None
    tree_stop = "process-group"
    spawn_kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        from tlb_agent.tools.windows_job import WindowsJob

        tree_stop = "job"
        try:
            job = WindowsJob()
        except OSError as exc:
            # 建 job 失败不静默降级：明确告警，日志里能看到「只剩单进程终止」。
            logger.warning(
                "schedule script job unavailable, tree cleanup degraded: %s", exc,
            )
            tree_stop = "single-process"
        spawn_kwargs["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        spawn_kwargs["start_new_session"] = True

    proc = await asyncio.create_subprocess_exec(
        *_command(path, lang),
        cwd=str(workdir),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **spawn_kwargs,
    )

    if job is not None:
        try:
            job.assign(proc.pid)
        except OSError as exc:
            logger.warning(
                "schedule script job assign failed, tree cleanup degraded: %s", exc,
            )
            job.close()
            job = None
            tree_stop = "single-process"

    timed_out = False
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(), timeout=max(1, timeout_seconds)
        )
    except asyncio.TimeoutError:
        timed_out = True
        _terminate(proc, job)
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=10)
        except asyncio.TimeoutError:
            stdout_b, stderr_b = b"", b""
    finally:
        # KILL_ON_JOB_CLOSE 只在关句柄时生效；正常结束后也要放掉，避免句柄泄漏。
        if job is not None:
            job.close()

    duration_ms = int((time.time() - started) * 1000)
    stdout = _decode(stdout_b)[:MAX_OUTPUT_CHARS]
    stderr = _decode(stderr_b)[:MAX_OUTPUT_CHARS]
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
        "tree_stop": tree_stop,
    }


def _terminate(proc: asyncio.subprocess.Process, job: Any) -> None:
    """终止脚本进程：Windows 关 job 回收整棵树，POSIX 按进程组发信号。

    没有 job 时 Windows 只能杀单进程，派生进程可能残留——那条路径已在
    ``run_script`` 里以 ``single-process`` 告警过，这里不再重复。
    """
    if job is not None:
        # KILL_ON_JOB_CLOSE：关句柄即连同该 job 内的派生进程一起回收。
        job.close()
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return
    if sys.platform == "win32":
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
