"""Agent 日程的 HTTP 接口。

只服务 Host 与设置面板；与 companion 内部路由一致，用 Host token 鉴权，
避免任何前端任意页面直接改写日程或授权档位。
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from tlb_agent.core.agent_schedule.format import (
    default_tz, parse_ts, serialize_schedule,
)
from tlb_agent.core.agent_schedule.recurrence import (
    RecurrenceError, next_after, remaining_occurrences,
)
from tlb_agent.core.agent_schedule.runtime import get_schedule_runtime
from tlb_agent.core.agent_schedule.store import (
    ScheduleValidationError, get_schedule_store,
)

router = APIRouter(prefix="/internal/schedule", tags=["agent-schedule"])


def _require_host(token: str | None) -> None:
    expected = os.environ.get("TLB_HOST_TOKEN")
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="host_auth_required")


class ScheduleCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    intent_text: str = Field(min_length=1, max_length=4000)
    not_before: str | float
    not_after: str | float | None = None
    action_kind: str = "prompt"
    script_body: str | None = None
    script_lang: str = "python"
    announce_text: str | None = None
    instant: bool = False
    execution_reason: str | None = None
    interpretation: str | None = None
    trigger_policy: str = "asap"
    recurrence: dict | None = None
    tz: str = ""
    autonomy: str = "ask"
    allowed_actions: list[str] = Field(default_factory=list)
    retryable: bool = False
    retry_reason: str | None = None
    retry_max: int = 2
    project_id: str | None = None


class SchedulePatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    intent_text: str | None = None
    not_before: str | float | None = None
    not_after: str | float | None = None
    action_kind: str | None = None
    script_body: str | None = None
    script_lang: str | None = None
    announce_text: str | None = None
    instant: bool | None = None
    execution_reason: str | None = None
    interpretation: str | None = None
    trigger_policy: str | None = None
    recurrence: dict | None = None
    tz: str | None = None
    autonomy: str | None = None
    allowed_actions: list[str] | None = None
    retryable: bool | None = None
    retry_reason: str | None = None
    retry_max: int | None = None


class EnabledBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _guard(fn):
    """把领域校验错误翻成 400，而不是 500。"""
    try:
        return fn()
    except (ScheduleValidationError, RecurrenceError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/status")
def schedule_status(x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    runtime = get_schedule_runtime()
    store = get_schedule_store()
    return {
        "liveness": runtime.liveness(),
        "running": store.running_count(),
        "enabled": store.get_flag("enabled", True),
    }


@router.get("/pending_notifications")
def schedule_pending_notifications(
    limit: int = 20,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    """取走尚未投递的提醒。Host 侧轮询后发系统通知，取走即标记，避免重复弹。"""
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    items = store.pending_notifications(limit=limit)
    if items:
        store.mark_notified([str(item["run_id"]) for item in items])
    return {"ok": True, "items": items}


def _pending_schedule_ids() -> set[str]:
    """仍在等用户处理的日程。

    日程把「停在确认」记成 run.status='blocked'，但待办被处理（resolve/dismiss）后
    日程侧收不到通知——只按 run 状态判断的话，用户处理完待办这里还会一直报「待处理」。
    所以以「有没有 pending 的 action 待办」为真源，run.status 只作为历史痕迹保留。
    """
    try:
        from tlb_agent.core.inbox.store import get_inbox_store

        items = get_inbox_store().list_items(status="pending", kind="action", limit=200)
    except Exception:  # noqa: BLE001 - 对账失败不该让整个概览不可用
        logger.warning("日程待办对账失败", exc_info=True)
        return set()
    return {
        str(item.get("ref_id"))
        for item in items
        if item.get("source") == "schedule" and item.get("ref_id")
    }


@router.get("/overview")
def schedule_overview(x_tlb_host_token: str | None = Header(None)) -> dict:
    """设置面板一次拿全：开关、心跳、条目、待处理统计。

    单独提供聚合端点而不是让面板串行调 list + status，是为了让"看起来没任务"
    和"循环已经停了"在 UI 上能被区分开——这两件事的处置完全不同。
    """
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    runtime = get_schedule_runtime()
    now = time.time()
    items = store.list(include_done=False, limit=200)
    payload = []
    blocked = missed = today = 0
    day_end = now + 86400
    waiting = _pending_schedule_ids()
    for schedule in items:
        runs = store.list_runs(schedule["id"], limit=3)
        data = serialize_schedule(schedule, runs)
        data["is_overdue"] = bool(
            schedule.get("next_fire_at") and schedule["next_fire_at"] < now
            and schedule.get("status") == "active"
        )
        data["needs_attention"] = schedule["id"] in waiting or any(
            r.get("status") == "missed" for r in runs
        )
        if data["needs_attention"]:
            blocked += 1
        if schedule.get("status") == "missed":
            missed += 1
        fire = schedule.get("next_fire_at")
        if fire and now <= fire <= day_end and schedule.get("status") == "active":
            today += 1
        payload.append(data)
    history = [
        serialize_schedule(schedule, store.list_runs(schedule["id"], limit=1))
        for schedule in store.list_history(limit=30)
    ]
    recent_runs = [
        {
            "run_id": run["run_id"],
            "schedule_id": run["schedule_id"],
            "schedule_title": run.get("schedule_title") or "",
            "planned_at": run.get("planned_at"),
            "finished_at": run.get("finished_at"),
            "status": run.get("status"),
            "outcome": run.get("outcome"),
            "attempt": int(run.get("attempt") or 1),
            "summary": run.get("summary") or "",
            "chat_run_id": run.get("chat_run_id") or None,
        }
        for run in store.list_all_runs(limit=40)
    ]
    return {
        "ok": True,
        "enabled": bool(store.get_flag("enabled", True)),
        "status": runtime.liveness(),
        "schedules": payload,
        "history": history,
        "recent_runs": recent_runs,
        "stats": {"today": today, "blocked": blocked, "missed": missed, "total": len(payload)},
    }


# 日历最多往未来看一个月：再远的循环规则多半还会改，展开出来只是假精确。
CALENDAR_FUTURE_DAYS = 31
CALENDAR_MAX_ITEMS = 500


def _occurrences_between(schedule: dict, start: float, end: float,
                         limit: int = 200) -> list[float]:
    """把一条日程在 [start, end] 内的触发点展开出来。

    起点用 ``next_fire_at``：已经发生过的那几次由运行记录体现，这里只回答
    「接下来会在什么时候发生」。一次性日程最多一个点。
    """
    cursor = schedule.get("next_fire_at")
    if cursor is None or schedule.get("status") != "active":
        return []
    rule = schedule.get("recurrence")
    not_after = schedule.get("not_after")
    tz = schedule.get("tz") or default_tz()
    # count 是总次数上限，next_after 只认 until：剩余额度按 run_count 扣，
    # 否则用尽次数的循环任务会被月历一路画到未来。
    budget = remaining_occurrences(rule, schedule.get("run_count"))
    if budget is not None and budget <= 0:
        return []
    out: list[float] = []
    while cursor is not None and cursor <= end and len(out) < limit:
        if not_after and cursor > not_after:
            break
        if cursor >= start:
            out.append(cursor)
        if not rule:
            break
        if budget is not None:
            budget -= 1
            if budget <= 0:
                break
        try:
            nxt = next_after(rule, cursor, tz)
        except RecurrenceError:
            break
        # 规则本身可能算出不前进的时刻；不拦就是死循环。
        if nxt is None or nxt <= cursor:
            break
        cursor = nxt
    return out


@router.get("/calendar")
def schedule_calendar(start: float | None = None, end: float | None = None,
                      x_tlb_host_token: str | None = Header(None)) -> dict:
    """日历取数：区间内的计划触发点 + 同一区间的运行记录。

    过去与未来语义相同（前端翻到哪一段就传哪一段）。未来侧由服务端夹到一个月
    内，更远的地方展开出来只是假精确；``clamped`` 告诉前端「你要的终点被截了」。
    """
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    now = time.time()
    requested_end = float(end) if end is not None else now + 86400.0
    requested_start = float(start) if start is not None else requested_end - 30 * 86400.0
    if requested_start > requested_end:
        requested_start, requested_end = requested_end, requested_start
    future_limit = now + CALENDAR_FUTURE_DAYS * 86400.0
    end_ts = min(requested_end, future_limit)
    clamped = requested_end > future_limit
    empty = {
        "ok": True, "start": requested_start, "end": end_ts,
        "future_limit": future_limit, "clamped": clamped,
        "planned": [], "runs": [],
    }
    if end_ts < requested_start:
        return empty

    planned: list[dict] = []
    for schedule in store.list(limit=200):
        for at in _occurrences_between(schedule, requested_start, end_ts):
            planned.append({
                "schedule_id": schedule["id"],
                "title": schedule["title"],
                "at": at,
                "action_kind": schedule.get("action_kind"),
                "instant": bool(schedule.get("instant")),
                "autonomy": schedule.get("autonomy"),
                "freq": (schedule.get("recurrence") or {}).get("freq"),
                "retryable": bool(schedule.get("retryable")),
            })
            if len(planned) >= CALENDAR_MAX_ITEMS:
                break
        if len(planned) >= CALENDAR_MAX_ITEMS:
            break

    runs = [
        {
            "run_id": run["run_id"],
            "schedule_id": run["schedule_id"],
            "schedule_title": run.get("schedule_title") or "",
            "planned_at": run.get("planned_at"),
            "finished_at": run.get("finished_at"),
            "status": run.get("status"),
            "outcome": run.get("outcome"),
            "attempt": int(run.get("attempt") or 1),
            "summary": run.get("summary") or "",
            "chat_run_id": run.get("chat_run_id") or None,
        }
        for run in store.runs_between(requested_start, end_ts, limit=CALENDAR_MAX_ITEMS)
    ]
    return {**empty, "planned": planned, "runs": runs}

@router.post("/enabled")
def schedule_enabled(body: EnabledBody, x_tlb_host_token: str | None = Header(None)) -> dict:
    """总开关。关闭后循环仍在跑但不触发任何日程。"""
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    store.set_flag("enabled", body.enabled)
    get_schedule_runtime().wake()
    return {"ok": True, "enabled": body.enabled}


@router.get("/list")
def schedule_list(include_done: bool = False, limit: int = 200,
                  x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    now = time.time()
    items = store.list(include_done=include_done, limit=limit)
    payload = []
    waiting = _pending_schedule_ids()
    for schedule in items:
        runs = store.list_runs(schedule["id"], limit=3)
        data = serialize_schedule(schedule, runs)
        data["is_overdue"] = bool(
            schedule.get("next_fire_at") and schedule["next_fire_at"] < now
            and schedule.get("status") == "active"
        )
        data["needs_attention"] = schedule["id"] in waiting or any(
            r.get("status") == "missed" for r in runs
        )
        payload.append(data)
    return {"ok": True, "count": len(payload), "schedules": payload}


@router.post("/create")
def schedule_create(body: ScheduleCreateBody,
                    x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    tz = (body.tz or "").strip() or default_tz()

    def run() -> dict:
        fields = store.normalize(
            title=body.title,
            intent_text=body.intent_text,
            action_kind=body.action_kind,
            script_body=body.script_body,
            script_lang=body.script_lang or "python",
            announce_text=body.announce_text,
            instant=bool(body.instant),
            execution_reason=body.execution_reason,
            interpretation=body.interpretation,
            not_before=parse_ts(body.not_before, tz) or 0.0,
            not_after=parse_ts(body.not_after, tz),
            trigger_policy=body.trigger_policy,
            recurrence=body.recurrence,
            tz=tz,
            autonomy=body.autonomy,
            allowed_actions=body.allowed_actions,
            retryable=body.retryable,
            retry_reason=body.retry_reason,
            retry_max=body.retry_max,
        )
        return store.create(fields=fields, project_id=body.project_id)

    schedule = _guard(run)
    get_schedule_runtime().wake()
    return {"ok": True, "schedule": serialize_schedule(schedule, [])}


@router.patch("/{schedule_id}")
def schedule_update(schedule_id: str, body: SchedulePatchBody,
                    x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    current = store.get(schedule_id)
    if current is None:
        raise HTTPException(status_code=404, detail="schedule_not_found")
    tz = (body.tz or current.get("tz") or default_tz())

    def run() -> dict:
        patch: dict = {}
        for key in ("title", "intent_text", "action_kind", "script_body", "script_lang",
                    "announce_text", "instant", "execution_reason", "interpretation", "trigger_policy",
                    "recurrence", "autonomy", "allowed_actions",
                    "retryable", "retry_reason", "retry_max"):
            value = getattr(body, key)
            if value is not None:
                patch[key] = value
        if body.not_before is not None:
            patch["not_before"] = parse_ts(body.not_before, tz)
        if body.not_after is not None:
            patch["not_after"] = parse_ts(body.not_after, tz)
        if body.tz is not None:
            patch["tz"] = tz
        if not patch:
            raise ScheduleValidationError("schedule_patch_empty: 没有要修改的字段。")
        return store.update(schedule_id, patch)

    schedule = _guard(run)
    get_schedule_runtime().wake()
    return {"ok": True, "schedule": serialize_schedule(schedule, [])}


class ScheduleMessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)


@router.get("/{schedule_id}/messages")
def schedule_messages(schedule_id: str, limit: int = 200,
                      x_tlb_host_token: str | None = Header(None)) -> dict:
    """日程自己的对话线程（跨运行保留），面板按它渲染对话框。"""
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    if store.get(schedule_id) is None:
        raise HTTPException(status_code=404, detail="schedule_not_found")
    return {"ok": True, "messages": store.list_messages(schedule_id, limit=limit)}


@router.post("/{schedule_id}/messages")
async def schedule_message(schedule_id: str, body: ScheduleMessageBody,
                           x_tlb_host_token: str | None = Header(None)) -> dict:
    """在这条日程自己的对话线程里继续说一句（待办确认 / 面板输入框）。

    不新开主智能体对话：线程里已有前几轮的过程，这里只追加一条用户消息并在
    同一线程上启动下一轮。
    """
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    if store.get(schedule_id) is None:
        raise HTTPException(status_code=404, detail="schedule_not_found")
    if store.has_running(schedule_id):
        raise HTTPException(status_code=409, detail="schedule_already_running")
    runtime = get_schedule_runtime()
    try:
        run_id = await runtime.continue_with_message(schedule_id, body.text)
    except (ScheduleValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "run_id": run_id}


@router.post("/{schedule_id}/{action}")
async def schedule_control(schedule_id: str, action: str,
                           x_tlb_host_token: str | None = Header(None)) -> dict:
    """pause / resume / run。三个动作都要把变化立刻反映到循环。"""
    _require_host(x_tlb_host_token)
    if action not in {"pause", "resume", "run"}:
        raise HTTPException(status_code=404, detail="unknown_action")
    store = get_schedule_store()
    runtime = get_schedule_runtime()
    schedule = store.get(schedule_id)
    if schedule is None:
        raise HTTPException(status_code=404, detail="schedule_not_found")

    if action in {"pause", "resume"}:
        updated = store.set_status(
            schedule_id, "active" if action == "resume" else "paused",
            reason=f"面板操作 {action}",
        )
        runtime.wake()
        return {"ok": True, "schedule": serialize_schedule(updated, [])}

    if store.has_running(schedule_id):
        raise HTTPException(status_code=409, detail="schedule_already_running")
    planned = time.time()
    run = store.claim(schedule, planned)
    if run is None:
        raise HTTPException(status_code=409, detail="schedule_claim_conflict")
    task = asyncio.create_task(runtime.dispatch_now(schedule, run, planned))
    runtime.track(schedule_id, task)
    return {"ok": True, "run_id": run["run_id"]}


@router.get("/{schedule_id}/runs")
def schedule_runs(schedule_id: str, limit: int = 20,
                  x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    if store.get(schedule_id) is None:
        raise HTTPException(status_code=404, detail="schedule_not_found")
    return {"ok": True, "runs": store.list_runs(schedule_id, limit=limit)}


@router.get("/runs/{run_id}/trace")
def schedule_run_trace(run_id: str, after_seq: int = 0,
                       x_tlb_host_token: str | None = Header(None)) -> dict:
    """日程执行的 ReAct 轨迹（REQ-326）。

    单独开一条只读通道，而不是放宽 `/internal/companion/runs/{id}/events` 的
    车道校验：那条路由只放行 companion_a/companion_b，若为日程放行就等于把
    机器人车道的作用域校验一起松掉了。这里只认 `lane_kind='schedule'`，且
    run 的 conversation 必须与账本里该日程记录的 conversation 一致。
    """
    from tlb_agent.core.agent_schedule.trace import trace_conversation_id
    from tlb_agent.core.chat_run_supervisor import get_chat_supervisor

    _require_host(x_tlb_host_token)
    supervisor = get_chat_supervisor()
    run = supervisor.get_run(run_id)
    if run is None or run.lane_kind != "schedule":
        raise HTTPException(status_code=404, detail="run_not_found")
    store = get_schedule_store()
    owner = store.schedule_for_chat_run(run_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    # 归属校验要比两个 id 而不是一个：轨迹行的会话是 `schedule:<id>`（刻意避开
    # `companion:` 前缀，否则前端会把日程当成机器人在跑），而日程记录自己的
    # conversation_id 是 `companion:schedule:<id>`。只比后者会让每次读取都 404。
    allowed_conversations = {
        trace_conversation_id(str(owner.get("id") or "")),
        str(owner.get("conversation_id") or ""),
    }
    if run.conversation_id not in allowed_conversations:
        raise HTTPException(status_code=404, detail="run_not_found")
    events = supervisor.events_page(run_id, after_seq, 200)
    return {
        "ok": True,
        "run": run.as_dict(),
        "events": events,
        "has_more": bool(events and events[-1]["seq"] < run.last_event_seq),
    }


@router.delete("/{schedule_id}")
def schedule_delete(schedule_id: str,
                    x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_schedule_store()
    if not store.delete(schedule_id):
        raise HTTPException(status_code=404, detail="schedule_not_found")
    return {"ok": True}
