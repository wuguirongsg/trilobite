"""日历取数：区间展开、未来夹取、按区间取运行记录。"""

from __future__ import annotations

import time

import pytest

from tlb_agent.core.agent_schedule import routes as schedule_routes
from tlb_agent.core.agent_schedule.routes import (
    CALENDAR_FUTURE_DAYS, _occurrences_between,
)
from tlb_agent.core.agent_schedule.store import AgentScheduleStore

TZ = "Asia/Shanghai"
DAY = 86400


@pytest.fixture()
def store(tmp_path):
    return AgentScheduleStore(tmp_path / "schedule.db")


def _create(store: AgentScheduleStore, *, not_before: float,
            recurrence: dict | None = None,
            not_after: float | None = None) -> dict:
    fields = store.normalize(
        title="检查订单", intent_text="每天检查待发货订单",
        action_kind="prompt", not_before=not_before, not_after=not_after,
        trigger_policy="asap", recurrence=recurrence, tz=TZ,
        autonomy="ask", allowed_actions=[],
    )
    return store.create(fields=fields)


def test_daily_rule_expands_within_window(store):
    base = time.time() + 600
    schedule = _create(store, not_before=base, recurrence={"freq": "daily"})
    # 窗口留 1 小时余量：展开点在本地时区对齐后可能与基准差几分钟。
    window_end = base + 3 * DAY + 3600
    points = _occurrences_between(schedule, base - 1, window_end)
    assert len(points) == 4
    assert all(base - 1 <= p <= window_end for p in points)


def test_one_shot_yields_single_point(store):
    base = time.time() + 600
    schedule = _create(store, not_before=base)
    points = _occurrences_between(schedule, base - 1, base + 30 * DAY)
    assert points == [base]


def test_window_end_stops_expansion(store):
    base = time.time() + 600
    schedule = _create(store, not_before=base, not_after=base + 3600,
                       recurrence={"freq": "daily"})
    points = _occurrences_between(schedule, base - 1, base + 30 * DAY)
    assert points == [base]  # 第二个触发点已越过 not_after


def test_inactive_schedule_has_no_plan(store):
    base = time.time() + 600
    schedule = _create(store, not_before=base, recurrence={"freq": "daily"})
    store.set_next_fire(schedule["id"], None, status="paused")
    paused = store.get(schedule["id"])
    assert _occurrences_between(paused, base - 1, base + 3 * DAY) == []


def test_runs_between_filters_by_window(store):
    base = time.time()
    schedule = _create(store, not_before=base, recurrence={"freq": "daily"})
    old = store.claim(schedule, base - 10 * DAY)
    recent = store.claim(schedule, base)
    store.finish_run(old["run_id"], status="success", outcome="done", summary="旧")
    store.finish_run(recent["run_id"], status="failed", outcome="failed", summary="新")

    runs = store.runs_between(base - DAY, base + 60)
    assert [r["run_id"] for r in runs] == [recent["run_id"]]
    assert runs[0]["schedule_title"] == "检查订单"


def test_calendar_clamps_future_and_reports_it(store, monkeypatch):
    monkeypatch.setattr(schedule_routes, "_require_host", lambda token: None)
    monkeypatch.setattr(schedule_routes, "get_schedule_store", lambda: store)

    base = time.time() + 3600
    _create(store, not_before=base, recurrence={"freq": "daily"})
    now = time.time()
    payload = schedule_routes.schedule_calendar(
        start=now, end=now + 90 * DAY, x_tlb_host_token="x",
    )

    assert payload["clamped"] is True
    assert payload["end"] <= now + CALENDAR_FUTURE_DAYS * DAY + 5
    assert payload["future_limit"] == pytest.approx(
        now + CALENDAR_FUTURE_DAYS * DAY, abs=5,
    )
    # 月内每一天都在窗口里，展开结果不该被截断成一条。
    assert len(payload["planned"]) >= 28


def test_calendar_returns_runs_in_same_window(store, monkeypatch):
    monkeypatch.setattr(schedule_routes, "_require_host", lambda token: None)
    monkeypatch.setattr(schedule_routes, "get_schedule_store", lambda: store)

    base = time.time() - 2 * DAY
    schedule = _create(store, not_before=base, recurrence={"freq": "daily"})
    run = store.claim(schedule, base)
    store.finish_run(run["run_id"], status="partial", outcome="partial",
                     summary="稿件写完了，还没传")

    payload = schedule_routes.schedule_calendar(
        start=base - DAY, end=base + DAY, x_tlb_host_token="x",
    )
    assert [r["status"] for r in payload["runs"]] == ["partial"]
    assert payload["runs"][0]["schedule_title"] == "检查订单"
    assert payload["clamped"] is False

def test_count_caps_planned_occurrences(store):
    """count 是总次数上限：已跑过的次数要从月历里扣掉，不能一直画到未来。"""
    base = time.time() + 600
    schedule = _create(store, not_before=base, recurrence={"freq": "daily", "count": 2})
    assert len(_occurrences_between(schedule, base - 1, base + 30 * DAY)) == 2

    # claim 一次并推进（run_count=1）→ 只剩 1 次，排出来的该是第二个点。
    store.claim(schedule, base)
    store.set_next_fire(schedule["id"], base + DAY, status="active")
    after_one = store.get(schedule["id"])
    points = _occurrences_between(after_one, base - 1, base + 30 * DAY)
    assert points == [base + DAY]

    # 次数用尽后不再有未来计划点。
    after_one["run_count"] = 2
    assert _occurrences_between(after_one, base - 1, base + 30 * DAY) == []


def test_count_budget_does_not_skip_window_start(store):
    """窗口起点之后的额度要按总量算，不是从窗口内重新数一遍。"""
    base = time.time() - 3 * DAY
    schedule = _create(store, not_before=base, recurrence={"freq": "daily", "count": 3})
    # 起点落在第 2 个点之后：只剩 1 个点（第 3 个）还能排出来。
    points = _occurrences_between(schedule, base + DAY + 3600, base + 30 * DAY)
    assert len(points) == 1
