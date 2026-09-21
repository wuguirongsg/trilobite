"""可信工作根（REQ-24 ~ REQ-27）单元测试。

覆盖：配置 CRUD / 宽目录拒绝 / suggested 不生效 / scope 判定，
只读白名单与脚本命令可信根判定，读工具 _safe_any，写工具 scoped 路径。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tlb_agent.core import trusted_roots as tr


@pytest.fixture()
def roots_tmp(monkeypatch, tmp_path):
    """将数据根指向临时目录，隔离 trusted-roots.json。"""
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "data"))
    yield tmp_path


# ── REQ-24 配置与校验 ────────────────────────────────────────────────────────

def test_add_and_load_root(roots_tmp):
    target = roots_tmp / "repo"
    target.mkdir()
    tr.add_root(str(target), scope="rw", source="user")
    roots = tr.active_roots()
    assert len(roots) == 1
    assert roots[0].scope == "rw"
    assert roots[0].path == str(target.resolve())


def test_reject_wide_roots(roots_tmp):
    for wide in ["/", "/Users", str(Path.home()), "/tmp"]:
        with pytest.raises(ValueError):
            tr.add_root(wide, scope="rw", source="user")
    assert tr.active_roots() == []


def test_invalid_scope_rejected(roots_tmp):
    target = roots_tmp / "repo"
    target.mkdir()
    with pytest.raises(ValueError):
        tr.add_root(str(target), scope="rws", source="user")


def test_suggested_not_active_until_confirmed(roots_tmp):
    target = roots_tmp / "repo"
    target.mkdir()
    tr.add_root(str(target), scope="rw", source="suggested")
    # 未确认的 suggested 不参与判定
    assert tr.active_roots() == []
    assert not tr.path_in_roots(str(target / "a.txt"))
    # 确认后生效
    tr.add_root(str(target), scope="rw", source="user")
    assert tr.path_in_roots(str(target / "a.txt"))


def test_remove_root(roots_tmp):
    target = roots_tmp / "repo"
    target.mkdir()
    tr.add_root(str(target), scope="rw", source="user")
    assert tr.remove_root(str(target)) is True
    assert tr.active_roots() == []
    assert tr.remove_root(str(target)) is False


def test_path_scope_resolution(roots_tmp):
    rw = roots_tmp / "rw"
    ro = roots_tmp / "ro"
    rw.mkdir()
    ro.mkdir()
    tr.add_root(str(rw), scope="rw", source="user")
    tr.add_root(str(ro), scope="ro", source="user")
    assert tr.path_writable(str(rw / "x.md")) is True
    assert tr.path_writable(str(ro / "x.md")) is False
    assert tr.path_in_roots(str(ro / "x.md")) is True
    assert tr.path_in_roots(str(roots_tmp / "outside.md")) is False


def test_longest_root_wins(roots_tmp):
    outer = roots_tmp / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    tr.add_root(str(outer), scope="ro", source="user")
    tr.add_root(str(inner), scope="rw", source="user")
    # 内层更具体的 rw 应覆盖外层 ro
    assert tr.path_writable(str(inner / "a.md")) is True


# ── REQ-25 白名单与免授权判定 ────────────────────────────────────────────────

def test_readonly_commands_global(roots_tmp):
    from tlb_agent.core.shell_policy import shell_global_needs_auth

    for cmd in [
        "git status", "git log --oneline -5", "ls -la", "cat foo.txt",
        "grep -rn TODO .", "rg pattern", "find . -name '*.py'", "wc -l a.txt",
        "jq . data.json", "pwd", "tree -L 2",
    ]:
        assert shell_global_needs_auth(cmd, cwd="/anywhere") is False, cmd


def test_git_write_subcommand_not_readonly(roots_tmp):
    from tlb_agent.core.shell_policy import shell_global_needs_auth

    assert shell_global_needs_auth("git push origin main", cwd="/anywhere") is True
    assert shell_global_needs_auth("git commit -m x", cwd="/anywhere") is True


def test_write_intent_denied(roots_tmp):
    from tlb_agent.core.shell_policy import shell_global_needs_auth

    for cmd in [
        "echo hi > out.txt", "cat a >> b", "ls | tee out",
        "git log --output=log.txt", "rm -f x", "sed -i 's/a/b/' f.txt",
        "mkdir newdir", "sudo ls",
    ]:
        assert shell_global_needs_auth(cmd, cwd="/anywhere") is True, cmd


def test_script_command_only_in_trusted_root(roots_tmp):
    from tlb_agent.core.shell_policy import shell_global_needs_auth

    root = roots_tmp / "repo"
    root.mkdir()
    tr.add_root(str(root), scope="rw", source="user")
    # 可信根内免授权
    assert shell_global_needs_auth("pnpm test", cwd=str(root)) is False
    assert shell_global_needs_auth("npm run build", cwd=str(root / "pkg")) is False
    # 可信根外仍需授权
    assert shell_global_needs_auth("pnpm test", cwd="/tmp/elsewhere") is True
    assert shell_global_needs_auth("pnpm test", cwd="") is True
