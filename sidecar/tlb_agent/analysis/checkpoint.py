"""Lightweight analysis checkpoint for conversational deep analysis."""

from __future__ import annotations

import json
import uuid
from typing import Any

from langchain_core.tools import tool

from tlb_agent.analysis.outline import (
    AnalysisOutlineStore,
    apply_outline_step,
    build_analysis_outline,
)

_CLAIM_KINDS = frozenset({"fact", "inference", "assumption", "unknown"})
_METHODS = frozenset({"systems_thinking", "first_principles", "critical_thinking"})
_MAX_ITEMS = 12
_MAX_TEXT = 500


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
    if not (
        resolved_conclusion
        or resolved_claims
        or resolved_evidence
        or resolved_objections
        or resolved_questions
        or resolved_uncovered
    ):
        raise ValueError("检查点不能为空：至少提供结论、主张、证据、反例、未决问题或未覆盖步骤")
    return {
        "ok": True,
        "checkpoint_id": str(uuid.uuid4()),
        "method": resolved_method,
        "outline_id": (outline_id or "").strip() or None,
        "step_id": (step_id or "").strip() or None,
        "conclusion": resolved_conclusion,
        "claims": resolved_claims,
        "evidence": resolved_evidence,
        "objections": resolved_objections,
        "unresolved_questions": resolved_questions,
        "uncovered_steps": resolved_uncovered,
    }


def build_analysis_tools(conversation_id: str) -> list:
    """Bind outline + checkpoint tools to one conversation."""
    store = AnalysisOutlineStore.get()

    @tool
    def submit_analysis_outline(method: str, title: str, steps: list) -> str:
        """先提交本次深度分析大纲，让用户看见要用的思维模型和步骤。

        原因不清、多因素或竞争性解释时，在取证前先调用。steps 为 2～6 项
        [{"id":"s1","title":"短标题","purpose":"这一步要回答什么"}]。
        方法选 systems_thinking / first_principles / critical_thinking，步骤按问题裁剪，
        不要套死四相位，也不要改用 create_plan。同一轮可以接着分析，不必等人批准。
        用户要改大纲时再次调用，传入完整新 steps。
        """
        try:
            outline = build_analysis_outline(method=method, title=title, steps=steps)
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        store.put(conversation_id, outline)
        return json.dumps(outline, ensure_ascii=False)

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
        store.put(conversation_id, updated)
        return json.dumps(updated, ensure_ascii=False)

    @tool
    def submit_analysis_checkpoint(
        conclusion: str = "",
        claims: list | None = None,
        evidence: list | None = None,
        objections: list | None = None,
        unresolved_questions: list | None = None,
        method: str | None = None,
        outline_id: str | None = None,
        step_id: str | None = None,
        uncovered_steps: list | None = None,
    ) -> str:
        """提交当前分析判断，而不是另起独立分析运行。

        深度分析应先有大纲，并尽量按步骤 mark_analysis_step。思考和取证用普通工具。
        不要调用 run_deep_analysis，不要把分析方法拆成 create_plan。
        简单事实查询、直接读写或明确执行任务不要调用。可多次提交以修正假设。
        uncovered_steps 写下未覆盖的大纲步骤及原因。
        """
        try:
            payload = build_analysis_checkpoint(
                conclusion=conclusion,
                claims=claims,
                evidence=evidence,
                objections=objections,
                unresolved_questions=unresolved_questions,
                method=method,
                outline_id=outline_id,
                step_id=step_id,
                uncovered_steps=uncovered_steps,
            )
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        if payload["outline_id"]:
            outline = store.get_outline(conversation_id, payload["outline_id"])
            if outline is not None:
                payload["outline"] = outline
                payload["method"] = payload["method"] or outline.get("method")
        return json.dumps(payload, ensure_ascii=False)

    return [submit_analysis_outline, mark_analysis_step, submit_analysis_checkpoint]


ANALYSIS_TOOLS = build_analysis_tools("__catalog__")
