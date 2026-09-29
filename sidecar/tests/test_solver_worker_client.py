"""App-data solver worker routing behavior."""

from __future__ import annotations

import sys
import json
import subprocess

import pytest

from tlb_agent import solver_worker_client as client


def test_development_uses_python_worker(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)

    command = client.solver_worker_command()

    assert command.args == (
        sys.executable,
        "-X",
        "utf8",
        "-m",
        "tlb_agent.tools.sandbox_worker",
    )


@pytest.mark.parametrize("code, expected, is_error", [
    ("print('中文🙂')", "中文🙂", False),
    ("int('中文错误🙂')", "中文错误🙂", True),
])
def test_synchronous_worker_unicode_roundtrip(monkeypatch, code, expected, is_error):
    monkeypatch.setenv("PYTHONIOENCODING", "cp936")
    monkeypatch.setenv("PYTHONUTF8", "0")
    result = client.run_solver_code("python", code, 20)
    assert not result.timed_out and not result.unavailable
    text = result.error if is_error else result.output
    assert expected in text
    assert "�" not in text
    if not is_error:
        assert result.error is None


def test_worker_entry_handles_utf8_even_when_launched_with_cp936(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp936")
    command = client.python_worker_command()
    completed = subprocess.run(
        [sys.executable, "-m", "tlb_agent.tools.sandbox_worker"],
        input=json.dumps({"sandbox": "python", "code": "print('中文🙂')"}, ensure_ascii=False).encode("utf-8"),
        capture_output=True, cwd=command.cwd, timeout=20,
    )
    assert completed.returncode == 0
    payload = json.loads(completed.stdout.decode("utf-8"))
    assert payload["output"].strip() == "中文🙂"


def test_probe_entry_emits_utf8_diagnostics(monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp936")
    script = (
        "from tlb_agent import solver_probe as probe\n"
        f"probe.probe_solvers = lambda: ({{'z3-solver': False}}, {{'z3-solver': {ascii('不可用🙂')}}})\n"
        "raise SystemExit(probe.main())\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script], capture_output=True,
        cwd=client.solver_worker_command().cwd, timeout=20,
    )
    assert completed.returncode == 1, completed.stderr
    payload = json.loads(completed.stdout.decode("utf-8"))
    assert payload["diagnostics"]["z3-solver"] == "不可用🙂"


def test_status_client_uses_utf8_environment_and_text(monkeypatch):
    def fake_run(args, **kwargs):
        assert kwargs["encoding"] == "utf-8"
        assert kwargs["env"]["PYTHONIOENCODING"] == "utf-8"
        assert "utf8" in args
        return subprocess.CompletedProcess(args, 1, json.dumps({
            "packages": {"z3-solver": False}, "diagnostics": {"z3-solver": "不可用🙂"},
        }, ensure_ascii=False), "")

    monkeypatch.setattr(client.subprocess, "run", fake_run)
    packages, diagnostics = client.get_solver_status()
    assert not packages["z3-solver"]
    assert diagnostics["z3-solver"] == "不可用🙂"
