"""TUI 工作区：启动目录即项目（``tlb_agent.tui.workspace``）。

覆盖用户 905a2d82 的两个诉求：
1. 在已登记项目目录启动 → 认出项目（``project_id`` 可用于 ``/workspace/activate``）；
2. 在未登记目录启动 → 一行**可操作**提示（带目录、带怎么登记），不是「请先绑定项目」。
另含：只读打开项目登记库（不改 Host 的表）、子目录归到最近的项目、逻辑项目/坏库不炸。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tlb_agent.tui import workspace


def _make_registry(data_root: Path, rows: list[tuple[str, str, str]]) -> Path:
    """造一个只有 ``projects`` 表的登记库（列与 Host 的 ``trilobite.db`` 一致）。"""
    data_root.mkdir(parents=True, exist_ok=True)
    db = data_root / workspace.DB_NAME
    connection = sqlite3.connect(db)
    try:
        connection.execute(
            "CREATE TABLE projects (id TEXT PRIMARY KEY, title TEXT, path TEXT, status TEXT)"
        )
        connection.executemany("INSERT INTO projects (id, title, path, status) VALUES (?,?,?,'active')", rows)
        connection.commit()
    finally:
        connection.close()
    return db


# ── 登记表只读访问 ──────────────────────────────────────────────────────────


def test_registered_projects_reads_registry(tmp_path: Path) -> None:
    _make_registry(tmp_path, [("p1", "项目一", str(tmp_path / "one"))])
    projects = workspace.registered_projects(tmp_path)
    assert [item.project_id for item in projects] == ["p1"]
    assert projects[0].title == "项目一"


def test_registered_projects_missing_db_is_empty(tmp_path: Path) -> None:
    assert workspace.registered_projects(tmp_path) == []


def test_registered_projects_broken_db_is_empty(tmp_path: Path) -> None:
    (tmp_path / workspace.DB_NAME).write_text("not a sqlite file", encoding="utf-8")
    assert workspace.registered_projects(tmp_path) == []


def test_registered_projects_skips_logical_projects(tmp_path: Path) -> None:
    """没有本地目录的逻辑项目不能当工作区根。"""
    _make_registry(tmp_path, [("logical", "逻辑项目", "")])
    assert workspace.registered_projects(tmp_path) == []


def test_registry_is_not_modified(tmp_path: Path) -> None:
    """TUI 只读登记表：项目登记的唯一入口是 GUI。"""
    db = _make_registry(tmp_path, [("p1", "项目一", str(tmp_path / "one"))])
    before = {path.name: path.stat().st_mtime_ns for path in tmp_path.iterdir()}
    workspace.registered_projects(tmp_path)
    workspace.workspace_binding(tmp_path, tmp_path)
    after = {path.name: path.stat().st_mtime_ns for path in tmp_path.iterdir()}
    assert db.name in before
    assert before == after


# ── 匹配 ────────────────────────────────────────────────────────────────────


def test_match_project_exact_directory(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _make_registry(tmp_path / "data", [("p1", "Repo", str(root))])
    binding = workspace.workspace_binding(root, tmp_path / "data")
    assert binding.registered is True
    assert binding.project is not None and binding.project.project_id == "p1"
    assert binding.hint() == ""


def test_match_project_from_subdirectory(tmp_path: Path) -> None:
    """在项目子目录里启动也算这个项目。"""
    root = tmp_path / "repo"
    nested = root / "sidecar" / "tlb_agent"
    nested.mkdir(parents=True)
    _make_registry(tmp_path / "data", [("p1", "Repo", str(root))])
    binding = workspace.workspace_binding(nested, tmp_path / "data")
    assert binding.project is not None and binding.project.project_id == "p1"


def test_match_project_prefers_deepest_registered_root(tmp_path: Path) -> None:
    """monorepo：外层仓也登记了，但子项目目录更近 → 取子项目。"""
    outer = tmp_path / "mono"
    inner = outer / "packages" / "app"
    inner.mkdir(parents=True)
    _make_registry(
        tmp_path / "data",
        [("outer", "Mono", str(outer)), ("inner", "App", str(inner))],
    )
    binding = workspace.workspace_binding(inner, tmp_path / "data")
    assert binding.project is not None and binding.project.project_id == "inner"


def test_unregistered_directory_gives_actionable_hint(tmp_path: Path) -> None:
    """未登记 → 不是「请先绑定项目」，而是一行带目录 + 带出路的提示。"""
    loose = tmp_path / "loose-dir"
    loose.mkdir()
    _make_registry(tmp_path / "data", [("p1", "别的项目", str(tmp_path / "other"))])
    binding = workspace.workspace_binding(loose, tmp_path / "data")
    assert binding.registered is False
    assert binding.project is None
    assert str(loose) in binding.describe()
    hint = binding.hint()
    assert str(loose) in hint
    assert "未在 Trilobite 登记" in hint
    assert "GUI" in hint            # 怎么登记
    assert "工作区根" in hint        # 现在也能干什么
    assert "请先绑定项目" not in hint


def test_activate_payload_only_for_registered_project(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _make_registry(tmp_path / "data", [("p1", "Repo", str(root))])
    registered = workspace.workspace_binding(root, tmp_path / "data")
    assert workspace.activate_payload(registered) == {
        "vault_path": str(root),
        "project_id": "p1",
    }
    loose = tmp_path / "loose"
    loose.mkdir()
    unregistered = workspace.workspace_binding(loose, tmp_path / "data")
    assert workspace.activate_payload(unregistered) is None


def test_resolve_root_expands_and_defaults_to_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert workspace.resolve_root(None) == tmp_path.resolve()
    assert workspace.resolve_root(str(tmp_path)) == tmp_path.resolve()
