from pathlib import Path

from tlb_agent.core.evolution_lifecycle import (
    EvolutionLifecycle,
    is_self_source_workspace,
    resolve_evolution_workspace,
)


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


def test_bound_project_workspace_drives_verdict_not_process_vault(tmp_path: Path):
    """回归：切到非自身源码项目（如 TuiCode）时不得点亮。

    进程级 fallback_vault 恒为 trilobite 仓库，但对话绑定的是 tuicode；
    应以绑定工作区为准 -> 判假 -> 不触发。
    """
    source = tmp_path / "trilobite"
    tuicode = tmp_path / "tuicode"
    source.mkdir()
    tuicode.mkdir()

    workspace = resolve_evolution_workspace(
        bound_workspace=str(tuicode),
        is_project_bound=True,
    )
    assert workspace == str(tuicode)
    assert not is_self_source_workspace(str(source), workspace)
    assert EvolutionLifecycle(str(source), workspace).tool_started("read_file", {"path": "src/main.rs"}) is None


def test_bound_self_project_still_lights_up(tmp_path: Path):
    workspace = resolve_evolution_workspace(
        bound_workspace=str(tmp_path),
        is_project_bound=True,
    )
    assert is_self_source_workspace(str(tmp_path), workspace)
    assert EvolutionLifecycle(str(tmp_path), workspace).tool_started("read_file", {"path": "x.py"})["phase"] == "modifying"


def test_unbound_conversation_never_lights_up(tmp_path: Path):
    """未绑定项目 = 没有自我进化态。

    回归：早先未绑定对话会回落到进程级 vault，而开发态下 vault 就是
    trilobite 仓库本身，于是任何草稿对话一调用工具就点亮 DNA 动画。
    进化指示器是按项目的信号：没有绑定项目就不评估、不点亮。
    """
    workspace = resolve_evolution_workspace(
        bound_workspace=None,
        is_project_bound=False,
    )
    assert workspace == ""
    assert EvolutionLifecycle(str(tmp_path), workspace).tool_started("read_file", {"path": "x.py"}) is None

