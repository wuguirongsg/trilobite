from __future__ import annotations

from typing import Any

WINDOW_SECONDS = 86_400
FRESH_SECONDS = 3_600
AGING_SECONDS = 21_600
SITUATION_EVENT_LIMIT = 200

# Channels the situation view always accounts for.
# `unplugged` means no sensor exists yet — an honest coverage gap.
CHANNELS: tuple[tuple[str, str], ...] = (
    ("user", "connected"),
    ("tool", "connected"),
    ("process", "connected"),
    ("self", "connected"),
    ("web", "unplugged"),
    ("filesystem", "unplugged"),
    ("physical", "unplugged"),
)


def is_investigable_key(dedupe_key: str) -> bool:
    return (dedupe_key or "").startswith("test-run:")


def compile_situation(
    events: list[dict[str, Any]],
    *,
    now: float,
    window_seconds: int = WINDOW_SECONDS,
    connected_channels: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Compress percepts into a current-world snapshot. No LLM."""
    cutoff = float(now) - max(1, int(window_seconds))
    in_window = [
        item
        for item in events
        if isinstance(item, dict)
        and float(item.get("observed_at") or 0.0) >= cutoff
    ]

    groups: dict[str, list[dict[str, Any]]] = {}
    for item in in_window:
        key = str(item.get("dedupe_key") or "").strip() or (
            f"{item.get('source', 'unknown')}:{item.get('kind', 'unknown')}:"
            f"{item.get('id', '')}"
        )
        groups.setdefault(key, []).append(item)

    facts: list[dict[str, Any]] = []
    for key, items in groups.items():
        items.sort(key=lambda item: float(item.get("observed_at") or 0.0))
        latest = items[-1]
        observed_at = float(latest.get("observed_at") or now)
        age = max(0.0, float(now) - observed_at)
        if age <= FRESH_SECONDS:
            freshness = "fresh"
        elif age <= AGING_SECONDS:
            freshness = "aging"
        else:
            freshness = "stale"
        summary = str(latest.get("summary") or "").strip()
        facts.append(
            {
                "id": str(latest.get("id") or key),
                "channel": str(latest.get("source") or "unknown"),
                "kind": str(latest.get("kind") or "unknown"),
                "summary": summary,
                "evidence_ref": str(
                    latest.get("payload_ref") or f"event:{latest.get('id', '')}"
                ),
                "event_id": str(latest.get("id") or ""),
                "dedupe_key": key,
                "observed_at": observed_at,
                "occurrences": len(items),
                "freshness": freshness,
                "disposition": (
                    "investigable" if is_investigable_key(key) else "recorded"
                ),
            }
        )
    facts.sort(key=lambda item: -float(item["observed_at"]))

    channels: list[dict[str, Any]] = []
    gap_count = 0
    connected = set(connected_channels)
    for source, wiring in CHANNELS:
        if source in connected:
            wiring = "connected"
        matching = [
            item for item in in_window if str(item.get("source") or "") == source
        ]
        last_observed_at = (
            max(float(item.get("observed_at") or 0.0) for item in matching)
            if matching
            else None
        )
        if wiring == "unplugged":
            coverage = "unplugged"
            gap_count += 1
        elif matching:
            coverage = "active"
        else:
            coverage = "quiet"
        channels.append(
            {
                "source": source,
                "coverage": coverage,
                "fact_count": len(matching),
                "last_observed_at": last_observed_at,
            }
        )

    stale_count = sum(1 for fact in facts if fact["freshness"] == "stale")
    return {
        "window_seconds": int(window_seconds),
        "compiled_at": float(now),
        "facts": facts,
        "channels": channels,
        "recorded_count": len(facts),
        "stale_count": stale_count,
        "gap_count": gap_count,
    }
