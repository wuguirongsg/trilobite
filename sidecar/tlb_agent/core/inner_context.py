"""B（内在智能体）决策上下文滚动压缩。

问题：B 的决策上下文 = 系统提示词 + 历史全部「B 决策 + A 回传叙述」。随着 cycle
线性增长，长跑后必然膨胀，既推高成本也会稀释近期信息。本模块把「最老的一批
cycle」折叠成一条结构化摘要，近期若干轮保留原文，从而给 B 的上下文设上限。

设计取舍（刻意保持最小）：
- 只作用于 B：A 每轮是独立短命上下文，不受影响；压缩器不改 A 侧行为。
- 结构化摘要：阶段性结论 / 关键决策 / 未决问题三段，比原文短。
- 第一版不做回查：压缩即丢弃原始逐轮文本，摘要中不承诺可检索回原始事件。
- 协议不变：只改变喂给 B 的 user 文本，不改 B 的 next_instruction / terminate 契约。
- 摘要用主模型生成：低频触发；失败时退化为规则化拼接，绝不因压缩失败而中断循环。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger("tlb_agent.inner_context")

DEFAULT_COMPACT_THRESHOLD_TOKENS = 10_000
DEFAULT_RECENT_WINDOW = 4
DEFAULT_COMPACT_BATCH = 4

_SUMMARY_SYSTEM = """你是内在智能体（B）的上下文压缩器。把下面若干轮已经结束的
「B 决策 / A 执行结果」压缩成一条**结构化历史摘要**，供 B 在后续轮次继续工作时参考。

严格要求：
1. 只保留对「继续推进当前目标」有用的信息，不要复述过程细节。
2. 输出三个小节，标题固定为：阶段性结论 / 关键决策 / 未决问题。
3. 未决问题写「还不知道什么、还差什么证据」；没有就写「无」。
4. 总长度必须显著短于原文，不得引入原文没有的事实。
5. 不要输出任何前言、后语或代码块围栏，直接输出三个小节。"""


def estimate_tokens(text: str) -> int:
    """粗粒度 token 估算：ASCII 约 4 字符/token，非 ASCII 约 1.5 字符/token。

    只用于判断是否触发压缩，不要求精确；偏保守（宁可高估）以避免漏压。
    """
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    other_chars = len(text) - ascii_chars
    return int(ascii_chars / 4) + int(other_chars / 1.5)


@dataclass
class CycleRecord:
    """一轮已结束 cycle 的最小记录：B 的决策文本 + A 的回传叙述。"""

    cycle_no: int
    b_decision: str = ""
    a_narrative: str = ""


@dataclass
class CompactedHistory:
    """压缩后的 B 上下文片段。"""

    summary: str = ""
    recent: list[CycleRecord] = field(default_factory=list)
    compacted_upto: int = 0

    def render(self) -> str:
        """把压缩结果渲染成喂给 B 的一段文本（无内容时返回空串）。"""
        blocks: list[str] = []
        if self.summary.strip():
            blocks.append(f"【历史摘要（早期轮次已压缩）】\n{self.summary.strip()}")
        for rec in self.recent:
            seg = [f"【第 {rec.cycle_no} 轮】"]
            if rec.b_decision.strip():
                seg.append(f"B 决策：{rec.b_decision.strip()}")
            if rec.a_narrative.strip():
                seg.append(f"A 回传：{rec.a_narrative.strip()}")
            blocks.append("\n".join(seg))
        return "\n\n".join(blocks)


class BContextCompactor:
    """B 上下文压缩器：有状态地累积 cycle，超过阈值时折叠最老的一批。"""

    def __init__(
        self,
        *,
        invoke_text=None,
        threshold_tokens: int = DEFAULT_COMPACT_THRESHOLD_TOKENS,
        recent_window: int = DEFAULT_RECENT_WINDOW,
        compact_batch: int = DEFAULT_COMPACT_BATCH,
    ) -> None:
        # invoke_text(system, user) -> str：注入的文本生成回调（测试可 mock）。
        self._invoke_text = invoke_text
        self.threshold_tokens = max(1, int(threshold_tokens))
        self.recent_window = max(0, int(recent_window))
        self.compact_batch = max(1, int(compact_batch))
        self._summary: str = ""
        self._compacted_upto: int = 0
        self._pending: list[CycleRecord] = []

    @property
    def summary(self) -> str:
        return self._summary

    def snapshot(self) -> CompactedHistory:
        """当前压缩视图：摘要 + 保留原文的近期轮。"""
        return CompactedHistory(
            summary=self._summary,
            recent=list(self._pending),
            compacted_upto=self._compacted_upto,
        )

    def current_tokens(self) -> int:
        """估算「若把当前摘要 + 全部待读轮喂给 B」的 token 量。"""
        return estimate_tokens(self.snapshot().render())

    def add(self, rec: CycleRecord) -> None:
        """登记一轮已结束的 cycle（在 B 下一轮决策之前调用）。"""
        self._pending.append(rec)

    async def maybe_compact(self) -> bool:
        """超过阈值则折叠最老的一批轮。返回是否发生了折叠。"""
        if self.current_tokens() <= self.threshold_tokens:
            return False
        # 至少要能留下 recent_window 轮，否则不折叠（避免把上下文榨干）。
        foldable = len(self._pending) - self.recent_window
        if foldable <= 0:
            return False
        batch = min(foldable, max(self.compact_batch, foldable))
        oldest = self._pending[:batch]
        rest = self._pending[batch:]
        self._summary = await self._summarize(oldest, self._summary)
        self._compacted_upto = oldest[-1].cycle_no
        self._pending = rest
        logger.info(
            "inner b context compacted",
            extra={
                "compacted_cycles": batch,
                "compacted_upto": self._compacted_upto,
                "remaining_cycles": len(rest),
            },
        )
        return True

    async def _summarize(self, batch: list[CycleRecord], prior: str) -> str:
        """把一批 cycle（及已有摘要）压成一条新的结构化摘要。

        任何失败都退化为规则化拼接：压缩是优化，不得中断循环。
        """
        raw = self._render_records(batch)
        if self._invoke_text is None:
            return self._fallback(batch, prior)
        user_parts: list[str] = []
        if prior.strip():
            user_parts.append(f"【已有历史摘要，请在此基础上增量更新】\n{prior.strip()}")
        user_parts.append(f"【本轮新折叠的若干轮原文】\n{raw}")
        user = "\n\n".join(user_parts)
        try:
            out = await self._invoke_text(_SUMMARY_SYSTEM, user)
            text = (out or "").strip()
            if text:
                return text
        except Exception as exc:  # noqa: BLE001 - 压缩失败不得致命
            logger.warning("inner b context summarize failed: %s", exc)
        return self._fallback(batch, prior)

    @staticmethod
    def _render_records(batch: list[CycleRecord]) -> str:
        lines: list[str] = []
        for rec in batch:
            lines.append(f"第 {rec.cycle_no} 轮：")
            if rec.b_decision.strip():
                lines.append(f"  B 决策：{rec.b_decision.strip()}")
            if rec.a_narrative.strip():
                lines.append(f"  A 回传：{rec.a_narrative.strip()}")
        return "\n".join(lines)

    @staticmethod
    def _fallback(batch: list[CycleRecord], prior: str) -> str:
        """摘要模型不可用时的规则化兜底：保留决策原文的关键行，明确标注为压缩。"""
        kept: list[str] = []
        if prior.strip():
            kept.append(prior.strip())
        for rec in batch:
            first = (rec.b_decision.strip().splitlines() or [""])[0][:120]
            kept.append(f"- 第 {rec.cycle_no} 轮：{first or '（无决策文本）'}")
        return (
            "【阶段性结论】（早期轮次已压缩，以下为保留要点）\n"
            + "\n".join(kept)
            + "\n【未决问题】继续推进时需重新确认早期细节（压缩后不再保留原文）。"
        )
