"""Deterministic lifecycle signals for runs inside Trilobite's own source repo.

Simplified model (A+):
  只要当前 workspace 就是 Trilobite 自身源码根，且本轮已经发生过至少一次
  工具调用，就认为处于「自我进化」态并点亮顶部 DNA 动画。

不再依赖模型选择的具体工具名或文件路径，避免路径解析漏判：

  - 之前只有 edit_file/write_file 且 path 解析落在 source_root 内才触发，
    导致 shell_exec 改文件、绝对路径、`./` 前缀、`sidecar/...` 等相对路径
    全部漏判；
  - 现在任何工具（读取、命令、写入）发生即视为「正在进化」，语义更贴近
    「在自身仓库里跑东西」。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_PROMOTION_TOOLS = frozenset({"promote_ui_generation", "rollback_ui_generation"})
_VALIDATION_COMMAND = re.compile(
    r"(?:^|[;&|\s])(?:cargo\s+(?:test|check|clippy|build)|"
    r"(?:pnpm|npm|yarn)\s+(?:run\s+)?(?:test|build|lint|check)|"
    r"pytest|vitest|tsc)(?:$|[;&|\s])",
    re.IGNORECASE,
)


def _resolved(path: str) -> Path | None:
    if not path.strip():
        return None
    try:
        return Path(path).expanduser().resolve(strict=False)
    except OSError:
        return None


def is_self_source_workspace(source_root: str, workspace_root: str) -> bool:
    source = _resolved(source_root)
    workspace = _resolved(workspace_root)
    if source is None or workspace is None:
        return False
    try:
        workspace.relative_to(source)
    except ValueError:
        return False
    return True


def resolve_evolution_workspace(
    *,
    bound_workspace: str | None,
    is_project_bound: bool,
) -> str:
    """Decide which workspace path should drive the self-evolution verdict.

    The authoritative signal is the *conversation's* bound project workspace,
    not the process-wide ``TLB_VAULT_PATH`` (which is fixed at sidecar spawn
    and never follows the user switching projects).

    Rules:
      - A bound conversation only ever evaluates its own project workspace.
        This is what stops a TuiCode chat from lighting up the DNA animation.
      - An unbound conversation is never self-evolution. Falling back to the
        process vault used to light the animation up in dev/source mode, where
        the vault *is* the repo, so every drafts chat looked like evolution.
        The indicator is a per-project signal: no bound project, no animation.
    """
    if not is_project_bound:
        return ""
    return bound_workspace or ""


class EvolutionLifecycle:
    """Classify tool activity without relying on model-authored skill loading."""

    def __init__(self, source_root: str, workspace_root: str):
        self.source_root = _resolved(source_root)
        self.workspace_root = _resolved(workspace_root)
        self.is_self_source = is_self_source_workspace(source_root, workspace_root)
        self.active = False
        self.phase: str | None = None

    def _detail(self, args: dict[str, Any]) -> str:
        """从工具参数中取一个可读的细节用于展示（不参与判定）。"""
        for key in ("path", "command", "file_path", "pattern", "query"):
            value = args.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:240]
        return ""

    def tool_started(self, name: str, args: dict[str, Any]) -> dict[str, object] | None:
        # 非自身源码工作区：永远不进入进化态。
        if not self.is_self_source:
            return None

        phase: str | None = None
        detail = ""

        if self.active and name in _PROMOTION_TOOLS:
            phase = "promoting"
        elif self.active and name == "shell_exec":
            command = str(args.get("command") or "")
            if _VALIDATION_COMMAND.search(command):
                phase = "validating"
                detail = command[:240]
            else:
                # 已激活后的普通命令：保持当前态，不重复发事件。
                return None
        else:
            # 任意工具调用即可点亮进化态。
            phase = "modifying"
            detail = self._detail(args)

        if phase is None or phase == self.phase:
            return None
        self.active = True
        self.phase = phase
        return {
            "type": "evolution_state",
            "active": True,
            "phase": phase,
            "detail": detail,
        }

    def finish(self, *, succeeded: bool) -> dict[str, object] | None:
        if not self.active:
            return None
        self.active = False
        self.phase = "completed" if succeeded else "failed"
        return {
            "type": "evolution_state",
            "active": False,
            "phase": self.phase,
            "detail": "",
        }
