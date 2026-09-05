from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

from inknote_agent.deep_analysis.lenses import LENS_REGISTRY
from inknote_agent.deep_analysis.method_registry import METHOD_REGISTRY
from inknote_agent.deep_analysis.models import DeepAnalysisExecutionResult


_SECRET_VALUE = re.compile(
    r"(?i)(api[_ -]?key|authorization|bearer|access[_ -]?token)\s*[:=]\s*([^\s,;}]+)"
)
_BEARER_VALUE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_SECRET_FIELD_PARTS = ("api_key", "authorization", "access_token", "bearer")


def sanitize_visible_text(value: str, *, max_chars: int | None = 8000) -> str:
    """Redact secrets in user-visible thought text without the trace 500-char cap."""
    redacted = _SECRET_VALUE.sub(r"\1=[REDACTED]", value)
    redacted = _BEARER_VALUE.sub("Bearer [REDACTED]", redacted)
    return redacted if max_chars is None else redacted[:max_chars]


def _safe_value(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_visible_text(value, max_chars=500)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_safe_value(item) for item in value[:20]]
    if isinstance(value, dict):
        return _safe_fields(
            {str(key)[:100]: item for key, item in list(value.items())[:30]}
        )
    return str(value)[:500]


def _safe_fields(fields: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in fields.items():
        normalized = key.lower().replace("-", "_").replace(" ", "_")
        safe[key] = (
            "[REDACTED]"
            if any(part in normalized for part in _SECRET_FIELD_PARTS)
            else _safe_value(value)
        )
    return safe


class DeepAnalysisTraceRecorder:
    """Emit and persist bounded metadata, never prompts or hidden reasoning."""

    def __init__(
        self,
        vault_path: str,
        *,
        parent_run_id: str = "",
        conversation_id: str = "",
        provider: str = "",
        model: str = "",
    ) -> None:
        self.parent_run_id = parent_run_id
        self.conversation_id = conversation_id
        self.provider = provider
        self.model = model
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._started_at: dict[str, float] = {}
        self._dir = (
            Path(vault_path) / ".inknote" / "agent-scratch" / "run-traces"
            if vault_path
            else None
        )

    def event(self, run_id: str, event: str, **fields: Any) -> None:
        """Print one safe JSON line and retain it for the final trace file."""

        now = time.monotonic()
        started_at = self._started_at.setdefault(run_id, now)
        record = {
            "event": event,
            "run_id": run_id,
            "parent_run_id": self.parent_run_id,
            "conversation_id": self.conversation_id,
            "provider": self.provider,
            "model": self.model,
            "elapsed_ms": round((now - started_at) * 1000, 1),
            "timestamp": time.time(),
            **_safe_fields(fields),
        }
        events = self._events.setdefault(run_id, [])
        if len(events) < 200:
            events.append(record)
        try:
            print(
                f"[deep-analysis] {json.dumps(record, ensure_ascii=False)}",
                file=sys.stderr,
                flush=True,
            )
        except (OSError, TypeError, ValueError):
            # Observability must never alter the analysis outcome.
            pass

    def bind(self, run_id: str) -> Callable[[str, dict[str, Any]], None]:
        def emit(event: str, fields: dict[str, Any]) -> None:
            self.event(run_id, event, **fields)

        return emit

    def _write(self, run_id: str, payload: dict[str, Any]) -> Path | None:
        if self._dir is None:
            return None
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            path = self._dir / f"deep-analysis-{run_id}.json"
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return path
        except OSError:
            return None

    def success(self, result: DeepAnalysisExecutionResult) -> Path | None:
        artifact = result.artifact
        status = "partial" if getattr(artifact, "partial", False) else "completed"
        self.event(
            result.run_id,
            "run.done",
            status=status,
            stop_reason=getattr(artifact, "stop_reason", None),
            model_calls=result.model_calls,
            tool_calls=result.tool_calls,
            elapsed_seconds=round(result.elapsed_seconds, 3),
        )
        if self._dir is None:
            return None
        return self._write(
            result.run_id,
            {
                "type": "deep_analysis",
                "run_id": result.run_id,
                "parent_run_id": self.parent_run_id,
                "conversation_id": self.conversation_id,
                "status": status,
                "method": artifact.method,
                "method_display_name": (
                    METHOD_REGISTRY.get(artifact.method).display_name
                    if METHOD_REGISTRY.get(artifact.method) is not None
                    else artifact.method
                ),
                "supporting_lenses": getattr(result.plan, "supporting_lenses", []),
                "supporting_lens_display_names": [
                    LENS_REGISTRY.get(lid).name
                    if LENS_REGISTRY.get(lid) is not None
                    else lid
                    for lid in getattr(result.plan, "supporting_lenses", [])
                ],
                "selection_reason": result.plan.selection_reason[:500],
                "plan": [
                    {
                        "id": stage.id,
                        "title": stage.title[:200],
                        "strategy": str(stage.strategy),
                        "depends_on": stage.depends_on,
                        "lens_requirements": [
                            req.model_dump(mode="json")
                            for req in getattr(stage, "lens_requirements", [])
                        ],
                    }
                    for stage in result.plan.stages
                ],
                "stages": [
                    {
                        "stage_id": stage.stage_id,
                        "summary": stage.summary[:1000],
                        "evidence_refs": stage.evidence_refs,
                        "assumptions": stage.assumptions[:20],
                        "unknowns": stage.unknowns[:20],
                    }
                    for stage in result.stages
                ],
                "evidence": [
                    {
                        "id": item.id,
                        "stage_id": item.stage_id,
                        "tool_name": item.tool_name,
                        "query": item.query[:500],
                        "summary": item.summary[:1000],
                    }
                    for item in result.evidence
                ],
                "usage": {
                    "model_calls": result.model_calls,
                    "tool_calls": result.tool_calls,
                    "evidence_rounds": result.evidence_rounds,
                    "elapsed_seconds": result.elapsed_seconds,
                },
                "coverage": artifact.coverage,
                "lens_outputs": getattr(artifact, "lens_outputs", {}),
                "stop_reason": artifact.stop_reason,
                "events": self._events.get(result.run_id, []),
                "created_at": time.time(),
            },
        )

    def failure(self, run_id: str, *, error: str, elapsed_seconds: float) -> Path | None:
        self.event(
            run_id,
            "run.failed",
            error_type="deep_analysis_error",
            error_summary=error,
            elapsed_seconds=round(elapsed_seconds, 3),
        )
        return self._write(
            run_id,
            {
                "type": "deep_analysis",
                "run_id": run_id,
                "parent_run_id": self.parent_run_id,
                "conversation_id": self.conversation_id,
                "status": "failed",
                "error": _safe_value(error),
                "elapsed_seconds": elapsed_seconds,
                "events": self._events.get(run_id, []),
                "created_at": time.time(),
            },
        )

    def cancelled(self, run_id: str, *, elapsed_seconds: float) -> Path | None:
        self.event(
            run_id,
            "run.cancelled",
            reason="parent_run_cancelled",
            elapsed_seconds=round(elapsed_seconds, 3),
        )
        return self._write(
            run_id,
            {
                "type": "deep_analysis",
                "run_id": run_id,
                "parent_run_id": self.parent_run_id,
                "conversation_id": self.conversation_id,
                "status": "cancelled",
                "reason": "parent_run_cancelled",
                "elapsed_seconds": elapsed_seconds,
                "events": self._events.get(run_id, []),
                "created_at": time.time(),
            },
        )
