"""``tlb_agent.tui.host_shim`` 的单测：不真起 sidecar，只起回环 shim。

覆盖成功信号要求的四件事，各至少一条：

1. **项目发现**：``/projects/discovery`` 列出登记项目且**不含路径**；
2. **未登记目录合成终端工作区**：``project-scope`` 给出 binding、``snapshot`` 的
   ``workspaceProfile.rootPath`` 就是启动目录（这是「cwd 即工作区」生效的唯一通道）；
3. **写入越界一律拒绝**：``../``、工作区外绝对路径、符号链接逃逸；
4. **approval-mode 恒为 user**，且不从请求体读档位。

另外覆盖：鉴权、未实现端点保持 ``host_unavailable``（TUI 据此给「回 GUI」提示）、
``describe()`` 不泄露 token、写入落盘字节数与磁盘一致。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
import requests

from tlb_agent.tui import host_shim
from tlb_agent.tui.host_shim import HostShim
from tlb_agent.tui.render import host_only_hint

TIMEOUT = 5.0


def _headers(shim: HostShim) -> dict[str, str]:
    return {"Authorization": f"Bearer {shim.token}"}


def _get(shim: HostShim, path: str) -> requests.Response:
    return requests.get(f"{shim.base_url}{path}", headers=_headers(shim), timeout=TIMEOUT)


def _post(shim: HostShim, path: str, payload: dict) -> requests.Response:
    return requests.post(
        f"{shim.base_url}{path}", json=payload, headers=_headers(shim), timeout=TIMEOUT
    )


def _make_registry(data_root: Path, rows: list[tuple[str, str, str]]) -> Path:
    """在数据根里造一个最小 ``projects`` 表（与 Host 的登记库同名列）。"""
    data_root.mkdir(parents=True, exist_ok=True)
    path = data_root / host_shim.DB_NAME
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE projects (id TEXT PRIMARY KEY, title TEXT, path TEXT, kind TEXT,"
        " status TEXT, stage TEXT, created_at TEXT, updated_at TEXT)"
    )
    connection.executemany(
        "INSERT INTO projects (id, title, path, kind, status, stage) VALUES (?, ?, ?, ?, ?, ?)",
        [(pid, title, root, "code", "active", "development") for pid, title, root in rows],
    )
    connection.commit()
    connection.close()
    return path


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """未登记的工作区目录（不写进登记库）。"""
    root = tmp_path / "unregistered-workspace"
    root.mkdir()
    return root


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    return tmp_path / "data-root"


@pytest.fixture
def shim(workspace: Path, data_root: Path):
    instance = HostShim.start(workspace=workspace, data_root=data_root)
    try:
        yield instance
    finally:
        instance.stop()


# ── 1. 项目发现 ────────────────────────────────────────────────────────────


def test_discovery_lists_registered_projects_without_paths(
    workspace: Path, data_root: Path
) -> None:
    _make_registry(
        data_root,
        [
            ("aaa111", "Alpha", "/elsewhere/alpha"),
            ("bbb222", "Beta", "/elsewhere/beta"),
        ],
    )
    instance = HostShim.start(workspace=workspace, data_root=data_root)
    try:
        response = _get(instance, "/projects/discovery?limit=12&offset=0")
        assert response.status_code == 200
        payload = response.json()
        projects = payload["projects"]
        assert [item["id"] for item in projects] == ["aaa111", "bbb222"]
        assert payload["total"] == 2
        # 发现结果刻意不带路径：终端未绑定时不该知道别的项目在哪。
        for item in projects:
            assert "path" not in item
        # 复数别名同样可达（不同版本 Host 的写法都认）。
        assert _get(instance, "/projects/discoveries").status_code == 200
    finally:
        instance.stop()


def test_discovery_tolerates_old_registry_without_extra_columns(
    workspace: Path, data_root: Path
) -> None:
    data_root.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(data_root / host_shim.DB_NAME)
    connection.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, title TEXT, path TEXT)")
    connection.execute("INSERT INTO projects VALUES ('ccc333', 'Gamma', '/elsewhere/gamma')")
    connection.commit()
    connection.close()
    instance = HostShim.start(workspace=workspace, data_root=data_root)
    try:
        payload = _get(instance, "/projects/discovery").json()
        assert [item["id"] for item in payload["projects"]] == ["ccc333"]
    finally:
        instance.stop()


# ── 2. 未登记目录 → 合成终端工作区 ──────────────────────────────────────────


def test_unregistered_directory_binds_terminal_workspace(shim: HostShim, workspace: Path) -> None:
    scope = _get(shim, "/conversations/c-1/project-scope").json()
    binding = scope["binding"]
    assert binding["projectId"].startswith(host_shim.TERMINAL_PROJECT_PREFIX)
    assert binding["vaultId"]
    # 同一路径合成的 id 必须可复现，否则每次启动都会换一个「项目」。
    assert binding["projectId"] == host_shim.terminal_project_id(workspace)

    snapshot = _get(shim, f"/projects/{binding['projectId']}/snapshot?session_id=c-1").json()
    assert snapshot["workspaceProfile"]["rootPath"] == str(workspace)
    assert snapshot["project"]["path"] == str(workspace)
    assert snapshot["terminalWorkspace"] is True
    # 终端工作区没有项目空间数据：空列表是事实。
    assert snapshot["requirements"] == [] and snapshot["tasks"] == []


def test_registered_directory_binds_real_project(
    tmp_path: Path, data_root: Path
) -> None:
    project_root = tmp_path / "registered-project"
    project_root.mkdir()
    _make_registry(data_root, [("ddd444", "Delta", str(project_root))])
    instance = HostShim.start(workspace=project_root, data_root=data_root)
    try:
        scope = _get(instance, "/conversations/c-2/project-scope").json()
        assert scope["binding"]["projectId"] == "ddd444"
        snapshot = _get(instance, "/projects/ddd444/snapshot?session_id=c-2").json()
        assert snapshot["workspaceProfile"]["rootPath"] == str(project_root)
        assert snapshot["terminalWorkspace"] is False
    finally:
        instance.stop()


def test_unknown_project_snapshot_is_not_fabricated(shim: HostShim) -> None:
    response = _get(shim, "/projects/some-other-project/snapshot?session_id=c-1")
    assert response.status_code == 503
    assert host_shim.HOST_UNAVAILABLE_MARKER in response.text


# ── 3. 写入：根内落盘，越界拒绝 ─────────────────────────────────────────────


def test_write_creates_file_with_real_bytes(shim: HostShim, workspace: Path) -> None:
    response = _post(
        shim,
        "/workspace/write",
        {"path": "notes/plan.md", "content": "你好\nworld\n", "project_id": shim.project.project_id},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    target = workspace / "notes" / "plan.md"
    assert target.is_file()
    assert target.read_bytes() == "你好\nworld\n".encode("utf-8")
    assert payload["path"] == str(target)
    assert payload["relative_path"] == "notes/plan.md"
    assert payload["created"] is True
    assert payload["bytes"] == len(target.read_bytes())

    again = _post(shim, "/workspace/write", {"path": "notes/plan.md", "content": "v2"})
    assert again.json()["created"] is False
    assert target.read_text(encoding="utf-8") == "v2"


def test_write_rejects_parent_traversal(shim: HostShim, workspace: Path) -> None:
    response = _post(shim, "/workspace/write", {"path": "../escape.txt", "content": "x"})
    assert response.status_code == 400
    assert "path_outside_workspace" in response.text
    assert not (workspace.parent / "escape.txt").exists()


def test_write_rejects_absolute_path_outside_root(shim: HostShim, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    response = _post(shim, "/workspace/write", {"path": str(outside), "content": "x"})
    assert response.status_code == 400
    assert "path_outside_workspace" in response.text
    assert not outside.exists()


def test_write_rejects_symlink_escape(shim: HostShim, workspace: Path, tmp_path: Path) -> None:
    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    (workspace / "link").symlink_to(outside_dir, target_is_directory=True)
    response = _post(shim, "/workspace/write", {"path": "link/pwned.txt", "content": "x"})
    assert response.status_code == 400
    assert "path_outside_workspace" in response.text
    assert not (outside_dir / "pwned.txt").exists()


def test_write_scoped_also_stays_inside_root(shim: HostShim, workspace: Path, tmp_path: Path) -> None:
    inside = _post(
        shim,
        "/workspace/write-scoped",
        {
            "path": str(workspace / "scoped.txt"),
            "content": "ok",
            "trusted_roots": [{"path": str(tmp_path), "writable": True}],
        },
    )
    assert inside.status_code == 200, inside.text
    assert (workspace / "scoped.txt").read_text(encoding="utf-8") == "ok"

    # trusted_roots 里即便列了别的目录，终端只有一个可写根：仍拒绝。
    outside = tmp_path / "trusted-outside.txt"
    rejected = _post(
        shim,
        "/workspace/write-scoped",
        {
            "path": str(outside),
            "content": "x",
            "trusted_roots": [{"path": str(tmp_path), "writable": True}],
        },
    )
    assert rejected.status_code == 400
    assert not outside.exists()


def test_write_rejects_foreign_project_id(shim: HostShim, workspace: Path) -> None:
    response = _post(
        shim,
        "/workspace/write",
        {"path": "x.txt", "content": "x", "project_id": "someone-elses-project"},
    )
    assert response.status_code == 400
    assert "project_mismatch" in response.text
    assert not (workspace / "x.txt").exists()


# ── 4. 审批档位与只读默认 ──────────────────────────────────────────────────


def test_approval_mode_is_always_user(shim: HostShim) -> None:
    first = _get(shim, "/conversations/c-1/approval-mode")
    assert first.status_code == 200
    assert json.loads(first.text) == "user"
    assert host_shim.APPROVAL_MODE == "user"
    # 不同会话、以及带「想提档」的请求体，都改变不了返回值（没有写入口）。
    assert json.loads(_get(shim, "/conversations/other/approval-mode").text) == "user"
    forced = _post(shim, "/conversations/c-1/approval-mode", {"mode": "full"})
    assert forced.status_code == 503


def test_llm_binding_is_null(shim: HostShim) -> None:
    response = _get(shim, "/conversations/c-1/llm")
    assert response.status_code == 200
    assert response.json() is None


# ── 降级与鉴权 ─────────────────────────────────────────────────────────────


def test_unimplemented_host_capability_stays_unavailable(shim: HostShim) -> None:
    """GUI 专属能力保持失败，且失败文本让 TUI 能给出「回 GUI」提示。"""
    response = _get(shim, "/app/state")
    assert response.status_code == 503
    assert host_shim.HOST_UNAVAILABLE_MARKER in response.text
    assert host_only_hint("get_app_state", response.text)
    # 数据库这类不在 HOST_ONLY_TOOLS 里的工具，靠错误文本里的标记也能认出是 Host 侧不可达。
    assert host_only_hint("list_databases", response.text)
    # 伙伴任务作用域绝不由终端伪造。
    task_scope = _post(shim, "/companion/task-scopes", {"conversationId": "a", "taskId": "t", "projectId": "p"})
    assert task_scope.status_code == 503


def test_requests_without_token_are_rejected(shim: HostShim) -> None:
    response = requests.get(f"{shim.base_url}/projects/discovery", timeout=TIMEOUT)
    assert response.status_code == 401
    wrong = requests.get(
        f"{shim.base_url}/projects/discovery",
        headers={"Authorization": "Bearer not-the-token"},
        timeout=TIMEOUT,
    )
    assert wrong.status_code == 401


def test_describe_does_not_leak_token(shim: HostShim) -> None:
    described = shim.describe()
    assert str(shim.port) in described
    assert shim.token not in described
    assert len(shim.token) >= 20


def test_shim_refuses_unreadable_workspace(tmp_path: Path, data_root: Path) -> None:
    missing = tmp_path / "does-not-exist"
    with pytest.raises(host_shim.ShimUnavailable):
        HostShim.start(workspace=missing, data_root=data_root)
