from pathlib import Path

from tlb_agent.core.evolution_lifecycle import EvolutionLifecycle, is_self_source_workspace


def test_self_source_write_starts_then_validation_advances_lifecycle(tmp_path: Path):
    lifecycle = EvolutionLifecycle(str(tmp_path), str(tmp_path))

    assert lifecycle.tool_started("read_file", {"path": "ui/src/App.tsx"}) is None
    assert lifecycle.tool_started("edit_file", {"path": "ui/src/App.tsx"}) == {
        "type": "evolution_state",
        "active": True,
        "phase": "modifying",
        "detail": "ui/src/App.tsx",
    }
    assert lifecycle.tool_started("shell_exec", {"command": "pnpm test"}) == {
        "type": "evolution_state",
        "active": True,
        "phase": "validating",
        "detail": "pnpm test",
    }
    assert lifecycle.finish(succeeded=True) == {
        "type": "evolution_state",
        "active": False,
        "phase": "completed",
        "detail": "",
    }


def test_write_outside_source_root_does_not_start_evolution(tmp_path: Path):
    source_root = tmp_path / "self"
    workspace_root = tmp_path / "workspace"
    source_root.mkdir()
    workspace_root.mkdir()
    lifecycle = EvolutionLifecycle(str(source_root), str(workspace_root))

    assert lifecycle.tool_started("write_file", {"path": "notes/today.md"}) is None
    assert lifecycle.finish(succeeded=False) is None


def test_missing_source_identity_never_claims_self_evolution(tmp_path: Path):
    lifecycle = EvolutionLifecycle("", str(tmp_path))

    assert lifecycle.tool_started("edit_file", {"path": "sidecar/agent.py"}) is None
    assert lifecycle.tool_started("shell_exec", {"command": "pytest"}) is None


def test_workspace_identity_is_deterministic(tmp_path: Path):
    source_root = tmp_path / "self"
    nested_workspace = source_root / "ui"
    other_workspace = tmp_path / "project"
    nested_workspace.mkdir(parents=True)
    other_workspace.mkdir()

    assert is_self_source_workspace(str(source_root), str(source_root))
    assert is_self_source_workspace(str(source_root), str(nested_workspace))
    assert not is_self_source_workspace(str(source_root), str(other_workspace))
    assert not is_self_source_workspace("", str(nested_workspace))
