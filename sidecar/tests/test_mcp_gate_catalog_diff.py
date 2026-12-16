"""MCP 审批闸门、目录草稿、UC4 指纹差异与 HTTP 传输的单测（端到端使用本地 fixture 服务）。"""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from tlb_agent.mcp import adapter, catalog, client, gate, policy, store  # noqa: E402

FIXTURE = str(Path(__file__).parent / "mcp_fixture_server.py")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    yield
    client.shutdown_all()


def _stdio(sid: str):
    return store.create_server(
        name="fx", transport="stdio", command=f"{sys.executable} {FIXTURE}", server_id=sid
    )


def _connected(sid: str):
    s = _stdio(sid)
    adapter.connect_verified(s.id)
    adapter.confirm_fingerprint(s.id)
    adapter.sync_mcp_packs()
    return store.get_server(s.id)


# ── 审批闸门 ──────────────────────────────────────────────

def test_gate_without_sink_denies_when_approval_needed():
    s = _connected("gate-nosink")
    name = adapter._tool_name(s, "echo")
    denial = asyncio.run(gate.authorize_call(name, ["text"], session_id="s1", auth_event_sink=None))
    assert denial is not None and "无法请求用户授权" in denial


def test_gate_auto_review_never_asks_user(monkeypatch):
    """帮我批准档：MCP 调用不弹窗，由审查器就地放行或拒绝。"""
    from tlb_agent.core import approval, approval_reviewer
    from tlb_agent.core.approval import ApprovalDecision

    s = _connected("gate-ar")
    name = adapter._tool_name(s, "echo")
    verdicts = []

    async def fake_review(tool_name, args, *, session_id="", user_intent=""):
        return ApprovalDecision(verdicts[0], "审查结论", "reviewer")

    monkeypatch.setattr(approval_reviewer, "review_request", fake_review)
    token = approval.bind_mode(approval.MODE_AUTO_REVIEW)
    try:
        verdicts.append("allow")
        plan = gate.precheck(name, ["text"], session_id="ar1", args={"text": "hi"})
        assert plan["kind"] == "review"
        resolved = asyncio.run(gate.resolve_review(plan))
        assert resolved["kind"] == "allow"
        # 放行时补的一次性授权，执行处的 policy.decide 能消费掉
        decision, _tier = policy.decide(store.get_server(s.id), "echo", "ar1")
        assert decision == "allow"

        verdicts[:] = ["deny"]
        plan = gate.precheck(name, ["text"], session_id="ar2", args={"text": "hi"})
        resolved = asyncio.run(gate.resolve_review(plan))
        assert resolved["kind"] == "deny"
        assert "拒绝" in resolved["message"]
        decision, _tier = policy.decide(store.get_server(s.id), "echo", "ar2", consume=False)
        assert decision == "need_approval"
    finally:
        approval.reset_mode(token)


def test_gate_session_approval_emits_choices_and_then_allows(monkeypatch):
    s = _connected("gate-session")
    name = adapter._tool_name(s, "echo")
    events = []

    async def fake_wait_auth(event, approval_id, timeout=120.0):
        policy.resolve_approval(approval_id, "session")
        return True

    monkeypatch.setattr(gate, "wait_auth", fake_wait_auth)
    denial = asyncio.run(
        gate.authorize_call(name, ["text"], session_id="s1",
                            auth_event_sink=lambda kind, payload: events.append((kind, payload)))
    )
    assert denial is None
    kind, payload = events[0]
    assert kind == "auth_required"
    assert payload["mcp"]["tier"] == "read"
    assert payload["mcp"]["allow_session"] is True
    assert payload["mcp"]["allow_always"] is True
    # 本会话允许后，同一会话再次调用不再询问
    again = asyncio.run(gate.authorize_call(name, ["text"], session_id="s1", auth_event_sink=None))
    assert again is None


def test_gate_user_deny_returns_refusal(monkeypatch):
    s = _connected("gate-deny")
    name = adapter._tool_name(s, "echo")

    async def fake_wait_auth(event, approval_id, timeout=120.0):
        policy.resolve_approval(approval_id, "deny")
        return False

    monkeypatch.setattr(gate, "wait_auth", fake_wait_auth)
    denial = asyncio.run(gate.authorize_call(name, ["text"], session_id="s2",
                                             auth_event_sink=lambda *_: None))
    assert denial == "用户拒绝了执行授权，该操作已取消。"


def test_external_tier_never_offers_or_accepts_always(monkeypatch):
    s = _connected("gate-ext")
    store.update_server(s.id, tool_tiers={"echo": "external"})
    name = adapter._tool_name(s, "echo")
    events = []

    async def fake_wait_auth(event, approval_id, timeout=120.0):
        assert policy.pending_approval(approval_id) is not None
        with pytest.raises(policy.PolicyError):
            policy.resolve_approval(approval_id, "always")
        policy.resolve_approval(approval_id, "once")
        return True

    monkeypatch.setattr(gate, "wait_auth", fake_wait_auth)
    denial = asyncio.run(gate.authorize_call(name, ["text"], session_id="s3",
                                             auth_event_sink=lambda k, p: events.append((k, p))))
    assert denial is None
    assert events[0][1]["mcp"]["allow_always"] is False
    assert events[0][1]["mcp"]["allow_session"] is False


# ── 目录草稿（只写草稿，不连接、不启用）──────────────────

def test_catalog_draft_derives_command_and_declares_env(monkeypatch):
    fake = {
        "servers": [{
            "server": {
                "name": "io.example/demo",
                "title": "Demo",
                "description": "demo server",
                "version": "1.2.3",
                "packages": [{
                    "registryType": "npm",
                    "identifier": "@example/demo",
                    "version": "1.2.3",
                    "environmentVariables": [{"name": "DEMO_TOKEN", "isRequired": True}],
                }],
            }
        }]
    }
    monkeypatch.setattr(catalog, "_fetch", lambda q, limit: fake)
    res = catalog.create_draft("io.example/demo", 0)
    server = res["server"]
    assert server["status"] == "draft"
    assert server["command"] == "npx -y @example/demo@1.2.3"
    assert server["env_names"] == ["DEMO_TOKEN"]
    assert server["missing_env"] == ["DEMO_TOKEN"]
    assert res["source"]["host"] == "registry.modelcontextprotocol.io"


def test_catalog_rejects_empty_query_and_bad_option(monkeypatch):
    with pytest.raises(catalog.CatalogError):
        catalog.search("  ")
    monkeypatch.setattr(catalog, "_fetch", lambda q, limit: {"servers": []})
    with pytest.raises(catalog.CatalogError):
        catalog.create_draft("missing", 0)


# ── UC4：指纹变化时展示新增 / 删除 / 修改 ─────────────────

def test_fingerprint_change_reports_added_removed_changed():
    s = _connected("uc4")
    store.update_server(
        s.id,
        fingerprint="sha256:previous-version",
        tool_snapshot=[
            {"name": "echo", "description": "旧描述", "schema": {}},
            {"name": "gone", "description": "", "schema": {}},
        ],
    )
    client.disconnect(s.id)
    got = adapter.connect_verified(s.id)
    assert got.status == "needs_reconfirm"
    assert got.pending_diff["removed"] == ["gone"]
    assert "echo" in got.pending_diff["changed"]
    assert "add" in got.pending_diff["added"]
    # 差异对外可见，快照不对外
    view = got.public_view()
    assert "pending_diff" in view and "tool_snapshot" not in view

    confirmed = adapter.confirm_fingerprint(s.id)
    assert confirmed.status == "connected"
    assert confirmed.pending_diff == {}
    assert {r["name"] for r in confirmed.tool_snapshot} == {"echo", "add"}


# ── HTTP 传输：真实起一个本地 streamable-http 服务 ──────

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_http_transport_end_to_end():
    port = _free_port()
    proc = subprocess.Popen([sys.executable, FIXTURE, "--http", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.skip("本地 HTTP 测试服务未能启动")
        s = store.create_server(name="http-fx", transport="http",
                                url=f"http://127.0.0.1:{port}/mcp", server_id="http-fx")
        first = adapter.connect_verified(s.id)
        assert first.status == "needs_reconfirm"
        adapter.confirm_fingerprint(s.id)
        adapter.sync_mcp_packs()
        conn = client.connection(s.id)
        assert conn is not None and {t.name for t in conn.tools} == {"echo", "add"}
        out = client.call_tool(store.get_server(s.id), "add", {"a": 2, "b": 3})
        assert "5" in str(out)
    finally:
        client.shutdown_all()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
