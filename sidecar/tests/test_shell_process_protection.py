"""Prevent the observed self-host termination before any process is launched."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tlb_agent.memory.tool_execution import classify_tool_result
from tlb_agent.tools import advanced, shell_runtime
from tlb_agent.tools.shell_guard import process_termination_command


_DANGEROUS = [
    "taskkill /F /IM cargo.exe /T & cargo check",
    "powershell -NoProfile -Command \"cd 'E:\\code\\trilobite'; taskkill /F /IM cargo.exe /T 2>&1 | Out-Null; taskkill /F /IM rustc.exe /T; cargo check\"",
    '"C:\\Windows\\System32\\TASKKILL.EXE" /F /PID 123 /T',
    'cmd.exe /d /s /c "echo checking & taskkill /F /IM cargo.exe /T"',
    'pwsh -Command "Get-Process cargo | Stop-Process -Force"',
    'powershell -Command "Get-Process cargo | spps"',
    'pwsh -c "Microsoft.PowerShell.Management\\Stop-Process -Name cargo"',
    'powershell -EncodedCommand ' + base64.b64encode('Stop-Process -Name cargo'.encode('utf-16-le')).decode('ascii'),
    "echo checking\n/bin/kill -9 123",
    'sh -c "pkill -f cargo"',
    'bash -c "killall cargo"',
    "tskill cargo",
    "wmic process where name='cargo.exe' call terminate",
    "Get-CimInstance Win32_Process | Invoke-CimMethod -MethodName Terminate",
    'pwsh -Command "Stop-Process -Name cargo" trailing-arg',
    'cmd /c "C:\\Program Files\\Tools\\pskill.exe" cargo',
    'powershell -Command "(Get-Process cargo).Kill()"',
]


@pytest.mark.parametrize("tool_name", ["shell_exec", "shell_exec_global"])
@pytest.mark.parametrize("command", _DANGEROUS)
def test_both_tools_refuse_termination_before_launch(tmp_path, monkeypatch, caplog, tool_name, command):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))

    async def never_spawn(*args, **kwargs):
        raise AssertionError("blocked commands must never be passed to the OS")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", never_spawn)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", never_spawn)
    args = {"command": command}
    if tool_name == "shell_exec_global":
        args["cwd"] = str(tmp_path)
    out = asyncio.run(getattr(advanced, tool_name).ainvoke(args))
    assert out.startswith("执行错误: policy=process_termination blocked=true")
    assert classify_tool_result(tool_name, out) == "error"
    assert "构建锁" in out and "运行时取消" in out
    assert "shell process termination blocked:" in caplog.text
    assert any(getattr(record, "event", "") == "shell_process_termination_blocked" for record in caplog.records)


@pytest.mark.parametrize("command", [
    'rg -n "taskkill|Stop-Process|kill" src',
    'echo "taskkill /F /IM cargo.exe /T"',
    'powershell -Command "Write-Output \'Stop-Process\'"',
    "cargo check --manifest-path src-tauri/Cargo.toml",
    '"C:\\Program Files\\Git\\bin\\bash.exe" -c "echo build-ok"',
    'git log --grep="kill"',
    'python tests/test_shell_process_protection.py',
])
def test_searches_and_normal_builds_are_not_process_termination(command):
    assert process_termination_command(command) is None


def test_blocked_audit_does_not_log_raw_command(tmp_path, caplog):
    command = "taskkill /F /IM cargo.exe /T & echo secret-do-not-log"
    out = asyncio.run(shell_runtime.run_shell(command, str(tmp_path), 5, 1000))
    assert "blocked=true" in out
    assert "secret-do-not-log" not in caplog.text
    assert "secret-do-not-log" not in out


def _self_source(tmp_path, monkeypatch):
    repo = tmp_path / "源码 空格"
    repo.mkdir()
    data = tmp_path / "data"
    monkeypatch.setenv("TLB_SOURCE_ROOT", str(repo))
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(data))
    monkeypatch.setenv("TLB_GENERATION_ID", "g-test")
    monkeypatch.setenv("CARGO_TARGET_DIR", str(repo / "target"))
    monkeypatch.setenv("CARGO_BUILD_BUILD_DIR", str(repo / "shared-build"))
    monkeypatch.setenv("TLB_VAULT_PATH", str(repo))
    return repo, data


@pytest.mark.parametrize("tool_name", ["shell_exec", "shell_exec_global"])
def test_self_source_child_gets_separate_absolute_cargo_dirs(tmp_path, monkeypatch, tool_name):
    repo, data = _self_source(tmp_path, monkeypatch)
    script = repo / "probe.py"
    script.write_text(
        "import json, os\nprint(json.dumps([os.environ['CARGO_TARGET_DIR'], "
        "os.environ['CARGO_BUILD_BUILD_DIR']]))\n", encoding="utf-8",
    )
    argv = [sys.executable, str(script)]
    command = subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)
    args = {"command": command}
    if tool_name == "shell_exec_global":
        args["cwd"] = str(repo)
    out = asyncio.run(getattr(advanced, tool_name).ainvoke(args))
    assert classify_tool_result(tool_name, out) == "success"
    target, build = json.loads(out.partition("\n")[2])
    assert target == str(data / "builds" / "g-test" / "cargo-target")
    assert build == str(data / "builds" / "g-test" / "cargo-build")
    assert "cargo_target_dir=" in out
    assert os.environ["CARGO_TARGET_DIR"] == str(repo / "target")
    assert os.environ["CARGO_BUILD_BUILD_DIR"] == str(repo / "shared-build")


def test_other_workspace_keeps_its_build_environment(tmp_path, monkeypatch):
    repo, data = _self_source(tmp_path, monkeypatch)
    other = tmp_path / (repo.name + "-other")
    other.mkdir()
    env, target = shell_runtime._shell_environment(str(other))
    assert target is None
    assert env["CARGO_TARGET_DIR"] == str(repo / "target")
    assert env["CARGO_BUILD_BUILD_DIR"] == str(repo / "shared-build")
    assert not data.exists()


def test_generations_separate_builds_and_cannot_escape_data_root(tmp_path, monkeypatch):
    repo, data = _self_source(tmp_path, monkeypatch)
    _, first = shell_runtime._shell_environment(str(repo))
    monkeypatch.setenv("TLB_GENERATION_ID", "../../outside")
    _, second = shell_runtime._shell_environment(str(repo))
    assert first != second
    assert second.is_relative_to(data)
    assert ".." not in second.relative_to(data).parts


def test_relative_data_root_is_not_resolved_from_cwd(tmp_path, monkeypatch):
    repo, _ = _self_source(tmp_path, monkeypatch)
    monkeypatch.setenv("TRILOBITE_DATA_DIR", "relative-data")
    with pytest.raises(ValueError, match="绝对路径"):
        shell_runtime._shell_environment(str(repo))


def test_blocked_command_does_not_create_build_directories(tmp_path, monkeypatch):
    repo, data = _self_source(tmp_path, monkeypatch)
    out = asyncio.run(shell_runtime.run_shell("taskkill /IM cargo.exe /T", str(repo), 5, 1000))
    assert "blocked=true" in out
    assert not data.exists()


def test_rejected_tool_can_be_followed_by_normal_execution(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    out = asyncio.run(advanced.shell_exec.ainvoke({"command": "taskkill /F /IM cargo.exe /T"}))
    assert classify_tool_result("shell_exec", out) == "error"
    out = asyncio.run(advanced.shell_exec.ainvoke({"command": "echo host-still-running"}))
    assert classify_tool_result("shell_exec", out) == "success"
    assert "host-still-running" in out


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Cargo host integration")
def test_real_cargo_check_keeps_running_cargo_host_alive(tmp_path, monkeypatch):
    """Use a tiny offline Rust host, never kill the real development app."""
    from tlb_agent.tools.windows_job import WindowsJob

    cargo = shutil.which("cargo")
    if cargo is None:
        pytest.skip("Cargo unavailable")
    repo, data = _self_source(tmp_path, monkeypatch)
    (repo / "src").mkdir()
    (repo / "Cargo.toml").write_text(
        '[package]\nname="protection-probe"\nversion="0.1.0"\nedition="2021"\n[workspace]\n',
        encoding="utf-8",
    )
    marker = repo / "host-started"
    (repo / "src" / "main.rs").write_text(
        'fn main() { std::fs::write(std::env::args().nth(1).unwrap(), "ready").unwrap(); '
        'std::thread::sleep(std::time::Duration::from_secs(60)); }\n', encoding="utf-8",
    )
    host_env = os.environ.copy()
    host_env.pop("CARGO_BUILD_BUILD_DIR", None)
    host_argv = [cargo, "run", "--offline", "--manifest-path", str(repo / "Cargo.toml"), "--", str(marker)]
    host_job = WindowsJob()
    host = None
    log = repo / "host.log"
    try:
        with log.open("wb") as output:
            host = subprocess.Popen(
                [sys.executable, str(Path(shell_runtime.__file__).with_name("shell_worker.py"))],
                cwd=repo, env=host_env, stdin=subprocess.PIPE, stdout=output,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            host_job.assign(host.pid)
            host.stdin.write(json.dumps({
                "command": subprocess.list2cmdline(host_argv),
                "shell": os.environ.get("COMSPEC", "cmd.exe"),
            }).encode("utf-8"))
            host.stdin.close()
            deadline = time.monotonic() + 30
            while not marker.exists() and host.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            assert marker.exists(), log.read_text(encoding="utf-8", errors="replace")
            command = subprocess.list2cmdline([cargo, "check", "--offline", "--manifest-path", str(repo / "Cargo.toml")])
            out = asyncio.run(shell_runtime.run_shell(command, str(repo), 30, 4000))
            assert classify_tool_result("shell_exec", out) == "success", out
            assert host.poll() is None
            assert (repo / "target" / "debug" / "protection-probe.exe").exists()
            isolated = data / "builds" / "g-test"
            assert list(isolated.rglob("*.rmeta"))
    finally:
        host_job.close()
        if host is not None:
            if host.stdin is not None and not host.stdin.closed:
                host.stdin.close()
            host.wait(timeout=5)
