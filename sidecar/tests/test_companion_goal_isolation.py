"""一个目标出问题，不能拖住所有目标。

原来的病灶在 tick 层：准入判断内联在循环里，任一目标在读表/配额/节点上抛异常
（任务行已被删、表结构缺列、节点被清理）都会打断整轮准入；异常再经 tick 冒到
CompanionAutonomyController._loop，把 B 的全局退避推到 600 秒——期间所有其他目标
的到期检查、A 完成收尾、待派任务一起停摆。这正是「一个目标拖全体」的成因，
而 fail() 里按节点计的退避本来就已经是隔离的。

这里守两件事：
1. 坏目标的异常不会让好目标丢掉本轮准入（reconcile 同理）；
2. tick 本身不再因为单目标异常而整体抛出（那才是全局退避的触发点）。
"""
from __future__ import annotations

import asyncio

import pytest

from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_messages import CompanionMessageStore


def _controller(path):
    ctrl = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    default = ctrl.goal_runtime.store.goal(DEFAULT_GOAL_ID)
    if default["status"] == "paused":
        ctrl.goal_runtime.store.control(DEFAULT_GOAL_ID, default["version"], "resume")
    return ctrl


def _install_cycle(monkeypatch, ctrl, seen):
    """记录哪些目标真的拿到了认知槽，但不做真实模型调用。"""
    async def cycle(goal, node, observations):
        seen.append(goal["goal_id"])
        ctrl.goal_runtime.store.defer(goal["goal_id"], "本轮已处理", delay=0, stage="execute")
    monkeypatch.setattr(ctrl.goal_runtime, "submit_cycle", cycle)


def test_broken_goal_does_not_block_other_goal_admission(monkeypatch, tmp_path):
    """坏目标在准入时抛异常，好目标仍要拿到本轮认知槽。"""
    ctrl = _controller(tmp_path / "runs.db")
    store = ctrl.goal_runtime.store
    bad = store.save_user(start_enabled=True, statement="坏目标", success_signal="应当完成")
    good = store.save_user(start_enabled=True, statement="好目标", success_signal="应当完成")

    real_nodes = store.nodes

    def nodes(goal_id, **kwargs):
        if goal_id == bad["goal_id"]:
            raise RuntimeError("companion_goal_nodes 行已损坏")
        return real_nodes(goal_id, **kwargs)

    monkeypatch.setattr(store, "nodes", nodes)
    seen = []
    _install_cycle(monkeypatch, ctrl, seen)

    # 坏目标排在前面时最容易验证「不中断」：它先抛，后面还得继续。
    for _ in range(4):
        asyncio.run(ctrl.tick())

    assert good["goal_id"] in seen, "好目标不应该被坏目标的异常挡住"
    assert bad["goal_id"] not in seen, "坏目标自己进不来，但不能连累别人"


def test_broken_goal_reconcile_does_not_stop_other_goals(monkeypatch, tmp_path):
    """reconcile 里单个目标抛异常，其他目标照常收尾。"""
    ctrl = _controller(tmp_path / "runs.db")
    runtime = ctrl.goal_runtime
    bad = runtime.store.save_user(start_enabled=True, statement="坏目标", success_signal="完成")
    good = runtime.store.save_user(start_enabled=True, statement="好目标", success_signal="完成")

    handled = []

    def reconcile_goal(goal):
        if goal["goal_id"] == bad["goal_id"]:
            raise RuntimeError("任务行已被删除")
        handled.append(goal["goal_id"])

    monkeypatch.setattr(runtime, "_reconcile_goal", reconcile_goal)

    runtime.reconcile()  # 不应抛出

    assert good["goal_id"] in handled, "坏目标异常不能中断其他目标的 reconcile"


def test_tick_does_not_raise_when_one_goal_submit_fails(monkeypatch, tmp_path):
    """提交阶段失败只影响该目标：tick 不抛，_loop 就不会把全局退避推到 600s。"""
    ctrl = _controller(tmp_path / "runs.db")
    store = ctrl.goal_runtime.store
    goal = store.save_user(start_enabled=True, statement="会失败的目标", success_signal="完成")

    async def boom(goal_row, node, observations):
        raise RuntimeError("goal_run_not_created")

    monkeypatch.setattr(ctrl.goal_runtime, "submit_cycle", boom)

    for _ in range(3):
        asyncio.run(ctrl.tick())  # 不应抛出

    after = store.goal(goal["goal_id"])
    assert after["next_wake_at"] is not None, "失败后要安排重试，而不是卡住不醒"
    import time
    assert after["next_wake_at"] - time.time() <= 65, "应在短退避后重试，不能拖到 600s"


def test_loop_backoff_still_recovers(monkeypatch, tmp_path):
    """tick 真整体失败时，全局退避仍然存在——隔离不等于取消兜底。"""
    ctrl = _controller(tmp_path / "runs.db")
    calls = {"n": 0}

    async def failing_tick():
        calls["n"] += 1
        raise RuntimeError("整轮调度失败")

    monkeypatch.setattr(ctrl, "tick", failing_tick)

    async def exercise():
        task = asyncio.create_task(ctrl._loop())
        for _ in range(50):
            await asyncio.sleep(0.01)
            if calls["n"] >= 1:
                break
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(exercise())
    assert calls["n"] >= 1, "整轮失败仍要被记录并重试"
