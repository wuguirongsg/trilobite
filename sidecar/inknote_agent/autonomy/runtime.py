from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from inknote_agent.core.settings import AgentSettings

from .models import (
    Drive,
    ExplorationCandidate,
    GoalBudget,
    GoalSeed,
    GoalStatus,
    PerceptEvent,
)
from .reflex import ReflexConfig, ReflexState, RuleReflexEngine
from .sensors.test_run import TestRunReport, adapt_test_run

logger = logging.getLogger(__name__)

_WAKEABLE = {GoalStatus.PROPOSED, GoalStatus.WAITING}
_BUSY = {GoalStatus.QUEUED, GoalStatus.ACTIVE}


class AutonomyRuntime:
    """Persistent side-channel observer.

    Generation 0 records and scores events but never executes a candidate.
    The scheduler may queue due goals; it does not run observations.
    """

    def __init__(
        self,
        data_dir: Path,
        *,
        config: ReflexConfig | None = None,
        clock: Callable[[], float] = time.time,
        max_concurrent_wakes: int = 1,
    ) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.data_dir / "events.jsonl"
        self.state_path = self.data_dir / "reflex-state.json"
        self._clock = clock
        self._max_concurrent_wakes = max(1, int(max_concurrent_wakes))
        self._lock = threading.RLock()
        self._goals: list[GoalSeed] = []
        self._paused = False
        self._wake_leases: dict[str, float] = {}
        self.engine = RuleReflexEngine(config=config, state=self._load_state())

    def ingest(self, event: PerceptEvent) -> ExplorationCandidate | None:
        normalized = event.normalized()
        with self._lock:
            with self.events_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(normalized.as_dict(), ensure_ascii=False) + "\n")
            candidate = self.engine.ingest(normalized)
            if candidate is not None:
                candidate = self._promote_candidate(candidate, normalized)
            self._save_state()
            return candidate

    def ingest_test_run(self, report: TestRunReport) -> ExplorationCandidate | None:
        payload_ref = ""
        excerpt = report.log_excerpt or ""
        if excerpt:
            run_id = str(uuid.uuid4())
            log_dir = self.data_dir / "test-logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{run_id}.log").write_text(excerpt[:8192], encoding="utf-8")
            payload_ref = f"test-log:{run_id}"
        elif report.log_ref:
            payload_ref = report.log_ref.strip()[:1000]
        return self.ingest(adapt_test_run(report, payload_ref=payload_ref))

    def tick(self, now: float | None = None) -> dict[str, Any]:
        current = float(now if now is not None else self._clock())
        with self._lock:
            self.engine.decay(current)
            if not self._paused:
                self._wake_due_goals(current)
            self._save_state()
            return self._snapshot_unlocked(current)

    def set_scheduler_paused(self, paused: bool) -> dict[str, Any]:
        with self._lock:
            self._paused = bool(paused)
            self._save_state()
            return self._snapshot_unlocked()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_unlocked()

    def _snapshot_unlocked(self, now: float | None = None) -> dict[str, Any]:
        current = float(now if now is not None else self._clock())
        state = self.engine.state
        next_wake_at, wait_reason = self._scheduler_view(current)
        return {
            "mode": "observe_only",
            "implemented": True,
            "automatic_execution": False,
            "paused": self._paused,
            "next_wake_at": next_wake_at,
            "wait_reason": wait_reason,
            "drives": {
                drive.value: round(state.drives[drive], 6)
                for drive in Drive
            },
            "candidates": [
                candidate.as_dict() for candidate in state.candidates
            ],
            "goals": [goal.as_dict() for goal in self._goals],
            "seen_event_keys": len(state.seen_counts),
            "last_updated_at": state.last_updated_at,
            "recent_events": self._load_recent_events(),
        }

    def _wake_due_goals(self, now: float) -> None:
        busy = sum(1 for goal in self._goals if goal.status in _BUSY)
        for index, goal in enumerate(self._goals):
            if busy >= self._max_concurrent_wakes:
                break
            if not self._is_due(goal, now):
                continue
            self._goals[index] = replace(
                goal,
                status=GoalStatus.QUEUED,
                updated_at=now,
            )
            if goal.next_check_at is not None:
                self._wake_leases[goal.id] = float(goal.next_check_at)
            busy += 1
        self._sort_goals()

    def _is_due(self, goal: GoalSeed, now: float) -> bool:
        if goal.status not in _WAKEABLE:
            return False
        if goal.next_check_at is None or goal.next_check_at > now:
            return False
        return self._wake_leases.get(goal.id) != goal.next_check_at

    def _scheduler_view(self, now: float) -> tuple[float | None, str | None]:
        pending = [
            goal
            for goal in self._goals
            if goal.status in _WAKEABLE
            and goal.next_check_at is not None
            and self._wake_leases.get(goal.id) != goal.next_check_at
        ]
        if not pending:
            return None, None
        due = [goal for goal in pending if goal.next_check_at is not None and goal.next_check_at <= now]
        future = [goal for goal in pending if goal.next_check_at is not None and goal.next_check_at > now]
        if self._paused:
            return min(goal.next_check_at for goal in pending if goal.next_check_at is not None), "paused"
        busy = sum(1 for goal in self._goals if goal.status in _BUSY)
        if due and busy >= self._max_concurrent_wakes:
            return min(goal.next_check_at for goal in due if goal.next_check_at is not None), "concurrency"
        if future and not due:
            return min(goal.next_check_at for goal in future if goal.next_check_at is not None), "scheduled"
        return None, None

    def transition_goal(self, goal_id: str, action: str) -> GoalSeed:
        transitions = {
            "pause": (
                {
                    GoalStatus.PROPOSED,
                    GoalStatus.QUEUED,
                    GoalStatus.ACTIVE,
                    GoalStatus.WAITING,
                },
                GoalStatus.PAUSED,
            ),
            "resume": ({GoalStatus.PAUSED}, GoalStatus.PROPOSED),
            "dismiss": (
                {
                    GoalStatus.PROPOSED,
                    GoalStatus.QUEUED,
                    GoalStatus.ACTIVE,
                    GoalStatus.WAITING,
                    GoalStatus.PAUSED,
                },
                GoalStatus.DISMISSED,
            ),
        }
        if action not in transitions:
            raise ValueError(f"unsupported goal action: {action}")
        allowed, target = transitions[action]
        with self._lock:
            for index, goal in enumerate(self._goals):
                if goal.id != goal_id:
                    continue
                if goal.status not in allowed:
                    raise ValueError(
                        f"cannot {action} goal in {goal.status.value} state"
                    )
                updated = replace(
                    goal,
                    status=target,
                    updated_at=self._clock(),
                )
                self._goals[index] = updated
                self._sort_goals()
                self._save_state()
                return updated
        raise KeyError(goal_id)

    def _promote_candidate(
        self,
        candidate: ExplorationCandidate,
        event: PerceptEvent,
    ) -> ExplorationCandidate:
        evidence_ref = event.payload_ref or f"event:{event.id}"
        existing_index = next(
            (
                index
                for index, goal in enumerate(self._goals)
                if goal.dedupe_key == candidate.dedupe_key
            ),
            None,
        )
        candidate_status = "promoted"
        if existing_index is None:
            goal = GoalSeed(
                dedupe_key=candidate.dedupe_key,
                drive=candidate.drive,
                title=candidate.title,
                reason=candidate.reason,
                observation_intent=candidate.observation_intent,
                evidence_refs=(evidence_ref,),
                expected_value=round(
                    candidate.activation * candidate.expected_information_gain,
                    6,
                ),
                urgency=candidate.activation,
                estimated_cost=event.cost,
                budget=GoalBudget(),
                stop_conditions=self._stop_conditions(candidate.drive),
                candidate_ids=(candidate.id,),
                created_at=candidate.created_at,
                updated_at=candidate.created_at,
                next_check_at=candidate.created_at,
            )
            self._goals.insert(0, goal)
            del self._goals[self.engine.config.max_candidates :]
        else:
            candidate_status = "merged"
            goal = self._goals[existing_index]
            evidence_refs = tuple(dict.fromkeys((*goal.evidence_refs, evidence_ref)))
            candidate_ids = tuple(dict.fromkeys((*goal.candidate_ids, candidate.id)))
            updated = replace(
                goal,
                evidence_refs=evidence_refs,
                candidate_ids=candidate_ids,
                expected_value=max(
                    goal.expected_value,
                    round(
                        candidate.activation * candidate.expected_information_gain,
                        6,
                    ),
                ),
                urgency=max(goal.urgency, candidate.activation),
                estimated_cost=max(goal.estimated_cost, event.cost),
                updated_at=candidate.created_at,
            )
            self._goals.pop(existing_index)
            self._goals.insert(0, updated)

        self._sort_goals()

        promoted = replace(candidate, status=candidate_status)
        self.engine.state.candidates = [
            promoted if item.id == candidate.id else item
            for item in self.engine.state.candidates
        ]
        return promoted

    def _sort_goals(self) -> None:
        status_rank = {
            GoalStatus.PROPOSED: 0,
            GoalStatus.QUEUED: 0,
            GoalStatus.ACTIVE: 0,
            GoalStatus.WAITING: 0,
            GoalStatus.PAUSED: 1,
            GoalStatus.COMPLETED: 2,
            GoalStatus.DISMISSED: 2,
        }
        self._goals.sort(
            key=lambda goal: (
                status_rank[goal.status],
                -(goal.expected_value + goal.urgency - goal.estimated_cost),
                -goal.updated_at,
            )
        )

    @staticmethod
    def _stop_conditions(drive: Drive) -> tuple[str, ...]:
        drive_condition = {
            Drive.FAILURE: "The smallest reproducible cause is isolated or cannot be reproduced.",
            Drive.CONTRADICTION: "The conflicting claims are reconciled or require a user decision.",
            Drive.STALENESS: "One authoritative source confirms whether a material update exists.",
            Drive.UNFINISHED: "A next executable step or an external blocker is identified.",
            Drive.OPPORTUNITY: "The signal is validated against an active long-term goal.",
            Drive.UNCERTAINTY: "The minimum evidence needed to reduce uncertainty is acquired.",
        }[drive]
        return (
            drive_condition,
            "The goal budget is exhausted.",
            "New evidence becomes repetitive or no longer changes the conclusion.",
        )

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
                    dedupe_key=str(item.get("dedupe_key", "")),
                    created_at=float(item["created_at"]),
                    status=item.get("status", "proposed"),
                )
                for item in raw.get("candidates", [])
            ]
            self._goals = [self._goal_from_dict(item) for item in raw.get("goals", [])]
            self._sort_goals()
            self._paused = bool(raw.get("paused", False))
            self._wake_leases = {
                str(key): float(value)
                for key, value in raw.get("wake_leases", {}).items()
            }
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
            self._goals = []
            self._paused = False
            self._wake_leases = {}
            return ReflexState()

    @staticmethod
    def _goal_from_dict(item: dict[str, Any]) -> GoalSeed:
        budget = item.get("budget", {})
        return GoalSeed(
            id=str(item["id"]),
            dedupe_key=str(item["dedupe_key"]),
            drive=Drive(item["drive"]),
            title=str(item["title"]),
            reason=str(item["reason"]),
            observation_intent=str(item["observation_intent"]),
            evidence_refs=tuple(str(value) for value in item.get("evidence_refs", [])),
            expected_value=float(item["expected_value"]),
            urgency=float(item["urgency"]),
            estimated_cost=float(item["estimated_cost"]),
            budget=GoalBudget(
                max_wall_seconds=int(budget.get("max_wall_seconds", 300)),
                max_tokens=int(budget.get("max_tokens", 4000)),
                max_tool_calls=int(budget.get("max_tool_calls", 5)),
                max_network_requests=int(budget.get("max_network_requests", 0)),
            ),
            stop_conditions=tuple(
                str(value) for value in item.get("stop_conditions", [])
            ),
            candidate_ids=tuple(str(value) for value in item.get("candidate_ids", [])),
            created_at=float(item["created_at"]),
            updated_at=float(item["updated_at"]),
            next_check_at=(
                float(item["next_check_at"])
                if item.get("next_check_at") is not None
                else None
            ),
            status=GoalStatus(item.get("status", GoalStatus.PROPOSED.value)),
        )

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
            "goals": [goal.as_dict() for goal in self._goals],
            "paused": self._paused,
            "wake_leases": self._wake_leases,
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
        logger.warning(
            "autonomy persistence disabled: missing INKNOTE_APP_DATA_DIR and INKNOTE_VAULT_PATH"
        )
        raise RuntimeError(
            "autonomy persistence requires INKNOTE_APP_DATA_DIR or INKNOTE_VAULT_PATH"
        )
    return root / "trilobite-autonomy"


def get_autonomy_runtime() -> AutonomyRuntime:
    global _runtime
    if _runtime is not None:
        return _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = AutonomyRuntime(_default_data_dir())
    return _runtime
