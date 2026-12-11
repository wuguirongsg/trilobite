"""日程脚本执行器：平台契约与进程树回收。

W3 的两个缺口都在这里落地：
- shell 脚本按平台选解释器与扩展名（Windows 走 COMSPEC，文件是 .cmd）；
- 超时/取消要回收整棵进程树（Windows 用 KILL_ON_JOB_CLOSE 的 Job Object）。
"""

from __future__ import annotations

import asyncio
import sys
import time

import pytest

from tlb_agent.core.agent_schedule import script_runner


@pytest.fixture
def runner(tmp_path, monkeypatch):
    """把脚本与工作目录都指到 tmp，别写进真实数据根。"""
    monkeypatch.setattr(script_runner, "_base_dir", lambda: tmp_path)
    return script_runner


def _shell_script(*lines: str) -> str:
    if sys.platform == "win32":
        return "\r\n".join(["@echo off", *lines]) + "\r\n"
    return "\n".join(lines) + "\n"


def _exit_line(code: int) -> str:
    return f"exit /b {code}" if sys.platform == "win32" else f"exit {code}"


def test_shell_script_uses_platform_extension(runner):
    """Windows 的 shell 脚本必须是 .cmd，POSIX 仍是 .sh。"""
    path, _digest = runner.write_script("ext", "echo hi\n", "shell")
    expected = ".cmd" if sys.platform == "win32" else ".sh"
    assert path.suffix == expected


def test_shell_script_runs_and_reports_stdout(runner):
    result = asyncio.run(
        runner.run_script(
            schedule_id="ok",
            body=_shell_script("echo hello"),
            lang="shell",
            timeout_seconds=30,
        )
    )
    assert result["ok"] is True
    assert result["exit_code"] == 0
    assert "hello" in result["stdout"]
    assert result["tree_stop"] in {"job", "process-group"}


def test_shell_script_nonzero_exit_is_reported(runner):
    result = asyncio.run(
        runner.run_script(
            schedule_id="fail",
            body=_shell_script("echo bad 1>&2", _exit_line(3)),
            lang="shell",
            timeout_seconds=30,
        )
    )
    assert result["ok"] is False
    assert result["timed_out"] is False
    assert result["exit_code"] == 3
    assert "bad" in result["stderr"]


def _wait_gone(pid: int, timeout: float = 10.0) -> bool:
    from tlb_agent.tui.launcher import pid_alive

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.1)
    return False


def test_timeout_reclaims_the_whole_process_tree(runner, tmp_path):
    """超时后派生进程也要一起消失——只看 leader 退出会漏掉孤儿。"""
    body = (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "pathlib.Path('child.pid').write_text(str(child.pid))\n"
        "time.sleep(120)\n"
    )
    result = asyncio.run(
        runner.run_script(
            schedule_id="tree", body=body, lang="python", timeout_seconds=1
        )
    )
    assert result["timed_out"] is True
    assert result["ok"] is False
    if sys.platform == "win32":
        assert result["tree_stop"] == "job", "Job Object 绑定失败会静默退化成只杀 leader"

    pid_file = tmp_path / "work" / "tree" / "child.pid"
    deadline = time.monotonic() + 15
    while not pid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert pid_file.exists(), "脚本没跑到写 pid 那一步，探针无效"
    child_pid = int(pid_file.read_text().strip())
    assert _wait_gone(child_pid), f"派生进程 {child_pid} 超时后仍然存在"

def test_shell_script_chinese_output_is_readable(runner):
    """中文输出要能读出来：不是替换字符，也不是乱码。

    Windows 的控制台代码页是 cp936，Python 子进程默认按 UTF-8 收管道内容会把中文
    解成替换字符；编码转换得落在执行器里，否则用户看到的是「脚本没输出」。
    """
    result = asyncio.run(
        runner.run_script(
            schedule_id="cn",
            body=_shell_script("echo 你好世界"),
            lang="shell",
            timeout_seconds=30,
        )
    )
    assert "你好世界" in result["stdout"], repr(result["stdout"])
