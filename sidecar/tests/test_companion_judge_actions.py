"""动作层的边界：只做可反悔动作，碰不到目标定义。

这些测试的价值在于它们锁住的是「判官不能做什么」。放宽白名单是一次无痛
改动，而后果（判官能把终点线往后挪）在运行期几乎看不出来。
"""
from __future__ import annotations

import asyncio

import pytest

from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_judge import (
    JudgeReport,
    JudgeVerdict,
    collect_facts,
    sanitize,
)
from tlb_agent.core.companion_judge_actions import apply_verdicts, recent_actions


def _store(tmp_path) -> CompanionGoalStore:
    return CompanionGoalStore(tmp_path / "runs.db")


def _with_goal(tmp_path):
    store = _store(tmp_path)
    store.save_user(statement="做 TUI 界面", success_signal="终端可运行主智能体",
                    priority=1, start_enabled=True)
    goal = next(g for g in store.snapshot()["goals"] if g["statement"] == "做 TUI 界面")
    facts = collect_facts(store)
    return store, goal, facts


def _verdict(goal_id, action, arg=None, verdict="drifting"):
    return JudgeVerdict(goal_id=goal_id, verdict=verdict, reason="依据成本与停滞",
                        evidence_refs=[f"{goal_id}#cost"], action=action, action_arg=arg)


def test_reprioritize_applies_as_delta(tmp_path):
    """判官只提增量，绝对取值由动作层按当前值算。"""
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="排序有误", verdicts=[_verdict(goal["goal_id"], "reprioritize", 2)])

    asyncio.run(apply_verdicts(store, report, facts, report_id="r1"))

    after = store.goal(goal["goal_id"])
    assert after["priority"] == goal["priority"] + 2
    assert after["statement"] == goal["statement"], "判官不得改目标声明"
    assert after["success_signal"] == goal["success_signal"], "判官不得改验收信号"
    assert after["phase_id"] == goal["phase_id"], "改优先级不该归档 phase"
    assert after["version"] == goal["version"] + 1


def test_reprioritize_cannot_overtake_user_goals(tmp_path):
    """产品默认目标不得被顶到用户目标之上。

    真实踩过：判官把 -100 的默认目标设成 10，压过用户目标 priority=1，
    焦点随之切走。动作「成功」了，从执行结果上完全看不出异常。
    """
    from tlb_agent.core.companion_goals import DEFAULT_GOAL_ID

    store, goal, facts = _with_goal(tmp_path)
    default = store.goal(DEFAULT_GOAL_ID)
    assert default["priority"] < goal["priority"]
    facts = collect_facts(store)
    report = JudgeReport(overall="想提默认目标", verdicts=[
        _verdict(DEFAULT_GOAL_ID, "reprioritize", 3),
    ])

    out = asyncio.run(apply_verdicts(store, report, facts, report_id="r8"))

    assert out[0]["status"] == "skipped"
    assert store.goal(DEFAULT_GOAL_ID)["priority"] == default["priority"]


def test_reprioritize_delta_is_bounded(tmp_path):
    """一次判决最多动 3，防止微小事实差异引来大幅重排。"""
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="狂想", verdicts=[_verdict(goal["goal_id"], "reprioritize", 999)])
    cleaned = sanitize(report, facts)

    assert cleaned.verdicts[0].action_arg == 3


def test_reprioritize_rejects_out_of_range(tmp_path):
    store, goal, facts = _with_goal(tmp_path)
    with pytest.raises(ValueError):
        store.set_priority(goal["goal_id"], 9999, "越界")
    # 产品默认目标长期用 -100，必须能设回去
    assert store.set_priority(goal["goal_id"], -100, "边界可用")["priority"] == -100


def test_reprioritize_respects_version_gate(tmp_path):
    """读事实与落动作之间目标被用户改过 → 拒绝，不用旧判断覆盖新状态。"""
    store, goal, facts = _with_goal(tmp_path)
    with pytest.raises(ValueError):
        store.set_priority(goal["goal_id"], 5, "过期", expected_version=goal["version"] + 7)


def test_pause_is_reversible_and_recorded(tmp_path):
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="卡住", verdicts=[_verdict(goal["goal_id"], "pause_goal")])

    out = asyncio.run(apply_verdicts(store, report, facts, report_id="r2"))

    assert store.goal(goal["goal_id"])["status"] == "paused"
    assert out[0]["status"] == "applied"
    # 可反悔：用户能再恢复
    current = store.goal(goal["goal_id"])
    store.control(current["goal_id"], current["version"], "resume")
    assert store.goal(goal["goal_id"])["status"] == "active"


def test_definition_changes_never_execute(tmp_path):
    """模型若硬要改验收信号，落成 pending_approval，绝不执行。"""
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="想改标准", verdicts=[
        JudgeVerdict(goal_id=goal["goal_id"], verdict="drifting", reason="标准太松",
                     evidence_refs=[f"{goal['goal_id']}#state"],
                     action="edit_success_signal"),
    ])
    # 注意：sanitize 会先降级为 none；直接测 apply 的保险丝仍然必要
    out = asyncio.run(apply_verdicts(store, report, facts, report_id="r3"))

    assert store.goal(goal["goal_id"])["success_signal"] == goal["success_signal"]
    assert out[0]["status"] == "pending_approval"


def test_flag_drift_does_not_change_state(tmp_path):
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="偏了", verdicts=[_verdict(goal["goal_id"], "flag_drift")])

    asyncio.run(apply_verdicts(store, report, facts, report_id="r4"))

    after = store.goal(goal["goal_id"])
    assert after["stage"] == goal["stage"]
    assert after["status"] == goal["status"]
    with store.connect() as conn:
        kinds = [r["kind"] for r in conn.execute(
            "SELECT kind FROM companion_goal_events WHERE goal_id=?", (goal["goal_id"],))]
    assert "judge_flag_drift" in kinds


def test_judge_never_touches_user_paused_goal(tmp_path):
    """用户显式暂停的目标不归判官管：再 pause 一次会把「谁停的」搞混。

    真实运行里判官干过这事：对用户已暂停的 TUI 目标建议 pause_goal。
    动作本身幂等、看不出坏处，但会让「用户停的」和「系统停的」无法区分，
    之后没人说得清该由谁来恢复。
    """
    store, goal, facts = _with_goal(tmp_path)
    store.control(goal["goal_id"], goal["version"], "pause")
    paused = store.goal(goal["goal_id"])
    facts = collect_facts(store)
    report = JudgeReport(overall="想再停一次", verdicts=[
        _verdict(goal["goal_id"], "pause_goal"),
    ])

    out = asyncio.run(apply_verdicts(store, report, facts, report_id="r7"))

    assert out[0]["status"] == "skipped"
    assert "用户暂停" in out[0]["detail"]
    assert store.goal(goal["goal_id"])["status"] == "paused"
    assert store.goal(goal["goal_id"])["version"] == paused["version"], "不该动用户暂停的目标"



def test_throttle_is_clamped(tmp_path):
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="太频繁", verdicts=[_verdict(goal["goal_id"], "throttle", 999999)])

    out = asyncio.run(apply_verdicts(store, report, facts, report_id="r5"))

    assert out[0]["status"] == "applied"
    assert out[0]["detail"] == "" and out[0]["action"] == "throttle"
    actions = recent_actions(store)
    assert actions[0]["payload"]["seconds"] == 21600


def test_throttle_never_rewrites_user_paused_stage(tmp_path):
    """降速不得把「该动没动」改成「合法等待」。

    真实踩过：throttle 对用户已暂停的目标调用 defer，把 stage 从 stalled
    改成 wait。目标于是从 stalled 变成 legal_wait——判官的动作把自己的触发
    依据抹掉了。动作状态是 applied，从返回值上完全看不出问题。
    """
    store, goal, facts = _with_goal(tmp_path)
    store.control(goal["goal_id"], goal["version"], "pause")
    paused = store.goal(goal["goal_id"])
    facts = collect_facts(store)
    report = JudgeReport(overall="想降速", verdicts=[
        _verdict(goal["goal_id"], "throttle", 1800),
    ])

    out = asyncio.run(apply_verdicts(store, report, facts, report_id="r9"))

    assert out[0]["status"] == "skipped"
    assert "用户暂停" in out[0]["detail"]
    after = store.goal(goal["goal_id"])
    assert after["stage"] == paused["stage"], "不得改写阶段"
    assert after["next_wake_at"] == paused["next_wake_at"], "不得移动唤醒时间"
    assert after["version"] == paused["version"]


def test_action_history_is_queryable(tmp_path):
    store, goal, facts = _with_goal(tmp_path)
    report = JudgeReport(overall="x", verdicts=[_verdict(goal["goal_id"], "flag_drift")])
    asyncio.run(apply_verdicts(store, report, facts, report_id="r6"))

    actions = recent_actions(store)

    assert actions and actions[0]["report_id"] == "r6"
    assert actions[0]["payload"]["evidence"] == [f"{goal['goal_id']}#cost"]
