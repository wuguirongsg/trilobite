"""Read-only bootstrap integration: rules + repo probe + search pruning."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tlb_agent.context.project_instructions import resolve_instruction_bundle
from tlb_agent.context.repo_probe import probe_repo
from tlb_agent.tools import files as files_mod


def _make_repo(tmp_path: Path) -> Path:
    try:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    except (OSError, subprocess.SubprocessError):
        pass
    (tmp_path / "AGENTS.md").write_text("规则：用 pytest 验证", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def run():\n    return 'needle'\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("needle", encoding="utf-8")
    return tmp_path


def test_bootstrap_describes_repo_and_rules(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)

    bundle = resolve_instruction_bundle(repo)
    assert [source.path for source in bundle.sources] == ["AGENTS.md"]
    assert "pytest" in bundle.text

    probe = probe_repo(repo)
    assert "pyproject.toml" in probe.manifests
    assert any(command.command == "pytest" for command in probe.candidate_commands)


def test_search_does_not_traverse_node_modules(tmp_path: Path, monkeypatch) -> None:
    repo = _make_repo(tmp_path)
    monkeypatch.setenv("TLB_VAULT_PATH", str(repo))
    out = files_mod.search_files.invoke({"query": "needle"})
    assert "src/app.py" in out
    assert "node_modules" not in out
