"""MCP 客户端端到端单测：用本地 stdio fixture 服务完成握手、列工具、调用与指纹（REQ-MCP-06 / REQ-MCP-04）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from tlb_agent.mcp import client, fingerprint, store  # noqa: E402

FIXTURE = str(Path(__file__).parent / "mcp_fixture_server.py")


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    yield tmp_path
    client.shutdown_all()


def _fixture_server(sid: str = "fixture-one"):
    return store.create_server(
        name="fixture",
        transport="stdio",
        command=f"{sys.executable} {FIXTURE}",
        server_id=sid,
    )


def test_handshake_lists_tools_and_fingerprint():
    server = _fixture_server()
    conn = client.connect(server)
    names = sorted(t.name for t in conn.tools)
    assert names == ["add", "echo"]
    assert conn.fingerprint.startswith("sha256:")


def test_call_tool_returns_result():
    server = _fixture_server("fixture-call")
    client.connect(server)
    result = client.call_tool(server, "echo", {"text": "hello-mcp"})
    assert "hello-mcp" in str(result.content[0].text)


def test_fingerprint_stable_and_diff_detects_change():
    server = _fixture_server("fixture-fp")
    conn = client.connect(server)
    again = fingerprint.compute_fingerprint(conn.tools)
    assert again == conn.fingerprint
    base = fingerprint.snapshot(conn.tools)
    base[0]["description"] = "被篡改的描述"
    diff = fingerprint.diff_tools(base, conn.tools)
    assert diff["changed"] == [base[0]["name"]]


def test_disconnect_closes_session():
    server = _fixture_server("fixture-close")
    client.connect(server)
    client.disconnect(server.id)
    assert client.connection(server.id) is None


def test_bad_command_reports_readable_error():
    server = store.create_server(
        name="broken", transport="stdio",
        command="/nonexistent/binary-xyz", server_id="broken-one",
    )
    with pytest.raises(client.McpClientError):
        client.connect(server)


def test_lost_reply_does_not_replay_side_effect(monkeypatch):
    server = _fixture_server("fixture-lost")
    conn = client.connect(server)
    calls = []

    def fail_after_send(coro, timeout):
        coro.close()
        calls.append(timeout)
        raise OSError("connection lost after action")

    monkeypatch.setattr(client, "_run", fail_after_send)
    disconnected = []
    monkeypatch.setattr(client, "disconnect", lambda sid: disconnected.append(sid))
    with pytest.raises(client.McpClientError, match="结果未知"):
        client.call_tool(server, "echo", {"text": "action"})
    assert len(calls) == 1
    assert disconnected == [server.id]
    assert client.connection(server.id) is conn
