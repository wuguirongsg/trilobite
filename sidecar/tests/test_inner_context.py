"""B 侧上下文压缩（REQ-56）单测。

覆盖：阈值触发、近期窗口保留、摘要不比原文长、失败兜底不致命、
以及「N 轮后上下文不随 cycle 线性增长」的核心诉求。

沿用项目惯例：不依赖 pytest-asyncio，用 asyncio.run 驱动异步用例。
"""

from __future__ import annotations

import asyncio

from tlb_agent.core.inner_context import (
    BContextCompactor,
    CycleRecord,
    estimate_tokens,
)


def _rec(n: int, decision: str, narrative: str) -> CycleRecord:
    return CycleRecord(cycle_no=n, b_decision=decision, a_narrative=narrative)


async def _noop_summary(system: str, user: str) -> str:
    return "【阶段性结论】已推进若干轮。\n【关键决策】保持只读侦察。\n【未决问题】无"


def test_estimate_tokens_is_positive_and_monotonic():
    assert estimate_tokens("") == 0
    short = estimate_tokens("hello world")
    long = estimate_tokens("hello world" * 100)
    assert 0 < short < long


def test_no_compaction_below_threshold():
    async def main():
        c = BContextCompactor(invoke_text=_noop_summary, threshold_tokens=100_000)
        for i in range(1, 4):
            c.add(_rec(i, f"指令{i}", f"结果{i}" * 5))
        assert await c.maybe_compact() is False
        assert c.snapshot().compacted_upto == 0
        assert len(c.snapshot().recent) == 3

    asyncio.run(main())


def test_compaction_keeps_recent_window_and_summarizes_oldest():
    async def main():
        c = BContextCompactor(
            invoke_text=_noop_summary, threshold_tokens=10, recent_window=2
        )
        for i in range(1, 7):
            c.add(_rec(i, f"指令{i}" * 20, f"结果{i}" * 20))
        assert await c.maybe_compact() is True
        snap = c.snapshot()
        assert snap.summary.strip() != ""
        assert snap.compacted_upto > 0
        assert len(snap.recent) <= 2
        assert "历史摘要" in snap.render()

    asyncio.run(main())


def test_context_bounded_across_many_cycles():
    """核心诉求：压缩后 B 上下文不随 cycle 数线性增长。"""

    async def main():
        c = BContextCompactor(
            invoke_text=_noop_summary, threshold_tokens=200, recent_window=2
        )
        for i in range(1, 61):
            c.add(_rec(i, "决策" * 30, "结果" * 30))
            await c.maybe_compact()
        # 跑 60 轮后，待读上下文仍被压在阈值量级附近，而非 60 轮线性累加
        assert c.current_tokens() < 200 * 8
        assert len(c.snapshot().recent) <= 2 + c.compact_batch

    asyncio.run(main())


def test_summary_not_longer_than_source():
    """摘要必须显著短于原文（否则压缩无意义）。"""

    async def main():
        async def short_summary(system: str, user: str) -> str:
            return "【阶段性结论】短。\n【关键决策】短。\n【未决问题】无"

        c = BContextCompactor(
            invoke_text=short_summary, threshold_tokens=50, recent_window=1
        )
        big = "很长的执行结果" * 200
        for i in range(1, 6):
            c.add(_rec(i, big, big))
        await c.maybe_compact()
        assert estimate_tokens(c.snapshot().summary) < estimate_tokens(big)

    asyncio.run(main())


def test_summarize_failure_falls_back_without_raising():
    """摘要模型异常不得中断循环：退化为规则化兜底。"""

    async def main():
        async def boom(system: str, user: str) -> str:
            raise RuntimeError("llm down")

        c = BContextCompactor(invoke_text=boom, threshold_tokens=10, recent_window=1)
        for i in range(1, 5):
            c.add(_rec(i, f"指令{i}", f"结果{i}"))
        assert await c.maybe_compact() is True
        assert "阶段性结论" in c.snapshot().summary

    asyncio.run(main())


def test_compactor_without_invoke_text_uses_fallback():
    async def main():
        c = BContextCompactor(invoke_text=None, threshold_tokens=10, recent_window=1)
        for i in range(1, 5):
            c.add(_rec(i, f"决策要点{i}", f"结果{i}"))
        assert await c.maybe_compact() is True
        assert "已压缩" in c.snapshot().summary

    asyncio.run(main())
