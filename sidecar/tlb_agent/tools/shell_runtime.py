"""Bounded shell execution, with a private process tree for each invocation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import locale
import os
import signal
import subprocess
import sys
from pathlib import Path


def _decode_output(raw: bytes) -> tuple[str, str]:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    # cmd /u writes UTF-16LE to pipes without a BOM.
    if raw and len(raw) % 2 == 0 and (
        raw.endswith(b"\r\x00\n\x00") or raw[1::2].count(0) > len(raw) // 4
    ):
        return raw.decode("utf-16-le", errors="replace"), "utf-16-le"
    try:
        return raw.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        if sys.platform == "win32":
            import ctypes

            # Python UTF-8 mode does not change native programs' ANSI code page.
            encoding = f"cp{ctypes.WinDLL('kernel32').GetACP()}"
        else:
            encoding = locale.getpreferredencoding(False)
        return raw.decode(encoding, errors="replace"), encoding


async def _read_output(stream, limit: int) -> tuple[bytes, int]:
    chunks = bytearray()
    total = 0
    while chunk := await stream.read(65536):
        total += len(chunk)
        if len(chunks) < limit:
            chunks.extend(chunk[:limit - len(chunks)])
    return bytes(chunks), total


def _signal_group(pid: int, sig: int) -> None:
    # start_new_session makes pid the group id, even after the leader exits.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, sig)


async def _stop_process_tree(proc, job) -> None:
    if job is not None:
        job.close()
        # Also cover failure to assign the launch gate to the job.
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
    else:
        _signal_group(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=1.0)
        except asyncio.TimeoutError:
            pass
        # A leader can exit before its children; always clear the group.
        _signal_group(proc.pid, signal.SIGKILL)
    await asyncio.wait_for(proc.wait(), timeout=5.0)


async def run_shell(command: str, cwd: str, timeout: float, output_limit: int) -> str:
    shell = (os.environ.get("COMSPEC") or "cmd.exe") if sys.platform == "win32" else "/bin/sh"
    proc = None
    job = None
    reader = None
    try:
        if sys.platform == "win32":
            from tlb_agent.tools.windows_job import WindowsJob

            job = WindowsJob()
            proc = await asyncio.create_subprocess_exec(
                sys.executable, str(Path(__file__).with_name("shell_worker.py")),
                cwd=cwd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            job.assign(proc.pid)
            proc.stdin.write(json.dumps({"command": command, "shell": shell}).encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()
        else:
            proc = await asyncio.create_subprocess_shell(
                command, executable=shell, cwd=cwd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        reader = asyncio.create_task(_read_output(proc.stdout, output_limit * 4))
        try:
            async with asyncio.timeout(timeout):
                await proc.wait()
                raw, total = await asyncio.shield(reader)
        except asyncio.TimeoutError:
            return f"shell={shell}\n命令执行超时（{timeout:g}s，已终止整个进程树）"
        output, encoding = _decode_output(raw)
        truncated = len(output) > output_limit or total > len(raw)
        output = output[:output_limit].strip() or "(无输出)"
        if truncated:
            output += f"\n…[输出已截断，原始输出共 {total} 字节]"
        return f"shell={shell} exit_code={proc.returncode} encoding={encoding}\n{output}"
    finally:
        if proc is not None:
            await _stop_process_tree(proc, job)
        elif job is not None:
            job.close()
        if reader is not None:
            if not reader.done():
                reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader
