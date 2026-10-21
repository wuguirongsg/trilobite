"""Host-only ingress for the companion message ledger.

The UI cannot submit sender, channel, task state, or a model origin. Agent
messages are created inside the sidecar by the companion scheduler.
"""

from __future__ import annotations

import os
import secrets

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from tlb_agent.core.companion_b import get_companion_b_processor
from tlb_agent.core.companion_a import get_companion_a_processor
from tlb_agent.core.companion_messages import get_companion_message_store
from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
from tlb_agent.core.companion_desires import HOME_CONVERSATION_ID, get_companion_desire_store

router = APIRouter(prefix="/internal/companion", tags=["companion-internal"])


class HostUserMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    content: str
    idempotency_key: str
    project_id: str | None = None
    binding_version: int | None = None


class HostTaskControl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    task_id: str
    project_id: str | None = None
    binding_version: int | None = None


class HostDesireControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str
    action: str


def _require_host(token: str | None) -> None:
    expected = os.environ.get("TLB_HOST_TOKEN")
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="host_auth_required")


@router.get("/desire")
def get_desire(conversation_id: str, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    if conversation_id != HOME_CONVERSATION_ID:
        raise HTTPException(status_code=404, detail="desire_home_only")
    store = get_companion_desire_store()
    return {"state": store.state(), "events": store.events(limit=100)}


@router.post("/desire/control")
def control_desire(body: HostDesireControl, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    if body.conversation_id != HOME_CONVERSATION_ID:
        raise HTTPException(status_code=404, detail="desire_home_only")
    try:
        return {"state": get_companion_desire_store().control(body.action)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/messages/user")
async def submit_user_message(
    body: HostUserMessage,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        message = get_companion_message_store().append_user(
            conversation_id=body.conversation_id,
            content=body.content,
            idempotency_key=body.idempotency_key,
            project_id=body.project_id,
            binding_version=body.binding_version,
        )
    except ValueError as exc:
        code = str(exc)
        raise HTTPException(
            status_code=409 if code == "idempotency_conflict" else 400,
            detail=code,
        ) from exc
    get_companion_b_processor().kick(body.conversation_id)
    return {"message": message}


@router.get("/messages")
def list_messages(
    conversation_id: str,
    thread_id: str,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        messages = get_companion_message_store().messages_after(
            conversation_id, thread_id=thread_id,
            after_seq=after_seq, limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"messages": messages}


@router.get("/messages/a-replies")
def list_a_replies(
    conversation_id: str,
    after_cursor: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        messages = get_companion_message_store().a_replies_after(
            conversation_id, after_cursor=after_cursor, limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"messages": messages}


@router.get("/tasks")
def list_tasks(
    conversation_id: str,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        tasks = get_companion_message_store().recent_tasks(conversation_id, limit=50)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"tasks": tasks}


@router.get("/runs")
def list_runs(
    conversation_id: str,
    lane: str,
    task_id: str | None = None,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    if lane not in {"a", "b"}:
        raise HTTPException(status_code=400, detail="invalid_companion_lane")
    if lane == "a":
        try:
            get_companion_message_store().task_for_conversation(conversation_id, task_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        runs = get_chat_supervisor().companion_runs(conversation_id, lane, task_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"runs": [run.as_dict() for run in runs]}


@router.get("/runs/{run_id}/events")
def list_run_events(
    run_id: str,
    conversation_id: str,
    after_seq: int = Query(0, ge=0),
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    run = get_chat_supervisor().get_run(run_id)
    if run is None or run.conversation_id != conversation_id or run.lane_kind not in {
        "companion_a", "companion_b"
    }:
        raise HTTPException(status_code=404, detail="run_not_found")
    return {"events": get_chat_supervisor().events_after(run_id, after_seq)}


@router.post("/tasks/pause")
async def pause_task(body: HostTaskControl, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_companion_message_store()
    try:
        task = store.task_for_conversation(body.conversation_id, body.task_id)
        if (task["project_id"], task["binding_version"]) != (body.project_id, body.binding_version):
            raise ValueError("task_scope_mismatch")
        return {"task": store.pause_task(body.conversation_id, body.task_id)}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/tasks/resume")
async def resume_task(body: HostTaskControl, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_companion_message_store()
    try:
        task = store.task_for_conversation(body.conversation_id, body.task_id)
        if (task["project_id"], task["binding_version"]) != (body.project_id, body.binding_version):
            raise ValueError("task_scope_mismatch")
        resumed = store.resume_task(body.conversation_id, body.task_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if resumed["status"] == "queued":
        get_companion_a_processor().kick(body.task_id)
    else:
        get_companion_b_processor().kick(body.conversation_id)
    return {"task": resumed}
