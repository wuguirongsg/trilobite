from __future__ import annotations

import asyncio

from inknote_agent import server


def test_solver_install_skips_pip_when_all_components_are_ready(monkeypatch):
    expected = {"z3-solver": True, "ortools": True, "open-spiel": True}
    monkeypatch.setattr(server, "get_solver_status", lambda: (expected, {}))

    def unexpected_pip(*_args, **_kwargs):
        raise AssertionError("pip must not run when all solver components are ready")

    monkeypatch.setattr(server, "_exec_smart_pip_install", unexpected_pip)

    response = asyncio.run(server.install_solver_packages())

    assert response.success is True
    assert response.packages == ["z3-solver", "ortools", "open-spiel"]
    assert "无需重复安装" in response.message
