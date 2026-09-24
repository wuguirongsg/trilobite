"""Tests for shell_policy 免授权判定。

回归重点：fd 重定向（2>&1 / &> / 2>/dev/null）不应被判为「写意图」，
否则只读侦察命令（如 ``cat x 2>&1 | head``）会误触发授权、中断自循环。
"""

from __future__ import annotations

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
