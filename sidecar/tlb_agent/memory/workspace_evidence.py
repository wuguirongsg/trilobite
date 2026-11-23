"""复盘用的工作区产物证据（只读、确定性）。

复盘的证据不能只看「工具名 + 状态」：执行侧可能通过 shell 或 python 脚本改
文件，工具名说明不了改了什么；反过来 ``write_file`` 返回成功也不等于目标文件
真的变了。这里直接取可核对的产物事实——git 工作区改动清单与最近一次提交时间
——作为「本轮是否真的动过东西」的独立证据。

设计约束：
- 只读：固定参数调用 ``git status`` / ``git log``，不接受外部输入拼接。
- 有界：单次调用 2 秒超时，超时或异常一律降级，绝不影响主流程。
- 可降级：非 git 目录返回 ``is_git=False``，调用方据此回退到「工具记录」判据。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT_SECONDS = 2.0
_MAX_DIRTY_PATHS = 40


@dataclass(frozen=True, slots=True)
class WorkspaceEvidence:
    """一次工作区取证的快照。"""

    root: str
    is_git: bool = False
    dirty_paths: tuple[str, ...] = ()
    head_commit_ts: int | None = None

    def changed_within(self, since_ts: float | None) -> bool:
        """工作区有未提交改动，或最近一次提交发生在 ``since_ts`` 之后。"""
        if self.dirty_paths:
            return True
        if since_ts is None or self.head_commit_ts is None:
            return False
        return self.head_commit_ts >= int(since_ts)

    def summary(self) -> str:
        """压成一段给复盘模型看的事实描述。"""
        if not self.is_git:
            return "（工作区不是 git 仓库，无法取得改动痕迹）"
        lines = [f"工作区：{self.root}"]
        if self.dirty_paths:
            shown = self.dirty_paths[:_MAX_DIRTY_PATHS]
            lines.append(f"未提交改动 {len(self.dirty_paths)} 个文件：")
            lines.extend(f"- {path}" for path in shown)
            if len(self.dirty_paths) > len(shown):
                lines.append(f"（其余 {len(self.dirty_paths) - len(shown)} 个已省略）")
        else:
            lines.append("未提交改动：无")
        if self.head_commit_ts is not None:
            lines.append(f"最近一次提交时间戳：{self.head_commit_ts}")
        return "\n".join(lines)


def _git(root: str, args: list[str], timeout: float) -> str | None:
    """执行一条只读 git 命令；失败或超时返回 None。"""
    try:
        completed = subprocess.run(
            ["git", "-C", root, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception:
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout


def collect(
    workspace_root: str | None,
    *,
    timeout: float = GIT_TIMEOUT_SECONDS,
) -> WorkspaceEvidence | None:
    """采集工作区产物证据；目录不存在返回 None，非 git 目录返回空证据。"""
    root = str(workspace_root or "").strip()
    if not root or not Path(root).is_dir():
        return None

    status = _git(root, ["status", "--porcelain=v1", "--untracked-files=normal"], timeout)
    if status is None:
        # 不是 git 仓库（或 git 不可用）：降级为空证据，由调用方回退到工具记录判据。
        return WorkspaceEvidence(root=root, is_git=False)

    paths: list[str] = []
    for line in status.splitlines():
        # porcelain 格式：XY<space>PATH，重命名时为 "old -> new"。
        path = line[3:].strip() if len(line) > 3 else ""
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        if path:
            paths.append(path)

    head_raw = _git(root, ["log", "-1", "--format=%ct"], timeout)
    head_ts: int | None = None
    if head_raw and head_raw.strip().isdigit():
        head_ts = int(head_raw.strip())

    return WorkspaceEvidence(
        root=root,
        is_git=True,
        dirty_paths=tuple(paths[:_MAX_DIRTY_PATHS]),
        head_commit_ts=head_ts,
    )
