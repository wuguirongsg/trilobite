"""Lightweight analysis checkpoint for conversational deep analysis."""

from __future__ import annotations

import json
import uuid
from typing import Any

from langchain_core.tools import tool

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
) -> dict[str, Any]:
    """Validate and normalize a conversational analysis checkpoint."""
    resolved_claims = _as_claims(claims)
    resolved_evidence = _as_evidence(evidence)
    resolved_objections = _as_str_list(objections, field="objections")
    resolved_questions = _as_str_list(unresolved_questions, field="unresolved_questions")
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
    ):
        raise ValueError("检查点不能为空：至少提供结论、主张、证据、反例或未决问题")
    return {
        "ok": True,
        "checkpoint_id": str(uuid.uuid4()),
        "method": resolved_method,
        "conclusion": resolved_conclusion,
        "claims": resolved_claims,
        "evidence": resolved_evidence,
        "objections": resolved_objections,
        "unresolved_questions": resolved_questions,
    }


@tool
def submit_analysis_checkpoint(
    conclusion: str = "",
    claims: list | None = None,
    evidence: list | None = None,
    objections: list | None = None,
    unresolved_questions: list | None = None,
    method: str | None = None,
) -> str:
    """在本对话里提交一次深度分析检查点，而不是另起独立分析运行。

    原因不清、多因素相互作用或存在竞争性解释时使用。思考和取证继续用普通工具，
    形成可审阅判断后再调用本工具。不要把分析方法拆成 create_plan 步骤。
    简单事实查询、直接读写或明确执行任务不要调用。

    同一轮或后续轮可以再次提交，用来修正假设、补证据或记录未决问题。
    """
    try:
        payload = build_analysis_checkpoint(
            conclusion=conclusion,
            claims=claims,
            evidence=evidence,
            objections=objections,
            unresolved_questions=unresolved_questions,
            method=method,
        )
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
    return json.dumps(payload, ensure_ascii=False)


ANALYSIS_TOOLS = [submit_analysis_checkpoint]
