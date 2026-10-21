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


def test_companion_a_workspace_uses_task_scope_and_fails_closed(monkeypatch, tmp_path):
    from tlb_agent.agents import research_agent as ra
    from tlb_agent.core import host_client
    from tlb_agent.core.models import ChatRequest
    from tlb_agent.tools.project_tools import bind_companion_task_scope

    root = tmp_path / "selected-project"
    root.mkdir()
    seen = []

    def scope(session_id):
        seen.append(session_id)
        return {"binding": {"vaultId": "p2", "projectId": "p2", "bindingVersion": 1}}

    monkeypatch.setattr(host_client, "get_conversation_project_scope", scope)
    monkeypatch.setattr(host_client, "get_project_snapshot",
                        lambda project_id, session_id: {
                            "workspaceProfile": {"rootPath": str(root)},
                        })
    req = ChatRequest(messages=[], session_id="companion:b:home", project_id="p2")
    req._project_scope_session_id = "companion-scope:companion-task:one"
    with bind_companion_task_scope(req.session_id, req._project_scope_session_id):
        assert ra._resolve_run_workspace(req)[:3] == (str(root), "p2", True)
    assert seen == ["companion-scope:companion-task:one"]

    monkeypatch.setattr(host_client, "get_conversation_project_scope",
                        lambda _: (_ for _ in ()).throw(RuntimeError("grant revoked")))
    with bind_companion_task_scope(req.session_id, req._project_scope_session_id):
        with pytest.raises(RuntimeError, match="companion_task_scope_unavailable"):
            ra._resolve_run_workspace(req)


def test_companion_a_logical_project_uses_isolated_scratch(monkeypatch, tmp_path):
    from tlb_agent.agents import research_agent as ra
    from tlb_agent.core import host_client, workspace_context
    from tlb_agent.core.models import ChatRequest
    from tlb_agent.tools.project_tools import bind_companion_task_scope

    monkeypatch.setattr(host_client, "get_conversation_project_scope",
                        lambda _: {"binding": {"vaultId": "metadata-only", "projectId": "metadata-only", "bindingVersion": 1}})
    monkeypatch.setattr(host_client, "get_project_snapshot",
                        lambda _project_id, _session_id: {"project": {"path": ""}})
    monkeypatch.setattr(workspace_context, "companion_task_scratch_root",
                        lambda _task_id: tmp_path / "task-scratch")
    req = ChatRequest(messages=[], session_id="companion:b:home", project_id="metadata-only")
    req._project_scope_session_id = "companion-scope:companion-task:logical"
    with bind_companion_task_scope(req.session_id, req._project_scope_session_id):
        assert ra._resolve_run_workspace(req)[:3] == (str(tmp_path / "task-scratch"), "metadata-only", False)


def test_logical_project_scratch_is_task_specific(monkeypatch, tmp_path):
    from tlb_agent.core import paths, workspace_context

    monkeypatch.setattr(paths, "data_root", lambda: tmp_path)
    first = workspace_context.companion_task_scratch_root("companion-task:one")
    second = workspace_context.companion_task_scratch_root("companion-task:two")
    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.parent == second.parent == tmp_path / "companion-task-scratch"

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


def test_write_route_bound_project_uses_project_rooted_host_write(monkeypatch, tmp_path):
    """绑定项目 ≠ 宿主工作区时：走 /workspace/write + project_id（REQ-62）。

    S2 起这类写入不再退化为「外部写不索引」：Host 按该项目根写入，并把派生索引写进
    该项目的桶。
    """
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
    assert "scoped" not in calls
    assert calls["native"]["project_id"] == "tuicode-1"
    assert calls["native"]["path"] == "src/app.py"


def test_write_route_trusted_root_still_scoped(monkeypatch, tmp_path):
    """可信根（既非进程 vault 也非 run 根）内的写入仍走 scoped 外部写（REQ-27）。"""
    from tlb_agent.core import trusted_roots

    vault = tmp_path / "trilobite"
    vault.mkdir()
    extra = tmp_path / "extra"
    (extra / "sub").mkdir(parents=True)
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    monkeypatch.setattr(
        trusted_roots, "path_in_roots", lambda path: str(path).startswith(str(extra))
    )
    monkeypatch.setattr(
        trusted_roots, "path_writable", lambda path: str(path).startswith(str(extra))
    )
    monkeypatch.setattr(
        trusted_roots,
        "active_roots",
        lambda *_, **__: [trusted_roots.TrustedRoot(path=str(extra), scope="rw")],
    )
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

    out = files_tool.write_file.invoke(
        {"path": str(extra / "sub" / "a.md"), "content": "x\n"}
    )

    assert "已写入" in out
    assert "scoped" in calls and "native" not in calls
    assert calls["scoped"]["path"] == str((extra / "sub" / "a.md").resolve())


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
