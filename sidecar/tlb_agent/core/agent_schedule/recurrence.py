"""循环规则展开。

只支持设计文档约定的四种频率：daily / weekly / monthly / yearly，叠加
interval / byweekday / bymonthday / count / until。不引入 dateutil，避免新依赖。

所有计算在用户时区上做，返回 UTC 时间戳，避免跨时区偏移累积。
"""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

FREQUENCIES = frozenset({"daily", "weekly", "monthly", "yearly"})


class RecurrenceError(ValueError):
    """规则非法或无法展开。"""


def validate_rule(rule: dict) -> dict:
    """规范化并校验规则；非法时抛 RecurrenceError。"""
    if not isinstance(rule, dict):
        raise RecurrenceError("recurrence_rule_invalid")
    freq = str(rule.get("freq") or "").strip().lower()
    if freq not in FREQUENCIES:
        raise RecurrenceError(f"recurrence_freq_invalid: {freq or '(空)'}")
    interval = rule.get("interval", 1)
    if not isinstance(interval, int) or isinstance(interval, bool) or not 1 <= interval <= 365:
        raise RecurrenceError("recurrence_interval_invalid")

    cleaned: dict = {"freq": freq, "interval": interval}

    if freq == "weekly":
        days = rule.get("byweekday")
        if days is None:
            cleaned["byweekday"] = []
        else:
            if not isinstance(days, (list, tuple)) or not days:
                raise RecurrenceError("recurrence_byweekday_invalid")
            norm: list[int] = []
            for day in days:
                if not isinstance(day, int) or isinstance(day, bool) or not 0 <= day <= 6:
                    raise RecurrenceError("recurrence_byweekday_invalid")
                if day not in norm:
                    norm.append(day)
            cleaned["byweekday"] = sorted(norm)

    if freq == "monthly":
        day = rule.get("bymonthday")
        if day is not None:
            if not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 31:
                raise RecurrenceError("recurrence_bymonthday_invalid")
            cleaned["bymonthday"] = day

    count = rule.get("count")
    if count is not None:
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 10000:
            raise RecurrenceError("recurrence_count_invalid")
        cleaned["count"] = count

    until = rule.get("until")
    if until is not None:
        if not isinstance(until, (int, float)) or isinstance(until, bool) or until <= 0:
            raise RecurrenceError("recurrence_until_invalid")
        cleaned["until"] = float(until)

    return cleaned


def _local(ts: float, tz: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(ts, tz)


def _to_ts(dt: datetime) -> float:
    return dt.timestamp()


def _add_days(dt: datetime, days: int) -> datetime:
    # 用「日历日 + 固定时刻」而不是 timedelta(hours=24)，
    # 夏令时切换当天仍落在同一墙上时间。
    return dt + timedelta(days=days)


def _next_daily(base: datetime, interval: int) -> datetime:
    return _add_days(base, interval)


def _next_weekly(base: datetime, interval: int, byweekday: list[int]) -> datetime:
    if not byweekday:
        return _add_days(base, 7 * interval)
    # 本周内的下一个指定星期；跨周时按 interval 跳。
    for step in range(1, 8 * interval + 1):
        candidate = _add_days(base, step)
        if candidate.weekday() not in byweekday:
            continue
        # 落在同一 interval 周内才算命中。
        weeks_apart = (candidate.date() - base.date()).days // 7
        if weeks_apart % max(interval, 1) == 0:
            return candidate
    return _add_days(base, 7 * interval)


def _next_monthly(base: datetime, interval: int, bymonthday: int | None) -> datetime:
    month_index = base.month - 1 + interval
    year = base.year + month_index // 12
    month = month_index % 12 + 1
    if bymonthday is None:
        day = base.day
    else:
        day = bymonthday
    last_day = calendar.monthrange(year, month)[1]
    return base.replace(year=year, month=month, day=min(day, last_day))


def _next_yearly(base: datetime, interval: int) -> datetime:
    year = base.year + interval
    month, day = base.month, base.day
    if month == 2 and day == 29 and not calendar.isleap(year):
        day = 28
    return base.replace(year=year, month=month, day=day)


def next_after(rule: dict, previous_ts: float, tz_name: str) -> float | None:
    """给定上一次的计划时刻，返回下一次计划时刻。

    达到 count / until 上限时返回 None（调用方据此把日程标为 done）。
    """
    cleaned = validate_rule(rule)
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception as exc:  # 时区表缺失或名称非法
        raise RecurrenceError(f"recurrence_tz_invalid: {tz_name}") from exc

    base = _local(previous_ts, tz)
    freq = cleaned["freq"]
    interval = cleaned["interval"]

    if freq == "daily":
        candidate = _next_daily(base, interval)
    elif freq == "weekly":
        candidate = _next_weekly(base, interval, cleaned.get("byweekday") or [])
    elif freq == "monthly":
        candidate = _next_monthly(base, interval, cleaned.get("bymonthday"))
    else:
        candidate = _next_yearly(base, interval)

    result = _to_ts(candidate)
    until = cleaned.get("until")
    if until is not None and result > until:
        return None
    return result


def remaining_occurrences(rule: dict | None, run_count: int | None) -> int | None:
    """规则带 count 时返回「还剩几次」，否则 None。

    ``next_after`` 只看 until：count 是总次数上限，必须结合已经认领过的 run_count
    才能判断有没有用尽。执行推进、错过补齐与日历展开都该走这里，否则显示出来
    的计划会比真实执行多（例如 count=2 已跑 1 次的日程仍被展开到每一天）。
    """
    if not rule:
        return None
    count = rule.get("count")
    if count is None:
        return None
    return max(0, int(count) - int(run_count or 0))


def describe(rule: dict) -> str:
    """人话描述，供工具直接复述给用户，避免模型自己算时间。"""
    cleaned = validate_rule(rule)
    freq = cleaned["freq"]
    interval = cleaned["interval"]
    weekday_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    if freq == "daily":
        return "每天" if interval == 1 else f"每 {interval} 天"
    if freq == "weekly":
        days = cleaned.get("byweekday") or []
        if not days:
            return "每周" if interval == 1 else f"每 {interval} 周"
        text = "、".join(weekday_names[d] for d in days)
        prefix = "每周" if interval == 1 else f"每 {interval} 周的"
        return f"{prefix}{text}"
    if freq == "monthly":
        day = cleaned.get("bymonthday")
        prefix = "每月" if interval == 1 else f"每 {interval} 个月"
        return f"{prefix} {day} 号" if day else f"{prefix}同一天"
    prefix = "每年" if interval == 1 else f"每 {interval} 年"
    return prefix
