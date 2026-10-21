"""Run 级工作区根（REQ-61）。

工作区根不再等于「进程级 TLB_VAULT_PATH」（那是一个全局单例，Ink node 迁移遗留），
而由**当前 run 所属对话绑定的项目**决定：

- 已绑定项目 → 该项目的工作区路径（Host 持久化 binding 为唯一权威）；
- 未绑定对话 → 应用级草稿根 ``data_root()/projects/default/scratch``，
  **不指向任何项目仓**（这类对话与项目无关）；
- A 绑定无本地目录的逻辑项目 → 任务独立草稿根，不把当前目录当项目仓；
- 无 run 上下文（HTTP 端点、后台任务、CLI）→ 回落进程 ``TLB_VAULT_PATH``，
  保持既有行为不变。

并发安全：用 ``ContextVar`` 承载，每个 run 在自己的 asyncio 任务里设置，互不串味。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
import hashlib
from pathlib import Path

# 未绑定对话的数据分桶名（与 core/paths.py 的历史默认值保持一致）。
UNBOUND_PROJECT_ID = "default"

__all__ = [
    "UNBOUND_PROJECT_ID",
    "RunWorkspace",
    "current",
    "describe",
    "process_vault_root",
    "reset_run_workspace",
    "set_run_workspace",
    "unbound_scratch_root",
    "companion_task_scratch_root",
    "workspace_project_id",
    "workspace_project_title",
    "workspace_root",
    "workspace_root_or_none",
]


@dataclass(frozen=True)
class RunWorkspace:
    """一次 run 的工作区上下文。``root`` 恒为解析后的绝对路径。"""

    root: Path
    project_id: str
    bound: bool
    project_title: str = ""


_current: ContextVar[RunWorkspace | None] = ContextVar("tlb_run_workspace", default=None)


def set_run_workspace(
    *,
    root: str | Path,
    project_id: str = "",
    bound: bool = False,
    project_title: str = "",
) -> Token:
    """为当前 run（asyncio 任务/上下文）绑定工作区根，返回重置用的 Token。"""
    pid = (project_id or "").strip() or UNBOUND_PROJECT_ID
    workspace = RunWorkspace(
        root=Path(root).expanduser().resolve(),
        project_id=pid,
        bound=bound,
        project_title=project_title or "",
    )
    return _current.set(workspace)


def reset_run_workspace(token: Token) -> None:
    """清理 run 级工作区上下文（幂等，失败不抛）。"""
    try:
        _current.reset(token)
    except (ValueError, LookupError):  # 跨上下文重置时降级为显式清空
        _current.set(None)


def current() -> RunWorkspace | None:
    """当前的 run 级工作区上下文；无 run（或未设置）时为 None。"""
    return _current.get()


def process_vault_root() -> Path | None:
    """进程级 TLB_VAULT_PATH（宿主活跃工作区）。仅作无 run 上下文时的兜底。"""
    from tlb_agent.core.settings import AgentSettings

    raw = (AgentSettings().tlb_vault_path or "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def unbound_scratch_root() -> Path:
    """未绑定对话的应用级草稿根：数据根分桶，绝不指向任何项目仓。

    与 ``paths.scratch_dir`` 是同一路径，优先委托给它（会 mkdir）：该目录同时是未绑定
    对话 ``shell_exec`` 的 cwd，存在时命令才能跑。但数据根不可写时（宿主沙箱、ACL、
    只读挂载）**必须退化为只解析路径**——建不出草稿根只应让 shell 命令失败，不能让整个
    run 在解析工作区时抛异常。
    """
    from tlb_agent.core.paths import data_root, scratch_dir

    try:
        return scratch_dir(UNBOUND_PROJECT_ID).resolve()
    except OSError:
        return (data_root() / "projects" / UNBOUND_PROJECT_ID / "scratch").resolve()


def companion_task_scratch_root(task_id: str) -> Path:
    """Isolated scratch for a task on a registered project without a local folder."""
    from tlb_agent.core.paths import data_root

    bucket = hashlib.sha256(task_id.encode()).hexdigest()[:32]
    root = (data_root() / "companion-task-scratch" / bucket).resolve()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass  # A file tool will report the storage error without broadening scope.
    return root


def workspace_root() -> Path:
    """当前 run 的工作区根（所有文件/shell 工具的相对路径基准）。"""
    workspace = current()
    if workspace is not None:
        return workspace.root
    vault = process_vault_root()
    if vault is None:
        raise ValueError("vault path 未配置")
    return vault


def workspace_root_or_none() -> Path | None:
    """与 :func:`workspace_root` 相同，但不可解析时返回 None（不抛）。"""
    try:
        return workspace_root()
    except ValueError:
        return None


def workspace_project_id() -> str:
    """数据分桶 id：绑定对话→项目 id；未绑定→``default``；无 run→进程 TLB_PROJECT_ID。"""
    workspace = current()
    if workspace is not None:
        return workspace.project_id
    from tlb_agent.core.settings import AgentSettings

    pid = (AgentSettings().tlb_project_id or "").strip()
    return pid or UNBOUND_PROJECT_ID


def workspace_project_title() -> str:
    workspace = current()
    return workspace.project_title if workspace is not None else ""


def describe() -> dict:
    """诊断用快照（不含敏感信息）。"""
    workspace = current()
    if workspace is None:
        vault = process_vault_root()
        return {
            "source": "process_vault",
            "root": str(vault) if vault else "",
            "project_id": workspace_project_id(),
            "bound": False,
        }
    return {
        "source": "run_bound" if workspace.bound else "run_unbound",
        "root": str(workspace.root),
        "project_id": workspace.project_id,
        "bound": workspace.bound,
        "project_title": workspace.project_title,
    }
