"""应用内待办的 HTTP 接口。

只服务 Host 与前端面板；与日程接口一致用 Host token 鉴权，避免任意页面直接
改写待办状态。
"""

from __future__ import annotations

import os
import secrets

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from tlb_agent.core.inbox.store import InboxValidationError, get_inbox_store

router = APIRouter(prefix="/internal/inbox", tags=["inbox"])


def _require_host(token: str | None) -> None:
    expected = os.environ.get("TLB_HOST_TOKEN")
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="host_auth_required")


class CloseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: str = ""


@router.get("")
def inbox_list(
    status: str = "open",
    kind: str | None = None,
    limit: int = 50,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    store = get_inbox_store()
    store.expire_stale()
    try:
        items = store.list_items(status=status, kind=kind, limit=limit)
    except InboxValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "items": items, "counts": store.counts()}


@router.get("/count")
def inbox_count(x_tlb_host_token: str | None = Header(None)) -> dict:
    """只取未处理计数，供角标轮询。"""
    _require_host(x_tlb_host_token)
    store = get_inbox_store()
    store.expire_stale()
    return {"ok": True, "counts": store.counts()}


@router.post("/{item_id}/resolve")
def inbox_resolve(
    item_id: str,
    body: CloseBody | None = None,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    item = get_inbox_store().resolve(item_id, body.resolution if body else "")
    if item is None:
        raise HTTPException(status_code=404, detail="inbox_item_not_found")
    return {"ok": True, "item": item}


@router.post("/{item_id}/dismiss")
def inbox_dismiss(
    item_id: str,
    body: CloseBody | None = None,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    item = get_inbox_store().dismiss(item_id, body.resolution if body else "")
    if item is None:
        raise HTTPException(status_code=404, detail="inbox_item_not_found")
    return {"ok": True, "item": item}
