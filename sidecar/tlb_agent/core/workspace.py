"""Hot-swap the active workspace without restarting the sidecar process."""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

#: 进程级激活指针的环境变量名（由 :func:`activate_workspace` 写入）。
VAULT_ENV = "TLB_VAULT_PATH"
PROJECT_ENV = "TLB_PROJECT_ID"

#: Host 的项目登记库（与数据根同目录）。项目目录 ↔ project_id 的对应关系只由 Host 写。
DB_NAME = "trilobite.db"
PROJECTS_TABLE = "projects"
_READ_TIMEOUT_SECONDS = 1.0


def activate_workspace(*, vault_path: str, project_id: str) -> dict[str, str]:
    vault = vault_path.strip()
    pid = project_id.strip()
    if not vault or not pid:
        raise ValueError("vault_path and project_id are required")
    os.environ["TLB_VAULT_PATH"] = vault
    os.environ["TLB_PROJECT_ID"] = pid
    from tlb_agent.plans.storage import PlanStore
    from tlb_agent.rag.store import WorkspaceSemanticIndex

    WorkspaceSemanticIndex.reset()
    PlanStore.reset()
    return {"vault_path": vault, "project_id": pid}


# ── 独立模式（没有 Host）的本地权威工作区 ────────────────────────────────────
#
# 终端 TUI 用 ``/workspace/activate`` 把进程级工作区指到启动目录，但「对话是否已
# 绑定项目」在 GUI 里由 Host 的 conversation binding 决定。独立模式没有 Host，
# 那条权威不存在，于是同一句话会掉进「请先绑定项目」的死路。
#
# 下面两个函数只服务这一种情况：把**已登记**项目 + 已激活工作区当作本地权威。
# 判定顺序刻意保守——先要求进程真被 activate 过，再回登记库里按路径核对一遍；
# 任何一步不成立就返回 None，调用方回落到「未绑定」（也就是原来的行为）。


def activated_workspace() -> tuple[str, str] | None:
    """进程级已激活的工作区 ``(vault_path, project_id)``；没激活过返回 ``None``。"""
    vault = (os.environ.get(VAULT_ENV) or "").strip()
    project_id = (os.environ.get(PROJECT_ENV) or "").strip()
    if not vault or not project_id:
        return None
    return vault, project_id


def _normalised(raw: str | Path) -> Path | None:
    try:
        return Path(raw).expanduser().resolve()
    except OSError:  # 路径不存在等：无法核对，当作不可用
        return None


def registered_project_root(
    vault_path: str, project_id: str, data_root: Path | None = None
) -> Path | None:
    """按 (工作区, project_id) 回登记库核对，返回**该项目登记的目录**。

    只读打开 ``<数据根>/trilobite.db``：登记的唯一入口是 GUI/Host，这里绝不写。
    库或表不可读、id 不匹配、工作区不在该项目目录之下，一律返回 ``None``。
    """
    vault = _normalised(vault_path)
    if vault is None:
        return None
    if data_root is None:
        try:
            from tlb_agent.core.paths import data_root as resolve_data_root

            data_root = resolve_data_root()
        except Exception:  # noqa: BLE001 - 数据根不可解析就不做本地回落
            return None
    path = Path(data_root) / DB_NAME
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(
            f"file:{path}?mode=ro", uri=True, timeout=_READ_TIMEOUT_SECONDS
        )
    except sqlite3.Error:
        return None
    try:
        row = connection.execute(
            f"SELECT path FROM {PROJECTS_TABLE} WHERE id = ?", (project_id,)
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    if not row:
        return None
    root = _normalised(str(row[0] or "").strip())
    if root is None:
        return None
    if vault != root:
        try:
            vault.relative_to(root)
        except ValueError:
            return None  # 激活的工作区不在这个项目的目录下：不认
    return root


def standalone_workspace_root() -> Path | None:
    """独立模式下的本地权威工作区根；不成立时 ``None``。

    返回的是**登记项目目录**（不是激活时传进来的子目录），与 GUI 里「绑定对话的
    工作区 = 项目根」保持同一口径。
    """
    activated = activated_workspace()
    if activated is None:
        return None
    vault, project_id = activated
    return registered_project_root(vault, project_id)
