"""Agent 日程：时间语义、存储幂等与触发循环。

不依赖真实数据根：每个用例用临时 db。
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tlb_agent.core.agent_schedule.recurrence import (
    RecurrenceError, describe, next_after, validate_rule,
)
from tlb_agent.core.agent_schedule.runtime import AgentScheduleRuntime
from tlb_agent.core.agent_schedule.store import (
    AgentScheduleStore, ScheduleValidationError,
)

TZ = "Asia/Shanghai"


def judge_done():
    """核查器替身：只验「门控不拦」的用例不需要真去问一次模型。"""

    async def _judge(schedule, *, summary, tool_calls):
        from tlb_agent.core.agent_schedule.judge import Verdict

        return Verdict("done", "测试替身：接受为完成", ("（替身）",))

    return _judge


def at(y, m, d, hh=9, mm=0) -> float:
    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo(TZ)).timestamp()


def local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, ZoneInfo(TZ))


# ---------- 循环规则 ----------

def test_daily_and_until():
    base = at(2026, 11, 23)
    assert local(next_after({"freq": "daily"}, base, TZ)) == local(at(2026, 11, 24))
    assert next_after({"freq": "daily", "until": base + 3600}, base, TZ) is None


def test_weekly_picks_next_listed_weekday():
    base = at(2026, 11, 23)  # 周一
    rule = {"freq": "weekly", "byweekday": [0, 2, 4]}
    assert local(next_after(rule, base, TZ)).weekday() == 2  # 周三
    assert describe(rule) == "每周周一、周三、周五"


def test_monthly_clamps_to_month_end():
    base = at(2026, 1, 31)
    assert local(next_after({"freq": "monthly", "bymonthday": 31}, base, TZ)).day == 28


def test_yearly_leap_day_falls_back():
    base = at(2024, 2, 29)
    assert local(next_after({"freq": "yearly"}, base, TZ)).day == 28


def test_invalid_rule_rejected():
    for bad in ({"freq": "hourly"}, {"freq": "daily", "interval": 0},
                {"freq": "weekly", "byweekday": [9]}):
        with pytest.raises(RecurrenceError):
            validate_rule(bad)


# ---------- 存储与幂等 ----------

@pytest.fixture()
def store(tmp_path):
    return AgentScheduleStore(tmp_path / "schedule.db")


def make_fields(store: AgentScheduleStore, *, not_before: float,
                not_after: float | None = None, recurrence: dict | None = None,
                action_kind: str = "remind") -> dict:
    return store.normalize(
        title="检查订单", intent_text="每天检查待发货订单",
        action_kind=action_kind, not_before=not_before, not_after=not_after,
        trigger_policy="asap", recurrence=recurrence, tz=TZ,
        autonomy="ask", allowed_actions=[],
    )


def test_claim_is_idempotent(store):
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=now + 120,
        recurrence={"freq": "daily"}))
    planned = schedule["next_fire_at"]
    assert store.claim(schedule, planned) is not None
    assert store.claim(schedule, planned) is None
    assert store.has_running(schedule["id"])
    assert store.running_count() == 1


def test_past_one_off_rejected(store):
    now = time.time()
    with pytest.raises(ScheduleValidationError):
        make_fields(store, not_before=now - 999, not_after=now - 500)


def test_inverted_range_rejected(store):
    now = time.time()
    with pytest.raises(ScheduleValidationError):
        make_fields(store, not_before=now + 500, not_after=now + 100)


def test_skip_leaves_a_record(store):
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=now + 120,
        recurrence={"freq": "daily"}))
    store.skip_occurrence(schedule, schedule["next_fire_at"],
                          status="skipped_busy", reason="上一轮未结束")
    runs = store.list_runs(schedule["id"])
    assert len(runs) == 1 and runs[0]["status"] == "skipped_busy"


# ---------- 触发循环 ----------

def test_once_fires_then_marks_done(store):
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 0.5, not_after=now + 3))

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        runtime.start()
        await asyncio.sleep(2.5)
        await runtime.stop()

    asyncio.run(run())
    runs = store.list_runs(schedule["id"])
    assert [r["status"] for r in runs] == ["success"]
    assert store.get(schedule["id"])["status"] == "done"


def test_recurring_advances_and_keeps_window(store):
    now = time.time()
    width = 1800
    schedule = store.create(fields=make_fields(
        store, not_before=now + 0.5, not_after=now + 0.5 + width,
        recurrence={"freq": "daily"}))

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        runtime.start()
        await asyncio.sleep(2.5)
        await runtime.stop()

    asyncio.run(run())
    after = store.get(schedule["id"])
    assert after["status"] == "active"
    assert after["run_count"] == 1
    assert after["next_fire_at"] - schedule["next_fire_at"] == pytest.approx(86400, abs=5)
    assert after["not_after"] - after["not_before"] == pytest.approx(width, abs=1)


def test_disabled_flag_blocks_firing(store):
    now = time.time()
    store.set_flag("enabled", False)
    schedule = store.create(fields=make_fields(
        store, not_before=now + 0.5, not_after=now + 3))

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        runtime.start()
        await asyncio.sleep(2)
        await runtime.stop()

    asyncio.run(run())
    assert store.list_runs(schedule["id"]) == []
    assert store.get(schedule["id"])["status"] == "active"


def test_stale_runs_recovered_on_start(store):
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=now + 120,
        recurrence={"freq": "daily"}))
    store.claim(schedule, schedule["next_fire_at"])

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        runtime.start()
        await asyncio.sleep(0.2)
        await runtime.stop()

    asyncio.run(run())
    runs = store.list_runs(schedule["id"])
    assert runs[0]["status"] == "failed"
    assert store.running_count() == 0


def test_human_readable_renders_clock_in_schedule_tz(tmp_path):
    """回归：曾经把 datetime 传给 time.strftime，创建日程直接 500。"""
    from tlb_agent.core.agent_schedule.format import human_readable

    now = time.time()
    daily = {
        "tz": "Asia/Shanghai",
        "not_before": now,
        "next_fire_at": now,
        "recurrence": {"freq": "daily"},
    }
    text = human_readable(daily)
    assert "每天" in text and "下次" in text

    once = {"tz": "Asia/Shanghai", "not_before": now, "not_after": now + 3600}
    assert human_readable(once).startswith("一次性")



def test_default_tz_does_not_silently_fall_back_to_utc():
    """回归：macOS 上 astimezone().tzinfo 无 key，曾一律回退 UTC，
    导致「五分钟后」的提醒被推迟 8 小时（实测事故 2026-11-23）。"""
    import datetime as _dt

    from tlb_agent.core.agent_schedule.format import default_tz, fmt_ts, parse_ts

    tz = default_tz()
    assert tz

    offset = _dt.datetime.now().astimezone().utcoffset()
    if offset and offset.total_seconds() != 0:
        assert tz != "UTC", f"本机偏移 {offset}，default_tz 却回退成 UTC"

    # 无偏移的 ISO 必须按本机时区解释，而不是 UTC
    ts = parse_ts("2026-11-23T13:42:00", tz)
    assert fmt_ts(ts, tz).endswith("13:42")



def test_list_history_separates_finished_from_active(store):
    """跑完的一次性任务不该留在进行中列表，但必须能在历史里回看。"""
    now = time.time()
    active = store.create(fields=make_fields(store, not_before=now + 600))
    finished = store.create(fields=make_fields(store, not_before=now + 900))
    store.set_next_fire(finished["id"], None, status="done")

    active_ids = {s["id"] for s in store.list()}
    assert active["id"] in active_ids
    assert finished["id"] not in active_ids

    history = store.list_history()
    assert [s["id"] for s in history] == [finished["id"]]



def test_announce_skips_during_quiet_hours(monkeypatch):
    from tlb_agent.core.agent_schedule import announce as mod

    monkeypatch.setattr(mod, "in_quiet_hours", lambda now=None: True)
    result = asyncio.run(mod.announce({"id": "s1", "title": "测试", "intent_text": ""}))
    assert result == {"spoken": False, "reason": "quiet_hours"}


def test_announce_text_keeps_intent():
    from tlb_agent.core.agent_schedule.announce import announce_text

    assert announce_text({"title": "开会", "intent_text": "三点开会"}) == "开会。三点开会"
    # 原话与标题相同时不重复拼接
    assert announce_text({"title": "开会", "intent_text": "开会"}) == "开会"


def test_voice_ready_degrades_when_service_missing(monkeypatch):
    from tlb_agent.core.agent_schedule import announce as mod
    import tlb_agent.voice.service as service

    def boom():
        raise RuntimeError("no service")

    monkeypatch.setattr(service, "get_voice_service", boom)
    ready, reason = mod.voice_ready()
    assert ready is False and reason == "voice_unavailable"



# ---------- M3：解析回显与确认前不落库 ----------

def test_legacy_action_kind_normalized_on_write(store):
    """旧值入口要当场归一，不能指望库迁移——新写入的行不会走迁移。"""
    now = time.time()
    fields = make_fields(store, not_before=now + 60, action_kind="remind")
    schedule = store.create(fields=fields)
    assert schedule["action_kind"] == "prompt"
    assert schedule["instant"] is True
    assert schedule["announce_text"]  # 播报词以标题兜底


def test_interpretation_roundtrip(store):
    now = time.time()
    fields = make_fields(store, not_before=now + 60, action_kind="prompt")
    fields["interpretation"] = "明天 09:00 提醒一次"
    schedule = store.create(fields=fields)
    assert schedule["interpretation"] == "明天 09:00 提醒一次"
    updated = store.update(schedule["id"], {"interpretation": "改成后天 09:00"})
    assert updated["interpretation"] == "改成后天 09:00"


def test_preview_does_not_persist(store):
    import json

    from tlb_agent.tools.schedule import build_schedule_tools

    tool = {t.name: t for t in build_schedule_tools(store=store)}["manage_schedule"]
    now = time.time()
    res = json.loads(tool.invoke({
        "action": "preview", "title": "准备材料",
        "intent_text": "下周三到下周五把发布材料准备好",
        "not_before": str(now + 3600), "not_after": str(now + 7200),
        "interpretation": "今天 10:00 到 11:00 这个窗口",
    }))
    assert res["ok"] is True and res["preview"] is True
    assert res["interpretation"] == "今天 10:00 到 11:00 这个窗口"
    assert store.list(include_done=True, limit=10) == []


def test_preview_rejects_past_without_persisting(store):
    import json

    from tlb_agent.tools.schedule import build_schedule_tools

    tool = {t.name: t for t in build_schedule_tools(store=store)}["manage_schedule"]
    past = time.time() - 86400
    res = json.loads(tool.invoke({
        "action": "preview", "title": "过期", "intent_text": "昨天提醒我",
        "not_before": str(past),
    }))
    assert res["ok"] is False and "schedule_in_past" in res["error"]
    assert store.list(include_done=True, limit=10) == []



# ---------- 卡住的运行要变成待办 ----------

def test_blocked_run_raises_inbox_item(store, monkeypatch, tmp_path):
    """卡住的运行必须变成待办：否则用户永远不知道有任务停在那。"""
    import tlb_agent.core.chat_observer as chat_observer
    import tlb_agent.core.inbox.store as inbox_store

    inbox = inbox_store.InboxStore(tmp_path / "inbox.db")
    monkeypatch.setattr(inbox_store, "_store", inbox)

    async def fake_observe(_req):
        yield {"type": "auth_required", "reason": "提交订单需要授权"}
        yield {"type": "done"}

    monkeypatch.setattr(chat_observer, "observe_chat", fake_observe)

    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 0.5, not_after=now + 3, action_kind="prompt"))

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        runtime.start()
        await asyncio.sleep(2.5)
        await runtime.stop()

    asyncio.run(run())

    assert [r["status"] for r in store.list_runs(schedule["id"])] == ["blocked"]
    items = inbox.list_items()
    assert len(items) == 1
    assert items[0]["kind"] == "action"
    assert items[0]["detail"]["blocked_reason"] == "提交订单需要授权"
    assert items[0]["detail"]["run_id"]



def test_project_gate_uses_schedule_intent_not_history(store, monkeypatch):
    """日程执行不再做项目门控预判，不会被「上次结果」或日程措辞拦住。

    回归：磁盘清理日程曾天天卡在「要读取或操作项目文件，请先选择要绑定的项目」——
    前一天的总结写了「白名单内可以自动清理的项目仍有余量」，关键词门控把「项目」
    +「读取」当成「要读项目文件」；拦下后卡点文案又写回 summary，第二天再从
    「上次结果」命中同一路径，日程从此无法自愈。现在门控整体移除：日程正文里
    出现项目类词汇也不会中断执行，是否真需要项目作用域交给模型按语境判断。
    """
    import tlb_agent.core.chat_observer as chat_observer
    from tlb_agent.agents.research_agent import _needs_unbound_project_selection
    from tlb_agent.core.agent_schedule import runtime as schedule_runtime

    seen: list = []

    async def fake_observe(req):
        seen.append(req)
        yield {"type": "done"}

    monkeypatch.setattr(chat_observer, "observe_chat", fake_observe)
    monkeypatch.setattr(schedule_runtime, "judge_run", judge_done())
    real_build = schedule_runtime.build_prompt
    monkeypatch.setattr(
        schedule_runtime, "build_prompt",
        lambda s, h, attempt=1: real_build(s, [{
            "status": "blocked",
            "summary": "白名单内可以自动清理的项目仍有余量，读取完成后汇报",
            "planned_at": time.time(),
        }], attempt=attempt),
    )

    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 5, action_kind="prompt"))

    run_id = (store.claim(schedule, schedule["next_fire_at"]) or {})["run_id"]
    assert run_id

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        await runtime._execute_task(schedule, run_id, late=False)

    asyncio.run(run())

    assert seen, "应当真的发起一次执行"
    req = seen[0]
    assert "项目" in req.messages[0].content  # 系统拼装的 prompt 里确实埋了这个坑
    # 日程不再被人为截取门控文本，也不再被关键词判成「要读项目文件」。
    assert req._project_selection_text is None
    assert _needs_unbound_project_selection(req, req.messages[0].content) is False


def test_schedule_keeps_running_when_project_selection_requested(store, monkeypatch):
    """日程收到 project_selection_required 不得中断，也不该弹「绑定项目」待办。

    无人值守执行停在「请先选择要绑定的项目」等于这条日程永久卡死，用户第二天只
    看到同一条卡点。现在只把提示记进 trace，本轮照常跑完。
    """
    import tlb_agent.core.chat_observer as chat_observer
    from tlb_agent.core.agent_schedule import runtime as schedule_runtime
    from tlb_agent.core.inbox import store as inbox_store_mod

    box = inbox_store_mod.InboxStore(str(store.db_path) + ".inbox")
    monkeypatch.setattr(inbox_store_mod, "get_inbox_store", lambda: box)
    monkeypatch.setattr(schedule_runtime, "judge_run", judge_done())

    async def fake_observe(req):
        yield {
            "type": "project_selection_required",
            "reason": "要读取或操作项目文件，请先选择要绑定的项目。",
        }
        yield {"type": "token", "content": "已按当前可写目录把稿件准备好了。"}
        yield {"type": "done"}

    monkeypatch.setattr(chat_observer, "observe_chat", fake_observe)

    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 5, action_kind="prompt"))
    run_id = (store.claim(schedule, schedule["next_fire_at"]) or {})["run_id"]
    assert run_id

    async def run() -> None:
        runtime = AgentScheduleRuntime(store=store)
        await runtime._execute_task(schedule, run_id, late=False)

    asyncio.run(run())

    runs = store.list_runs(schedule["id"])
    assert [r["status"] for r in runs] == ["success"]
    assert "已按当前可写目录把稿件准备好了。" in (runs[0]["summary"] or "")
    assert box.list_items() == []


# ---------- 待处理对账 ----------

def test_pending_schedule_ids_drops_after_todo_resolved(tmp_path, monkeypatch):
    """待办处理后，日程概览不能再报「待处理」。

    回归：needs_attention 原先只看 run.status='blocked'，而待办被 resolve/dismiss
    后日程侧收不到通知，用户处理完待办、界面还一直挂着「需要你处理」。
    """
    from tlb_agent.core.agent_schedule import routes as schedule_routes
    from tlb_agent.core.inbox import store as inbox_store_mod

    box = inbox_store_mod.InboxStore(tmp_path / "inbox.db")
    monkeypatch.setattr(inbox_store_mod, "get_inbox_store", lambda: box)

    item = box.add(
        kind="action",
        source="schedule",
        ref_id="sch_x",
        title="磁盘清理停在需要确认的一步",
        detail={"schedule_id": "sch_x", "run_id": "run_x"},
    )
    assert schedule_routes._pending_schedule_ids() == {"sch_x"}

    box.resolve(item["id"], "已处理")
    assert schedule_routes._pending_schedule_ids() == set()


def test_pending_schedule_ids_ignores_dismissed(tmp_path, monkeypatch):
    """忽略（dismiss）也不算还在等用户，同样要摘掉提醒。"""
    from tlb_agent.core.agent_schedule import routes as schedule_routes
    from tlb_agent.core.inbox import store as inbox_store_mod

    box = inbox_store_mod.InboxStore(tmp_path / "inbox.db")
    monkeypatch.setattr(inbox_store_mod, "get_inbox_store", lambda: box)

    item = box.add(
        kind="action",
        source="schedule",
        ref_id="sch_y",
        title="等你确认",
        detail={"schedule_id": "sch_y", "run_id": "run_y"},
    )
    box.dismiss(item["id"])
    assert schedule_routes._pending_schedule_ids() == set()



# ---------- 过期结算与宽限 ----------

def _move_to(store: AgentScheduleStore, schedule: dict, fire: float,
             width: float | None) -> None:
    """把一条已创建的日程挪到过去的某个时刻，用于构造「错过」场景。"""
    store.advance_occurrence(
        schedule["id"], not_before=fire,
        not_after=(fire + width) if width is not None else None,
        next_fire_at=fire,
    )


def test_expired_once_task_marked_missed(store):
    """窗口过太久的一次性任务：标 missed，不能静默卡在 active。"""
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=now + 120))
    _move_to(store, schedule, now - 3 * 86400, width=60)

    asyncio.run(AgentScheduleRuntime(store=store).tick())

    after = store.get(schedule["id"])
    assert after["status"] == "missed"
    assert after["next_fire_at"] is None
    assert [r["status"] for r in store.list_runs(schedule["id"])] == ["missed"]


def test_missed_recurring_merges_into_one_record(store):
    """关三天再打开：只留一条汇总，不逐次补跑三轮。"""
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=None,
        recurrence={"freq": "daily"}))
    store.set_next_fire(schedule["id"], now - 3 * 86400)

    asyncio.run(AgentScheduleRuntime(store=store).tick())

    after = store.get(schedule["id"])
    assert after["status"] == "active"
    assert after["next_fire_at"] > now
    runs = store.list_runs(schedule["id"])
    assert [r["status"] for r in runs] == ["missed"]
    assert "次未执行" in runs[0]["summary"]


def test_grace_window_still_runs_late(store):
    """刚过窗口 30 分钟、仍在宽限内：照常补跑并标 late。"""
    from tlb_agent.core.agent_schedule.runtime import GRACE_SECONDS

    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=now + 120))
    fire = now - 30 * 60
    _move_to(store, schedule, fire, width=60)

    # 宽限没接线时它压根不会被选中
    assert schedule["id"] not in {s["id"] for s in store.due_candidates(now)}
    assert schedule["id"] in {
        s["id"] for s in store.due_candidates(now, window_grace=GRACE_SECONDS)
    }

    runtime = AgentScheduleRuntime(store=store)

    async def fake_task(schedule_, run_id, late):  # 不真调模型
        store.finish_run(
            run_id, status="late" if late else "success", outcome="done", summary="ok",
        )

    async def run() -> None:
        runtime._execute_task = fake_task  # type: ignore[method-assign]
        await runtime.tick()
        await asyncio.sleep(0.2)

    asyncio.run(run())
    assert [r["status"] for r in store.list_runs(schedule["id"])] == ["late"]
    assert store.get(schedule["id"])["status"] == "done"



def test_expired_recurrence_exhausted_marks_done(store):
    """循环规则次数已用尽：终态是 done，不该误标 missed。"""
    now = time.time()
    schedule = store.create(fields=make_fields(
        store, not_before=now + 60, not_after=None,
        recurrence={"freq": "daily", "count": 1}))
    store.set_next_fire(schedule["id"], now - 3 * 86400)
    with store._connect() as conn:  # 模拟这条已经跑满次数
        conn.execute(
            "UPDATE agent_schedules SET run_count=1 WHERE id=?", (schedule["id"],),
        )

    asyncio.run(AgentScheduleRuntime(store=store).tick())

    assert store.get(schedule["id"])["status"] == "done"
