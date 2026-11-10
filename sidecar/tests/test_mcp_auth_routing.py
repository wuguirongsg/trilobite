"""MCP 工具在 Agent 侧的授权路由（REQ-MCP-03/05）。

覆盖两件事：
1. MCP 工具必须被判定为「需要授权」，从而进入串行审批路径，而不是被直接执行；
2. precheck / finalize 把审批拆成「发事件 + 等结果 + 收尾」两段，供 run 循环使用。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from tlb_agent.mcp import adapter, client, gate, policy, store  # noqa: E402

FIXTURE = str(Path(__file__).parent / "mcp_fixture_server.py")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    yield
    client.shutdown_all()


def _connected(sid: str):
    server = store.create_server(
        name="fx", transport="stdio", command=f"{sys.executable} {FIXTURE}", server_id=sid
    )
    adapter.connect_verified(server.id)
    adapter.confirm_fingerprint(server.id)
    adapter.sync_mcp_packs()
    return store.get_server(server.id)


def test_mcp_tool_is_routed_to_auth_path():
    from tlb_agent.agents.research_agent import _tool_auth_reason

    server = _connected("auth-route")
    tool_name = adapter._tool_name(server, "echo")
    needs, reason = _tool_auth_reason(tool_name, {}, "s1")
    assert needs is True
    assert "MCP" in reason


def test_non_mcp_tool_stays_out_of_auth_path():
    from tlb_agent.agents.research_agent import _tool_auth_reason

    assert _tool_auth_reason("get_current_time", {}, "s1")[0] is False


def test_precheck_returns_approval_event_then_finalize_denies():
    server = _connected("precheck-deny")
    tool_name = adapter._tool_name(server, "echo")
    plan = gate.precheck(tool_name, ["text"], session_id="s2")
    assert plan["kind"] == "approval"
    assert plan["event"]["mcp"]["server_name"] == "fx"
    assert plan["event"]["mcp"]["tier"] == "read"
    denial = gate.finalize(plan["approval_id"], False)
    assert denial and "拒绝" in denial
    assert policy.pending_approval(plan["approval_id"]) is None


def test_precheck_after_session_grant_allows_without_event():
    server = _connected("precheck-allow")
    tool_name = adapter._tool_name(server, "echo")
    first = gate.precheck(tool_name, ["text"], session_id="s3")
    policy.resolve_approval(first["approval_id"], "session")
    second = gate.precheck(tool_name, ["text"], session_id="s3")
    assert second["kind"] == "allow"


def test_precheck_rejects_unknown_tool():
    plan = gate.precheck("mcp_missing_tool", [], session_id="s4")
    assert plan["kind"] == "deny"
    assert "未注册" in plan["message"]


def test_mcp_request_preloads_registry_pack():
    from tlb_agent.agents.research_agent import _preloaded_pack_ids_for_tier

    for text in ("帮我添加一个 mcp 服务", "add an mcp server for me", "接入 MCP 服务"):
        assert "mcp_registry" in _preloaded_pack_ids_for_tier(text, "full"), text
