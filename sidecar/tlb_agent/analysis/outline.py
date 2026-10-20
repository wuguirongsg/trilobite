"""Conversation-scoped analysis outline. Visible method steps, not a work plan."""

from __future__ import annotations

import uuid
from typing import Any

from tlb_agent.analysis.method_slots import COMPLEXITY_ORDER, max_complexity

_METHODS = frozenset({"systems_thinking", "first_principles", "critical_thinking"})
_STEP_STATUSES = frozenset({"pending", "active", "completed", "skipped"})
_MAX_STEPS = 6
_MIN_STEPS = 2


def _trim(value: str, limit: int = 200) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def build_analysis_outline(
    *,
    method: str,
    title: str,
    steps: list[Any],
    outline_id: str | None = None,
    complexity: str | None = None,
) -> dict[str, Any]:
    resolved_method = (method or "").strip().lower()
    if resolved_method not in _METHODS:
        raise ValueError(
            "method 必须是 systems_thinking、first_principles 或 critical_thinking"
        )
    resolved_title = _trim(title, 80)
    if not resolved_title:
        raise ValueError("大纲标题不能为空")
    if not isinstance(steps, list) or not ( _MIN_STEPS <= len(steps) <= _MAX_STEPS):
        raise ValueError(f"大纲需要 {_MIN_STEPS}～{_MAX_STEPS} 个分析步骤")
    resolved_steps: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(steps, start=1):
        item = raw if isinstance(raw, dict) else {"title": raw}
        step_id = _trim(str(item.get("id") or f"s{index}"), 32) or f"s{index}"
        if step_id in seen_ids:
            step_id = f"{step_id}-{index}"
        seen_ids.add(step_id)
        step_title = _trim(str(item.get("title") or ""), 40)
        if not step_title:
            raise ValueError(f"第 {index} 步缺少 title")
        status = str(item.get("status") or "pending").strip().lower()
        if status not in _STEP_STATUSES:
            status = "pending"
        resolved_steps.append({
            "id": step_id,
            "title": step_title,
            "purpose": _trim(str(item.get("purpose") or item.get("description") or ""), 160),
            "status": status,
            "summary": _trim(str(item.get("summary") or ""), 300),
        })
    return {
        "ok": True,
        "outline_id": outline_id or str(uuid.uuid4()),
        "method": resolved_method,
        "title": resolved_title,
        "complexity": max_complexity(complexity),
        "steps": resolved_steps,
        "completed": sum(1 for step in resolved_steps if step["status"] == "completed"),
        "total": len(resolved_steps),
    }


def apply_outline_step(
    outline: dict[str, Any],
    *,
    step_id: str,
    status: str = "completed",
    summary: str = "",
) -> dict[str, Any]:
    resolved_status = status.strip().lower()
    if resolved_status not in _STEP_STATUSES:
        raise ValueError("步骤状态只能是 pending、active、completed 或 skipped")
    target = (step_id or "").strip()
    if not target:
        raise ValueError("step_id 不能为空")
    updated: list[dict[str, str]] = []
    found = False
    for step in outline.get("steps") or []:
        item = dict(step)
        if item.get("id") == target:
            found = True
            item["status"] = resolved_status
            note = _trim(summary, 300)
            if note:
                item["summary"] = note
        elif item.get("status") == "active" and resolved_status == "active":
            item["status"] = "pending"
        updated.append(item)
    if not found:
        raise ValueError(f"大纲中没有步骤 {target}")
    outline = dict(outline)
    outline["steps"] = updated
    outline["completed"] = sum(1 for step in updated if step["status"] == "completed")
    outline["total"] = len(updated)
    outline["ok"] = True
    return outline


class AnalysisOutlineStore:
    _instance: "AnalysisOutlineStore | None" = None

    def __init__(self) -> None:
        self._by_conversation: dict[str, dict[str, dict[str, Any]]] = {}
        # 单向棘轮的落点：一次会话里出现过的最高强度，模型不能把它调低。
        self._complexity_by_conversation: dict[str, str] = {}

    @classmethod
    def get(cls) -> "AnalysisOutlineStore":
        if cls._instance is None:
            cls._instance = AnalysisOutlineStore()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        cls._instance = None

    def put(self, conversation_id: str, outline: dict[str, Any]) -> dict[str, Any]:
        bucket = self._by_conversation.setdefault(conversation_id, {})
        bucket[str(outline["outline_id"])] = outline
        return outline

    def get_outline(self, conversation_id: str, outline_id: str) -> dict[str, Any] | None:
        return self._by_conversation.get(conversation_id, {}).get(outline_id)

    def latest(self, conversation_id: str) -> dict[str, Any] | None:
        bucket = self._by_conversation.get(conversation_id) or {}
        if not bucket:
            return None
        return next(reversed(bucket.values()))

    def get_complexity(self, conversation_id: str) -> str | None:
        return self._complexity_by_conversation.get(conversation_id)

    def note_complexity(self, conversation_id: str, level: str | None) -> str:
        """Raise (never lower) the conversation's analysis level; return the result."""
        if not conversation_id:
            return max_complexity(level)
        current = self._complexity_by_conversation.get(conversation_id)
        raised = max_complexity(current, level)
        if COMPLEXITY_ORDER.get(raised, 0) >= COMPLEXITY_ORDER.get(current or "", 0):
            self._complexity_by_conversation[conversation_id] = raised
        return self._complexity_by_conversation[conversation_id]


def format_analysis_outline_block(conversation_id: str) -> str:
    if not conversation_id:
        return ""
    outline = AnalysisOutlineStore.get().latest(conversation_id)
    if not outline:
        return ""
    complexity = AnalysisOutlineStore.get().get_complexity(conversation_id)
    lines = [
        "【当前分析大纲】",
        "推进分析步骤时必须原样使用下面的 outline_id / step_id，禁止截断。",
        f"- outline_id={outline['outline_id']} | {outline['title']} | {outline['method']} | "
        f"{outline['completed']}/{outline['total']}",
    ]
    if complexity:
        lines.append(f"- 当前档位：{complexity}（只能升不能降）")
    for step in outline.get("steps") or []:
        lines.append(
            f"  - {step['id']} [{step['status']}] {step['title']}"
        )
    return "\n".join(lines)
