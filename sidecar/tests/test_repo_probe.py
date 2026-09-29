"""Tests for the read-only repository probe."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tlb_agent.context.repo_probe import probe_repo


def test_non_git_repo_reports_manifests_and_commands(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    probe = probe_repo(tmp_path)
    assert probe.vcs_kind == "none"
    assert "pyproject.toml" in probe.manifests
    assert any(c.command == "pytest" for c in probe.candidate_commands)


def test_package_json_scripts_become_candidates(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"scripts": {"test": "vitest", "build": "vite build"}}', encoding="utf-8"
    )
    probe = probe_repo(tmp_path)
    commands = {c.kind: c.command for c in probe.candidate_commands}
    assert commands["test"] == "npm run test"
    assert commands["build"] == "npm run build"


def test_git_repo_detected(tmp_path: Path) -> None:
    try:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    except (OSError, subprocess.SubprocessError):
        return
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    probe = probe_repo(tmp_path)
    assert probe.vcs_kind == "git"
    assert probe.repo_root == str(tmp_path.resolve())
