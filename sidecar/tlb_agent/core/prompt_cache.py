"""Request-local cache breakpoints for documented Messages/OpenRouter APIs."""

from __future__ import annotations

import copy
from typing import Any


def merge_anthropic_stream_usage(event: Any, initial_usage: dict[str, Any]) -> Any:
    """Gateways may report input/cache only at start, output only at end."""
    if event.type == "message_start":
        initial_usage.update(event.message.usage.model_dump(exclude_none=True))
    elif event.type == "message_delta" and initial_usage:
        final_usage = event.usage.model_dump(exclude_none=True)
        usage = event.usage.model_copy(update={**initial_usage, **final_usage})
        return event.model_copy(update={"usage": usage})
    return event


def apply_prompt_cache(payload: dict[str, Any], *, messages_api: bool) -> dict[str, Any]:
    """Cache tools/system plus the growing history; never mutate caller history.

    Reserve at most four breakpoints, honoring caller-supplied cache policy.
    Thinking blocks are deliberately ineligible for explicit breakpoints.
    """
    result = copy.deepcopy(payload)

    def has_policy(value: Any) -> bool:
        if isinstance(value, dict):
            return "cache_control" in value or any(has_policy(v) for v in value.values())
        return isinstance(value, list) and any(has_policy(v) for v in value)

    # An explicit caller policy (including top-level automatic caching) wins.
    if has_policy(result):
        return result

    def mark_content(owner: dict[str, Any], key: str = "content") -> bool:
        content = owner.get(key)
        if isinstance(content, str):
            if not content.strip():
                return False
            content = [{"type": "text", "text": content}]
            owner[key] = content
        if not isinstance(content, list):
            return False
        allowed = {"text", "image", "tool_use", "tool_result"} if messages_api else {"text"}
        for block in reversed(content):
            if not isinstance(block, dict) or block.get("type") not in allowed:
                continue
            if block.get("type") == "text" and not str(block.get("text", "")).strip():
                continue
            block["cache_control"] = {"type": "ephemeral"}
            return True
        return False

    if messages_api:
        tools = result.get("tools")
        if isinstance(tools, list) and tools and isinstance(tools[-1], dict):
            tools[-1]["cache_control"] = {"type": "ephemeral"}
        mark_content(result, "system")
    else:
        systems = [m for m in result.get("messages", []) if m.get("role") in {"system", "developer"}]
        if systems:
            mark_content(systems[-1])
    messages = [m for m in result.get("messages", []) if m.get("role") not in {"system", "developer"}]
    for message in messages[-2:]:
        mark_content(message)
    return result


def retain_cache_usage(message: Any, usage: dict[str, Any] | None) -> None:
    """Preserve OpenRouter cache writes that LangChain's OpenAI mapping drops."""
    if not usage or not getattr(message, "usage_metadata", None):
        return
    raw_details = usage.get("prompt_tokens_details") or {}
    details = message.usage_metadata.setdefault("input_token_details", {})
    for source, target in (("cached_tokens", "cache_read"), ("cache_write_tokens", "cache_creation")):
        if target == "cache_read" and any(k in details for k in ("cache_read", "priority_cache_read", "flex_cache_read")):
            continue
        value = raw_details.get(source)
        if isinstance(value, int) and value >= 0:
            details[target] = value
    if not any(k in details for k in ("cache_read", "priority_cache_read", "flex_cache_read")):
        value = usage.get("prompt_cache_hit_tokens")
        if isinstance(value, int) and value >= 0:
            details["cache_read"] = value
