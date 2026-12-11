"""Tests for session-scoped context injection and tool-history replay."""

from __future__ import annotations

from pathlib import Path

from tlb_agent.agents.research_agent import _project_context_workspace, _render_tool_trace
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


def test_render_tool_trace_uses_evidence_when_output_is_dropped() -> None:
    traces = [
        ChatToolTrace(
            name="shell_exec",
            input={"command": "git status --short"},
            output="",
            status="done",
            evidence="exit=0 · M sidecar/a.py",
        ),
    ]
    rendered = _render_tool_trace(traces)
    assert 'shell_exec(command="git status --short") → exit=0 · M sidecar/a.py' in rendered
    assert "输出已省略" not in rendered


def test_render_tool_trace_keeps_bulk_args_out_of_history() -> None:
    traces = [
        ChatToolTrace(
            name="write_file",
            input={"path": "note.md", "content": "正文" * 4000},
            output="",
            status="done",
            evidence="已更新：note.md",
        ),
    ]
    rendered = _render_tool_trace(traces)
    assert "path=note.md" in rendered
    assert "content=<8000字符>" in rendered
    assert "正文正文" not in rendered
    assert "已更新：note.md" in rendered



def test_project_context_workspace_prefers_bound_project_workspace() -> None:
    """REQ-59 回归：项目规则/仓库状态取对话绑定项目工作区，而非进程级 vault。

    复现「选了一个项目却读另一个项目」：进程级 TLB_VAULT_PATH 恒为 trilobite，
    但对话绑定的是 tuicode，注入源必须跟随绑定。
    """
    assert (
        _project_context_workspace(
            bound_workspace="/ws/tuicode",
            is_project_bound=True,
            fallback_vault="/ws/trilobite",
        )
        == "/ws/tuicode"
    )
    # 绑定快照失败（bound_workspace=None）回落进程 vault，不能让项目规则静默丢失。
    assert (
        _project_context_workspace(
            bound_workspace=None,
            is_project_bound=True,
            fallback_vault="/ws/trilobite",
        )
        == "/ws/trilobite"
    )
    # 未绑定对话不注入项目上下文，解析结果仍为进程 vault（由 is_project_bound 门控）。
    assert (
        _project_context_workspace(
            bound_workspace=None,
            is_project_bound=False,
            fallback_vault="/ws/trilobite",
        )
        == "/ws/trilobite"
    )
