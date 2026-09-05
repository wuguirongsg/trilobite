from __future__ import annotations

import json
import threading
from collections import deque
from pathlib import Path
from typing import Any

from inknote_agent.core.settings import AgentSettings

from .models import Drive, ExplorationCandidate, PerceptEvent
from .reflex import ReflexConfig, ReflexState, RuleReflexEngine


class AutonomyRuntime:
    """Persistent side-channel observer.

    Generation 0 records and scores events but never executes a candidate.
    """

    def __init__(
        self,
        data_dir: Path,
        *,
        config: ReflexConfig | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.data_dir / "events.jsonl"
        self.state_path = self.data_dir / "reflex-state.json"
        self._lock = threading.RLock()
        self.engine = RuleReflexEngine(config=config, state=self._load_state())

    def ingest(self, event: PerceptEvent) -> ExplorationCandidate | None:
        normalized = event.normalized()
        with self._lock:
            with self.events_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(normalized.as_dict(), ensure_ascii=False) + "\n")
            candidate = self.engine.ingest(normalized)
            self._save_state()
            return candidate

    def tick(self, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            self.engine.decay(now)
            self._save_state()
            return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = self.engine.state
            return {
                "mode": "observe_only",
                "implemented": True,
                "automatic_execution": False,
                "drives": {
                    drive.value: round(state.drives[drive], 6)
                    for drive in Drive
                },
                "candidates": [
                    candidate.as_dict() for candidate in state.candidates
                ],
                "seen_event_keys": len(state.seen_counts),
                "last_updated_at": state.last_updated_at,
                "recent_events": self._load_recent_events(),
            }

    def _load_recent_events(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return a bounded audit tail without loading an unbounded event log."""
        if not self.events_path.exists():
            return []
        items: deque[dict[str, Any]] = deque(maxlen=max(1, limit))
        try:
            with self.events_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(item, dict):
                        items.append(item)
        except OSError:
            return []
        return list(reversed(items))

    def _load_state(self) -> ReflexState:
        if not self.state_path.exists():
            return ReflexState()
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            drives = {
                drive: float(raw.get("drives", {}).get(drive.value, 0.0))
                for drive in Drive
            }
            candidates = [
                ExplorationCandidate(
                    id=item["id"],
                    event_id=item["event_id"],
                    drive=Drive(item["drive"]),
                    title=item["title"],
                    reason=item["reason"],
                    observation_intent=item["observation_intent"],
                    activation=float(item["activation"]),
                    expected_information_gain=float(
                        item["expected_information_gain"]
                    ),
                    created_at=float(item["created_at"]),
                    status=item.get("status", "proposed"),
                )
                for item in raw.get("candidates", [])
            ]
            return ReflexState(
                drives=drives,
                seen_counts={
                    str(key): int(value)
                    for key, value in raw.get("seen_counts", {}).items()
                },
                cooldown_until={
                    str(key): float(value)
                    for key, value in raw.get("cooldown_until", {}).items()
                },
                candidates=candidates,
                last_updated_at=float(raw.get("last_updated_at", 0.0)),
            )
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return ReflexState()

    def _save_state(self) -> None:
        state = self.engine.state
        payload = {
            "drives": {
                drive.value: state.drives[drive]
                for drive in Drive
            },
            "seen_counts": state.seen_counts,
            "cooldown_until": state.cooldown_until,
            "candidates": [
                candidate.as_dict() for candidate in state.candidates
            ],
            "last_updated_at": state.last_updated_at,
        }
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.state_path)


_runtime: AutonomyRuntime | None = None
_runtime_lock = threading.Lock()


def _default_data_dir() -> Path:
    settings = AgentSettings()
    if settings.inknote_app_data_dir:
        root = Path(settings.inknote_app_data_dir)
    elif settings.inknote_vault_path:
        root = Path(settings.inknote_vault_path) / ".inknote" / "agent-scratch"
    else:
        root = Path.cwd() / ".trilobite"
    return root / "trilobite-autonomy"


def get_autonomy_runtime() -> AutonomyRuntime:
    global _runtime
    if _runtime is not None:
        return _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = AutonomyRuntime(_default_data_dir())
    return _runtime
