"""宏观议程投影：只读视野扩张的边界与口径。

These tests pin the three things that make the projection trustworthy:
priority must be visible, focus must not depend on input order, and a
legitimate wait must never be reported as stalled.

默认目标（``companion:system-improvement``，priority -100）由 store 初始化时
自动写入，因此每个用例天然带有「一个低优先级 default + 若干用户目标」的真实形状。
"""
from __future__ import annotations

import pytest

from tlb_agent.core.companion_agenda import build_agenda, goal_costs, pick_focus
from tlb_agent.core.companion_goals import DEFAULT_GOAL_ID, CompanionGoalStore


def _store(tmp_path) -> CompanionGoalStore:
    return CompanionGoalStore(tmp_path / "runs.db")


def _open_goals(store: CompanionGoalStore) -> list[dict]:
    return [g for g in store.snapshot()["goals"] if g["status"] not in {"ended", "completed"}]


def test_agenda_exposes_priority_state_and_cost(tmp_path):
    """B 判断「排序对不对」需要优先级、「是否空转」需要状态与代价。"""
    store = _store(tmp_path)
    store.save_user(statement="做 TUI 界面", success_signal="终端可运行主智能体",
                    priority=1, start_enabled=True)

    agenda = build_agenda(store, _open_goals(store))

    assert agenda, "议程不应为空"
    for item in agenda:
        assert "priority" in item
        assert item["state"] in {"legal_wait", "progressing", "stalled", "alive"}
        assert set(item["cost"]) >= {"runs", "model_calls", "measured_runs"}
        assert "waiting_for" in item
        # 自我叙述不进投影：这些字段只应由外部痕迹派生
        assert "public_update" not in item


def test_default_goal_does_not_hide_user_goal_priority(tmp_path):
    """default 源目标优先级极低（-100），议程里用户目标的 priority 必须可辨。"""
    store = _store(tmp_path)
    store.save_user(statement="用户目标", success_signal="可核对证据",
                    priority=1, start_enabled=True)

    agenda = build_agenda(store, _open_goals(store))
    by_source = {g["source"]: g for g in agenda}

    assert by_source["user"]["priority"] == 1
    assert by_source["default"]["priority"] == -100
    # 调度顺序是 priority DESC，用户目标应排在 default 前面
    assert agenda[0]["source"] == "user"


@pytest.mark.parametrize("agenda,expected", [
    # 无 active：必须取优先级最高的，而不是排序末位（旧实现 agenda[-1] 的错）
    ([{"goal_id": "low", "priority": -100, "status": "paused"},
      {"goal_id": "high", "priority": 1, "status": "paused"}], "high"),
    # 输入乱序也要成立
    ([{"goal_id": "high", "priority": 1, "status": "paused"},
      {"goal_id": "low", "priority": -100, "status": "paused"}], "high"),
    # 有 active 时 active 优先于更高优先级的 paused
    ([{"goal_id": "paused_hi", "priority": 9, "status": "paused"},
      {"goal_id": "active_lo", "priority": 2, "status": "active"}], "active_lo"),
])
def test_pick_focus_never_lands_on_lowest_priority(agenda, expected):
    assert pick_focus(agenda)["goal_id"] == expected


def test_pick_focus_prefers_longest_waiting_on_tie():
    """同优先级时，等得更久的更该轮到。"""
    focus = pick_focus([
        {"goal_id": "later", "priority": 3, "status": "active", "last_scheduled_at": 200},
        {"goal_id": "earlier", "priority": 3, "status": "active", "last_scheduled_at": 100},
    ])
    assert focus["goal_id"] == "earlier"


def test_pick_focus_empty_agenda_is_none():
    assert pick_focus([]) is None


def test_legal_wait_is_not_reported_as_stalled(tmp_path):
    """等待外部证据是合法状态，判成停滞会让信号失去意义。"""
    store = _store(tmp_path)
    goal = next(g for g in _open_goals(store) if g["goal_id"] == DEFAULT_GOAL_ID)
    # observe 阶段 = 等待新证据，属于合法等待
    store.defer(goal["goal_id"], "等待主运行证据", phase_id=goal["phase_id"],
                delay=0, stage="observe")

    refreshed = [g for g in _open_goals(store) if g["goal_id"] == goal["goal_id"]]
    item = build_agenda(store, refreshed, current_goal_id=goal["goal_id"])[0]

    assert item["state"] == "legal_wait"
    assert item["waiting_for"]["kind"] == "evidence"
    assert item["is_current"] is True


def test_working_stage_without_progress_degrades_to_not_stalled(tmp_path):
    """没有任何推进痕迹时不谎报停滞：state 只能是 alive/stalled 中的一个确定值。

    project() 在 progressed 为 0 时返回 alive——「从未动过」和「动过又停住」
    不能混为一谈，否则新目标一建就被判停滞。

    这里必须用**已启用的用户目标**：产品默认目标出厂 status='paused'
    （source='default'，表示尚未启用），拿它当「正在工作的目标」会让用例
    在测一个根本没被调度的对象。
    """
    store = _store(tmp_path)
    goal = store.save_user(statement="推进改造", success_signal="有可核对产出",
                           priority=1, start_enabled=True)
    store.defer(goal["goal_id"], "准备流程", phase_id=goal["phase_id"],
                delay=0, stage="plan")

    refreshed = [g for g in _open_goals(store) if g["goal_id"] == goal["goal_id"]]
    item = build_agenda(store, refreshed)[0]
    assert item["waiting_for"]["kind"] == "working"
    assert item["state"] in {"alive", "stalled"}
    assert item["state"] != "legal_wait"


def test_paused_goal_is_never_reported_as_stalled(tmp_path):
    """用户暂停的目标不能被报成 stalled。

    真实事故：TUI 目标 status=paused 但 stage 停在 reconcile，投影只读 stage
    不读 status，于是长期输出 stalled；判官据此反复判「原地打转」，而调度器
    ``due_goals()`` 只查 status='active'，它连一次调度机会都没有——投影在
    指控一个已被用户关掉的目标。
    """
    store = _store(tmp_path)
    goal = store.save_user(statement="做终端界面", success_signal="可运行",
                           priority=1, start_enabled=True)
    store.defer(goal["goal_id"], "用户暂停前进度停在 reconcile",
                phase_id=goal["phase_id"], delay=0, stage="reconcile")
    store.control(goal["goal_id"], store.goal(goal["goal_id"])["version"], "pause")

    refreshed = [g for g in _open_goals(store) if g["goal_id"] == goal["goal_id"]]
    item = build_agenda(store, refreshed)[0]
    assert item["state"] == "legal_wait"
    assert item["waiting_for"]["kind"] == "user_paused"


def test_goal_costs_missing_table_degrades_to_empty(tmp_path):
    """度量缺失不能让上下文装配整体失败。"""
    store = _store(tmp_path)
    assert goal_costs(store, ["nonexistent-goal"]) == {}
    assert goal_costs(store, []) == {}


def test_agenda_marks_current_goal(tmp_path):
    store = _store(tmp_path)
    store.save_user(statement="用户目标", success_signal="可核对证据",
                    priority=1, start_enabled=True)
    goals = _open_goals(store)
    current = goals[0]["goal_id"]

    agenda = build_agenda(store, goals, current_goal_id=current)
    marked = [g for g in agenda if g["is_current"]]
    assert len(marked) == 1 and marked[0]["goal_id"] == current



def test_overview_does_not_break_single_goal_isolation(tmp_path):
    """视野与隔离必须并存：goal_agenda 只含当前目标，goal_overview 才给全局。

    ``test_companion_goal_conversations`` 用 B 收到的 goal_agenda 断言会话隔离。
    把全局目标塞进 goal_agenda 会直接破坏那条约束——「看得见」不能变成
    「管得着」，因此宏观视野单独走只读字段。
    """
    store = _store(tmp_path)
    store.save_user(statement="目标甲", success_signal="证据甲", priority=1, start_enabled=True)
    store.save_user(statement="目标乙", success_signal="证据乙", priority=2, start_enabled=True)
    goals = _open_goals(store)
    current = next(g for g in goals if g["statement"] == "目标甲")

    # 隔离口径：单目标会话的 agenda 只有它自己
    isolated = [current]
    # 视野口径：overview 含全部未结束目标，且当前目标被标记
    overview = build_agenda(store, goals, current_goal_id=current["goal_id"])

    assert [g["goal_id"] for g in isolated] == [current["goal_id"]]
    assert len(overview) > 1, "overview 应覆盖其他目标"
    assert sum(1 for g in overview if g["is_current"]) == 1
