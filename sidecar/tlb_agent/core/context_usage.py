"""Best-effort context usage accounting for foreground chat runs.

Providers expose usage metadata inconsistently.  We always show the provider's
reported counts when available, and otherwise estimate the complete prompt
(messages plus the bound tool schemas) without claiming that estimate is exact.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any


# Built-in entries are intentionally limited to official, model-ID-specific
# limits.  Do not infer a limit from a family prefix: provider aliases and
# regional deployments can expose different windows.
_BUILTIN_CONTEXT_WINDOWS: dict[tuple[str, str], int] = {
    ("aliyun", "qwen3.8-flash"): 1_000_000,
}


def resolve_context_window(
    provider: str,
    model: str,
    manual_override: int | None = None,
    local_runtime_window: int | None = None,
) -> int | None:
    """Resolve in precedence order without fabricating an unknown limit."""
    if manual_override:
        return manual_override
    if local_runtime_window:
        return local_runtime_window
    return _BUILTIN_CONTEXT_WINDOWS.get((provider.strip().lower(), model.strip().lower()))


def _token_estimate(value: Any) -> int:
    """A deliberately conservative, dependency-free token estimate."""
    if value is None:
        return 0
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str, separators=(",", ":")
    )
    ascii_chars = sum(1 for char in text if ord(char) < 128)
    non_ascii_chars = len(text) - ascii_chars
    # English/code is roughly four chars/token; CJK and symbols need a safer
    # one-char/token estimate.  Add a small envelope for message framing.
    return max(1, math.ceil(ascii_chars / 4) + non_ascii_chars)


def estimate_prompt_tokens(messages: list[Any], tools: list[Any] | None = None) -> int:
    total = 0
    for message in messages:
        total += _token_estimate(getattr(message, "content", message)) + 4
    for tool in tools or []:
        schema = getattr(tool, "args_schema", None)
        try:
            raw_schema = schema.model_json_schema() if schema is not None else {}
        except Exception:  # a third-party tool schema must not break chat
            raw_schema = str(schema or "")
        total += _token_estimate({"name": getattr(tool, "name", ""), "parameters": raw_schema})
    return total + 8


def usage_metadata(message: Any) -> tuple[int | None, int | None, int | None]:
    raw = getattr(message, "usage_metadata", None) or {}
    if not isinstance(raw, dict):
        return None, None, None
    input_tokens = raw.get("input_tokens")
    output_tokens = raw.get("output_tokens")
    total_tokens = raw.get("total_tokens")
    return (
        int(input_tokens) if isinstance(input_tokens, (int, float)) else None,
        int(output_tokens) if isinstance(output_tokens, (int, float)) else None,
        int(total_tokens) if isinstance(total_tokens, (int, float)) else None,
    )


@dataclass
class ContextUsageTracker:
    window_tokens: int | None
    run_input_tokens: int = 0
    run_output_tokens: int = 0
    _current_input: int = 0
    _current_output: int = 0
    _has_current: bool = False
    _current_source: str = "estimate"

    def _event(self, *, phase: str, source: str, input_tokens: int, output_tokens: int | None) -> dict:
        total = input_tokens + (output_tokens or 0)
        current: dict[str, Any] = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total if output_tokens is not None else None,
            "source": source,
        }
        if self.window_tokens:
            current["percent"] = min(100, round(input_tokens / self.window_tokens * 100, 1))
        return {
            "type": "context_usage",
            "phase": phase,
            "window_tokens": self.window_tokens,
            "current": current,
            "run_total": {
                "input_tokens": self.run_input_tokens,
                "output_tokens": self.run_output_tokens,
                "total_tokens": self.run_input_tokens + self.run_output_tokens,
            },
        }

    def begin(self, phase: str, messages: list[Any], tools: list[Any] | None = None) -> dict:
        if self._has_current:
            self.run_input_tokens += self._current_input
            self.run_output_tokens += self._current_output
        self._current_input = estimate_prompt_tokens(messages, tools)
        self._current_output = 0
        self._has_current = True
        self._current_source = "estimate"
        return self._event(phase=phase, source="estimate", input_tokens=self._current_input, output_tokens=None)

    def finish(self, phase: str, message: Any) -> dict:
        exact_input, exact_output, exact_total = usage_metadata(message)
        if exact_input is not None:
            self._current_input = exact_input
        if exact_output is not None:
            self._current_output = exact_output
        elif exact_total is not None and exact_input is not None:
            self._current_output = max(0, exact_total - exact_input)
        source = "exact" if exact_input is not None else "estimate"
        self._current_source = source
        return self._event(
            phase=phase,
            source=source,
            input_tokens=self._current_input,
            output_tokens=self._current_output if source == "exact" else None,
        )

    def final(self, phase: str = "complete") -> dict:
        run_input = self.run_input_tokens + (self._current_input if self._has_current else 0)
        run_output = self.run_output_tokens + (self._current_output if self._has_current else 0)
        event = self._event(
            phase=phase,
            source=self._current_source,
            input_tokens=self._current_input,
            output_tokens=self._current_output if self._current_source == "exact" else None,
        )
        event["run_total"] = {
            "input_tokens": run_input,
            "output_tokens": run_output,
            "total_tokens": run_input + run_output,
        }
        return event
