"""REQ-61：run 级工作区根上下文与写入路由回归。

复现并锁住原始缺陷：绑定 TuiCode 的对话，其文件/shell 根必须落在 tuicode，
而不是宿主进程的活跃工作区（TLB_VAULT_PATH，开发态恒为 trilobite 仓库）。
"""

from __future__ import annotations

import asyncio

import pytest

from tlb_agent.core import workspace_context as wc
from tlb_agent.core.paths import data_root, project_dir
from tlb_agent.tools import files as files_tool


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("TLB_PROJECT_ID", raising=False)
    yield


def test_no_run_context_falls_back_to_process_vault(monkeypatch, tmp_path):
    """无 run 上下文（HTTP 端点/后台任务）保持既有行为：进程 vault。"""
    vault = tmp_path / "trilobite"
    vault.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))

    assert wc.current() is None
    assert wc.workspace_root() == vault.resolve()
    assert wc.workspace_project_id() == wc.UNBOUND_PROJECT_ID
    assert files_tool._vault() == vault.resolve()


def test_bound_run_uses_bound_project_workspace(monkeypatch, tmp_path):
    """绑定对话：相对路径根 = 绑定项目工作区（不看进程 vault）。"""
    vault = tmp_path / "trilobite"
    vault.mkdir()
    bound = tmp_path / "tuicode"
    (bound / "src").mkdir(parents=True)
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))

    token = wc.set_run_workspace(root=bound, project_id="tuicode-1", bound=True)
    try:
        assert wc.workspace_root() == bound.resolve()
        assert wc.workspace_project_id() == "tuicode-1"
        assert files_tool._vault() == bound.resolve()
        # 相对路径解析落在绑定项目内，且不越界
        assert files_tool._safe("src/app.py") == (bound / "src" / "app.py").resolve()
        # 数据分桶同步跟随绑定项目
        assert project_dir() == data_root() / "projects" / "tuicode-1"
    finally:
        wc.reset_run_workspace(token)

    assert wc.workspace_root() == vault.resolve()
    assert project_dir() == data_root() / "projects" / wc.UNBOUND_PROJECT_ID


def test_unbound_run_uses_app_level_scratch_root(monkeypatch, tmp_path):
    """未绑定对话：根 = 应用级草稿根，绝不指向任何项目仓。"""
    vault = tmp_path / "trilobite"
    vault.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))

    scratch = wc.unbound_scratch_root()
    token = wc.set_run_workspace(
        root=scratch, project_id=wc.UNBOUND_PROJECT_ID, bound=False
    )
    try:
        assert wc.workspace_root() == scratch
        assert wc.workspace_project_id() == wc.UNBOUND_PROJECT_ID
        assert str(scratch).startswith(str(data_root()))
        assert not str(scratch).startswith(str(vault))
    finally:
        wc.reset_run_workspace(token)


def test_run_workspace_scope_sets_and_clears(monkeypatch, tmp_path):
    """run_chat 的上下文管理器：正常结束与异常都要清理。"""
    from tlb_agent.agents import research_agent as ra

    bound = tmp_path / "tuicode"
    bound.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path / "trilobite"))
    monkeypatch.setattr(
        ra, "_resolve_run_workspace", lambda req: (str(bound), "tuicode-1", True, "")
    )
    req = type("FakeReq", (), {"session_id": "s1"})()

    async def ok():
        with ra._run_workspace_scope(req):
            assert wc.workspace_root() == bound.resolve()
        return True

    assert asyncio.run(ok()) is True
    assert wc.current() is None

    async def boom():
        with ra._run_workspace_scope(req):
            raise RuntimeError("run failed")

    with pytest.raises(RuntimeError):
        asyncio.run(boom())
    assert wc.current() is None


def test_concurrent_runs_do_not_leak_workspace(monkeypatch, tmp_path):
    """并发两个 run 各自工作区根互不串味（ContextVar 按任务隔离）。"""
    left = tmp_path / "tuicode"
    right = tmp_path / "trilobite"
    left.mkdir()
    right.mkdir()
    seen: list[str] = []

    async def worker(root, project_id, delay):
        token = wc.set_run_workspace(root=root, project_id=project_id, bound=True)
        try:
            await asyncio.sleep(delay)
            await asyncio.sleep(0)
            seen.append(f"{wc.workspace_project_id()}:{wc.workspace_root()}")
        finally:
            wc.reset_run_workspace(token)

    async def main():
        await asyncio.gather(
            worker(left, "tuicode-1", 0.02),
            worker(right, "trilobite-1", 0.01),
        )

    asyncio.run(main())
    assert sorted(seen) == sorted(
        [
            f"tuicode-1:{left.resolve()}",
            f"trilobite-1:{right.resolve()}",
        ]
    )
    assert wc.current() is None


def test_write_route_prefers_process_vault(monkeypatch, tmp_path):
    """目标在宿主进程 vault 内 → 走原命令（会索引），不进 scoped 分支。"""
    vault = tmp_path / "trilobite"
    (vault / "docs").mkdir(parents=True)
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    calls: dict[str, dict] = {}
    monkeypatch.setattr(
        files_tool.host_client,
        "write_workspace_file",
        lambda **kw: calls.setdefault("native", kw) or {"path": kw["path"], "created": True},
    )
    monkeypatch.setattr(
        files_tool.host_client,
        "write_workspace_file_scoped",
        lambda **kw: calls.setdefault("scoped", kw) or {"path": kw["path"], "created": False},
    )

    out = files_tool.write_file.invoke({"path": "docs/note.md", "content": "hi\n"})

    assert "已写入" in out
    assert "native" in calls and "scoped" not in calls


def test_write_route_passes_run_root_as_explicit_writable_root(monkeypatch, tmp_path):
    """绑定项目 ≠ 宿主工作区时：写入走 scoped，并把 run 根作为显式可写根交给 Host。"""
    vault = tmp_path / "trilobite"
    vault.mkdir()
    bound = tmp_path / "tuicode"
    (bound / "src").mkdir(parents=True)
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    calls: dict[str, dict] = {}
    monkeypatch.setattr(
        files_tool.host_client,
        "write_workspace_file",
        lambda **kw: calls.setdefault("native", kw) or {"path": kw["path"], "created": True},
    )
    monkeypatch.setattr(
        files_tool.host_client,
        "write_workspace_file_scoped",
        lambda **kw: calls.setdefault("scoped", kw) or {"path": kw["path"], "created": True},
    )

    token = wc.set_run_workspace(root=bound, project_id="tuicode-1", bound=True)
    try:
        out = files_tool.write_file.invoke({"path": "src/app.py", "content": "print(1)\n"})
    finally:
        wc.reset_run_workspace(token)

    assert "已写入" in out
    assert "scoped" in calls and "native" not in calls
    roots = [item["path"] for item in calls["scoped"]["trusted_roots"]]
    assert str(bound.resolve()) in roots
    assert calls["scoped"]["path"] == str((bound / "src" / "app.py").resolve())


def test_write_outside_run_root_and_trusted_roots_is_rejected(monkeypatch, tmp_path):
    """既不在进程 vault、也不在 run 根/可信根内 → 仍被拒（REQ-26/27 不回退）。"""
    vault = tmp_path / "trilobite"
    vault.mkdir()
    bound = tmp_path / "tuicode"
    bound.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))

    token = wc.set_run_workspace(root=bound, project_id="tuicode-1", bound=True)
    try:
        out = files_tool.write_file.invoke(
            {"path": str(elsewhere / "out.md"), "content": "x\n"}
        )
    finally:
        wc.reset_run_workspace(token)

    assert "read-only or not trusted" in out or "outside" in out
