"""Investigation planner contract for real-workspace episodes.

The planner turns an already-selected object and its evidence into one
checkable question and a short list of read steps. It may only choose *how* to
investigate the object the SNN selected; it can never change the frontier or
object. If it cannot produce an executable question the episode is marked
inconclusive rather than retried forever.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol

MAX_PROBE_STEPS = 3

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


@dataclass(frozen=True)
class InvestigationPlan:
    question: str
    prediction: str
    probe_steps: tuple[str, ...]
    expected_observable: str = ""
    stop_condition: str = ""
    theme: str = ""
    follow_up_questions: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "question": self.question,
            "prediction": self.prediction,
            "probe_steps": list(self.probe_steps),
            "expected_observable": self.expected_observable,
            "stop_condition": self.stop_condition,
            "theme": self.theme,
            "follow_up_questions": list(self.follow_up_questions),
        }


class InvestigationPlanner(Protocol):
    def plan(
        self,
        *,
        object_ref: str,
        excerpt: str,
        evidence_refs: tuple[str, ...] = (),
        open_questions: tuple[str, ...] = (),
    ) -> InvestigationPlan | None:
        ...


def parse_plan(text: str) -> InvestigationPlan | None:
    match = _JSON_BLOCK.search(text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    steps = [
        str(step).strip()
        for step in data.get("probe_steps", [])
        if str(step).strip()
    ][:MAX_PROBE_STEPS]
    question = str(data.get("question", "")).strip()
    if not question or not steps:
        return None
    return InvestigationPlan(
        question=question,
        prediction=str(data.get("prediction", "")).strip(),
        probe_steps=tuple(steps),
        expected_observable=str(data.get("expected_observable", "")).strip(),
        stop_condition=str(data.get("stop_condition", "")).strip(),
        theme=str(data.get("theme", "")).strip(),
        follow_up_questions=tuple(
            str(item).strip()
            for item in data.get("follow_up_questions", [])
            if str(item).strip()
        )[:5],
    )


_PROMPT = """You are the investigation planner for a self-driven agent.
The agent has ALREADY chosen the object below; you must not change it.
Continue the existing theme when one is given, and propose at most {max_steps}
read steps that could test one checkable question. Only reference files inside
the workspace or event ids; never propose shell commands.

Object: {object_ref}
Excerpt:
{excerpt}
Existing evidence: {evidence}
Open questions from previous rounds: {questions}

Respond with a single JSON object:
{{"theme": "short direction", "question": "...", "prediction": "...", \
"probe_steps": ["relative/path"], "expected_observable": "...", \
"stop_condition": "...", "follow_up_questions": ["..."]}}"""


class LlmInvestigationPlanner:
    """Planner backed by ``get_llm()``; parsing failures mean inconclusive."""

    def __init__(self, llm=None) -> None:
        self._llm = llm

    def plan(
        self,
        *,
        object_ref: str,
        excerpt: str,
        evidence_refs: tuple[str, ...] = (),
        open_questions: tuple[str, ...] = (),
    ) -> InvestigationPlan | None:
        llm = self._llm
        if llm is None:
            from tlb_agent.core.llm import get_llm

            llm = get_llm()
        prompt = _PROMPT.format(
            max_steps=MAX_PROBE_STEPS,
            object_ref=object_ref,
            excerpt=(excerpt or "")[:2000],
            evidence=", ".join(evidence_refs) or "none",
            questions="; ".join(open_questions) or "none",
        )
        try:
            response = llm.invoke(prompt)
        except Exception:  # noqa: BLE001 - planner failure is inconclusive
            return None
        content = getattr(response, "content", response)
        return parse_plan(str(content))


__all__ = [
    "MAX_PROBE_STEPS",
    "InvestigationPlan",
    "InvestigationPlanner",
    "LlmInvestigationPlanner",
    "parse_plan",
]
