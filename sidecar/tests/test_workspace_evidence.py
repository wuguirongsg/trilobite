"""工作区产物取证：只读 git 快照、超时/非仓库降级。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tlb_agent.memory.workspace_evidence import collect


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(root: Path) -> None:
    _git(root, "init")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    (root / "a.txt").write_text("a", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")


def test_clean_repo_reports_git_without_changes(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    evidence = collect(str(tmp_path))
    assert evidence is not None
    assert evidence.is_git is True
    assert evidence.dirty_paths == ()
    assert evidence.head_commit_ts is not None


def test_modified_file_appears_in_dirty_paths(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "a.txt").write_text("changed", encoding="utf-8")
    evidence = collect(str(tmp_path))
    assert evidence is not None
    assert "a.txt" in evidence.dirty_paths


def test_non_git_directory_degrades(tmp_path: Path) -> None:
    (tmp_path / "note.md").write_text("x", encoding="utf-8")
    evidence = collect(str(tmp_path))
    assert evidence is not None
    assert evidence.is_git is False
    assert "不是 git 仓库" in evidence.summary()


def test_missing_directory_returns_none(tmp_path: Path) -> None:
    assert collect(str(tmp_path / "nope")) is None
    assert collect(None) is None
    assert collect("") is None


def test_changed_within_uses_commit_timestamp(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    evidence = collect(str(tmp_path))
    assert evidence is not None
    assert evidence.changed_within(0) is True
    # 未来时间戳不可能被「本轮开始」覆盖，除非工作区确有未提交改动。
    assert evidence.changed_within(10**12) is False
