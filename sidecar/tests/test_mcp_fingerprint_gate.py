"""工具指纹闸门（REQ-MCP-04）：首次确认、一致通过、变化暂停、确认后恢复。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from tlb_agent.mcp import adapter, client, store  # noqa: E402

FIXTURE = str(Path(__file__).parent / "mcp_fixture_server.py")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    yield
    client.shutdown_all()


def _server(sid: str):
    return store.create_server(
        name="fx", transport="stdio", command=f"{sys.executable} {FIXTURE}", server_id=sid
    )


def test_first_connect_requires_confirmation_then_confirm_recovers():
    s = _server("fp-first")
    got = adapter.connect_verified(s.id)
    assert got.status == "needs_reconfirm"
    assert got.pending_fingerprint.startswith("sha256:")
    confirmed = adapter.confirm_fingerprint(s.id)
    assert confirmed.status == "connected"
    assert confirmed.fingerprint == got.pending_fingerprint


def test_matching_fingerprint_connects_directly():
    s = _server("fp-same")
    first = adapter.connect_verified(s.id)
    adapter.confirm_fingerprint(s.id)
    client.disconnect(s.id)
    again = adapter.connect_verified(s.id)
    assert again.status == "connected"
    assert again.fingerprint == first.pending_fingerprint


def test_changed_fingerprint_pauses_server():
    s = _server("fp-changed")
    adapter.connect_verified(s.id)
    adapter.confirm_fingerprint(s.id)
    store.update_server(s.id, fingerprint="sha256:tampered-old-value")
    client.disconnect(s.id)
    got = adapter.connect_verified(s.id)
    assert got.status == "needs_reconfirm"
    assert "不一致" in got.last_error


def test_bad_command_marks_failed_with_readable_error():
    s = store.create_server(name="bad", transport="stdio", command="/no/such/bin", server_id="fp-bad")
    got = adapter.connect_verified(s.id)
    assert got.status == "failed"
    assert got.last_error
