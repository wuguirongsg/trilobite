"""MCP 服务在进程重启后的恢复，以及动态服务包的预加载。

覆盖两个真实缺陷：
1. ``status=connected`` 是持久化字段，进程重启后连接并不存在；不重连则
   ``sync_mcp_packs`` 不注册工具包，模型侧看到「服务已连接但没有任何工具」。
2. 动态 ``mcp:<server_id>`` 包不在静态关键词表里，预加载必须显式带上它，
   否则模型同样看不到工具。
"""

from __future__ import annotations

import asyncio

import pytest


def _server(sid: str, status: str):
    from tlb_agent.mcp import store

    return store.McpServer(id=sid, name=sid, transport="stdio", status=status)


def test_reconnect_skips_non_connected_servers(monkeypatch):
    from tlb_agent import server as server_mod
    from tlb_agent.mcp import adapter, store

    called: list[str] = []

    monkeypatch.setattr(
        store,
        "list_servers",
        lambda *_a, **_k: [_server("draft-1", "draft"), _server("live-1", "connected")],
    )

    def fake_connect(sid: str):
        called.append(sid)
        return _server(sid, "connected")

    monkeypatch.setattr(adapter, "connect_verified", fake_connect)
    monkeypatch.setattr(adapter, "sync_mcp_packs", lambda *_a, **_k: ["mcp:live-1"])

    asyncio.run(server_mod._reconnect_mcp_servers())
    assert called == ["live-1"]


def test_reconnect_registers_packs_only_when_still_connected(monkeypatch):
    from tlb_agent import server as server_mod
    from tlb_agent.mcp import adapter, store

    monkeypatch.setattr(store, "list_servers", lambda *_a, **_k: [_server("live-1", "connected")])
    monkeypatch.setattr(adapter, "connect_verified", lambda sid: _server(sid, "needs_reconfirm"))
    synced: list[int] = []
    monkeypatch.setattr(adapter, "sync_mcp_packs", lambda *_a, **_k: synced.append(1) or [])

    asyncio.run(server_mod._reconnect_mcp_servers())
    assert synced == []


def test_reconnect_continues_after_one_failure(monkeypatch):
    from tlb_agent import server as server_mod
    from tlb_agent.mcp import adapter, store

    monkeypatch.setattr(
        store,
        "list_servers",
        lambda *_a, **_k: [_server("bad", "connected"), _server("good", "connected")],
    )
    called: list[str] = []

    def fake_connect(sid: str):
        called.append(sid)
        if sid == "bad":
            raise RuntimeError("boom")
        return _server(sid, "connected")

    monkeypatch.setattr(adapter, "connect_verified", fake_connect)
    monkeypatch.setattr(adapter, "sync_mcp_packs", lambda *_a, **_k: [])

    asyncio.run(server_mod._reconnect_mcp_servers())
    assert called == ["bad", "good"]


def test_mcp_service_pack_is_preloaded_together_with_registry(monkeypatch):
    from tlb_agent.agents import research_agent
    from tlb_agent.tools import tool_packs

    pack = tool_packs.ToolPack(
        id="mcp:demo-server",
        name="MCP · demo",
        description="demo",
        tools=(),
        keywords=("demo-server", "mcp"),
        prompt="",
    )
    monkeypatch.setitem(tool_packs.PACK_CATALOG, pack.id, pack)

    ids = research_agent._preloaded_pack_ids_for_tier("用 mcp 打开 demo 应用", "full")
    assert "mcp:demo-server" in ids
    assert "mcp_registry" in ids


def test_non_mcp_text_does_not_preload_service_packs(monkeypatch):
    from tlb_agent.agents import research_agent
    from tlb_agent.tools import tool_packs

    pack = tool_packs.ToolPack(
        id="mcp:demo-server",
        name="MCP · demo",
        description="demo",
        tools=(),
        keywords=("demo-server", "mcp"),
        prompt="",
    )
    monkeypatch.setitem(tool_packs.PACK_CATALOG, pack.id, pack)

    ids = research_agent._preloaded_pack_ids_for_tier("帮我写一首诗", "full")
    assert "mcp:demo-server" not in ids
