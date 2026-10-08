from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from tlb_agent.core.settings import AgentSettings

from .event_store import EVENTS_DB_NAME, MAX_EVENTS, RETENTION_DAYS, EventStore
from .models import (
    AttentionItem,
    Drive,
    ExplorationCandidate,
    GoalBudget,
    GoalSeed,
    GoalStatus,
    ObservationIntent,
    OutcomeEvent,
    OutcomeResult,
    PerceptEvent,
)
from .observer import TestDiagnosticObserver
from .reflex import ReflexConfig, ReflexState, RuleReflexEngine
from .sensors.test_run import TestRunReport, adapt_test_run
from .sensors.web_world import WebWorldSensor
from .situation import (
    SITUATION_EVENT_LIMIT,
    compile_situation,
    is_investigable_key,
)

logger = logging.getLogger(__name__)

_WAKEABLE = {GoalStatus.PROPOSED, GoalStatus.WAITING}
_BUSY = {GoalStatus.QUEUED, GoalStatus.ACTIVE}
_PRUNE_INTERVAL_SECONDS = 3600.0


class AutonomyRuntime:
    """Persistent side-channel observer.

    Generation 0 records events, queues due goals, and may run a bounded
    read-only test diagnosis. It never writes the user's workspace.
    """

    def __init__(
        self,
        data_dir: Path,
        *,
        config: ReflexConfig | None = None,
        clock: Callable[[], float] = time.time,
        max_concurrent_wakes: int = 1,
        workspace_dir: Path | None = None,
        observer: TestDiagnosticObserver | None = None,
        web_world: WebWorldSensor | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.data_dir / "events.jsonl"
        self.event_store = EventStore(self.data_dir / EVENTS_DB_NAME)
        self.event_store.migrate_jsonl(self.events_path)
        self._last_prune_at = 0.0
        self.state_path = self.data_dir / "reflex-state.json"
        self._clock = clock
        self._max_concurrent_wakes = max(1, int(max_concurrent_wakes))
        self._lock = threading.RLock()
        # 网络抓取可能耗时数十秒，用它保证同一时刻只有一个 web poll 在跑。
        self._web_poll_lock = threading.Lock()
        self._goals: list[GoalSeed] = []
        self._paused = False
        self._wake_leases: dict[str, float] = {}
        self._observations: list[dict[str, Any]] = []
        self._outcomes: list[OutcomeEvent] = []
        self._attention: list[AttentionItem] = []
        self._health_alerts: list[dict[str, Any]] = []
        self._loop_fingerprints: dict[str, str] = {}
        self._tool_calls_total = 0
        self.workspace_dir = Path(workspace_dir) if workspace_dir else None
        self._observer = observer
        self._web_world = web_world or WebWorldSensor(self.data_dir, clock=self._clock)
        self.engine = RuleReflexEngine(config=config, state=self._load_state())

    def ingest(self, event: PerceptEvent) -> ExplorationCandidate | None:
        normalized = event.normalized()
        with self._lock:
            self.event_store.insert(normalized.as_dict())
            investigable = is_investigable_key(normalized.dedupe_key)
            candidate = self.engine.ingest(
                normalized,
                form_candidate=investigable,
            )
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
            self._compact_history(current)
            self._save_state()
            return self._snapshot_unlocked(current)

    def observe_due(self, now: float | None = None) -> dict[str, Any]:
        current = float(now if now is not None else self._clock())
        with self._lock:
            if self._paused:
                return self._snapshot_unlocked(current)
            due_ids = [
                goal.id
                for goal in self._goals
                if goal.status is GoalStatus.QUEUED
                and goal.dedupe_key.startswith("test-run:")
            ]
        for goal_id in due_ids:
            self._run_observation(goal_id, current)
        with self._lock:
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

    def query_events(self, **filters: Any) -> tuple[list[dict[str, Any]], str | None]:
        return self.event_store.query(**filters)

    def read_test_log(self, run_id: str) -> str | None:
        safe = "".join(ch for ch in str(run_id) if ch.isalnum() or ch in "-_")
        if not safe or safe != str(run_id):
            return None
        path = self.data_dir / "test-logs" / f"{safe}.log"
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")[:65_536]

    def set_web_interests(self, topic_ids: list[str]) -> dict[str, Any]:
        self._web_world.set_topics(topic_ids)
        return self.snapshot()

    def poll_web_world(self, now: float | None = None) -> dict[str, Any]:
        current = float(now if now is not None else self._clock())
        if self._paused:
            return self.snapshot()
        # 网络抓取是同步阻塞的（requests / Playwright Sync），且要读写 web-world
        # 状态文件；非阻塞守卫确保同一时刻只有一个 poll 在跑，避免并发抓取与
        # 状态交错。调用方（scheduler / HTTP 路由）应把它放到工作线程执行。
        if not self._web_poll_lock.acquire(blocking=False):
            logger.debug("web world poll skipped: a poll is already running")
            return self.snapshot()
        try:
            try:
                events = self._web_world.poll(current)
            except Exception:  # noqa: BLE001 — web poll must not stop the autonomy loop
                logger.exception("web world poll failed")
                return self.snapshot()
            for event in events:
                self.ingest(event)
            return self.snapshot()
        finally:
            self._web_poll_lock.release()

    def _snapshot_unlocked(self, now: float | None = None) -> dict[str, Any]:
        current = float(now if now is not None else self._clock())
        state = self.engine.state
        next_wake_at, wait_reason = self._scheduler_view(current)
        recent_events = self._load_recent_events(limit=SITUATION_EVENT_LIMIT)
        web_world = self._web_world.snapshot()
        connected = ("web",) if web_world.get("connected") else ()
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
            "observations": list(self._observations),
            "outcomes": [item.as_dict() for item in self._outcomes],
            "attention_items": [item.as_dict() for item in self._attention],
            "health_alerts": list(self._health_alerts),
            "metrics": self._metrics(),
            "seen_event_keys": len(state.seen_counts),
            "last_updated_at": state.last_updated_at,
            "recent_events": recent_events[:20],
            "situation": compile_situation(
                recent_events,
                now=current,
                connected_channels=connected,
            ),
            "web_world": web_world,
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

    def _run_observation(self, goal_id: str, now: float) -> None:
        with self._lock:
            goal = next((item for item in self._goals if item.id == goal_id), None)
            if goal is None or goal.status is not GoalStatus.QUEUED:
                return
            index = next(i for i, item in enumerate(self._goals) if item.id == goal.id)
            self._goals[index] = replace(goal, status=GoalStatus.ACTIVE, updated_at=now)
            log_ref = next(
                (ref for ref in goal.evidence_refs if ref.startswith("test-log:")),
                "",
            )
            command = goal.dedupe_key.removeprefix("test-run:")
            intent = ObservationIntent(
                question=goal.observation_intent,
                belief_to_update=goal.reason,
                acceptable_sources=("log", "git_diff", "whitelist_test"),
                expected_information_gain=goal.expected_value,
                budget=goal.budget,
                allowed_actions=("read_log", "read_diff", "run_whitelist_test"),
                stop_conditions=goal.stop_conditions,
            )
            observer = self._observer or self._default_observer(goal.id)
            evidence_seed = goal.evidence_refs
            budget = goal.budget
            fingerprint = f"{goal.dedupe_key}"
            if self._loop_fingerprints.get(goal.id) == fingerprint:
                for item in self._observations:
                    if item.get("goal_id") == goal_id:
                        item["stop_reason"] = "loop_detected"
                        break
                self._goals[index] = replace(
                    goal,
                    status=GoalStatus.WAITING,
                    updated_at=now,
                    next_check_at=now + 3600.0,
                )
                self._sort_goals()
                return
        result = observer.run(
            intent,
            log_ref=log_ref,
            source_command=command,
            started_at=now,
        )
        evidence_refs = tuple(
            dict.fromkeys(
                (
                    *evidence_seed,
                    *(step.evidence_ref for step in result.steps if step.evidence_ref),
                )
            )
        )
        record = {
            "id": intent.id,
            "goal_id": goal_id,
            **result.as_dict(),
            "current_step": result.steps[-1].action if result.steps else None,
            "budget": budget.as_dict(),
            "started_at": now,
            "finished_at": self._clock(),
        }
        with self._lock:
            self._observations.insert(0, record)
            del self._observations[20:]
            current = next((item for item in self._goals if item.id == goal_id), None)
            if current is None or current.status in {GoalStatus.PAUSED, GoalStatus.DISMISSED}:
                return
            self._goals[next(i for i, item in enumerate(self._goals) if item.id == goal_id)] = replace(
                current,
                evidence_refs=evidence_refs,
                updated_at=self._clock(),
            )
            if result.stop_reason != "cancelled":
                self._loop_fingerprints[goal_id] = fingerprint
                self._tool_calls_total += int(result.usage.tool_calls)
                self._apply_outcome(goal_id, intent.id, result, now)
            self._sort_goals()

    def _default_observer(self, goal_id: str) -> TestDiagnosticObserver:
        workspace = self.workspace_dir
        if workspace is None:
            vault = AgentSettings().tlb_vault_path
            workspace = Path(vault) if vault else self.data_dir
        return TestDiagnosticObserver(
            workspace_dir=workspace,
            read_log=self._read_test_log,
            clock=self._clock,
            should_cancel=lambda: self._observation_cancelled(goal_id),
        )

    def _read_test_log(self, log_ref: str) -> str:
        if not log_ref.startswith("test-log:"):
            return ""
        path = self.data_dir / "test-logs" / f"{log_ref.removeprefix('test-log:')}.log"
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")[:8192]

    def _observation_cancelled(self, goal_id: str) -> bool:
        if self._paused:
            return True
        goal = next((item for item in self._goals if item.id == goal_id), None)
        return goal is None or goal.status in {GoalStatus.PAUSED, GoalStatus.DISMISSED}

    def _apply_outcome(
        self,
        goal_id: str,
        intent_id: str,
        result: Any,
        now: float,
    ) -> None:
        from .observer import ObservationResult

        assert isinstance(result, ObservationResult)
        goal = next((item for item in self._goals if item.id == goal_id), None)
        if goal is None:
            return
        uncertainty_before = self.engine.state.drives[Drive.UNCERTAINTY]
        test_step = next(
            (step for step in reversed(result.steps) if step.action == "run_whitelist_test"),
            None,
        )
        if result.stop_reason == "tool_error":
            kind = OutcomeResult.FAILED
            progress = 0.0
            next_check = now + 300.0
            status = GoalStatus.WAITING
            attention = True
            summary = result.steps[-1].summary if result.steps else "observation tool error"
        elif test_step is not None and test_step.status == "ok":
            kind = OutcomeResult.USEFUL
            progress = 1.0
            next_check = None
            status = GoalStatus.COMPLETED
            attention = True
            summary = test_step.summary
            self.engine.state.drives[Drive.FAILURE] *= 0.25
            self.engine.state.drives[Drive.UNCERTAINTY] *= 0.5
        else:
            kind = OutcomeResult.INCONCLUSIVE
            progress = 0.2
            next_check = now + 300.0
            status = GoalStatus.WAITING
            attention = False
            summary = test_step.summary if test_step else result.stop_reason
            self.engine.state.drives[Drive.UNCERTAINTY] = max(
                0.0,
                self.engine.state.drives[Drive.UNCERTAINTY] - 0.05,
            )
        for drive in Drive:
            self.engine.state.drives[drive] = max(0.0, min(1.0, self.engine.state.drives[drive]))
        uncertainty_after = self.engine.state.drives[Drive.UNCERTAINTY]
        evidence = tuple(
            dict.fromkeys(
                (
                    *goal.evidence_refs,
                    *(step.evidence_ref for step in result.steps if step.evidence_ref),
                )
            )
        )
        outcome = OutcomeEvent(
            goal_id=goal_id,
            intent_id=intent_id,
            evidence_refs=evidence,
            uncertainty_before=round(uncertainty_before, 6),
            uncertainty_after=round(uncertainty_after, 6),
            goal_progress=progress,
            result=kind,
            capability_gaps=(),
            next_check_at=next_check,
            user_attention_required=attention,
            summary=summary[:500],
            created_at=now,
        )
        self._outcomes.insert(0, outcome)
        del self._outcomes[50:]
        index = next(i for i, item in enumerate(self._goals) if item.id == goal_id)
        self._goals[index] = replace(
            goal,
            status=status,
            evidence_refs=evidence,
            updated_at=now,
            next_check_at=next_check,
        )
        if attention:
            item = AttentionItem(
                title=goal.title,
                summary=summary[:240],
                kind="result" if kind is OutcomeResult.USEFUL else "pending",
                outcome_id=outcome.id,
                goal_id=goal_id,
                created_at=now,
                enter_chat=True,
            )
            self._attention.insert(0, item)
            del self._attention[50:]

    def feedback_attention(self, item_id: str, action: str) -> dict[str, Any]:
        if action not in {"adopt", "ignore"}:
            raise ValueError(f"unsupported attention action: {action}")
        with self._lock:
            index = next(
                (i for i, item in enumerate(self._attention) if item.id == item_id),
                None,
            )
            if index is None:
                raise KeyError(item_id)
            item = self._attention[index]
            status = "adopted" if action == "adopt" else "ignored"
            self._attention[index] = replace(item, status=status)
            self._outcomes = [
                replace(outcome, user_feedback=action)
                if outcome.id == item.outcome_id
                else outcome
                for outcome in self._outcomes
            ]
            self._save_state()
            return self._snapshot_unlocked()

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
        return self.event_store.recent(limit)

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
            self._observations = [
                item
                for item in raw.get("observations", [])
                if isinstance(item, dict)
            ][:20]
            self._outcomes = [
                self._outcome_from_dict(item)
                for item in raw.get("outcomes", [])
                if isinstance(item, dict)
            ][:50]
            self._attention = [
                self._attention_from_dict(item)
                for item in raw.get("attention_items", [])
                if isinstance(item, dict)
            ][:50]
            self._loop_fingerprints = {
                str(key): str(value)
                for key, value in raw.get("loop_fingerprints", {}).items()
            }
            self._tool_calls_total = int(raw.get("tool_calls_total", 0))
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
            return self._recover_corrupt_state()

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

    @staticmethod
    def _outcome_from_dict(item: dict[str, Any]) -> OutcomeEvent:
        return OutcomeEvent(
            id=str(item["id"]),
            goal_id=str(item["goal_id"]),
            intent_id=str(item["intent_id"]),
            evidence_refs=tuple(str(value) for value in item.get("evidence_refs", [])),
            uncertainty_before=float(item["uncertainty_before"]),
            uncertainty_after=float(item["uncertainty_after"]),
            goal_progress=float(item["goal_progress"]),
            result=OutcomeResult(item["result"]),
            capability_gaps=tuple(str(value) for value in item.get("capability_gaps", [])),
            next_check_at=(
                float(item["next_check_at"])
                if item.get("next_check_at") is not None
                else None
            ),
            user_attention_required=bool(item.get("user_attention_required", False)),
            summary=str(item.get("summary", "")),
            created_at=float(item.get("created_at", 0.0)),
            user_feedback=item.get("user_feedback"),
        )

    @staticmethod
    def _attention_from_dict(item: dict[str, Any]) -> AttentionItem:
        return AttentionItem(
            id=str(item["id"]),
            title=str(item["title"]),
            summary=str(item["summary"]),
            kind=str(item.get("kind", "result")),
            outcome_id=str(item["outcome_id"]),
            goal_id=str(item["goal_id"]),
            created_at=float(item.get("created_at", 0.0)),
            status=str(item.get("status", "pending")),
            enter_chat=bool(item.get("enter_chat", False)),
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
            "observations": list(self._observations),
            "outcomes": [item.as_dict() for item in self._outcomes],
            "attention_items": [item.as_dict() for item in self._attention],
            "paused": self._paused,
            "wake_leases": self._wake_leases,
            "loop_fingerprints": self._loop_fingerprints,
            "tool_calls_total": self._tool_calls_total,
            "last_updated_at": state.last_updated_at,
        }
        encoded = json.dumps(payload, ensure_ascii=False, indent=2)
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(encoded, encoding="utf-8")
        temporary.replace(self.state_path)
        healthy = self.data_dir / "reflex-state.healthy.json"
        healthy.write_text(encoded, encoding="utf-8")

    def _recover_corrupt_state(self) -> ReflexState:
        try:
            stamp = int(self._clock())
            corrupt = self.data_dir / f"reflex-state.corrupt-{stamp}.json"
            if self.state_path.exists():
                corrupt.write_bytes(self.state_path.read_bytes())
        except OSError:
            pass
        alert = {
            "kind": "state_corrupt",
            "summary": "Autonomy state was unreadable and has been quarantined.",
            "at": self._clock(),
        }
        healthy = self.data_dir / "reflex-state.healthy.json"
        if healthy.exists():
            try:
                raw = json.loads(healthy.read_text(encoding="utf-8"))
                state = self._state_from_payload(raw)
                self._health_alerts = [alert]
                return state
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
                pass
        self._goals = []
        self._paused = False
        self._wake_leases = {}
        self._observations = []
        self._outcomes = []
        self._attention = []
        self._loop_fingerprints = {}
        self._tool_calls_total = 0
        self._health_alerts = [alert]
        return ReflexState()

    def _state_from_payload(self, raw: dict[str, Any]) -> ReflexState:
        self._goals = [self._goal_from_dict(item) for item in raw.get("goals", [])]
        self._sort_goals()
        self._paused = bool(raw.get("paused", False))
        self._wake_leases = {
            str(key): float(value)
            for key, value in raw.get("wake_leases", {}).items()
        }
        self._observations = [
            item for item in raw.get("observations", []) if isinstance(item, dict)
        ][:20]
        self._outcomes = [
            self._outcome_from_dict(item)
            for item in raw.get("outcomes", [])
            if isinstance(item, dict)
        ][:50]
        self._attention = [
            self._attention_from_dict(item)
            for item in raw.get("attention_items", [])
            if isinstance(item, dict)
        ][:50]
        self._loop_fingerprints = {
            str(key): str(value)
            for key, value in raw.get("loop_fingerprints", {}).items()
        }
        self._tool_calls_total = int(raw.get("tool_calls_total", 0))
        return ReflexState(
            drives={
                drive: float(raw.get("drives", {}).get(drive.value, 0.0))
                for drive in Drive
            },
            seen_counts={
                str(key): int(value)
                for key, value in raw.get("seen_counts", {}).items()
            },
            cooldown_until={
                str(key): float(value)
                for key, value in raw.get("cooldown_until", {}).items()
            },
            candidates=[
                ExplorationCandidate(
                    id=item["id"],
                    event_id=item["event_id"],
                    drive=Drive(item["drive"]),
                    title=item["title"],
                    reason=item["reason"],
                    observation_intent=item["observation_intent"],
                    activation=float(item["activation"]),
                    expected_information_gain=float(item["expected_information_gain"]),
                    dedupe_key=str(item.get("dedupe_key", "")),
                    created_at=float(item["created_at"]),
                    status=item.get("status", "proposed"),
                )
                for item in raw.get("candidates", [])
            ],
            last_updated_at=float(raw.get("last_updated_at", 0.0)),
        )

    def _compact_history(self, now: float | None = None) -> None:
        current = float(now if now is not None else self._clock())
        if current - self._last_prune_at >= _PRUNE_INTERVAL_SECONDS:
            self._prune_events(current)
            self._last_prune_at = current
        seen = self.engine.state.seen_counts
        if len(seen) > 200:
            self.engine.state.seen_counts = dict(list(seen.items())[-200:])
        cooldown = self.engine.state.cooldown_until
        if len(cooldown) > 200:
            self.engine.state.cooldown_until = dict(list(cooldown.items())[-200:])
        if len(self._goals) > 20:
            active = [goal for goal in self._goals if goal.status not in {GoalStatus.COMPLETED, GoalStatus.DISMISSED}]
            finished = [goal for goal in self._goals if goal.status in {GoalStatus.COMPLETED, GoalStatus.DISMISSED}]
            self._goals = (active + finished)[:20]
            self._sort_goals()
        self._save_state()

    def _prune_events(self, now: float) -> None:
        self.event_store.prune(
            now=now,
            retention_days=RETENTION_DAYS,
            max_events=MAX_EVENTS,
        )
        self._cleanup_test_logs()

    def _cleanup_test_logs(self) -> None:
        log_dir = self.data_dir / "test-logs"
        if not log_dir.is_dir():
            return
        keep = self.event_store.referenced_test_log_ids()
        grace_cutoff = time.time() - _PRUNE_INTERVAL_SECONDS
        for path in log_dir.glob("*.log"):
            if path.stem in keep:
                continue
            try:
                if path.stat().st_mtime >= grace_cutoff:
                    continue
                path.unlink()
            except OSError:
                continue

    def _metrics(self) -> dict[str, float | int]:
        total = len(self._outcomes)
        useful = sum(1 for item in self._outcomes if item.result is OutcomeResult.USEFUL)
        ignored = sum(1 for item in self._attention if item.status == "ignored")
        decided = sum(1 for item in self._attention if item.status in {"adopted", "ignored"})
        with_evidence = sum(1 for goal in self._goals if goal.evidence_refs)
        return {
            "useful_outcome_rate": (useful / total) if total else 0.0,
            "ignored_attention_rate": (ignored / decided) if decided else 0.0,
            "evidence_coverage": (with_evidence / len(self._goals)) if self._goals else 0.0,
            "tool_calls": int(self._tool_calls_total),
        }


_runtime: AutonomyRuntime | None = None
_runtime_lock = threading.Lock()


def _default_data_dir() -> Path:
    settings = AgentSettings()
    if settings.tlb_app_data_dir:
        root = Path(settings.tlb_app_data_dir)
    else:
        logger.warning("autonomy persistence disabled: missing TLB_APP_DATA_DIR")
        raise RuntimeError("autonomy persistence requires TLB_APP_DATA_DIR")
    return root / "trilobite-autonomy"


def get_autonomy_runtime() -> AutonomyRuntime:
    global _runtime
    if _runtime is not None:
        return _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = AutonomyRuntime(_default_data_dir())
    return _runtime
