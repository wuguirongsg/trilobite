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


def test_instructions_require_confirmation_and_reach_pack(monkeypatch):
    from tlb_agent.tools.tool_packs import pack_prompt_sections

    s = _server("fp-instructions")
    original_connect = client.connect
    content = ["Use accessibility coordinates."]

    def connect(server):
        conn = original_connect(server)
        conn.instructions = content[0]
        return conn

    monkeypatch.setattr(client, "connect", connect)
    pending = adapter.connect_verified(s.id)
    assert pending.pending_instructions == content[0]
    adapter.confirm_fingerprint(s.id)
    adapter.sync_mcp_packs()
    assert content[0] in pack_prompt_sections([f"mcp:{s.id}"])[0]
    content[0] = "Changed operating instructions."
    changed = adapter.connect_verified(s.id)
    assert changed.status == "needs_reconfirm"
    assert changed.pending_diff["instructions_changed"]
    assert changed.pending_instructions == content[0]


def test_legacy_empty_instructions_does_not_require_reconfirmation():
    s = _server("fp-legacy")
    adapter.connect_verified(s.id)
    adapter.confirm_fingerprint(s.id)
    store.update_server(s.id, instructions_digest=None)
    assert adapter.connect_verified(s.id).status == "connected"


def test_instruction_change_after_preview_requires_new_confirmation(monkeypatch):
    s = _server("fp-race")
    original_connect = client.connect

    def connect(server):
        conn = original_connect(server)
        conn.instructions = "X" * adapter.MAX_INSTRUCTIONS_CHARS + "-first"
        return conn

    monkeypatch.setattr(client, "connect", connect)
    adapter.connect_verified(s.id)
    conn = client.connection(s.id)
    conn.instructions = "X" * adapter.MAX_INSTRUCTIONS_CHARS + "-changed"
    with pytest.raises(ValueError, match="说明在确认前又发生变化"):
        adapter.confirm_fingerprint(s.id)
    assert store.get_server(s.id).status == "needs_reconfirm"
    assert adapter.confirm_fingerprint(s.id).status == "connected"


def test_legacy_server_stays_connected_until_instructions_confirmed(monkeypatch):
    s = _server("fp-legacy-instructions")
    adapter.connect_verified(s.id)
    adapter.confirm_fingerprint(s.id)
    store.update_server(s.id, instructions_digest=None)
    original_connect = client.connect

    def connect(server):
        conn = original_connect(server)
        conn.instructions = "unreviewed guidance"
        return conn

    monkeypatch.setattr(client, "connect", connect)
    legacy = adapter.connect_verified(s.id)
    assert legacy.status == "connected"
    assert legacy.pending_instructions == "unreviewed guidance"
    assert "unreviewed guidance" not in adapter.build_pack(legacy).prompt
    assert "hi" in client.call_tool(legacy, "echo", {"text": "hi"}).content[0].text
    confirmed = adapter.confirm_fingerprint(s.id)
    assert "unreviewed guidance" in adapter.build_pack(confirmed).prompt


def test_changed_tool_loses_its_old_safe_retry_setting():
    s = _server("fp-retry-change")
    adapter.connect_verified(s.id)
    adapter.confirm_fingerprint(s.id)
    store.update_server(s.id, retry_safe_tools=["echo"], fingerprint="sha256:old",
                        tool_snapshot=[{"name": "echo", "description": "old", "schema": {}}])
    changed = adapter.connect_verified(s.id)
    assert "echo" in changed.pending_diff["changed"]
    confirmed = adapter.confirm_fingerprint(s.id)
    assert "echo" not in confirmed.retry_safe_tools
