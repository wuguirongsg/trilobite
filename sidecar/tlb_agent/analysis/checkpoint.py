"""Lightweight analysis checkpoint for conversational deep analysis."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from langchain_core.tools import tool

from tlb_agent.analysis.method_slots import (
    COMPLEXITY_DEEP,
    COMPLEXITY_MODERATE,
    evaluate_coverage,
    followup_complexity,
    format_coverage_hint,
    max_complexity,
    parse_slots,
    resolve_level,
    signal_hint,
    slots_payload,
    wants_simplified,
)
from tlb_agent.analysis.outline import (
    AnalysisOutlineStore,
    apply_outline_step,
    build_analysis_outline,
)

logger = logging.getLogger(__name__)

_CLAIM_KINDS = frozenset({"fact", "inference", "assumption", "unknown"})
_METHODS = frozenset({"systems_thinking", "first_principles", "critical_thinking"})
_MAX_ITEMS = 12
_MAX_TEXT = 500

# 只用于日志与错误信息：让「为什么定成这一档」可追溯。
_TRIGGER_LABELS = {
    "default": "未声明，按简单处理",
    "declared": "模型声明",
    "recorded": "会话已记录档位",
    "fact": "取证事实回填",
    "followup": "用户追问",
    "user-simplify": "用户要求从简",
}


def _trim(value: str, limit: int = _MAX_TEXT) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _as_str_list(value: Any, *, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} 必须是字符串列表")
    items: list[str] = []
    for raw in value[:_MAX_ITEMS]:
        text = _trim(str(raw or ""))
        if text:
            items.append(text)
    return items


def _as_claims(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("claims 必须是对象列表")
    claims: list[dict[str, str]] = []
    for raw in value[:_MAX_ITEMS]:
        if isinstance(raw, str):
            text = _trim(raw)
            if text:
                claims.append({"text": text, "kind": "inference"})
            continue
        if not isinstance(raw, dict):
            raise ValueError("claims 每项必须是对象或字符串")
        text = _trim(str(raw.get("text") or raw.get("claim") or ""))
        if not text:
            continue
        kind = str(raw.get("kind") or "inference").strip().lower()
        if kind not in _CLAIM_KINDS:
            raise ValueError(
                "claims.kind 只能是 fact、inference、assumption 或 unknown"
            )
        claims.append({"text": text, "kind": kind})
    return claims


def _as_evidence(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("evidence 必须是对象列表")
    items: list[dict[str, str]] = []
    for raw in value[:_MAX_ITEMS]:
        if isinstance(raw, str):
            text = _trim(raw)
            if text:
                items.append({"text": text})
            continue
        if not isinstance(raw, dict):
            raise ValueError("evidence 每项必须是对象或字符串")
        text = _trim(str(raw.get("text") or raw.get("summary") or ""))
        if not text:
            continue
        entry = {"text": text}
        source = _trim(str(raw.get("source") or ""), 200)
        if source:
            entry["source"] = source
        items.append(entry)
    return items


def build_analysis_checkpoint(
    *,
    conclusion: str = "",
    claims: Any = None,
    evidence: Any = None,
    objections: Any = None,
    unresolved_questions: Any = None,
    method: str | None = None,
    outline_id: str | None = None,
    step_id: str | None = None,
    uncovered_steps: Any = None,
    slots: Any = None,
    complexity: str | None = None,
    judgement: str = "",
    user_text: str = "",
    fact_complexity: str | None = None,
    recorded_complexity: str | None = None,
) -> dict[str, Any]:
    """Validate and normalize a conversational analysis checkpoint."""
    resolved_claims = _as_claims(claims)
    resolved_evidence = _as_evidence(evidence)
    resolved_objections = _as_str_list(objections, field="objections")
    resolved_questions = _as_str_list(unresolved_questions, field="unresolved_questions")
    resolved_uncovered = _as_str_list(uncovered_steps, field="uncovered_steps")
    resolved_conclusion = _trim(str(conclusion or ""), 800)
    resolved_method = (method or "").strip().lower() or None
    if resolved_method and resolved_method not in _METHODS:
        raise ValueError(
            "method 只能是 systems_thinking、first_principles 或 critical_thinking"
        )
    resolved_judgement = _trim(judgement, 300)
    resolved_slots = parse_slots(slots, resolved_method)
    # 定档权归模型：关键词只作提示，不参与定档。能改变档位的只有取证事实、
    # 用户追问（事后信号），以及用户明确要求从简（唯一合法降档通道）。
    level, trigger = resolve_level(
        declared=complexity,
        recorded=recorded_complexity,
        fact=fact_complexity,
        followup=followup_complexity(user_text),
        simplified=wants_simplified(user_text),
    )
    strict = bool(complexity or slots is not None) or level == COMPLEXITY_DEEP
    coverage = evaluate_coverage(
        method=resolved_method,
        slots=resolved_slots,
        objections=resolved_objections,
        judgement=resolved_judgement,
        complexity=level,
    )
    if strict and not coverage["ok"]:
        raise ValueError(
            f"检查点未达到 {level} 档要求（定档来源：{_TRIGGER_LABELS.get(trigger, trigger)}）："
            f"{format_coverage_hint(coverage)}"
        )
    if not (
        resolved_conclusion
        or resolved_claims
        or resolved_evidence
        or resolved_objections
        or resolved_questions
        or resolved_uncovered
        or resolved_slots
        or resolved_judgement
    ):
        raise ValueError("检查点不能为空：至少提供结论、主张、证据、反例、未决问题或未覆盖步骤")
    payload = {
        "ok": True,
        "checkpoint_id": str(uuid.uuid4()),
        "method": resolved_method,
        "complexity": level,
        "trigger": trigger,
        "signal_hint": signal_hint(user_text),
        "strict": strict,
        "judgement": resolved_judgement,
        "slots": resolved_slots,
        "method_slots": slots_payload(resolved_method),
        "coverage": coverage,
        "outline_id": (outline_id or "").strip() or None,
        "step_id": (step_id or "").strip() or None,
        "conclusion": resolved_conclusion,
        "claims": resolved_claims,
        "evidence": resolved_evidence,
        "objections": resolved_objections,
        "unresolved_questions": resolved_questions,
        "uncovered_steps": resolved_uncovered,
    }
    # 零成本埋点：没有这行，改完就无法判断它是变准了还是变懒了。
    logger.info(
        "analysis_decision level=%s trigger=%s method=%s strict=%s "
        "slots_done=%s slots_skipped=%s claims=%s objections=%s",
        level,
        trigger,
        resolved_method,
        strict,
        len(coverage["done"]),
        len(coverage["skipped"]),
        len(resolved_claims),
        len(resolved_objections),
    )
    return payload


def build_analysis_tools(conversation_id: str, user_text: str = "") -> list:
    """Bind outline + checkpoint tools to one conversation."""
    store = AnalysisOutlineStore.get()

    @tool
    def submit_analysis_outline(
        method: str,
        title: str,
        steps: list[dict],
        complexity: str = "",
    ) -> str:
        """提交本次分析的方向，让用户看见你要用哪个思维模型。

        要不要用方法由你判断：真不需要就直接回答，不调用本工具。
        要用时在这里声明力度——
        - simple：只走方向，检查点需一句 judgement 说明为什么不逐维度展开
        - moderate：至少 2 个维度给结论，且至少 1 条反例
        - deep：除最多 1 个带理由的跳过外，所有维度给结论，且至少 1 条反例
        用户明确说「简单说」之类会覆盖你的声明并降到 simple。

        steps 为 2～6 项 [{"id":"s1","title":"短标题","purpose":"这一步要回答什么"}]。
        方法选 systems_thinking / first_principles / critical_thinking，步骤按问题裁剪，
        不要套死四相位，也不要改用 create_plan。同一轮可以接着分析，不必等人批准。

        返回值里的 method_slots 是这个方法必须回答的维度清单（不是执行步骤）。
        提交检查点时用 slots 逐项回应，可标 skipped 但必须写判据。
        """
        try:
            outline = build_analysis_outline(method=method, title=title, steps=steps)
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        level, trigger = resolve_level(
            declared=complexity,
            recorded=store.get_complexity(conversation_id),
            followup=followup_complexity(user_text),
            simplified=wants_simplified(user_text),
        )
        outline["complexity"] = level
        store.put(conversation_id, outline)
        store.note_complexity(conversation_id, level)
        payload = dict(outline)
        payload["method_slots"] = slots_payload(outline["method"])
        payload["trigger"] = trigger
        hint = signal_hint(user_text)
        hint_note = (
            f"提醒：用户消息里出现了分析类措辞，可能确实该用方法，也可能只是顺带提到"
            f"（比如在评价功能、引用别人的说法）。是否采用 {hint} 档由你按问题本身判断，"
            "不要仅因出现该词就升档。"
            if hint not in {level, "simple"}
            else ""
        )
        payload["next"] = (
            f"当前档位 {level}（{_TRIGGER_LABELS.get(trigger, trigger)}）。"
            f"{hint_note}"
            "检查点用 slots 逐项回答上面的问句：done 写结论，skipped 必须写清为什么不需要。"
        )
        return json.dumps(payload, ensure_ascii=False)

    @tool
    def mark_analysis_step(
        outline_id: str,
        step_id: str,
        summary: str,
        status: str = "completed",
    ) -> str:
        """完成或跳过大纲中的一步，并写下该步结论。

        每步先在对话里思考/取证，再调用本工具。status=completed 或 skipped。
        用户改方向时可以把未做步骤标 skipped 并说明原因。
        """
        outline = store.get_outline(conversation_id, outline_id)
        if outline is None:
            return json.dumps(
                {"ok": False, "error": "找不到该分析大纲，请先 submit_analysis_outline"},
                ensure_ascii=False,
            )
        try:
            updated = apply_outline_step(
                outline,
                step_id=step_id,
                status=status,
                summary=summary,
            )
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        updated["complexity"] = max_complexity(
            store.get_complexity(conversation_id),
            updated.get("complexity"),
        )
        store.put(conversation_id, updated)
        return json.dumps(updated, ensure_ascii=False)

    @tool
    def submit_analysis_checkpoint(
        conclusion: str = "",
        claims: list[dict] | None = None,
        evidence: list[dict] | None = None,
        objections: list[str] | None = None,
        unresolved_questions: list[str] | None = None,
        method: str | None = None,
        outline_id: str | None = None,
        step_id: str | None = None,
        uncovered_steps: list[str] | None = None,
        slots: list[dict] | None = None,
        complexity: str | None = None,
        judgement: str = "",
    ) -> str:
        """提交当前分析判断，而不是另起独立分析运行。

        新协议：用 slots 按方法槽位逐项回答（大纲返回值里的 method_slots）。
        - {"id":"system_boundary","status":"done","note":"结论"}
        - {"id":"possible_delays","status":"skipped","note":"为什么这里没有延迟"}
        skipped 必须带可复核的 note；写「不适用」「无」会被拒绝。

        力度由你判断，但会被事实抬高、或被用户「简单说」降低：
        - simple：可全部跳过，但必须用 judgement 一句话说明为什么不需要展开
        - moderate：至少 2 个槽位 done，且至少 1 条 objections
        - deep：除最多 1 个带理由的跳过外全部 done，且至少 1 条 objections
        已取证 3 步以上、或用户在追问时，档位会自动升到 moderate 并要求补槽位。

        深度分析应先有大纲，并尽量按步骤 mark_analysis_step。思考和取证用普通工具。
        不要调用 run_deep_analysis，不要把分析方法拆成 create_plan。
        简单事实查询、直接读写或明确执行任务不要调用。可多次提交以修正假设。
        uncovered_steps 写下未覆盖的大纲步骤及原因。
        """
        outline = (
            store.get_outline(conversation_id, outline_id) if outline_id else None
        )
        recorded = store.get_complexity(conversation_id)
        resolved_outline_id = outline_id
        if outline is not None:
            recorded = max_complexity(recorded, outline.get("complexity"))
            method = method or outline.get("method")
            resolved_outline_id = resolved_outline_id or outline.get("outline_id")
        # 事实回填：已完成 3 步以上说明取证真的发生了，档位至少 moderate。
        # 未传 outline_id 时用最近一份大纲做事实来源，但不把它挂到本次检查点上。
        fact_source = outline or store.latest(conversation_id)
        completed = sum(
            1 for item in (fact_source or {}).get("steps") or []
            if item.get("status") == "completed"
        )
        fact_complexity = COMPLEXITY_MODERATE if completed >= 3 else None
        try:
            payload = build_analysis_checkpoint(
                conclusion=conclusion,
                claims=claims,
                evidence=evidence,
                objections=objections,
                unresolved_questions=unresolved_questions,
                method=method,
                outline_id=resolved_outline_id,
                step_id=step_id,
                uncovered_steps=uncovered_steps,
                slots=slots,
                complexity=complexity,
                judgement=judgement,
                user_text=user_text,
                fact_complexity=fact_complexity,
                recorded_complexity=recorded,
            )
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        store.note_complexity(conversation_id, payload["complexity"])
        if payload["outline_id"]:
            current = store.get_outline(conversation_id, payload["outline_id"])
            if current is not None:
                payload["outline"] = current
                payload["method"] = payload["method"] or current.get("method")
        return json.dumps(payload, ensure_ascii=False)

    return [submit_analysis_outline, mark_analysis_step, submit_analysis_checkpoint]


ANALYSIS_TOOLS = build_analysis_tools("__catalog__")
