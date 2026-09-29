"""Tests for workspace-contained project instruction discovery."""

from __future__ import annotations

import os
from pathlib import Path

from tlb_agent.context.project_instructions import (
    MAX_TOTAL_BYTES,
    resolve_instruction_bundle,
)


def test_layered_discovery_root_to_cwd_with_override(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "AGENTS.md").write_text("root rules", encoding="utf-8")
    nested = tmp_path / "pkg"
    nested.mkdir()
    (nested / "AGENTS.md").write_text("ignored: override wins", encoding="utf-8")
    (nested / "AGENTS.override.md").write_text("nested override", encoding="utf-8")

    bundle = resolve_instruction_bundle(tmp_path, nested)

    assert [s.path for s in bundle.sources] == ["AGENTS.md", "pkg/AGENTS.override.md"]
    assert bundle.text.index("root rules") < bundle.text.index("nested override")
    assert bundle.repo_root == str(tmp_path)
    assert not bundle.truncated


def test_claude_fallback_used_only_without_agents(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("claude fallback", encoding="utf-8")
    bundle = resolve_instruction_bundle(tmp_path)
    assert [s.path for s in bundle.sources] == ["CLAUDE.md"]


def test_no_git_repo_degrades_to_workspace_root(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("rules", encoding="utf-8")
    bundle = resolve_instruction_bundle(tmp_path)
    assert bundle.repo_root == str(tmp_path)
    assert [s.path for s in bundle.sources] == ["AGENTS.md"]


def test_truncation_reports_warning_and_keeps_closest(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("R" * (MAX_TOTAL_BYTES), encoding="utf-8")
    nested = tmp_path / "pkg"
    nested.mkdir()
    (nested / "AGENTS.md").write_text("CLOSEST", encoding="utf-8")

    bundle = resolve_instruction_bundle(tmp_path, nested)

    assert bundle.truncated
    assert any("truncated" in w for w in bundle.warnings)
    assert "CLOSEST" in bundle.text
    assert bundle.total_bytes <= MAX_TOTAL_BYTES


def test_symlink_escape_is_refused(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "AGENTS.md").write_text("secret", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    try:
        os.symlink(outside / "AGENTS.md", project / "AGENTS.md")
    except OSError:
        return  # platform without symlink support
    bundle = resolve_instruction_bundle(project)
    assert bundle.sources == []
    assert any("symlink escape" in w for w in bundle.warnings)


def test_cwd_escape_is_skipped(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "AGENTS.md").write_text("rules", encoding="utf-8")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    bundle = resolve_instruction_bundle(project, outside)
    assert bundle.sources == []
    assert any("escapes workspace root" in w for w in bundle.warnings)
