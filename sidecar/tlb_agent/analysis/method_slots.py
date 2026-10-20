"""Method slot contracts for conversational deep analysis.

A slot is a *question the method must answer*, not a work step.  Agents may skip
slots — but a skipped slot has to carry a judgeable note.  That is the only
difference between "I checked and it does not apply" and "I forgot to look".

Complexity is decided by the agent itself. Facts and user follow-ups can raise
it afterwards; the only legal downgrade is an explicit user request for brevity.
Keywords are hints about wording — never a gate on entry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

COMPLEXITY_SIMPLE = "simple"
COMPLEXITY_MODERATE = "moderate"
COMPLEXITY_DEEP = "deep"

COMPLEXITY_ORDER: dict[str, int] = {
    COMPLEXITY_SIMPLE: 0,
    COMPLEXITY_MODERATE: 1,
    COMPLEXITY_DEEP: 2,
}

SLOT_DONE = "done"
SLOT_SKIPPED = "skipped"
SLOT_UNTESTED = "untested"
_SLOT_STATUSES = frozenset({SLOT_DONE, SLOT_SKIPPED})

MIN_JUDGEMENT_CHARS = 8
MIN_SKIP_NOTE_CHARS = 8

# 明显敷衍的判据，一律视为未提供判断。
_FILLER_NOTES = frozenset(
    {
        "不适用",
        "无关",
        "略",
        "无",
        "没有",
        "不需要",
        "可忽略",
        "n/a",
        "na",
        "none",
        "skip",
        "skipped",
        "不涉及",
        "略过",
    }
)


@dataclass(frozen=True)
class MethodSlot:
    """One dimension the method must at least consider."""

    id: str
    label: str
    question: str


_SYSTEMS_THINKING: tuple[MethodSlot, ...] = (
    MethodSlot("system_boundary", "系统边界", "这次分析的边界在哪？哪些在系统内、哪些属于外部环境？"),
    MethodSlot("key_factors", "关键因素", "哪几个变量真的在互相影响？其余为什么不重要？"),
    MethodSlot("causal_hypotheses", "竞争性假设", "至少两个能解释同一现象的不同机制分别是什么？"),
    MethodSlot("feedback_or_linear", "反馈还是线性", "这是线性累加，还是存在自我强化的反馈回路？"),
    MethodSlot("possible_delays", "延迟", "从变化发生到结果可见，中间有没有时间差？"),
    MethodSlot("possible_side_effects", "副作用", "局部改善会不会在别处产生代价？"),
    MethodSlot("leverage_point", "杠杆点", "改动哪个点收益最大、代价最小？"),
)

_FIRST_PRINCIPLES: tuple[MethodSlot, ...] = (
    MethodSlot("problem_definition", "问题定义", "真正要解决的问题是什么？当前的问法有没有偷换目标？"),
    MethodSlot("constraints", "真实约束", "哪些约束是物理/成本/时间上的硬约束？"),
    MethodSlot("assumptions_to_test", "待检验的惯例假设", "哪些「大家都这么做」其实是未经检验的假设？"),
    MethodSlot("foundational_facts", "不可再拆的事实", "继续追问到不能再拆，剩下的事实是什么？"),
    MethodSlot("derivation", "重新推导", "从这些事实出发重新推导，会得到什么结论？"),
    MethodSlot("reconstructed_options", "重建选项", "推翻惯例后，可选项变成哪些？"),
)

_CRITICAL_THINKING: tuple[MethodSlot, ...] = (
    MethodSlot("core_claims", "核心论点", "要检验的论点到底是哪一条？"),
    MethodSlot("evidence_quality", "证据质量", "支撑它的证据有多强？是直接证据还是转述？"),
    MethodSlot("reasoning_gaps", "推理缺口", "从证据到论点中间少了哪一步？"),
    MethodSlot("alternative_explanations", "竞争性解释", "还有哪些解释同样能说明这些证据？"),
    MethodSlot("counterarguments", "最强反例", "最强的反驳是什么？它能成立吗？"),
    MethodSlot("confidence", "置信度", "考虑到以上，现在的置信度是多少？"),
    MethodSlot("falsification", "证伪条件", "什么证据出现时，就该放弃这个结论？"),
)

_METHOD_SLOTS: dict[str, tuple[MethodSlot, ...]] = {
    "systems_thinking": _SYSTEMS_THINKING,
    "first_principles": _FIRST_PRINCIPLES,
    "critical_thinking": _CRITICAL_THINKING,
}

# 用户明确要求深分析 → 直接锁 deep 档，模型不得下调。
_DEEP_SIGNALS = (
    "深度分析",
    "根因",
    "系统思考",
    "第一性原理",
    "批判性",
    "证伪",
    "钢人化",
    "复盘",
    "postmortem",
    "root cause",
    "deep analysis",
    "deep-dive",
)

# 取舍类决策问题 → 至少 moderate，避免「要不要保留」被当成简单问答。
_MODERATE_SIGNALS = (
    "评估",
    "权衡",
    "取舍",
    "该不该",
    "要不要",
    "值不值得",
    "保留",
    "方案对比",
    "诊断",
    "为什么",
    "分析",
    "架构",
)

# 用户明示从简：唯一合法的降档通道，优先于任何自动判断。
_SIMPLIFY_SIGNALS = (
    "简单说",
    "简单讲",
    "简单说说",
    "一句话",
    "不用展开",
    "别展开",
    "不用分析",
    "不需要分析",
    "直接说",
    "简短",
    "少废话",
    "tl;dr",
    "just tell me",
)

# 追问是最强的“你刚才判轻了”信号——事后才出现，不参与事前定档。
# 只收“要求更深入”的明确说法：「可是」「真的吗」这类转折/惊讶在任何对话里都常见，
# 收进来会让几乎每次反驳都触发升档，等于把噪音当信号。
_FOLLOWUP_SIGNALS = (
    "再想想",
    "还有别的",
    "还有别的原因",
    "还有其他解释",
    "确定吗",
    "根因呢",
    "但为什么",
    "再深入",
    "深一点",
    "再挖",
)


def slots_for(method: str | None) -> tuple[MethodSlot, ...]:
    """Return the slot contract of a method; unknown method yields no slots."""
    return _METHOD_SLOTS.get((method or "").strip().lower(), ())


def slots_payload(method: str | None) -> list[dict[str, str]]:
    """Serializable slot contract, sent back through tool results."""
    return [
        {"id": slot.id, "label": slot.label, "question": slot.question}
        for slot in slots_for(method)
    ]


def signal_hint(user_text: str) -> str:
    """用户措辞透露的档位**提示**，不再是档位地板。

    历史教训：把关键词当前置门会双向失效——「要不要保留」不含分析词却被漏掉，
    「根因」在排障对话里高频却被误锁成深档。所以这里只给提示，定档权归模型，
    事实回填与用户授权负责纠偏。
    """
    text = (user_text or "").lower()
    if not text:
        return COMPLEXITY_SIMPLE
    if any(signal in text for signal in _DEEP_SIGNALS):
        return COMPLEXITY_DEEP
    if any(signal in text for signal in _MODERATE_SIGNALS):
        return COMPLEXITY_MODERATE
    return COMPLEXITY_SIMPLE


def wants_simplified(user_text: str) -> bool:
    """用户明确要求从简：这是唯一合法的降档通道（外部授权覆盖机器判断）。"""
    text = (user_text or "").lower()
    return bool(text) and any(signal in text for signal in _SIMPLIFY_SIGNALS)


def followup_complexity(user_text: str) -> str | None:
    """用户追问说明上一步判断偏轻——事后信号，不参与事前定档。"""
    text = (user_text or "").lower()
    if not text:
        return None
    return COMPLEXITY_MODERATE if any(s in text for s in _FOLLOWUP_SIGNALS) else None


def resolve_level(
    *,
    declared: str | None = None,
    recorded: str | None = None,
    fact: str | None = None,
    followup: str | None = None,
    simplified: bool = False,
) -> tuple[str, str]:
    """定档并返回 (level, trigger)。

    用户明示从简 → 直接 simple；其余只升不降：事实与追问优先于模型声明，
    模型声明优先于会话已记录档位。
    """
    if simplified:
        return COMPLEXITY_SIMPLE, "user-simplify"
    contributors = (
        ("fact", fact),
        ("followup", followup),
        ("declared", declared),
        ("recorded", recorded),
    )
    level = COMPLEXITY_SIMPLE
    trigger = "default"
    for name, value in contributors:
        resolved = normalize_complexity(value)
        if resolved and COMPLEXITY_ORDER[resolved] > COMPLEXITY_ORDER[level]:
            level, trigger = resolved, name
    return level, trigger


def fact_floor(evidence_tool_calls: int) -> str:
    """Facts can only raise the floor: heavy evidence gathering implies depth."""
    return COMPLEXITY_MODERATE if (evidence_tool_calls or 0) >= 3 else COMPLEXITY_SIMPLE


def normalize_complexity(value: str | None) -> str | None:
    text = (value or "").strip().lower()
    if not text:
        return None
    return text if text in COMPLEXITY_ORDER else None


def max_complexity(*values: str | None) -> str:
    """Pick the highest level; unknown values are ignored (single-direction ratchet)."""
    best = COMPLEXITY_SIMPLE
    for value in values:
        resolved = normalize_complexity(value)
        if resolved and COMPLEXITY_ORDER[resolved] > COMPLEXITY_ORDER[best]:
            best = resolved
    return best


def _is_meaningful(text: str, *, minimum: int) -> bool:
    normalized = " ".join(str(text or "").split()).strip("。.！!，,；;：:").lower()
    if len(normalized) < minimum:
        return False
    return normalized not in _FILLER_NOTES


def parse_slots(raw: Any, method: str | None) -> list[dict[str, str]]:
    """Normalize incoming slot reports; unknown ids are rejected."""
    contract = {slot.id: slot for slot in slots_for(method)}
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("slots 必须是对象列表")
    resolved: dict[str, dict[str, str]] = {}
    for item in raw:
        if isinstance(item, str):
            slot_id, status, note = item.strip(), SLOT_DONE, ""
        elif isinstance(item, dict):
            slot_id = str(item.get("id") or item.get("slot") or "").strip()
            status = str(item.get("status") or SLOT_DONE).strip().lower()
            note = " ".join(
                str(item.get("note") or item.get("summary") or "").split()
            )
        else:
            raise ValueError("slots 每项必须是对象或槽位 id 字符串")
        if slot_id not in contract:
            raise ValueError(
                f"未知槽位 {slot_id}；可用槽位：{', '.join(contract) or '（该方法无槽位）'}"
            )
        if status not in _SLOT_STATUSES:
            raise ValueError("slots.status 只能是 done 或 skipped")
        if status == SLOT_SKIPPED and not note:
            raise ValueError(f"槽位 {slot_id} 标记 skipped 时必须写 note 说明为什么不需要")
        entry = {"id": slot_id, "status": status, "label": contract[slot_id].label}
        if note:
            entry["note"] = note
        resolved[slot_id] = entry
    return list(resolved.values())


def evaluate_coverage(
    *,
    method: str | None,
    slots: list[dict[str, str]],
    objections: list[str],
    judgement: str,
    complexity: str,
) -> dict[str, Any]:
    """Check a checkpoint against its level. Returns problems + missing slot ids."""
    contract = slots_for(method)
    level = normalize_complexity(complexity) or COMPLEXITY_SIMPLE
    reported = {item["id"]: item for item in slots}
    done_ids = [i for i, v in reported.items() if v["status"] == SLOT_DONE]
    skipped_ids = [i for i, v in reported.items() if v["status"] == SLOT_SKIPPED]
    missing = [slot.id for slot in contract if slot.id not in reported]
    problems: list[str] = []

    for slot_id in skipped_ids:
        note = reported[slot_id].get("note") or ""
        if not _is_meaningful(note, minimum=MIN_SKIP_NOTE_CHARS):
            problems.append(
                f"槽位 {slot_id} 标记 skipped，但 note 不是可复核的判断"
                f"（至少 {MIN_SKIP_NOTE_CHARS} 字，且不能是「不适用」这类敷衍）"
            )

    if level == COMPLEXITY_SIMPLE:
        if not _is_meaningful(judgement, minimum=MIN_JUDGEMENT_CHARS):
            problems.append(
                "simple 档必须给 judgement：一句话说明为什么这些问题不需要展开"
                f"（至少 {MIN_JUDGEMENT_CHARS} 字）"
            )
    elif level == COMPLEXITY_MODERATE:
        if len(done_ids) < 2:
            problems.append(f"moderate 档至少要 2 个槽位 done，当前 {len(done_ids)} 个")
        if not objections:
            problems.append("moderate 档至少写 1 条 objections（反例或竞争性解释）")
    else:  # deep
        allowed_skips = 1
        required_done = max(0, len(contract) - allowed_skips)
        if len(done_ids) < required_done:
            problems.append(
                f"deep 档至少要 {required_done}/{len(contract)} 个槽位 done，"
                f"当前 {len(done_ids)} 个"
            )
        if len(skipped_ids) > allowed_skips:
            problems.append(f"deep 档最多允许 {allowed_skips} 个槽位跳过，当前 {len(skipped_ids)} 个")
        if not objections:
            problems.append("deep 档至少写 1 条 objections（反例或竞争性解释）")

    return {
        "level": level,
        "method": (method or "").strip().lower() or None,
        "total": len(contract),
        "done": done_ids,
        "skipped": skipped_ids,
        "missing": missing,
        "problems": problems,
        "ok": not problems,
    }


def format_coverage_hint(coverage: dict[str, Any]) -> str:
    """One-line, model-facing hint describing what the level still requires."""
    if coverage["ok"]:
        return ""
    parts = list(coverage["problems"])
    if coverage["missing"]:
        parts.append("未涉及槽位：" + "、".join(coverage["missing"]))
    return "；".join(parts)
