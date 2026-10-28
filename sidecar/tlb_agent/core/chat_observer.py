"""Shared chat event observer.

Yields parsed chat SSE event payloads so the run ledger can persist and replay
them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import aclosing

from tlb_agent.agents.research_agent import run_chat
from tlb_agent.core.models import ChatRequest
from tlb_agent.core.async_io import run_sync_write
from tlb_agent.core.run_discipline import build_run_context, write_run_summary


def parse_sse_payload(chunk: str) -> dict | None:
    if not isinstance(chunk, str):
        return None
    for line in chunk.splitlines():
        if line.startswith("data:"):
            try:
                value = json.loads(line[5:].strip())
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def format_sse_event(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


async def observe_chat(req: ChatRequest) -> AsyncIterator[dict]:
    # 条目4: 运行开始注入项目状态摘要（best-effort，不影响主流程）
    project_id = getattr(req, "project_id", None) or ""
    if project_id:
        try:
            brief, stage = await asyncio.to_thread(build_run_context, project_id, req.session_id)
            if brief:
                setattr(req, "_run_brief", brief)
            if stage:
                setattr(req, "_run_stage", stage)
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    run_status = "completed"
    run_error: str | None = None
    event_counts: dict[str, int] = {}
    from tlb_agent.core.companion_observation import MainRunObservation
    observation = MainRunObservation(req)

    try:
        async with aclosing(run_chat(req)) as stream:
            async for chunk in stream:
                payload = parse_sse_payload(chunk)
                if payload is None:
                    continue
                event_type = str(payload.get("type") or "")
                observation.event(payload)
                event_counts[event_type] = event_counts.get(event_type, 0) + 1
                if event_type == "error":
                    run_status = "failed"
                    run_error = str(payload.get("message") or "Chat run failed")
                yield payload
    except BaseException as exc:
        run_status = "interrupted" if isinstance(exc, (asyncio.CancelledError, GeneratorExit)) else "failed"
        if isinstance(exc, GeneratorExit) and getattr(req, '_companion_handoff_completed', False):
            run_status = 'completed'
        from tlb_agent.core.companion_goal_policy import GoalActionPending
        if isinstance(exc, GoalActionPending):
            run_status = "waiting_for_decision"
            run_error = None
        else:
            run_error = None if run_status == 'completed' else type(exc).__name__
        raise
    finally:
        if observation.enabled:
            try:
                from tlb_agent.core.companion_desires import get_companion_desire_store
                from tlb_agent.core.companion_goals import CompanionGoalStore
                desire_store = get_companion_desire_store()
                if desire_store.state()["enabled"]:
                    await run_sync_write(observation.save, CompanionGoalStore(desire_store.db_path), run_status, run_error)
            except Exception:
                logging.getLogger(__name__).exception("Could not record public main-agent observation")
        # 条目4: 运行时确定性兜底写 run_summary（Agent 已写则跳过）
        if project_id:
            try:
                await run_sync_write(
                    write_run_summary,
                    project_id,
                    req.session_id,
                    getattr(req, "run_id", "") or "",
                    status=run_status,
                    error=run_error,
                    event_counts=event_counts,
                )
            except Exception:  # noqa: BLE001
                traceback.print_exc()
