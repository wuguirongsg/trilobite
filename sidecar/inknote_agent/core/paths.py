"""Canonical Trilobite data paths: ~/.trilobite/projects/{id}/..."""

from __future__ import annotations

import os
from pathlib import Path

from inknote_agent.core.settings import AgentSettings


def data_root() -> Path:
    """Resolve the live data root. Does not create directories."""
    override = os.environ.get("TRILOBITE_DATA_DIR", "").strip()
    if override:
        return Path(override)
    settings = AgentSettings()
    if settings.inknote_app_data_dir.strip():
        return Path(settings.inknote_app_data_dir)
    return Path.home() / ".trilobite"


def project_id() -> str:
    settings = AgentSettings()
    pid = (settings.inknote_project_id or "").strip()
    return pid or "default"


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
