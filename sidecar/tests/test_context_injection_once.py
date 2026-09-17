"""Tests for session-scoped context injection and tool-history replay."""

from __future__ import annotations

from pathlib import Path

from tlb_agent.agents.research_agent import _render_tool_trace
from tlb_agent.context import session_cache
from tlb_agent.context.project_instructions import (
    format_instruction_stub,
    resolve_instruction_bundle,
)
from tlb_agent.context.repo_probe import (
    CandidateCommand,
    RepoProbe,
    format_repo_state,
    probe_repo,
    repo_context_identity,
)
from tlb_agent.core.models import ChatToolTrace


def test_session_cache_reports_change_then_stability(tmp_path: Path) -> None:
    cache = session_cache.SessionContextCache(tmp_path / "runs.db")
    assert cache.changed("c1", "instructions", "fp-a") is True
    assert cache.changed("c1", "instructions", "fp-a") is False
    assert cache.changed("c1", "instructions", "fp-b") is True
    # Independent keys and sessions never interfere.
    assert cache.changed("c1", "repo", "fp-a") is True
    assert cache.changed("c2", "instructions", "fp-a") is True


def test_session_cache_survives_process_restart(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "runs.db"
    monkeypatch.setattr(session_cache, "cache_db_path", lambda: db_path)
    session_cache.reset()
    assert session_cache.changed("c1", "instructions", "fp-a") is True

    # A fresh module-level handle models a restarted sidecar process. The
    # persisted fingerprint must still suppress a duplicate full injection.
    session_cache.reset()
    assert session_cache.changed("c1", "instructions", "fp-a") is False
    assert session_cache.changed("c1", "instructions", "fp-b") is True
    session_cache.reset()


def test_anonymous_session_always_reports_change(tmp_path: Path) -> None:
    cache = session_cache.SessionContextCache(tmp_path / "runs.db")
    assert cache.changed("", "instructions", "fp") is True
    assert cache.changed(None, "instructions", "fp") is True


def test_instruction_stub_names_sources(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("rules", encoding="utf-8")
    bundle = resolve_instruction_bundle(tmp_path)
    stub = format_instruction_stub(bundle)
    assert "AGENTS.md" in stub
    assert "本对话已加载" in stub


def test_repo_state_is_compact(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    probe = probe_repo(tmp_path)
    state = format_repo_state(probe)
    assert "pyproject.toml" in state


def test_repo_context_identity_ignores_volatile_git_state() -> None:
    first = RepoProbe(
        repo_root="/repo",
        vcs_kind="git",
        branch="main",
        head="aaa",
        dirty_paths=["a.py"],
        manifests=["pyproject.toml"],
        candidate_commands=[CandidateCommand("test", "pytest", "ecosystem")],
    )
    after_commit = RepoProbe(
        repo_root="/repo",
        vcs_kind="git",
        branch="feature/cache",
        head="bbb",
        dirty_paths=[],
        manifests=["pyproject.toml"],
        candidate_commands=[CandidateCommand("test", "pytest", "ecosystem")],
    )
    assert repo_context_identity(first) == repo_context_identity(after_commit)

    after_commit.manifests.append("Cargo.toml")
    assert repo_context_identity(first) != repo_context_identity(after_commit)


def test_render_tool_trace_includes_calls_and_drops_omitted_output() -> None:
    traces = [
        ChatToolTrace(name="read_file", input={"path": "a.md"}, output="body", status="done"),
        ChatToolTrace(name="shell_exec", input={"command": "ls"}, output="", status="done"),
    ]
    rendered = _render_tool_trace(traces)
    assert "read_file" in rendered
    assert "body" in rendered
    assert "shell_exec" in rendered
    assert "输出已省略" in rendered


def test_render_tool_trace_empty() -> None:
    assert _render_tool_trace([]) == ""
