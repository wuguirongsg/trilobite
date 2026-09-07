from __future__ import annotations

import sys

from inknote_agent import component_runtime


def test_pip_install_targets_app_data(monkeypatch, tmp_path):
    monkeypatch.setenv("INKNOTE_COMPONENTS_ROOT", str(tmp_path))

    command = component_runtime.pip_install_command(
        "solvers",
        ["z3-solver==5.0.0.0"],
        None,
    )

    assert command[:5] == [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--upgrade",
    ]
    assert command[command.index("--target") + 1] == str(tmp_path / "solvers")


def test_activate_component_prepends_existing_target(monkeypatch, tmp_path):
    monkeypatch.setenv("INKNOTE_COMPONENTS_ROOT", str(tmp_path))
    target = tmp_path / "science"
    target.mkdir()

    component_runtime.activate_component("science")

    assert sys.path[0] == str(target)
    sys.path.remove(str(target))


def test_ensure_pip_available():
    from inknote_agent.server import _ensure_pip_available

    assert _ensure_pip_available() is True

