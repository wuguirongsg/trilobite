"""日程的时间解析与人话格式化，供工具层与路由层共用。"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from tlb_agent.core.agent_schedule.recurrence import RecurrenceError, describe as describe_rule


def default_tz() -> str:
    """本机时区名（如 Asia/Shanghai）。

    注意：`datetime.now().astimezone().tzinfo` 在 macOS 上通常是固定偏移对象，
    **没有 key 属性**。早期实现写成 `getattr(local, "key", None) or "UTC"`，
    于是一律回退成 UTC —— 2026-11-23 实测事故：用户说「五分钟后提醒我」，
    13:42 的提醒被排到了 21:42，看起来像「没有执行」。
    """
    local = datetime.now().astimezone().tzinfo
    key = getattr(local, "key", None)
    if key:
        return key
    # macOS / Linux：/etc/localtime 是指向 zoneinfo 文件的符号链接
    try:
        target = os.path.realpath("/etc/localtime")
        marker = "zoneinfo/"
        idx = target.find(marker)
        if idx >= 0:
            name = target[idx + len(marker):].strip("/")
            if name:
                ZoneInfo(name)  # 确认可加载再返回
                return name
    except Exception:
        pass
    tz_env = (os.environ.get("TZ") or "").lstrip(":")
    if tz_env:
        try:
            ZoneInfo(tz_env)
            return tz_env
        except Exception:
            pass
    # 最后回退：用固定偏移拼 Etc/GMT±N（注意 Etc 区符号与偏移相反）
    offset = datetime.now().astimezone().utcoffset()
    if offset is not None:
        hours = int(offset.total_seconds() // 3600)
        if hours:
            return f"Etc/GMT{-hours:+d}"
    return "UTC"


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
    """一句话人话描述，让模型直接复述，不用自己算时间。

    展示一律用本机时区：记录里的 tz 可能是错的（历史事故），
    但用户在意的永远是「我手表上的几点」。
    """
    tz = default_tz()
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
            "id", "title", "intent_text", "action_kind", "script_body", "script_lang",
            "announce_text", "instant", "execution_reason", "interpretation", "not_before", "not_after",
            "trigger_policy", "recurrence", "tz", "autonomy", "allowed_actions",
            "status", "next_fire_at", "run_count", "enabled", "conversation_id",
            "retryable", "retry_reason", "retry_max",
        )
    }
    data["human_readable"] = human_readable(schedule)
    local_tz = default_tz()
    data["tz_local"] = local_tz
    data["next_fire_local"] = fmt_ts(schedule.get("next_fire_at"), local_tz)
    data["recent_runs"] = [_serialize_run(r) for r in (runs or [])]
    return data


def _serialize_run(run: dict) -> dict:
    """单次运行的人话视图：结论 + 它到底调了哪些工具。

    工具明细来自 runtime 采集的 tool_calls；这是「放权后评估安全性」的唯一依据，
    所以即使记录很长也只截断字段，不丢弃调用条数。
    """
    detail = run.get("detail") or {}
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except Exception:  # noqa: BLE001
            detail = {}
    if not isinstance(detail, dict):
        detail = {}
    calls = detail.get("tool_calls") or []
    return {
        "planned_at": run.get("planned_at"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "status": run.get("status"),
        "outcome": run.get("outcome"),
        # 有 chat_run_id 才能点开完整 ReAct 轨迹；白名单里漏掉它会让前端
        # 的「执行过程」按钮条件恒为假，用户永远看不到循环过程。
        "chat_run_id": run.get("chat_run_id") or None,
        "attempt": int(run.get("attempt") or 1),
        "summary": (run.get("summary") or "")[:300],
        "mode": detail.get("mode"),
        "tool_count": detail.get("tool_count") or len(calls),
        "tool_calls": [
            {
                "name": str(c.get("name") or ""),
                "input": str(c.get("input") or "")[:160],
                "ok": c.get("ok"),
                "output": str(c.get("output") or "")[:160],
            }
            for c in calls[:20]
            if isinstance(c, dict)
        ],
    }
