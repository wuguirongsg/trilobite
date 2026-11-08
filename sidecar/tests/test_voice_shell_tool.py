"""语音侧 shell 执行（REQ-206）：工作目录、硬拒模式与失败回报。

真实执行一条 echo 命令，其余用替身 scope 控制边界——要验证的是"命令跑在哪、
什么情况下根本不跑"，不是 shell 本身。
"""

import asyncio

from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.voice.tool_tasks import QueryScope


def tools_for(tmp_path) -> VoiceReadTools:
    instance = VoiceReadTools.__new__(VoiceReadTools)

    async def scope() -> QueryScope:
        return QueryScope(1, "project", (str(tmp_path),))

    instance.file_scope = scope
    return instance


def run(instance: VoiceReadTools, name: str, command: str, *, cwd: str = "", timeout: int = 20):
    return asyncio.run(instance.run_shell_tool(name, {
        "command": command, "cwd": cwd, "timeout_seconds": timeout,
    }))


def test_runs_command_in_project_root(tmp_path):
    result = run(tools_for(tmp_path), "shell_exec", "echo hello-voice")
    assert result["ok"] is True
    assert "hello-voice" in result["result"]
    # 工作目录由 scope 决定，模型给的 cwd 对 shell_exec 无效。
    assert result["cwd"] == str(tmp_path)


def test_blocked_pattern_never_runs(tmp_path):
    result = run(tools_for(tmp_path), "shell_exec", "sudo ls")
    assert result["ok"] is False
    assert result["error"] == "blocked_pattern"


def test_global_requires_absolute_cwd(tmp_path):
    result = run(tools_for(tmp_path), "shell_exec_global", "echo x", cwd="relative/dir")
    assert result["ok"] is False
    assert result["error"] == "cwd_not_absolute"


def test_global_reports_missing_cwd(tmp_path):
    result = run(tools_for(tmp_path), "shell_exec_global", "echo x", cwd=str(tmp_path / "nope"))
    assert result["ok"] is False
    assert result["error"] == "cwd_not_found"


def test_without_project_command_is_not_run():
    instance = VoiceReadTools.__new__(VoiceReadTools)

    async def scope() -> QueryScope:
        return QueryScope(1, None, ())

    instance.file_scope = scope
    result = run(instance, "shell_exec", "echo should-not-run")
    assert result["ok"] is False
    assert result["error"] == "workspace_unavailable"
