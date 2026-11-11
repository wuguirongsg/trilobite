"""MCP HTTP 路由端到端：添加 → 连接（需确认）→ 确认 → 审批选择 → 审计，且响应不含密钥明文。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from fastapi.testclient import TestClient  # noqa: E402

from tlb_agent.mcp import adapter, client, policy  # noqa: E402

FIXTURE = str(Path(__file__).parent / "mcp_fixture_server.py")
SECRET = "SECRET-VALUE-XYZ-123"


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    from tlb_agent.server import app

    yield TestClient(app)
    client.shutdown_all()


def test_route_flow_add_connect_confirm_audit_without_leaking_secret(api):
    created = api.post("/mcp/servers", json={
        "name": "Fixture",
        "transport": "stdio",
        "command": f"{sys.executable} {FIXTURE}",
        "env": {"DEMO_TOKEN": SECRET},
        "default_tier": "read",
    })
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    assert created.json()["env_names"] == ["DEMO_TOKEN"]

    connected = api.post(f"/mcp/servers/{sid}/connect")
    assert connected.status_code == 200
    body = connected.json()
    assert body["status"] == "needs_reconfirm"
    assert body["pending_diff"]["added"] == ["add", "echo"]
    assert "tool_snapshot" not in body

    confirmed = api.post(f"/mcp/servers/{sid}/confirm-fingerprint")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "connected"
    assert confirmed.json()["pending_diff"] == {}

    # 审批选择经路由写入策略：只读档可选 always
    approval_id = policy.request_approval(
        adapter.store.get_server(sid), "echo", "read", "route-session"
    )
    resp = api.post(f"/auth/{approval_id}/decision", json={"approved": True, "choice": "always"})
    assert resp.status_code == 200 and resp.json()["choice"] == "always"

    # 外部副作用档不能设为始终允许（路由返回 400，且审批仍保留）
    ext_id = policy.request_approval(
        adapter.store.get_server(sid), "add", "external", "route-session"
    )
    bad = api.post(f"/auth/{ext_id}/decision", json={"approved": True, "choice": "always"})
    assert bad.status_code == 400
    assert policy.pending_approval(ext_id) is not None

    audit = api.get(f"/mcp/audit?server_id={sid}").json()["records"]
    assert any(r.get("decision") == "user_always" for r in audit)

    # 任何响应都不含密钥明文
    for path in ["/mcp/servers", f"/mcp/audit?server_id={sid}"]:
        assert SECRET not in api.get(path).text

def test_route_persists_and_updates_description(api):
    created = api.post("/mcp/servers", json={
        "name": "桌面操作",
        "description": "在本机 Mac 上点击与输入",
        "transport": "stdio",
        "command": "/bin/echo",
    })
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["description"] == "在本机 Mac 上点击与输入"
    # 中文显示名不影响 id 合法性
    assert body["id"].startswith("server-")
    sid = body["id"]
    patched = api.patch(f"/mcp/servers/{sid}", json={"description": "改过的用途"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["description"] == "改过的用途"
