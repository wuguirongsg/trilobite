"""续跑支持：把父 run（及祖先链）的进度摘要成一段可注入 B 的文本。

背景：A/B 自驱循环结束后，进程内 ``InnerLoopHandle`` 即被销毁，历史只剩事件
流水。用户「继续」时若直接以旧目标开新 run，B 会失忆。本模块从账本聚合出
「做到哪一步了」，让 B 在新 run 首轮先读旧账再决策。

设计取舍：
- **只读直接父 run 的全量 + 祖先链的摘要**：避免链式爆炸，也避免把上万条事件
  塞进 B 的上下文。
- **滑动窗口**：只带最近 N 轮决策/结果的要点，更早的折叠为计数与结论。
- **纯函数**：不依赖 LLM，产出确定性文本，便于单测与留证。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 默认带进摘要的最近轮数
DEFAULT_RECENT_CYCLES = 5

_TERMINAL_REASON_LABELS = {
    "goal_reached": "目标达成",
    "no_progress": "连续无进展",
    "abandon": "主动放弃",
    "max_cycles": "达到轮次上限",
    "cancelled": "被用户/系统取消",
    "auth_required": "等待授权而暂停",
    "project_selection_required": "未指定项目",
}


@dataclass
class ParentProgress:
    """一次父 run 的进度摘要。"""

    run_id: str
    goal: str = ""
    status: str = ""
    cycles_completed: int = 0
    desire_statement: str = ""
    success_signal: str = ""
    recent_steps: list[str] = field(default_factory=list)
    stop_reason: str = ""
    last_instruction: str = ""

    def render(self, *, ancestor_note: str = "") -> str:
        """渲染成喂给 B 的一段文本（供首轮取证/兜底注入）。"""
        lines: list[str] = ["【上一次自驱循环的进度（父 run）】"]
        if self.goal:
            lines.append(f"- 当时的初始目标：{self.goal}")
        if self.desire_statement:
            lines.append(f"- B 当时细化的欲望：{self.desire_statement}")
        if self.success_signal:
            lines.append(f"- 满足信号：{self.success_signal}")
        lines.append(f"- 已完成的循环轮次：{self.cycles_completed}")
        if self.recent_steps:
            lines.append("- 最近若干轮的进展：")
            lines.extend(f"    {step}" for step in self.recent_steps)
        if self.last_instruction:
            lines.append(f"- 最后一轮给 A 的指令：{self.last_instruction}")
        lines.append(
            f"- 结束状态：{self.status}"
            + (f"（{self.stop_reason}）" if self.stop_reason else "")
        )
        if ancestor_note:
            lines.append(f"- 更早的祖先链：{ancestor_note}")
        lines.append(
            "请在你开始新一轮工作前，先确认上述进度：已经做到哪一步、哪些结论可用、"
            "还有哪些未决问题，然后据此决定下一步，而不要从头重复已完成的工作。"
        )
        return "\n".join(lines)


def summarize_run_events(
    run_id: str,
    events: list[dict],
    *,
    recent_cycles: int = DEFAULT_RECENT_CYCLES,
) -> ParentProgress:
    """把一次 run 的事件聚合为 ParentProgress（纯函数，确定性输出）。"""
    progress = ParentProgress(run_id=run_id)

    goal = ""
    desire = ""
    success_signal = ""
    cycles = 0
    stop_reason = ""
    last_instruction = ""
    # cycle_no -> (b_instruction, a_narrative_first_line)
    per_cycle: dict[int, dict[str, str]] = {}

    for evt in events:
        etype = str(evt.get("type") or "")
        if etype == "inner_ab_loop_started" and not goal:
            goal = str(evt.get("goal") or "")
        elif etype == "inner_b_goal_received" and not goal:
            goal = str(evt.get("goal") or "")
        elif etype == "inner_b_decision":
            cycle_no = int(evt.get("cycle_no") or 0)
            slot = per_cycle.setdefault(cycle_no, {})
            refl = str(evt.get("reflection") or "").strip()
            instr = str(evt.get("next_instruction") or "").strip()
            if refl:
                slot["b"] = refl.splitlines()[0][:160]
            if instr:
                slot["instr"] = instr[:200]
                last_instruction = instr[:200]
            if not desire and evt.get("desire_statement"):
                desire = str(evt.get("desire_statement") or "")
            if not success_signal and evt.get("success_signal"):
                success_signal = str(evt.get("success_signal") or "")
            cycles = max(cycles, cycle_no)
        elif etype == "inner_a_result_narrated":
            cycle_no = int(evt.get("cycle_no") or 0)
            slot = per_cycle.setdefault(cycle_no, {})
            narrative = str(evt.get("narrative") or "").strip()
            if narrative:
                slot["a"] = narrative.splitlines()[0][:200]
        elif etype == "inner_b_terminated":
            reason = str(evt.get("reason") or evt.get("terminate") or "").strip()
            stop_reason = _TERMINAL_REASON_LABELS.get(reason, reason)
        elif etype == "inner_ab_loop_stopped":
            reason = str(evt.get("reason") or "").strip()
            if reason:
                stop_reason = _TERMINAL_REASON_LABELS.get(reason, reason)
        elif etype == "inner_ab_loop_error":
            reason = str(evt.get("reason") or "").strip()
            if reason:
                stop_reason = _TERMINAL_REASON_LABELS.get(reason, reason)

    # 只保留最近 N 轮的要点
    ordered = sorted(per_cycle.items())
    recent = ordered[-recent_cycles:] if recent_cycles > 0 else []
    steps: list[str] = []
    for cycle_no, slot in recent:
        piece = f"第 {cycle_no} 轮："
        if slot.get("instr"):
            piece += f"B 指令「{slot['instr']}」"
        if slot.get("a"):
            piece += f" → A 结果「{slot['a']}」"
        if not slot.get("instr") and not slot.get("a") and slot.get("b"):
            piece += f"B 思考「{slot['b']}」"
        steps.append(piece)
    if len(ordered) > len(recent) and recent:
        steps.insert(0, f"（更早的 {len(ordered) - len(recent)} 轮已折叠，仅保留近期）")

    progress.goal = goal
    progress.desire_statement = desire
    progress.success_signal = success_signal
    progress.cycles_completed = cycles
    progress.recent_steps = steps
    progress.stop_reason = stop_reason
    progress.last_instruction = last_instruction
    return progress
