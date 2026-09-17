"""Deterministic lifecycle signals for runs that modify Trilobite's own source."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


_SELF_WRITE_TOOLS = frozenset({"edit_file", "write_file"})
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


class EvolutionLifecycle:
    """Classify tool activity without relying on model-authored skill loading."""

    def __init__(self, source_root: str, workspace_root: str):
        self.source_root = _resolved(source_root)
        self.workspace_root = _resolved(workspace_root)
        self.active = False
        self.phase: str | None = None

    def _self_source_path(self, raw_path: object) -> Path | None:
        if self.source_root is None or self.workspace_root is None:
            return None
        text = str(raw_path or "").strip()
        candidate = Path(text)
        if not text or candidate.is_absolute() or ".." in candidate.parts:
            return None
        target = (self.workspace_root / candidate).resolve(strict=False)
        try:
            target.relative_to(self.source_root)
        except ValueError:
            return None
        return target

    def tool_started(self, name: str, args: dict[str, Any]) -> dict[str, object] | None:
        phase: str | None = None
        detail = ""

        if name in _SELF_WRITE_TOOLS:
            target = self._self_source_path(args.get("path"))
            if target is None:
                return None
            self.active = True
            phase = "modifying"
            detail = str(target.relative_to(self.source_root))
        elif self.active and name in _PROMOTION_TOOLS:
            phase = "promoting"
        elif self.active and name == "shell_exec":
            command = str(args.get("command") or "")
            if _VALIDATION_COMMAND.search(command):
                phase = "validating"
                detail = command[:240]

        if phase is None or phase == self.phase:
            return None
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
