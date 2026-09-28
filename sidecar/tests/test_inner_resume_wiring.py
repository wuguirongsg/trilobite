"""续跑接线契约（REQ-58）单测。

覆盖三件事：
1. InnerLoopHandle 的续跑字段默认值（全新启动时不得携带父摘要）；
2. 「首轮兜底注入恰好一次」的契约——consumed 之后任何轮次都不再注入，
   同时 cycle_no>1 也不注入（检查不丢、也不重复注入）；
3. 续跑相关事件常量存在（前端/账本依赖这些 type 字符串）。
"""

from __future__ import annotations

from tlb_agent.core.inner_agent import (
    B_PARENT_CONTEXT_INJECTED,
    InnerLoopHandle,
)


def _should_inject(handle, cycle_no: int) -> bool:
    """复刻 controller 里的兜底判定条件（纯函数化，便于锁契约）。

    与 inner_agent.run_loop 中首轮兜底块保持一致：仅当存在父摘要、
    尚未消费、且处于首轮时才注入。
    """
    return bool(handle.parent_summary) and not handle.parent_summary_consumed and cycle_no == 1


def test_handle_defaults_are_fresh_start():
    h = InnerLoopHandle(
        conversation_id="companion:primary",
        run_id="run-new",
        b_session_id="companion:primary:b",
        a_session_id="companion:primary:a",
    )
    assert h.parent_summary == ""
    assert h.parent_run_id == ""
    assert h.parent_summary_consumed is False
    # 全新启动不应触发任何兜底注入
    assert _should_inject(h, 1) is False


def test_resume_handle_injects_on_first_cycle_only():
    h = InnerLoopHandle(
        conversation_id="companion:primary",
        run_id="run-child",
        b_session_id="companion:primary:b",
        a_session_id="companion:primary:a",
        parent_run_id="run-parent",
        parent_summary="【上一次自驱循环的进度（父 run）】...",
    )
    # 首轮：应注入（B 先读旧账）
    assert _should_inject(h, 1) is True
    # 非首轮：即使未消费也不注入（避免中途重复灌摘要）
    assert _should_inject(h, 2) is False
    # 模拟 controller 在首轮注入后置位 consumed
    h.parent_summary_consumed = True
    assert _should_inject(h, 1) is False


def test_parent_context_event_type_stable():
    # 前端与账本按此字符串消费续跑注入事件，改动属破坏性接口变更
    assert B_PARENT_CONTEXT_INJECTED == "inner_b_parent_context_injected"


def test_handle_carries_parent_run_id_for_traceability():
    h = InnerLoopHandle(
        conversation_id="companion:primary",
        run_id="run-child",
        b_session_id="b",
        a_session_id="a",
        parent_run_id="run-parent",
        parent_summary="摘要",
    )
    assert h.parent_run_id == "run-parent"
    assert h.parent_summary == "摘要"
