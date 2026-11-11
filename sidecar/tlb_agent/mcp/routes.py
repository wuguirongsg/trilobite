"""MCP 服务管理 HTTP 接口（供设置页与对话审批卡片使用）。

返回值一律不含密钥明文：只给变量名与「已保存」状态。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from tlb_agent.mcp import adapter, client, policy, secrets, store

router = APIRouter(prefix="/mcp", tags=["mcp"])


class ServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=200)
    transport: str
    command: str = ""
    url: str = ""
    env: dict[str, str] = Field(default_factory=dict)
    scope: str = "global"
    project_id: str = ""
    default_tier: str = "read"
    tool_tiers: dict[str, str] = Field(default_factory=dict)


class ServerPatch(BaseModel):
    name: str | None = None
    description: str | None = Field(default=None, max_length=200)
    command: str | None = None
    url: str | None = None
    env: dict[str, str] | None = None
    default_tier: str | None = None
    tool_tiers: dict[str, str] | None = None
    retry_safe_tools: list[str] | None = None


class ApprovalIn(BaseModel):
    choice: str  # once | session | always | deny


def _view(server: store.McpServer) -> dict[str, Any]:
    data = server.public_view()
    data["env_status"] = {name: "已保存" for name in server.env_names}
    data["missing_env"] = store.missing_env(server.id)
    return data


def _wrap(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (store.McpStoreError, policy.PolicyError, secrets.SecretStoreError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/servers")
async def list_servers(project_id: str | None = None) -> dict[str, Any]:
    return {"servers": [_view(s) for s in store.list_servers(project_id)]}


@router.post("/servers")
async def create_server(payload: ServerIn) -> dict[str, Any]:
    server = _wrap(
        store.create_server,
        name=payload.name,
        description=payload.description,
        transport=payload.transport,  # type: ignore[arg-type]
        command=payload.command,
        url=payload.url,
        env=payload.env,
        scope=payload.scope,  # type: ignore[arg-type]
        project_id=payload.project_id,
        default_tier=payload.default_tier,  # type: ignore[arg-type]
    )
    if payload.tool_tiers:
        server = _wrap(store.update_server, server.id, tool_tiers=payload.tool_tiers)
    return _view(server)


@router.patch("/servers/{server_id}")
async def patch_server(server_id: str, payload: ServerPatch) -> dict[str, Any]:
    changes = {k: v for k, v in payload.model_dump().items() if v is not None}
    server = _wrap(store.update_server, server_id, **changes)
    adapter.sync_mcp_packs()
    return _view(server)


@router.delete("/servers/{server_id}")
async def delete_server(server_id: str) -> dict[str, Any]:
    client.disconnect(server_id)
    _wrap(store.delete_server, server_id)
    adapter.sync_mcp_packs()
    return {"ok": True}


@router.post("/servers/{server_id}/connect")
async def connect(server_id: str) -> dict[str, Any]:
    server = _wrap(adapter.connect_verified, server_id)
    adapter.sync_mcp_packs()
    return _view(server)


@router.post("/servers/{server_id}/confirm-fingerprint")
async def confirm_fingerprint(server_id: str) -> dict[str, Any]:
    server = _wrap(adapter.confirm_fingerprint, server_id)
    adapter.sync_mcp_packs()
    return _view(server)


@router.post("/servers/{server_id}/disable")
async def disable(server_id: str) -> dict[str, Any]:
    client.disconnect(server_id)
    server = _wrap(store.set_status, server_id, "disabled")
    adapter.sync_mcp_packs()
    return _view(server)


class DraftIn(BaseModel):
    catalog_name: str = Field(min_length=1, max_length=200)
    option_index: int = 0
    scope: str = "global"
    project_id: str = ""


@router.get("/catalog")
async def catalog_search(q: str, limit: int = 8) -> dict[str, Any]:
    from tlb_agent.mcp import catalog

    try:
        return catalog.search(q, limit)
    except catalog.CatalogError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/catalog/draft")
async def catalog_draft(payload: DraftIn) -> dict[str, Any]:
    from tlb_agent.mcp import catalog

    try:
        return catalog.create_draft(
            payload.catalog_name, payload.option_index,
            scope=payload.scope, project_id=payload.project_id,
        )
    except (catalog.CatalogError, store.McpStoreError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/audit")
async def audit(server_id: str | None = None, limit: int = 200) -> dict[str, Any]:
    return {"records": policy.read_audit(server_id, min(max(limit, 1), 1000))}


@router.post("/approvals/{approval_id}")
async def resolve(approval_id: str, payload: ApprovalIn) -> dict[str, Any]:
    if payload.choice not in ("once", "session", "always", "deny"):
        raise HTTPException(status_code=400, detail="未知的审批选项")
    _wrap(policy.resolve_approval, approval_id, payload.choice)  # type: ignore[arg-type]
    return {"ok": True}
