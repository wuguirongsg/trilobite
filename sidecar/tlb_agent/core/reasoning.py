"""Normalize provider-specific reasoning content into a small internal contract."""

from __future__ import annotations

from typing import Any

REASONING_CONTENT_KEYS = (
    "reasoning_content",
    "reasoning",
    "thinking",
    "thinking_content",
    "reasoning_details",
    "thought",
)
REASONING_CONTENT_TYPES = {
    "reasoning",
    "reasoning_content",
    "thinking",
    "thinking_content",
    "thinking_delta",
    "thought",
}
_REASONING_VALUE_KEYS = (
    "text",
    "content",
    "thinking",
    "reasoning",
    "reasoning_content",
    "thinking_content",
    "summary",
)


def _is_reasoning_type(value: Any) -> bool:
    type_name = str(value or "").strip().lower()
    return (
        type_name in REASONING_CONTENT_TYPES
        or type_name.startswith("reasoning")
        or type_name.startswith("thinking")
    )


def _unique_join(parts: list[str]) -> str:
    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        if not part or part in seen:
            continue
        seen.add(part)
        result.append(part)
    return "".join(result)


def _reasoning_value_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return _unique_join([_reasoning_value_text(item) for item in value])
    if not isinstance(value, dict):
        return ""

    parts: list[str] = []
    for key in _REASONING_VALUE_KEYS:
        if key in value:
            parts.append(_reasoning_value_text(value[key]))
    return _unique_join(parts)


def visible_text_from_content(content: Any) -> str:
    """Return user-visible text while excluding structured reasoning blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(visible_text_from_content(item) for item in content)
    if isinstance(content, dict):
        if _is_reasoning_type(content.get("type")):
            return ""
        value = content.get("text")
        if value is None:
            value = content.get("content")
        return visible_text_from_content(value)
    if content is None:
        return ""
    return str(content)


def reasoning_text_from_content(content: Any) -> str:
    """Extract reasoning from typed content blocks used by LangChain providers."""
    if isinstance(content, list):
        return _unique_join([reasoning_text_from_content(item) for item in content])
    if not isinstance(content, dict) or not _is_reasoning_type(content.get("type")):
        return ""
    return _reasoning_value_text(content)


def reasoning_text_from_mapping(source: Any) -> str:
    """Extract provider reasoning fields from a raw response mapping."""
    if not isinstance(source, dict):
        return ""
    return _unique_join(
        [
            _reasoning_value_text(source[key])
            for key in REASONING_CONTENT_KEYS
            if key in source
        ]
    )


def reasoning_text_from_chunk(chunk: Any) -> str:
    """Extract one deduplicated reasoning delta from a provider message chunk."""
    parts: list[str] = []
    for source_name in ("additional_kwargs", "response_metadata"):
        source = getattr(chunk, source_name, None) or {}
        if not isinstance(source, dict):
            continue
        parts.append(reasoning_text_from_mapping(source))
    parts.append(reasoning_text_from_content(getattr(chunk, "content", "")))
    return _unique_join(parts)


class ThinkTagSplitter:
    """Split visible text from local-model ``<think>...</think>`` deltas."""

    def __init__(self) -> None:
        self._buffer = ""
        self._in_think = False
        self._hold = len("<think>") - 1

    def feed(self, text: str) -> tuple[str, str]:
        self._buffer += text
        thought = ""
        visible = ""
        while self._buffer:
            if self._in_think:
                end = self._buffer.lower().find("</think>")
                if end < 0:
                    thought += self._buffer
                    self._buffer = ""
                    break
                thought += self._buffer[:end]
                self._buffer = self._buffer[end + len("</think>"):]
                self._in_think = False
                continue

            start = self._buffer.lower().find("<think>")
            if start >= 0:
                visible += self._buffer[:start]
                self._buffer = self._buffer[start + len("<think>"):]
                self._in_think = True
                continue

            if len(self._buffer) <= self._hold:
                break
            visible += self._buffer[:-self._hold]
            self._buffer = self._buffer[-self._hold:]
            break
        return thought, visible

    def flush(self) -> tuple[str, str]:
        if not self._buffer:
            return "", ""
        if self._in_think:
            thought, visible = self._buffer, ""
        else:
            thought, visible = "", self._buffer
        self._buffer = ""
        return thought, visible
