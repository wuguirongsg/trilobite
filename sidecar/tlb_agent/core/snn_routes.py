"""UI-only SNN learning inspection and reversible controls."""
import asyncio
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, StrictBool
from tlb_agent.core.settings import AgentSettings
from tlb_agent.core.snn_learning import get_learning_store

router = APIRouter(prefix="/snn")
UI_ORIGINS = {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost",
              "http://localhost:31420", "http://127.0.0.1:31420"}


def _store(request):
    if request.headers.get("origin") not in UI_ORIGINS:
        raise HTTPException(403, "snn_requires_trilobite_ui")
    try:
        return get_learning_store(AgentSettings())
    except Exception as exc:
        raise HTTPException(503, "snn_checkpoint_unavailable") from exc


@router.get("/status")
async def status(request: Request):
    store = await asyncio.to_thread(_store, request)
    return await asyncio.to_thread(store.status) if store else {"available": False}


class LearningControl(BaseModel):
    enabled: StrictBool


@router.post("/enabled")
async def enabled(request: Request, body: LearningControl):
    store = await asyncio.to_thread(_store, request)
    if store is None:
        raise HTTPException(409, "snn_not_configured")
    await asyncio.to_thread(store.set_snn_enabled, body.enabled)
    return await asyncio.to_thread(store.status)


@router.post("/learning")
async def control(request: Request, body: LearningControl):
    store = await asyncio.to_thread(_store, request)
    if store is None:
        raise HTTPException(409, "snn_not_configured")
    await asyncio.to_thread(store.set_enabled, body.enabled)
    return await asyncio.to_thread(store.status)


@router.post("/rollback")
async def rollback(request: Request):
    store = await asyncio.to_thread(_store, request)
    if store is None:
        raise HTTPException(409, "snn_not_configured")
    try:
        await asyncio.to_thread(store.rollback)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return await asyncio.to_thread(store.status)
