"""App-data solver worker routing behavior."""

from __future__ import annotations

import sys

from tlb_agent import solver_worker_client as client


def test_development_uses_python_worker(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)

    command = client.solver_worker_command()

    assert command.args == (
        sys.executable,
        "-m",
        "tlb_agent.tools.sandbox_worker",
    )
