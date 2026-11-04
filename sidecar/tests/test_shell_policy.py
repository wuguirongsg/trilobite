"""Tests for shell_policy 免授权判定。

回归重点：fd 重定向（2>&1 / &> / 2>/dev/null）不应被判为「写意图」，
否则只读侦察命令（如 ``cat x 2>&1 | head``）会误触发授权、中断自循环。
"""

from __future__ import annotations

import pytest

from tlb_agent.core import shell_policy


# ── fd 重定向不算写意图（本次修复的回归） ──────────────────────────────────
def test_fd_redirect_not_write_intent():
    assert shell_policy.is_readonly_command("cat /a/b.md 2>&1 | head -100") is True
    assert shell_policy.is_readonly_command("ls -la 2>/dev/null") is True
    assert shell_policy.is_readonly_command("git log --oneline -20 &> /dev/null") is True


def test_output_redirect_still_write_intent():
    # 真正的输出重定向到文件仍应判为写意图。
    assert shell_policy.is_readonly_command("cat a.txt > out.txt") is False
    assert shell_policy.is_readonly_command("echo hi >> log.txt") is False
    assert shell_policy.is_readonly_command("echo hi >& out.txt") is False


# ── 原有只读 / 写命令判定不回退 ────────────────────────────────────────────
def test_plain_readonly():
    assert shell_policy.is_readonly_command("ls -la") is True
    assert shell_policy.is_readonly_command("git status") is True
    assert shell_policy.is_readonly_command("git log --oneline") is True


def test_write_commands_not_readonly():
    assert shell_policy.is_readonly_command("rm -rf build") is False
    assert shell_policy.is_readonly_command("sed -i 's/a/b/' f.txt") is False
    assert shell_policy.is_readonly_command("git commit -m x") is False


# ── needs_auth 端到端 ─────────────────────────────────────────────────────
def test_needs_auth_for_readonly_pipe_with_fd_redirect():
    # 截图里卡住循环的那条命令，修复后应免授权。
    cmd = "cat /Users/x/proj/.harness/SESSION_START.md 2>&1 | head -100"
    assert shell_policy.shell_global_needs_auth(cmd, "/Users/x/proj") is False


def test_needs_auth_for_write_redirect():
    assert shell_policy.shell_global_needs_auth("echo x > f", "/tmp") is True


@pytest.mark.parametrize("command", [
    "dir /b", "TYPE readme.md", "Get-Content readme.md", "Get-ChildItem .",
    "git.exe status", '"C:\\Program Files\\Git\\bin\\git.exe" -C "C:\\中文 仓库" status',
    "dir /b & type readme.md", "git status && git diff", "type readme.md | more",
])
def test_windows_readonly_commands(command, monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    assert shell_policy.is_readonly_command(command)
    assert not shell_policy.shell_global_needs_auth(command, "C:\\outside")


@pytest.mark.parametrize("command", [
    "echo ok & del file.txt", "echo ok&DEL file.txt", "dir | Set-Content out.txt",
    "type f && Remove-Item f", "echo ok || powershell.exe -Command Remove-Item f",
    "echo ok & cmd.exe /c del file.txt", "echo ok & pwsh -Command Get-Content f",
    "echo ok & python.exe -c print(1)", "echo ok; rm f", "echo ok\ndel f",
    "echo %PAYLOAD%", "echo !PAYLOAD!", "echo ok ^& del f", "echo ok & (del f)",
    "echo '& del f'", "echo $(python bad.py)", "echo `whoami`",
    "echo ok 2>/dev/null.evil", "echo ok 2>NUL.txt", "echo ok >> file.txt",
])
def test_compound_or_dynamic_commands_need_auth(command, monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    assert not shell_policy.is_readonly_command(command)
    assert shell_policy.shell_global_needs_auth(command, "C:\\outside")


def test_literal_quoted_operator_and_null_redirection(monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    assert shell_policy.is_readonly_command('echo "a & b"')
    assert shell_policy.is_readonly_command("dir 2>NUL")
    monkeypatch.setattr(shell_policy.sys, "platform", "darwin")
    assert shell_policy.is_readonly_command("echo 'a & b'")
    assert not shell_policy.is_readonly_command("echo hi >NUL")


@pytest.mark.parametrize("command", [
    "git branch new-name", "git branch -D old", "git tag v1", "git tag -d v1",
    "git config user.name Bob", "git config --add x y", "git config --get x --unset x",
    "git stash", "git stash pop", "git remote add x url", "git reflog expire --all",
    "git -c core.fsmonitor=evil status", "git diff --ext-diff",
    "find . -delete", "find . -exec python bad.py {} +", "rg --pre=python needle",
    "env python bad.py",
])
def test_readonly_program_can_have_write_or_executor_arguments(command):
    assert not shell_policy.is_readonly_command(command)


@pytest.mark.parametrize("command", [
    "git -C repo status", "git --no-pager log", "git branch", "git branch -a",
    "git tag --list", "git config --get user.name", "git stash list", "git remote -v",
])
def test_git_inspection_still_readonly(command):
    assert shell_policy.is_readonly_command(command)


def test_windows_script_suffix_keeps_trusted_root_requirement(monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    monkeypatch.setattr(shell_policy, "_cwd_in_trusted_root", lambda cwd: cwd == "C:\\trusted")
    assert not shell_policy.shell_global_needs_auth("pnpm.cmd test && git.exe status", "C:\\trusted")
    assert shell_policy.shell_global_needs_auth("pnpm.cmd test", "C:\\outside")
    assert shell_policy.shell_global_needs_auth("pnpm.cmd test & del f", "C:\\trusted")
    assert shell_policy.shell_global_needs_auth("pnpm.cmd test & cmd.exe /c del f", "C:\\trusted")


def test_windows_date_setter_needs_auth(monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    assert shell_policy.is_readonly_command("date /t")
    assert not shell_policy.is_readonly_command("date 2026-09-29")


def test_posix_time_wrapper_needs_auth(monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "darwin")
    assert not shell_policy.is_readonly_command("time python evil.py")


def test_agent_authorization_entry_uses_compound_policy(monkeypatch):
    from tlb_agent.agents.research_agent import _tool_needs_auth

    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    assert _tool_needs_auth("shell_exec_global", {"command": "echo ok & del f"}, "session")
    assert not _tool_needs_auth("shell_exec_global", {"command": "git.exe status"}, "session")


@pytest.mark.parametrize("command", ["echo2>&1", "dir2>NUL", "git.cmd status", "dir.bat", "type.cmd f"])
def test_redirection_cannot_shorten_program_and_wrappers_are_not_readonly(command, monkeypatch):
    monkeypatch.setattr(shell_policy.sys, "platform", "win32")
    assert shell_policy.shell_global_needs_auth(command, "C:\\outside")



def test_global_git_commit_allowed_outside_trusted_root(monkeypatch):
    """可信根之外的项目内常规命令与 shell_exec 同口径：提交不该被拦。"""
    from tlb_agent.agents.research_agent import _tool_needs_auth

    monkeypatch.setattr(shell_policy, "_cwd_in_trusted_root", lambda cwd: False)
    commit = "cd /tmp/repo && pnpm version:bump && git add -A && git commit -m x"
    assert not _tool_needs_auth("shell_exec_global", {"command": commit, "cwd": "/tmp/repo"}, "session")
    assert not _tool_needs_auth("shell_exec_global", {"command": "git status", "cwd": "/tmp/repo"}, "session")


def test_global_outside_trusted_root_still_blocks_risky_commands(monkeypatch):
    """放宽只覆盖常规开发命令；关键动作与解释器执行仍要授权。"""
    from tlb_agent.agents.research_agent import _tool_needs_auth

    monkeypatch.setattr(shell_policy, "_cwd_in_trusted_root", lambda cwd: False)
    for command in (
        "git push origin main",
        "cd /tmp/repo && pnpm install",
        "echo ok & del f",
        "python evil.py",
        "git reset --hard HEAD~1",
    ):
        assert _tool_needs_auth("shell_exec_global", {"command": command, "cwd": "/tmp/repo"}, "session"), command
