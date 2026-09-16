"""Per-conversation discovery cache.

Chat system prompts are rebuilt on every turn and are *not* persisted in the
conversation history. "Inject project rules and repo context once per
conversation" is therefore realized as: emit the full section on the first turn
of a session (or whenever it changes), and a compact stub on later turns so the
runtime neither re-derives nor re-broadcasts unchanged context.
"""

from __future__ import annotations

import hashlib

_STATE: dict[str, dict[str, str]] = {}


def fingerprint(*parts: str) -> str:
    joined = "\x00".join(parts)
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16]


def changed(session_id: str | None, key: str, value: str) -> bool:
    """Record ``value`` for ``(session_id, key)`` and report whether it changed.

    Anonymous sessions (empty ``session_id``) always report ``True`` so the full
    section is injected, matching the pre-cache behavior.
    """
    sid = (session_id or "").strip()
    if not sid:
        return True
    bucket = _STATE.setdefault(sid, {})
    if bucket.get(key) == value:
        return False
    bucket[key] = value
    return True


def reset() -> None:
    _STATE.clear()
