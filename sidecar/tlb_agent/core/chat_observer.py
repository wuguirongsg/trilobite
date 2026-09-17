"""Shared chat event observer.

Mirrors chat SSE events into the Generation-0 reflex engine and yields parsed
event payloads so the run ledger can persist and replay them.
"""

from __future__ import annotations

import json
import traceback
from collections.abc import AsyncIterator

from tlb_agent.agents.research_agent import run_chat
from tlb_agent.autonomy import PerceptEvent, get_autonomy_runtime
from tlb_agent.core.models import ChatRequest
from tlb_agent.core.run_discipline import build_run_context, write_run_summary


def record_autonomy_event(**kwargs) -> dict | None:
    """Best-effort observer: autonomy telemetry must never break a chat run."""
    try:
        candidate = get_autonomy_runtime().ingest(PerceptEvent(**kwargs))
        return candidate.as_dict() if candidate else None
    except Exception:
        traceback.print_exc()
        return None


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
    user_message = next(
        (message for message in reversed(req.messages) if message.role == "user"),
        None,
    )
    if user_message is not None:
        record_autonomy_event(
            source="user",
            kind="user_input",
            summary=user_message.content[:1000],
            salience=0.55,
            novelty=0.55,
            confidence=1.0,
            dedupe_key=f"chat:{req.session_id}:{user_message.content[:160]}",
            payload_ref=f"chat:{req.session_id}",
        )

    # 条目4: 运行开始注入项目状态摘要（best-effort，不影响主流程）
    project_id = getattr(req, "project_id", None) or ""
    if project_id:
        try:
            brief, stage = build_run_context(project_id, req.session_id)
            if brief:
                setattr(req, "_run_brief", brief)
            if stage:
                setattr(req, "_run_stage", stage)
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    run_status = "completed"
    run_error: str | None = None
    event_counts: dict[str, int] = {}

    try:
        async for chunk in run_chat(req):
            payload = parse_sse_payload(chunk)
            if payload is None:
                continue
            event_type = str(payload.get("type") or "")
            event_counts[event_type] = event_counts.get(event_type, 0) + 1
            if event_type == "tool_end":
                tool_name = str(payload.get("name") or "unknown")
                output = str(payload.get("output") or "")
                lowered = output.lower()
                failed = any(
                    marker in lowered
                    for marker in ("error", "exception", "failed", "失败", "错误", "超时")
                )
                record_autonomy_event(
                    source="tool",
                    kind="tool_failure" if failed else "tool_result",
                    summary=f"{tool_name}: {output[:600]}",
                    salience=0.85 if failed else 0.45,
                    novelty=0.65,
                    confidence=0.9,
                    dedupe_key=f"tool:{tool_name}:{'failure' if failed else 'result'}",
                    payload_ref=f"chat:{req.session_id}",
                )
            elif event_type == "done":
                record_autonomy_event(
                    source="self",
                    kind="task_completed",
                    summary="Chat run completed",
                    salience=0.35,
                    novelty=0.25,
                    confidence=1.0,
                    dedupe_key=f"chat-completed:{req.session_id}",
                    payload_ref=f"chat:{req.session_id}",
                )
            elif event_type == "error":
                run_status = "failed"
                run_error = str(payload.get("message") or "Chat run failed")
                record_autonomy_event(
                    source="self",
                    kind="task_blocked",
                    summary=run_error[:1000],
                    salience=0.95,
                    novelty=0.75,
                    confidence=1.0,
                    dedupe_key="chat-runtime-error",
                    payload_ref=f"chat:{req.session_id}",
                )
            yield payload
    finally:
        # 条目4: 运行时确定性兜底写 run_summary（Agent 已写则跳过）
        if project_id:
            try:
                write_run_summary(
                    project_id,
                    req.session_id,
                    getattr(req, "run_id", "") or "",
                    status=run_status,
                    error=run_error,
                    event_counts=event_counts,
                )
            except Exception:  # noqa: BLE001
                traceback.print_exc()
