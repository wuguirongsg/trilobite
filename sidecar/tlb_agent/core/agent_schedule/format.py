"""日程的时间解析与人话格式化，供工具层与路由层共用。"""

from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

from tlb_agent.core.agent_schedule.recurrence import RecurrenceError, describe as describe_rule


def default_tz() -> str:
    local = datetime.now().astimezone().tzinfo
    return getattr(local, "key", None) or "UTC"


def parse_ts(raw: str | float | int | None, tz: str) -> float | None:
    """接受 ISO8601（可带偏移）或 Unix 时间戳；无偏移时按日程时区解释。"""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"schedule_time_invalid: 无法解析时间 {text!r}，请用 ISO8601，如 2026-11-24T09:00:00+08:00。"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(tz))
    return parsed.timestamp()


def fmt_ts(ts: float | None, tz: str) -> str:
    if ts is None:
        return "—"
    return datetime.fromtimestamp(ts, ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")


def human_readable(schedule: dict) -> str:
    """一句话人话描述，让模型直接复述，不用自己算时间。"""
    tz = schedule.get("tz") or "UTC"
    rule = schedule.get("recurrence")
    when = fmt_ts(schedule.get("next_fire_at") or schedule.get("not_before"), tz)
    if rule:
        try:
            pattern = describe_rule(rule)
        except RecurrenceError:
            pattern = "循环"
        clock = datetime.fromtimestamp(schedule["not_before"], ZoneInfo(tz)).strftime("%H:%M")
        return f"{pattern} {clock}，下次 {when}"
    if schedule.get("not_after"):
        return f"一次性：{fmt_ts(schedule.get('not_before'), tz)} 到 {fmt_ts(schedule.get('not_after'), tz)}"
    return f"一次性：{when}"


def serialize_schedule(schedule: dict, runs: list[dict] | None = None) -> dict:
    data = {
        key: schedule.get(key) for key in (
            "id", "title", "intent_text", "action_kind", "not_before", "not_after",
            "trigger_policy", "recurrence", "tz", "autonomy", "allowed_actions",
            "status", "next_fire_at", "run_count", "enabled", "conversation_id",
        )
    }
    data["human_readable"] = human_readable(schedule)
    data["next_fire_local"] = fmt_ts(schedule.get("next_fire_at"), schedule.get("tz") or "UTC")
    data["recent_runs"] = [
        {
            "planned_at": r.get("planned_at"),
            "status": r.get("status"),
            "outcome": r.get("outcome"),
            "summary": (r.get("summary") or "")[:300],
        }
        for r in (runs or [])
    ]
    return data
