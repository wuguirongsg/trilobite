"""Tests for hardened shell_exec: cancellation kills the process group, output capped."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import shlex
import subprocess
import sys
import time

import pytest

from tlb_agent.tools import advanced
from tlb_agent.tools.shell_runtime import run_shell


def _vault(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    return tmp_path


def test_shell_exec_runs_command(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    out = asyncio.run(advanced.shell_exec.ainvoke({"command": "echo trilobite-hi"}))
    assert "trilobite-hi" in out


def test_shell_exec_blocks_dangerous(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    out = asyncio.run(advanced.shell_exec.ainvoke({"command": "sudo reboot"}))
    assert "拦截" in out


def _python_command(script):
    args = [sys.executable, str(script)]
    return subprocess.list2cmdline(args) if sys.platform == "win32" else shlex.join(args)


def _tree_command(tmp_path, *, background=False):
    marker = tmp_path / "pids.json"
    child = tmp_path / "child.py"
    child.write_text(
        "import json, os, time\n"
        f"with open({str(marker)!r}, 'w') as f:\n"
        "    json.dump([os.getpid(), os.getppid()], f)\n"
        "time.sleep(30)\n", encoding="utf-8",
    )
    parent = tmp_path / "parent.py"
    parent.write_text(
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, {str(child)!r}], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        + ("time.sleep(0.5)\n" if background else "time.sleep(30)\n"),
        encoding="utf-8",
    )
    return _python_command(parent), marker


def _alive(pid):
    if sys.platform == "win32":
        from ctypes import wintypes

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        api.OpenProcess.restype = wintypes.HANDLE
        api.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        api.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = api.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            assert api.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259
        finally:
            api.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        # Linux zombies have exited but can await init's reaping.
        from pathlib import Path
        status = Path(f"/proc/{pid}/stat")
        return not (status.exists() and status.read_text().split(") ", 1)[1].startswith("Z"))
    except ProcessLookupError:
        return False


def _assert_tree_stopped(marker):
    pids = json.loads(marker.read_text())
    deadline = time.monotonic() + 5
    while any(_alive(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not any(_alive(pid) for pid in pids)
    assert _alive(os.getpid())


@pytest.mark.parametrize("tool_name", ["shell_exec", "shell_exec_global"])
def test_shell_exec_cancel_terminates_process_group(tmp_path, monkeypatch, tool_name):
    _vault(tmp_path, monkeypatch)
    command, marker = _tree_command(tmp_path)

    async def run():
        args = {"command": command}
        if tool_name == "shell_exec_global":
            args["cwd"] = str(tmp_path)
        task = asyncio.create_task(getattr(advanced, tool_name).ainvoke(args))
        try:
            for _ in range(100):
                if marker.exists():
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("command did not create a child")
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())
    _assert_tree_stopped(marker)
    assert "exit_code=0" in asyncio.run(run_shell("echo still-alive", str(tmp_path), 5, 100))


def test_timeout_terminates_descendants(tmp_path):
    command, marker = _tree_command(tmp_path)
    out = asyncio.run(run_shell(command, str(tmp_path), 3, 1000))
    assert "超时" in out and "进程树" in out
    _assert_tree_stopped(marker)


def test_background_descendants_are_cleaned_on_normal_exit(tmp_path):
    command, marker = _tree_command(tmp_path, background=True)
    out = asyncio.run(run_shell(command, str(tmp_path), 10, 1000))
    assert "exit_code=0" in out
    _assert_tree_stopped(marker)


@pytest.mark.parametrize("encoding", ["utf-8", "gbk"])
def test_shell_output_encoding_and_exit_code(tmp_path, encoding):
    if encoding == "gbk" and sys.platform != "win32":
        pytest.skip("Windows locale output")
    work_dir = tmp_path / "中文 空格"
    work_dir.mkdir()
    script = work_dir / "输出.py"
    text = "中文🙂" if encoding == "utf-8" else "中文输出"
    script.write_text(
        f"import sys\nsys.stdout.buffer.write({text!r}.encode({encoding!r}))\nsys.exit(7)\n",
        encoding="utf-8",
    )
    out = asyncio.run(run_shell(_python_command(script), str(work_dir), 10, 1000))
    assert text in out
    assert "exit_code=7" in out
    assert "shell=" in out
    assert "�" not in out


def test_output_is_capped_but_drained(tmp_path):
    script = tmp_path / "output.py"
    script.write_text("print('x' * 3000000)\n", encoding="utf-8")
    out = asyncio.run(run_shell(_python_command(script), str(tmp_path), 10, 100))
    assert "输出已截断" in out
    assert "exit_code=0" in out
    assert len(out) < 300


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native code page")
def test_native_encoding_independent_of_python_utf8_mode(monkeypatch):
    from tlb_agent.tools import shell_runtime

    api = ctypes.WinDLL("kernel32")
    if api.GetACP() != 936:
        pytest.skip("GBK ANSI environment required")
    monkeypatch.setattr(shell_runtime.locale, "getpreferredencoding", lambda _: "utf-8")
    text, encoding = shell_runtime._decode_output("中文".encode("gbk"))
    assert text == "中文"
    assert encoding == "cp936"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launch gate")
def test_job_assignment_failure_never_executes_command(tmp_path, monkeypatch):
    from tlb_agent.tools.windows_job import WindowsJob

    def fail(self, pid):
        raise OSError("test job assignment failure")

    monkeypatch.setattr(WindowsJob, "assign", fail)
    script = tmp_path / "must-not-run.py"
    marker = tmp_path / "executed"
    script.write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")
    with pytest.raises(OSError, match="assignment failure"):
        asyncio.run(run_shell(_python_command(script), str(tmp_path), 10, 100))
    assert not marker.exists()
