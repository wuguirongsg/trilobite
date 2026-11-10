"""授权等待的时序缺陷回归（用户点了「始终允许」却被判拒绝）。

历史缺陷：先发 auth_required、后注册等待位。用户响应较快时决定先到达，
resolve_auth 找不到等待位就静默丢弃（端点仍返回 200），Agent 侧等满 120s 超时并被判拒绝。
"""

from __future__ import annotations

import asyncio

from tlb_agent.core import auth_gate


def test_decision_arriving_before_begin_is_not_lost():
    """决定先到（用户点得比等待位建立更快）时，begin 必须立即兑现，而不是丢掉。"""
    assert auth_gate.resolve_auth("race-early", True) is False
    waiter = auth_gate.begin_auth("race-early")
    assert asyncio.run(auth_gate.wait_auth(waiter, "race-early", timeout=1.0)) is True


def test_early_deny_is_also_honoured():
    assert auth_gate.resolve_auth("race-early-deny", False) is False
    waiter = auth_gate.begin_auth("race-early-deny")
    assert asyncio.run(auth_gate.wait_auth(waiter, "race-early-deny", timeout=1.0)) is False


def test_normal_order_allow():
    async def flow() -> bool:
        waiter = auth_gate.begin_auth("race-normal")
        task = asyncio.create_task(auth_gate.wait_auth(waiter, "race-normal", timeout=1.0))
        await asyncio.sleep(0.01)
        assert auth_gate.resolve_auth("race-normal", True) is True
        return await task

    assert asyncio.run(flow()) is True


def test_normal_order_deny():
    async def flow() -> bool:
        waiter = auth_gate.begin_auth("race-normal-deny")
        task = asyncio.create_task(auth_gate.wait_auth(waiter, "race-normal-deny", timeout=1.0))
        await asyncio.sleep(0.01)
        auth_gate.resolve_auth("race-normal-deny", False)
        return await task

    assert asyncio.run(flow()) is False


def test_timeout_still_returns_false():
    async def flow() -> bool:
        waiter = auth_gate.begin_auth("race-timeout")
        return await auth_gate.wait_auth(waiter, "race-timeout", timeout=0.05)

    assert asyncio.run(flow()) is False


def test_pending_is_cleared_after_wait():
    async def flow() -> None:
        waiter = auth_gate.begin_auth("race-clean")
        auth_gate.resolve_auth("race-clean", True)
        await auth_gate.wait_auth(waiter, "race-clean", timeout=1.0)

    asyncio.run(flow())
    assert "race-clean" not in auth_gate._pending
    assert "race-clean" not in auth_gate._decisions



def test_decision_reaches_waiter_even_when_event_wakeup_is_lost():
    """唤醒失效（只写决定表、不 set event）时，轮询仍能读到决定。

    真实症状：策略层记了 user_always、grants 也落盘，工具却报「用户拒绝」。
    等待若只依赖 event 唤醒，这一跳一失效就等满超时；轮询兜底让决定表成为权威来源。
    """

    async def flow():
        waiter = auth_gate.begin_auth("race-lost")
        task = asyncio.create_task(auth_gate.wait_auth(waiter, "race-lost", timeout=2.0))
        await asyncio.sleep(0.05)
        # 只写决定表，不触发 event.set()，模拟唤醒丢失
        auth_gate._decisions["race-lost"] = True
        return await asyncio.wait_for(task, 3.0)

    assert asyncio.run(flow()) is True
