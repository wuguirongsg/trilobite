"""MCP 工具适配、三档授权、指纹闸门与审计的端到端单测（REQ-MCP-03 / 04 / 05）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("mcp")

from tlb_agent.mcp import adapter, client, policy, store  # noqa: E402
from tlb_agent.tools.tool_packs import PACK_CATALOG  # noqa: E402
from tlb_agent.tools.tool_search import search_catalog_tools  # noqa: E402

FIXTURE = str(Path(__file__).parent / "mcp_fixture_server.py")
SID = "fixture-adapt"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(adapter, "session_id", lambda: "sess-1")
    monkeypatch.setattr(policy, "_session_grants", set())
    monkeypatch.setattr(policy, "_once_grants", set())
    monkeypatch.setattr(policy, "_pending", {})
    yield tmp_path
    client.shutdown_all()
    for key in [k for k in PACK_CATALOG if k.startswith("mcp:")]:
        del PACK_CATALOG[key]


def _connected_server(sid: str = SID):
    server = store.create_server(
        name="fixture", transport="stdio",
        command=f"{sys.executable} {FIXTURE}", server_id=sid,
    )
    client.connect(server)
    store.set_status(sid, "connected")
    adapter.sync_mcp_packs()
    return store.get_server(sid)


def _tool(name: str):
    pack = PACK_CATALOG[f"mcp:{SID}"]
    return next(t for t in pack.tools if t.name == name)


def test_sync_registers_pack_and_search_finds_tool():
    _connected_server()
    assert f"mcp:{SID}" in PACK_CATALOG
    hits = search_catalog_tools("echo")
    assert any(h["pack"] == f"mcp:{SID}" for h in hits)


def test_read_tool_needs_approval_then_session_allow_then_runs():
    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    first = tool.invoke({"text": "hi"})
    assert "需要用户授权" in first
    approval_id = first.split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval_id, "session")
    assert "hi" in tool.invoke({"text": "hi"})


def test_write_tier_never_session_or_always():
    server = _connected_server()
    store.update_server(server.id, default_tier="write")
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    with pytest.raises(policy.PolicyError):
        policy.resolve_approval(approval, "session")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    with pytest.raises(policy.PolicyError):
        policy.resolve_approval(approval, "always")


def test_external_once_is_consumed_after_single_use():
    server = _connected_server()
    store.update_server(server.id, default_tier="external")
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "once")
    assert "x" in tool.invoke({"text": "x"})
    # 用后即焚：第二次又需要审批
    assert "需要用户授权" in tool.invoke({"text": "x"})


def test_read_once_is_consumed_after_single_use():
    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "once")
    assert "x" in tool.invoke({"text": "x"})
    assert "需要用户授权" in tool.invoke({"text": "x"})


def test_once_grant_consumption_is_atomic():
    from concurrent.futures import ThreadPoolExecutor

    server = _connected_server()
    approval = policy.request_approval(server, "echo", "read", "sess-1")
    policy.resolve_approval(approval, "once")
    with ThreadPoolExecutor(max_workers=8) as pool:
        decisions = list(pool.map(lambda _: policy.decide(server, "echo", "sess-1")[0], range(8)))
    assert decisions.count("allow") == 1


def test_tier_change_revokes_only_changed_tool_and_rejects_stale_approval():
    server = _connected_server()
    other = _connected_server("other-service")
    for sid in (server.id, other.id):
        current = store.get_server(sid)
        approval = policy.request_approval(current, "echo", "read", "sess-1")
        policy.resolve_approval(approval, "always")
    approval = policy.request_approval(store.get_server(server.id), "add", "read", "sess-1")
    policy.resolve_approval(approval, "always")
    stale = policy.request_approval(store.get_server(server.id), "echo", "read", "sess-1")
    store.update_server(server.id, tool_tiers={"echo": "write"})
    assert policy.decide(server, "echo", "sess-1")[0] == "deny"
    with pytest.raises(policy.PolicyError, match="权限或状态已变化"):
        policy.resolve_approval(stale, "always")
    assert policy.decide(store.get_server(server.id), "echo", "sess-1")[0] == "need_approval"
    assert policy.decide(store.get_server(other.id), "echo", "sess-1")[0] == "allow"
    assert policy.decide(store.get_server(server.id), "add", "sess-1")[0] == "allow"
    store.update_server(server.id, tool_tiers={})
    assert policy.decide(store.get_server(server.id), "echo", "sess-1")[0] == "need_approval"


def test_external_cannot_be_always_even_via_tool_override():
    server = _connected_server()
    store.update_server(server.id, tool_tiers={"echo": "external"})
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    with pytest.raises(policy.PolicyError):
        policy.resolve_approval(approval, "always")


def test_always_grant_persists_for_read_tier():
    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "always")
    assert "x" in tool.invoke({"text": "x"})


def test_needs_reconfirm_blocks_calls():
    server = _connected_server()
    store.set_status(server.id, "needs_reconfirm")
    # 状态变化后需重建工具包，旧包不能再通过闸门
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    assert "不可用" in tool.invoke({"text": "x"})


def test_long_output_is_truncated_and_spilled(env):
    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "a"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "session")
    big = "Z" * (adapter.MAX_OUTPUT_CHARS + 500)
    out = tool.invoke({"text": big})
    assert "输出已截断" in out
    assert len(out) < len(big)
    spilled = list(Path(env).rglob("mcp-output/*.txt"))
    assert spilled and spilled[0].read_text(encoding="utf-8") == big


def test_audit_records_names_not_values(env):
    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "TOP-SECRET-ARG"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "session")
    tool.invoke({"text": "TOP-SECRET-ARG"})
    rows = policy.read_audit(SID)
    assert rows, "审计应有记录"
    raw = json.dumps(rows, ensure_ascii=False)
    assert "TOP-SECRET-ARG" not in raw
    assert any(r["outcome"] == "ok" for r in rows)
    assert any(r["decision"] == "need_approval" for r in rows)


def test_result_preserves_structured_and_non_text_content(env, monkeypatch):
    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "session")
    result = SimpleNamespace(content=[SimpleNamespace(text="visible"), SimpleNamespace(text=None)],
                             structuredContent={"rows": [1, 2]}, isError=False)
    monkeypatch.setattr(client, "call_tool", lambda *_: result)
    output = tool.invoke({"text": "x"})
    assert "visible" in output and '"rows": [1, 2]' in output
    assert "非文本内容" in output
    assert list(Path(env).rglob("mcp-output/*.txt"))


def test_real_mcp_image_content_is_preserved(env):
    from mcp.types import CallToolResult, ImageContent

    result = CallToolResult(content=[ImageContent(type="image", data="aGVsbG8=", mimeType="image/png")])
    output = adapter._extract_text(result, SID)
    assert "非文本内容" in output
    saved = json.loads(next(Path(env).rglob("mcp-output/*.txt")).read_text())
    assert saved[0]["data"] == "aGVsbG8=" and saved[0]["mimeType"] == "image/png"


def test_protocol_error_does_not_look_like_success(monkeypatch):
    from langchain_core.tools import ToolException

    _connected_server()
    tool = _tool(f"mcp_{SID.replace('-', '_')}__echo")
    approval = tool.invoke({"text": "x"}).split("审批编号 ")[1].split("。")[0]
    policy.resolve_approval(approval, "session")
    monkeypatch.setattr(client, "call_tool", lambda *_: SimpleNamespace(
        content=[SimpleNamespace(text="denied")], structuredContent=None, isError=True))
    with pytest.raises(ToolException, match="denied"):
        tool.invoke({"text": "x"})

def test_display_for_labels_mcp_tool_and_skips_builtin_tools():
    _connected_server()
    name = f"mcp_{SID.replace('-', '_')}__echo"
    # 尚未确认工具快照时回落到去下划线的工具名，不出现空白标题。
    assert adapter.display_for(name) == {"server": "fixture", "title": "echo"}
    store.update_server(SID, tool_snapshot=[
        {"name": "echo", "description": "Echo back the given text. Extra detail", "schema": {}}
    ])
    assert adapter.display_for(name) == {"server": "fixture", "title": "Echo back the given text"}
    assert adapter.display_for("read_file") is None


def test_tool_description_and_pack_carry_service_purpose():
    sid = "fixture-purpose"
    server = store.create_server(
        name="fixture-purpose",
        description="本机桌面点击与输入",
        transport="stdio",
        command=f"{sys.executable} {FIXTURE}",
        server_id=sid,
    )
    client.connect(server)
    store.set_status(sid, "connected")
    adapter.sync_mcp_packs()
    pack = PACK_CATALOG[f"mcp:{sid}"]
    assert "本机桌面点击与输入" in pack.tools[0].description
    assert "本机桌面点击与输入" in pack.description
    assert "本机桌面点击与输入" in pack.prompt
