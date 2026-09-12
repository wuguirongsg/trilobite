"""Read-only, scoped workspace adapter for real exploration.

Only whitelist text files inside the allowed root can be read; there is no
shell, no network and no write. INVESTIGATE delegates question/probe design to
an injected planner but still validates every step against the scope, so the
planner cannot redirect the SNN's chosen object.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..explorer import InvestigationPlanner
from ..frontiers import EXCLUDED_NAME_HINTS, TEXT_SUFFIXES, WorkspaceScanner
from ..models import ActionKind, Decision, ExplorationImpulse, Frontier
from ..service import ProbeOutcome

EXCERPT_CHARS = 500
STEP_LIMIT = 3


class WorkspaceExecutor:
    """ProbeExecutor over a read-only workspace root."""

    def __init__(
        self,
        root: Path,
        *,
        scanner: WorkspaceScanner | None = None,
        planner: InvestigationPlanner | None = None,
        event_query: Callable[[str], dict[str, Any]] | None = None,
        event_source: Callable[[], list[dict[str, Any]]] | None = None,
        scope: tuple[str, ...] = (),
        max_read_bytes: int = 256 * 1024,
    ) -> None:
        self.root = Path(root)
        self.scope = tuple(str(item).strip() for item in scope if str(item).strip())
        self.scanner = scanner or WorkspaceScanner(self.root, scope=self.scope)
        self.planner = planner
        self.event_query = event_query
        self.event_source = event_source
        self.max_read_bytes = max(1, int(max_read_bytes))
        self._by_id: dict[str, str] = {}
        self._events: dict[str, dict[str, Any]] = {}
        self._hashes: dict[str, str] = {}
        self._open_questions: dict[str, list[str]] = {}

    # --- executor contract ----------------------------------------------

    def initial_frontiers(self) -> list[Frontier]:
        self.scanner = self.scanner or WorkspaceScanner(self.root, scope=self.scope)
        frontiers = self.scanner.scan()
        frontier_refs = {item.source_ref for item in frontiers}
        for frontier in frontiers:
            self._by_id[frontier.id] = frontier.source_ref
        for event in self._events_from_source():
            source_ref = f"event:{event.get('id', '')}"
            if source_ref in frontier_refs:
                continue
            frontier = _event_frontier(event)
            self._by_id[frontier.id] = frontier.source_ref
            self._events[frontier.source_ref] = event
            frontiers.append(frontier)
        return frontiers

    def set_scope(self, scope: tuple[str, ...]) -> None:
        self.scope = tuple(str(item).strip() for item in scope if str(item).strip())
        self.scanner = WorkspaceScanner(self.root, scope=self.scope)

    def _events_from_source(self) -> list[dict[str, Any]]:
        if self.event_source is None:
            return []
        try:
            items = self.event_source()
        except Exception:  # noqa: BLE001 - world source must not break scanning
            return []
        return [
            item
            for item in items
            if isinstance(item, dict) and str(item.get("id") or "")
        ]

    def schema(self) -> dict[str, Any]:
        return {
            "adapter": "organism-workspace",
            "version": 1,
            "read_only": True,
            "shell": False,
            "network": False,
            "sources": ["workspace"]
            + (["world_events"] if self.event_source is not None else []),
        }

    def execute(
        self, impulse: ExplorationImpulse, decision: Decision
    ) -> ProbeOutcome:
        del decision
        ref = self._by_id.get(impulse.frontier_id, "")
        if not ref:
            return ProbeOutcome(
                episode_id=impulse.episode_id,
                inconclusive=True,
                error="unknown frontier",
            )
        action = impulse.action_kind
        if action is ActionKind.SAMPLE:
            return self._sample(impulse, ref)
        if action is ActionKind.REVISIT:
            return self._sample(impulse, ref, revisit=True)
        if action is ActionKind.COMPARE:
            return self._compare(impulse, ref)
        if action is ActionKind.INVESTIGATE:
            return self._investigate(impulse, ref)
        return ProbeOutcome(episode_id=impulse.episode_id, inconclusive=True)

    # --- scoped tools ----------------------------------------------------

    def read_scoped_text(self, ref: str) -> dict[str, Any]:
        value = str(ref)
        if value.startswith("event:"):
            return self._read_event(value)
        resolved = self._resolve(ref)
        if resolved is None:
            return {"ref": str(ref), "availability": "denied"}
        try:
            raw = resolved.read_bytes()[: self.max_read_bytes]
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return {"ref": str(ref), "availability": "unreadable"}
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self._hashes[str(ref)] = digest
        return {
            "ref": str(ref),
            "availability": "ok",
            "content": text,
            "bytes": len(raw),
            "line_count": text.count("\n") + 1,
            "evidence_hash": digest,
        }

    def _read_event(self, ref: str) -> dict[str, Any]:
        event = self._events.get(ref)
        if event is None:
            return {"ref": ref, "availability": "unavailable"}
        content = str(event.get("summary") or "")
        payload_ref = str(event.get("payload_ref") or "")
        if payload_ref:
            content = f"{content}\n{payload_ref}".strip()
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        self._hashes[ref] = digest
        return {
            "ref": ref,
            "availability": "ok",
            "content": content,
            "bytes": len(content.encode("utf-8")),
            "line_count": content.count("\n") + 1,
            "evidence_hash": digest,
        }

    def compare_structured_values(
        self, ref_a: str, ref_b: str
    ) -> dict[str, Any]:
        first = self.read_scoped_text(ref_a)
        second = self.read_scoped_text(ref_b)
        if first.get("availability") != "ok" or second.get("availability") != "ok":
            return {"availability": "inconclusive"}
        lines_a = first["content"].splitlines()
        lines_b = second["content"].splitlines()
        shared = set(lines_a) & set(lines_b)
        different = [line for line in lines_a if line not in shared][:10]
        return {
            "availability": "ok",
            "ref": ref_a,
            "other_ref": ref_b,
            "same_lines": len(shared),
            "different_lines": len(set(lines_a) ^ set(lines_b)),
            "candidates": different,
        }

    def follow_scoped_reference(self, ref: str) -> dict[str, Any]:
        target = _extract_reference(ref)
        if not target:
            return {"availability": "denied"}
        return self.read_scoped_text(target)

    def query_scoped_events(self, frontier: str) -> dict[str, Any]:
        if self.event_query is None:
            return {"availability": "unavailable", "count": 0, "items": []}
        return self.event_query(str(frontier))

    # --- actions ---------------------------------------------------------

    def _sample(
        self, impulse: ExplorationImpulse, ref: str, *, revisit: bool = False
    ) -> ProbeOutcome:
        read = self.read_scoped_text(ref)
        if read.get("availability") != "ok":
            return ProbeOutcome(
                episode_id=impulse.episode_id,
                inconclusive=True,
                error=str(read.get("availability")),
            )
        previous = self._hashes.get(ref)
        changed = revisit and previous is not None and previous != read["evidence_hash"]
        payload = {
            "source_ref": ref,
            "availability": "ok",
            "bytes": read["bytes"],
            "line_count": read["line_count"],
            "excerpt": read["content"][:EXCERPT_CHARS],
            "changed": changed,
        }
        return self._outcome(impulse, payload, tool_receipt={"tool": "read_scoped_text"})

    def _compare(self, impulse: ExplorationImpulse, ref: str) -> ProbeOutcome:
        other = self._other_ref(ref)
        if other is None:
            return ProbeOutcome(episode_id=impulse.episode_id, inconclusive=True)
        comparison = self.compare_structured_values(ref, other)
        if comparison.get("availability") != "ok":
            return ProbeOutcome(episode_id=impulse.episode_id, inconclusive=True)
        payload = {
            "source_ref": ref,
            "other_ref": other,
            "availability": "ok",
            "same_lines": comparison["same_lines"],
            "different_lines": comparison["different_lines"],
        }
        return self._outcome(
            impulse, payload, tool_receipt={"tool": "compare_structured_values"}
        )

    def _investigate(self, impulse: ExplorationImpulse, ref: str) -> ProbeOutcome:
        if self.planner is None:
            return ProbeOutcome(episode_id=impulse.episode_id, inconclusive=True)
        base = self.read_scoped_text(ref)
        excerpt = base.get("content", "") if base.get("availability") == "ok" else ""
        plan = self.planner.plan(
            object_ref=ref,
            excerpt=excerpt,
            open_questions=tuple(self._open_questions.get(ref, ())),
        )
        if plan is None or not plan.probe_steps:
            return ProbeOutcome(episode_id=impulse.episode_id, inconclusive=True)
        self._open_questions[ref] = list(plan.follow_up_questions)[:5]

        evidence: list[dict[str, Any]] = []
        for step in plan.probe_steps[:STEP_LIMIT]:
            read = self.read_scoped_text(step)
            if read.get("availability") != "ok":
                continue
            evidence.append(
                {
                    "ref": read["ref"],
                    "evidence_hash": read["evidence_hash"],
                    "excerpt": read["content"][:EXCERPT_CHARS],
                }
            )
        if not evidence:
            return ProbeOutcome(episode_id=impulse.episode_id, inconclusive=True)

        payload = {
            "source_ref": ref,
            "availability": "ok",
            "theme": plan.theme,
            "question": plan.question,
            "prediction": plan.prediction,
            "expected_observable": plan.expected_observable,
            "stop_condition": plan.stop_condition,
            "follow_up_questions": list(plan.follow_up_questions),
            "evidence": evidence,
        }
        receipt = {
            "tool": "investigate",
            "verification": "unverified",
            "theme": plan.theme,
            "question": plan.question,
            "prediction": plan.prediction,
            "evidence_refs": [item["ref"] for item in evidence],
            "follow_up_questions": list(plan.follow_up_questions),
            "status": "pending",
        }
        return self._outcome(impulse, payload, tool_receipt=receipt)

    # --- internals -------------------------------------------------------

    def _outcome(
        self,
        impulse: ExplorationImpulse,
        payload: dict[str, Any],
        *,
        tool_receipt: dict[str, Any] | None = None,
    ) -> ProbeOutcome:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return ProbeOutcome(
            episode_id=impulse.episode_id,
            observation_after=encoded,
            evidence_hash=hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
            tool_receipt=tool_receipt or {},
        )

    def _other_ref(self, ref: str) -> str | None:
        refs = sorted(
            value
            for value in self._by_id.values()
            if value and value != ref and not value.startswith("event:")
        )
        if not refs:
            return None
        # Prefer a neighbour in the same directory for a meaningful comparison.
        parent = str(Path(ref).parent)
        for candidate in refs:
            if str(Path(candidate).parent) == parent:
                return candidate
        return refs[0]

    def _resolve(self, ref: str) -> Path | None:
        if not ref:
            return None
        candidate = Path(ref)
        if candidate.is_absolute() or ".." in candidate.parts:
            return None
        if candidate.suffix.lower() not in TEXT_SUFFIXES:
            return None
        lowered = candidate.name.lower()
        if lowered.startswith(".") or any(
            hint in lowered for hint in EXCLUDED_NAME_HINTS
        ):
            return None
        for part in candidate.parts[:-1]:
            if part.startswith("."):
                return None
        target = (self.root / candidate).resolve()
        try:
            target.relative_to(self.root.resolve())
        except ValueError:
            return None
        return target if target.is_file() else None


def _extract_reference(raw: str) -> str:
    value = str(raw).strip().strip("`\"'")
    for separator in ("#", "?", ":"):
        if separator in value:
            value = value.split(separator, 1)[0]
    return value


def _event_frontier(event: dict[str, Any]) -> Frontier:
    event_id = str(event.get("id") or "")
    source_ref = f"event:{event_id}"
    content_version = "event:" + hashlib.sha256(source_ref.encode("utf-8")).hexdigest()[:16]
    return Frontier(
        id="ev-" + hashlib.sha1(event_id.encode("utf-8")).hexdigest()[:16],
        source_ref=source_ref,
        content_version=content_version,
        slot_epoch=0,
    )


__all__ = ["EXCERPT_CHARS", "STEP_LIMIT", "WorkspaceExecutor"]
