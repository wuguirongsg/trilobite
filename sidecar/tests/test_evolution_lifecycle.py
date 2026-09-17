from pathlib import Path

from tlb_agent.core.evolution_lifecycle import EvolutionLifecycle, is_self_source_workspace


def test_any_tool_in_self_workspace_starts_then_validation_advances(tmp_path: Path):
    lifecycle = EvolutionLifecycle(str(tmp_path), str(tmp_path))

    # A+ 判据：任意工具调用即点亮（不再要求 edit_file/write_file）。
    assert lifecycle.tool_started("read_file", {"path": "ui/src/App.tsx"}) == {
        "type": "evolution_state",
        "active": True,
        "phase": "modifying",
        "detail": "ui/src/App.tsx",
    }
    # 重复的普通工具：保持当前态，不重复发事件。
    assert lifecycle.tool_started("search_files", {"query": "evolution"}) is None
    # 激活后，构建/测试命令升级为 validating。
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


def test_shell_exec_write_and_relative_paths_now_trigger(tmp_path: Path):
    """回归：以前 shell_exec / 相对路径 / 绝对路径会漏判，现在都应触发。"""
    lifecycle = EvolutionLifecycle(str(tmp_path), str(tmp_path))

    shell = lifecycle.tool_started("shell_exec", {"command": "sed -i '' 's/a/b/' ui/src/App.tsx"})
    assert shell == {
        "type": "evolution_state",
        "active": True,
        "phase": "modifying",
        "detail": "sed -i '' 's/a/b/' ui/src/App.tsx",
    }

    other = EvolutionLifecycle(str(tmp_path), str(tmp_path))
    assert other.tool_started("edit_file", {"path": "./sidecar/tlb_agent/x.py"}) == {
        "type": "evolution_state",
        "active": True,
        "phase": "modifying",
        "detail": "./sidecar/tlb_agent/x.py",
    }

    absolute = EvolutionLifecycle(str(tmp_path), str(tmp_path))
    abs_path = str(tmp_path / "sidecar" / "tlb_agent" / "x.py")
    assert absolute.tool_started("edit_file", {"path": abs_path}) == {
        "type": "evolution_state",
        "active": True,
        "phase": "modifying",
        "detail": abs_path,
    }


def test_workspace_outside_source_root_never_starts_evolution(tmp_path: Path):
    source_root = tmp_path / "self"
    workspace_root = tmp_path / "workspace"
    source_root.mkdir()
    workspace_root.mkdir()
    lifecycle = EvolutionLifecycle(str(source_root), str(workspace_root))

    assert lifecycle.tool_started("read_file", {"path": "notes/today.md"}) is None
    assert lifecycle.tool_started("shell_exec", {"command": "pytest"}) is None
    assert lifecycle.finish(succeeded=False) is None


def test_missing_source_identity_never_claims_self_evolution(tmp_path: Path):
    lifecycle = EvolutionLifecycle("", str(tmp_path))

    assert lifecycle.tool_started("edit_file", {"path": "sidecar/agent.py"}) is None
    assert lifecycle.tool_started("shell_exec", {"command": "pytest"}) is None


def test_promotion_phase_after_activation(tmp_path: Path):
    lifecycle = EvolutionLifecycle(str(tmp_path), str(tmp_path))

    assert lifecycle.tool_started("read_file", {"path": "ui/src/App.tsx"})["phase"] == "modifying"
    assert lifecycle.tool_started("promote_ui_generation", {}) == {
        "type": "evolution_state",
        "active": True,
        "phase": "promoting",
        "detail": "",
    }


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
