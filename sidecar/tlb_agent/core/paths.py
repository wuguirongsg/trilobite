"""Canonical Trilobite data paths: ~/.trilobite/projects/{id}/..."""

from __future__ import annotations

import os
from pathlib import Path

from tlb_agent.core.settings import AgentSettings


def data_root() -> Path:
    """Resolve the live data root. Does not create directories."""
    override = os.environ.get("TRILOBITE_DATA_DIR", "").strip()
    if override:
        return Path(override)
    settings = AgentSettings()
    if settings.tlb_app_data_dir.strip():
        return Path(settings.tlb_app_data_dir)
    return Path.home() / ".trilobite"


def project_id() -> str:
    """数据分桶 id（REQ-61）。

    绑定对话 → 该项目 id；未绑定对话 → ``"default"``（应用级分桶）；
    无 run 上下文（HTTP 端点、后台任务）→ 回落进程 TLB_PROJECT_ID，保持既有行为。
    """
    from tlb_agent.core.workspace_context import workspace_project_id

    return workspace_project_id()


def project_dir() -> Path:
    return data_root() / "projects" / project_id()


def scratch_dir() -> Path:
    path = project_dir() / "scratch"
    path.mkdir(parents=True, exist_ok=True)
    return path


def assets_dir() -> Path:
    path = project_dir() / "assets"
    path.mkdir(parents=True, exist_ok=True)
    return path
