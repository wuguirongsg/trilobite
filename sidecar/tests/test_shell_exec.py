"""Tests for hardened shell_exec: cancellation kills the process group, output capped."""

from __future__ import annotations

import asyncio

import pytest

from tlb_agent.tools import advanced


def _vault(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    return tmp_path


def test_shell_exec_runs_command(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    out = asyncio.run(advanced.shell_exec.ainvoke({"command": "echo trilobite-hi"}))
    assert "trilobite-hi" in out


def test_shell_exec_blocks_dangerous(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    out = asyncio.run(advanced.shell_exec.ainvoke({"command": "sudo reboot"}))
    assert "拦截" in out


def test_shell_exec_cancel_terminates_process_group(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)

    async def run():
        task = asyncio.create_task(advanced.shell_exec.coroutine("sleep 30"))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())


def test_truncate_output_marks_truncation():
    text = "x" * (advanced.MAX_SHELL_OUTPUT + 100)
    out = advanced._truncate_output(text)
    assert "输出已截断" in out
    assert len(out) < len(text)
