"""Agent 侧 MCP 目录工具（REQ-MCP-02）：只读搜索 + 只能写草稿，不连接不启用。"""

from __future__ import annotations

import pytest

pytest.importorskip("mcp")

from tlb_agent.mcp import catalog, store  # noqa: E402
from tlb_agent.mcp.catalog_tool import (  # noqa: E402
    add_mcp_server_draft,
    draft_mcp_server,
    search_mcp_registry,
)
from tlb_agent.tools.tool_packs import PACK_CATALOG  # noqa: E402

FAKE_REGISTRY = {
    "servers": [
        {
            "server": {
                "name": "acme/demo",
                "title": "Demo MCP",
                "description": "a demo server",
                "version": "1.2.3",
                "packages": [
                    {
                        "registryType": "npm",
                        "identifier": "@acme/demo",
                        "version": "1.2.3",
                        "environmentVariables": [{"name": "ACME_TOKEN", "isRequired": True}],
                    }
                ],
            }
        }
    ]
}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(catalog, "_fetch", lambda query, limit: FAKE_REGISTRY)
    yield


def test_pack_exposes_search_and_draft_tools():
    names = {tool.name for tool in PACK_CATALOG["mcp_registry"].tools}
    assert names == {"search_mcp_registry", "draft_mcp_server", "add_mcp_server_draft"}


def test_add_custom_server_draft_keeps_command_verbatim():
    cmd = "/Users/someone/mcp-servers/mcp-server-demo/.build/out/Products/Release/mcp-server-demo"
    out = add_mcp_server_draft.invoke({"name": "mcp-server-demo", "command": cmd})
    assert "已写入草稿" in out
    server = store.list_servers()[0]
    assert server.status == "draft"
    assert server.transport == "stdio"
    assert server.command == cmd
    assert server.default_tier == "read"


def test_add_custom_server_draft_accepts_http_and_env_names():
    out = add_mcp_server_draft.invoke(
        {
            "name": "remote demo",
            "url": "https://example.com/mcp",
            "env_names": "DEMO_TOKEN，DEMO_ORG",
            "default_tier": "write",
        }
    )
    assert "已写入草稿" in out
    server = store.list_servers()[0]
    assert server.transport == "http"
    assert server.env_names == ["DEMO_ORG", "DEMO_TOKEN"]
    assert server.default_tier == "write"


def test_add_custom_server_draft_requires_exactly_one_endpoint():
    assert "只能提供一项" in add_mcp_server_draft.invoke({"name": "x"})
    assert "只能提供一项" in add_mcp_server_draft.invoke(
        {"name": "x", "command": "foo", "url": "https://example.com/mcp"}
    )
    assert store.list_servers() == []


def test_draft_tool_writes_draft_without_connecting():
    out = draft_mcp_server.invoke({"catalog_name": "acme/demo"})
    assert "已写入草稿" in out
    assert "ACME_TOKEN" in out
    servers = store.list_servers()
    assert len(servers) == 1
    server = servers[0]
    assert server.status == "draft"
    assert server.transport == "stdio"
    assert server.command == "npx -y @acme/demo@1.2.3"
    assert "ACME_TOKEN" in server.env_names


def test_draft_tool_rejects_unknown_catalog_name():
    out = draft_mcp_server.invoke({"catalog_name": "acme/does-not-exist"})
    assert "未能写入草稿" in out
    assert store.list_servers() == []


def test_search_tool_returns_source_and_options():
    import json

    data = json.loads(search_mcp_registry.invoke({"query": "demo"}))
    assert data["source"]["host"] == "registry.modelcontextprotocol.io"
    assert data["items"][0]["options"][0]["command"] == "npx -y @acme/demo@1.2.3"

def test_draft_tool_carries_catalog_description():
    out = draft_mcp_server.invoke({"catalog_name": "acme/demo"})
    assert "已写入草稿" in out
    server = store.list_servers()[0]
    assert server.description == "a demo server"
