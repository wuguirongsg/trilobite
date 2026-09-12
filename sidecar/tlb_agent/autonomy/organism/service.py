"""OrganismCore control loop.

A single control thread owns the model, RNG, slots and updates. Slow work
(probes, LLM, I/O) is executed by a bounded worker and returned as a message;
the control loop keeps ticking while a probe is in flight. FastAPI only reads
the cached snapshot.

MVP runs with budget enforcement disabled (see models.BudgetPolicy); the only
hard limit is the per-operation liveness timeout that keeps the loop from
wedging on a hung LLM or tool call.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import queue
import struct
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from .evaluator import EvidenceRecord, MeasurementEngine
from .learning import ReadoutLearner
from .models import (
    POLICY_VERSION,
    ActionKind,
    BudgetPolicy,
    Decision,
    Discovery,
    DiscoveryStatus,
    Episode,
    EpisodeStatus,
    ExplorationImpulse,
    Frontier,
    FrontierStatus,
    OrganismLifecycle,
    Probe,
    TriggerOrigin,
)
from .store import OrganismStore

logger = logging.getLogger(__name__)

TIMELINE_LIMIT = 50
EVENT_BUFFER_LIMIT = 100


@dataclass(frozen=True)
class FrontierView:
    id: str
    slot_epoch: int
    source_ref: str


@dataclass(frozen=True)
class PolicyChoice:
    frontier_id: str
    action: ActionKind
    slot_epoch: int = 0
    origin: TriggerOrigin = TriggerOrigin.SNN

    def as_dict(self) -> dict[str, Any]:
        return {
            "frontier_id": self.frontier_id,
            "action": self.action.value,
            "slot_epoch": self.slot_epoch,
            "origin": self.origin.value,
        }


class DecisionPolicy(Protocol):
    def choose(self, frontiers: Sequence[FrontierView]) -> PolicyChoice | None:
        ...


class RoundRobinPolicy:
    """Deterministic scaffold used before the SNN policy lands.

    It is explicitly not the SNN: it cycles ``SAMPLE`` over the available
    frontiers and labels its choices with ``trigger_origin=rule``.
    """

    def __init__(self, action: ActionKind = ActionKind.SAMPLE) -> None:
        self._cursor = 0
        self._action = action

    def choose(self, frontiers: Sequence[FrontierView]) -> PolicyChoice | None:
        if not frontiers:
            return None
        view = frontiers[self._cursor % len(frontiers)]
        self._cursor += 1
        return PolicyChoice(
            frontier_id=view.id,
            action=self._action,
            slot_epoch=view.slot_epoch,
            origin=TriggerOrigin.RULE,
        )


@dataclass(frozen=True)
class ProbeOutcome:
    episode_id: str
    step: int = 0
    prediction_before: str = ""
    observation_after: str = ""
    evidence_hash: str = ""
    tool_receipt: dict[str, Any] = field(default_factory=dict)
    timed_out: bool = False
    inconclusive: bool = False
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "step": self.step,
            "observation_after": self.observation_after,
            "evidence_hash": self.evidence_hash,
            "timed_out": self.timed_out,
            "inconclusive": self.inconclusive,
            "error": self.error,
        }


class ProbeExecutor(Protocol):
    def initial_frontiers(self) -> list[Frontier]:
        ...

    def execute(self, impulse: ExplorationImpulse, decision: Decision) -> ProbeOutcome:
        ...

    def schema(self) -> dict[str, Any]:
        ...


def _hash_payload(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _floats_to_bytes(values) -> bytes:
    data = [float(value) for value in values]
    return struct.pack(f"<{len(data)}f", *data) if data else b""


def _evidence_target(outcome: ProbeOutcome) -> float:
    """Measurable outcome for the live predictor; adapter-aware and factual."""
    try:
        payload = json.loads(outcome.observation_after or "{}")
    except (TypeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        return 1.0
    value = payload.get("value")
    if isinstance(value, (int, float)):
        return float(value)
    if payload.get("changed") is True:
        return 1.0
    if payload.get("question") or payload.get("evidence"):
        return 1.0
    return 1.0 if payload.get("availability") == "ok" else 0.0


def _summarize_observation(payload: str) -> str:
    """Human-readable one-liner for the process timeline."""
    if not payload:
        return "probe returned no content"
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return payload[:200]
    if not isinstance(data, dict):
        return payload[:200]
    parts: list[str] = []
    for key in ("source_ref", "object_id", "path", "value", "probe_index"):
        if key in data and data[key] is not None:
            parts.append(f"{key}={data[key]}")
    if parts:
        return " · ".join(parts)[:200]
    return payload[:200]


def _load_scope(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item) for item in data]


def _decision_view(decision: Decision) -> dict[str, Any]:
    """Decision metadata without the heavy eligibility/readout blobs."""
    return {
        "id": decision.id,
        "seq": decision.seq,
        "neural_state_ref": decision.neural_state_ref,
        "slot_mapping": decision.slot_mapping,
        "mask": list(decision.mask),
        "probabilities": list(decision.probabilities),
        "sampled_action": decision.sampled_action,
        "rng_state": decision.rng_state,
        "baseline": decision.baseline,
        "policy_version": decision.policy_version,
        "created_at": decision.created_at,
    }


class OrganismService:
    """Single-writer control loop for exploratory episodes."""

    def __init__(
        self,
        data_dir: Path,
        *,
        policy: DecisionPolicy | None = None,
        executor: ProbeExecutor | None = None,
        clock: Callable[[], float] = time.monotonic,
        tick_interval: float = 1.0,
        decision_interval: float = 5.0,
        operation_timeout: float | None = 90.0,
        budget: BudgetPolicy | None = None,
        policy_version: str = POLICY_VERSION,
        enabled: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._store = OrganismStore(self.data_dir / "organism.db")
        self._policy = policy or RoundRobinPolicy()
        self._executor = executor
        self._clock = clock
        self.tick_interval = max(0.001, float(tick_interval))
        self.decision_interval = max(0.0, float(decision_interval))
        self.operation_timeout = operation_timeout
        self.budget = budget or BudgetPolicy(enforced=False)
        self.policy_version = policy_version
        has_executor = executor is not None
        stored_enabled = self._store.get_meta("enabled")
        if stored_enabled is None:
            self._enabled = bool(enabled) and has_executor
        else:
            self._enabled = has_executor and stored_enabled == "true"

        self._lock = threading.RLock()
        self._job_queue: queue.Queue[tuple[ExplorationImpulse, Decision]] = queue.Queue(
            maxsize=1
        )
        self._result_queue: queue.Queue[ProbeOutcome] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker: threading.Thread | None = None

        self._lifecycle = (
            OrganismLifecycle.DISABLED
            if not self._enabled
            else OrganismLifecycle.OBSERVING
        )
        self._paused = self._store.get_meta("paused") == "true"
        if self._paused and self._enabled:
            self._lifecycle = OrganismLifecycle.PAUSED
        self._scope = _load_scope(self._store.get_meta("scope"))
        adapter = (
            (executor.schema() or {}).get("adapter") if executor is not None else None
        )
        self._engine = MeasurementEngine(
            kind="binary" if adapter == "organism-workspace" else "continuous",
            n_features=16,
        )
        self._learner = ReadoutLearner()
        self._last_measurement: dict[str, Any] | None = None
        self._learn_target = self._resolve_learn_target()
        self._last_decision_context: dict[str, Any] | None = None
        self._last_settle_at = 0.0
        self._pending_external_events = 0
        self._in_flight: str | None = None
        self._decision_seq = 0
        self._next_decision_at = 0.0
        self._tick_count = 0
        self._last_tick_at = 0.0
        self._episodes_total = 0
        self._completed_total = 0
        self._last_impulse: dict[str, Any] | None = None
        self._last_outcome: dict[str, Any] | None = None
        self._timeline: deque[dict[str, Any]] = deque(maxlen=TIMELINE_LIMIT)
        self._events: deque[dict[str, Any]] = deque(maxlen=EVENT_BUFFER_LIMIT)
        self._snapshot: dict[str, Any] = {}
        self._seed_frontiers()
        with self._lock:
            self._refresh_snapshot(self._clock())

    # --- lifecycle -------------------------------------------------------

    def start(self) -> None:
        if not self._enabled or self._thread is not None:
            return
        self._stop.clear()
        self._lifecycle = OrganismLifecycle.STARTING
        self._worker = threading.Thread(
            target=self._worker_loop, name="organism-worker", daemon=True
        )
        self._worker.start()
        self._thread = threading.Thread(
            target=self._control_loop, name="organism-control", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for thread in (self._thread, self._worker):
            if thread is not None:
                thread.join(timeout=timeout)
        self._thread = None
        self._worker = None

    def pause(self) -> dict[str, Any]:
        with self._lock:
            self._paused = True
            self._store.set_meta("paused", "true")
            self._lifecycle = OrganismLifecycle.PAUSED
            self._record_timeline("paused", "exploration paused by user")
            self._refresh_snapshot(self._clock())
            return copy.deepcopy(self._snapshot)

    def resume(self) -> dict[str, Any]:
        with self._lock:
            self._paused = False
            self._store.set_meta("paused", "false")
            self._lifecycle = OrganismLifecycle.OBSERVING
            self._next_decision_at = 0.0
            self._record_timeline("resumed", "exploration resumed by user")
            self._refresh_snapshot(self._clock())
            return copy.deepcopy(self._snapshot)

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def lifecycle(self) -> OrganismLifecycle:
        return self._lifecycle

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        """Enable/disable exploration; budget enforcement stays off in MVP."""
        want = bool(enabled) and self._executor is not None
        if want == self._enabled:
            with self._lock:
                self._refresh_snapshot(self._clock())
                return copy.deepcopy(self._snapshot)
        self._enabled = want
        with self._lock:
            self._store.set_meta("enabled", "true" if want else "false")
            if want:
                self._lifecycle = (
                    OrganismLifecycle.PAUSED if self._paused else OrganismLifecycle.OBSERVING
                )
                self._next_decision_at = 0.0
            else:
                self._lifecycle = OrganismLifecycle.DISABLED
            self._record_timeline(
                "enabled" if want else "disabled",
                "exploration enabled by user"
                if want
                else "exploration disabled by user",
            )
            self._refresh_snapshot(self._clock())
        if want:
            self.start()
        else:
            self.stop()
        return self.snapshot()

    def set_scope(self, scope: Sequence[str]) -> dict[str, Any]:
        """Persist the exploratory scope and rescan the allowed sources."""
        cleaned = [str(item).strip() for item in scope if str(item).strip()]
        with self._lock:
            self._scope = cleaned
            self._store.set_meta("scope", json.dumps(cleaned, ensure_ascii=False))
            setter = getattr(self._executor, "set_scope", None)
            if callable(setter):
                setter(tuple(cleaned))
            self._reseed_frontiers()
            self._refresh_snapshot(self._clock())
            return copy.deepcopy(self._snapshot)

    # --- inputs ----------------------------------------------------------

    def observe(self, event: dict[str, Any]) -> None:
        """Buffer an already-persisted percept event for later features."""
        with self._lock:
            self._events.append(dict(event))
            self._pending_external_events += 1

    def tick(self, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            self._tick_once(self._clock() if now is None else float(now))
            return copy.deepcopy(self._snapshot)

    def next_decision(self, now: float | None = None) -> dict[str, Any] | None:
        """Force one decision when idle; returns the impulse or ``None``."""
        current = self._clock() if now is None else float(now)
        with self._lock:
            if self._paused or not self._enabled or self._in_flight is not None:
                return None
            impulse = self._decide(current)
            self._refresh_snapshot(current)
            return impulse.as_dict() if impulse else None

    def complete_probe(self, outcome: ProbeOutcome) -> dict[str, Any]:
        with self._lock:
            self._settle(outcome, self._clock())
            self._refresh_snapshot(self._clock())
            return copy.deepcopy(self._snapshot)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._snapshot)

    def list_episodes_page(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
        status: EpisodeStatus | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        with self._lock:
            episodes, next_cursor = self._store.query_episodes(
                status=status, limit=limit, cursor=cursor
            )
        return [episode.as_dict() for episode in episodes], next_cursor

    def episode_detail(self, episode_id: str) -> dict[str, Any] | None:
        with self._lock:
            episode = self._store.get_episode(episode_id)
            if episode is None:
                return None
            decision = self._store.get_decision_by_seq(episode.decision_seq)
            probes = self._store.list_probes(episode_id)
            measurement = self._store.get_measurement(episode_id)
            update = self._store.get_update(episode_id)
        return {
            "episode": episode.as_dict(),
            "decision": _decision_view(decision) if decision else None,
            "probes": [probe.as_dict() for probe in probes],
            "measurement": measurement.as_dict() if measurement else None,
            "update": update.as_dict() if update else None,
        }

    def close(self) -> None:
        self.stop()

    # --- control thread --------------------------------------------------

    def _control_loop(self) -> None:
        while not self._stop.is_set():
            started = self._clock()
            try:
                with self._lock:
                    self._tick_once(started)
            except Exception:  # noqa: BLE001 - control loop must survive
                logger.exception("organism control tick failed")
                with self._lock:
                    self._lifecycle = OrganismLifecycle.FAULTED
            elapsed = self._clock() - started
            self._stop.wait(max(0.0, self.tick_interval - elapsed))
        self._lifecycle = OrganismLifecycle.DISABLED

    def _tick_once(self, now: float) -> None:
        if not self._enabled:
            self._lifecycle = OrganismLifecycle.DISABLED
            self._refresh_snapshot(now)
            return
        if self._paused:
            self._lifecycle = OrganismLifecycle.PAUSED
            self._last_tick_at = now
            self._tick_count += 1
            self._refresh_snapshot(now)
            return

        self._tick_count += 1
        self._last_tick_at = now
        self._drain_results(now)

        if self._in_flight is not None:
            self._lifecycle = OrganismLifecycle.PROBING
        elif now >= self._next_decision_at:
            self._decide(now)
        else:
            self._lifecycle = OrganismLifecycle.OBSERVING
        self._refresh_snapshot(now)

    def _drain_results(self, now: float) -> None:
        while True:
            try:
                outcome = self._result_queue.get_nowait()
            except queue.Empty:
                return
            self._settle(outcome, now)

    def _decide(self, now: float) -> ExplorationImpulse | None:
        frontiers = self._store.list_frontiers(status=FrontierStatus.ACTIVE)
        if not frontiers:
            self._lifecycle = OrganismLifecycle.OBSERVING
            self._record_timeline("no_objects", "no explorable objects available")
            self._next_decision_at = now + self.decision_interval
            return None

        views = [
            FrontierView(id=item.id, slot_epoch=item.slot_epoch, source_ref=item.source_ref)
            for item in frontiers
        ]
        self._lifecycle = OrganismLifecycle.DECIDING
        set_globals = getattr(self._policy, "set_global_context", None)
        if callable(set_globals):
            bound = min(len(views), self._policy.space.n_slots) if hasattr(
                self._policy, "space"
            ) else min(len(views), 8)
            unserved = (len(views) - bound) / len(views) if views else 0.0
            recent = list(self._timeline)[:10]
            invalid = (
                sum(
                    1
                    for entry in recent
                    if entry.get("kind") in ("inconclusive", "failed")
                )
                / len(recent)
                if recent
                else 0.0
            )
            set_globals(
                unserved_frontier_ratio=unserved,
                execution_busy=0.0,
                new_external_event=1.0 if self._pending_external_events > 0 else 0.0,
                time_since_active_observation=(
                    min(1.0, (now - self._last_settle_at) / 600.0)
                    if self._last_settle_at
                    else 0.0
                ),
                recent_invalid_action_ratio=invalid,
                user_busy=0.0,
            )
            self._pending_external_events = 0
        choice = self._policy.choose(views)
        if choice is None or choice.action is ActionKind.WAIT:
            self._lifecycle = OrganismLifecycle.OBSERVING
            self._record_timeline("wait", "policy chose to wait")
            self._next_decision_at = now + self.decision_interval
            return None

        episode = Episode(
            frontier_id=choice.frontier_id,
            action=choice.action,
            trigger_origin=choice.origin,
            decision_seq=self._decision_seq,
            policy_version=self.policy_version,
            status=EpisodeStatus.RUNNING,
            budget_reserved={},
            started_at=now,
        )
        self._store.insert_episode(episode)
        context = None
        last_decision = getattr(self._policy, "last_decision", None)
        if callable(last_decision):
            context = last_decision()
        self._last_decision_context = context
        decision = Decision(
            seq=self._decision_seq,
            input_snapshot=b"",
            neural_state_ref="",
            readout_r=(
                _floats_to_bytes(context.get("rate", ())) if context else b""
            ),
            slot_mapping={choice.frontier_id: choice.slot_epoch},
            mask=tuple(bool(value) for value in context.get("mask", ())) if context else (),
            probabilities=(
                tuple(float(value) for value in context.get("probabilities", ()))
                if context
                else ()
            ),
            sampled_action=int(context.get("index", 0)) if context else 0,
            rng_state="",
            eligibility=b"",
            baseline=float(self._learner.baseline),
            policy_version=self.policy_version,
        )
        self._store.insert_decision(decision)
        impulse = ExplorationImpulse(
            episode_id=episode.id,
            frontier_id=choice.frontier_id,
            slot_epoch=choice.slot_epoch,
            action_kind=choice.action,
            trigger_origin=choice.origin,
            policy_version=self.policy_version,
            decision_seq=self._decision_seq,
            budget=self.budget,
        )
        self._decision_seq += 1
        self._episodes_total += 1
        self._in_flight = episode.id
        self._last_impulse = impulse.as_dict()
        note_sampled = getattr(self._policy, "note_sampled", None)
        if callable(note_sampled):
            note_sampled(choice.frontier_id, now)
        self._record_timeline(
            "selected",
            f"selected {choice.action.value} on {choice.frontier_id}",
            episode_id=episode.id,
            action=choice.action.value,
            frontier_id=choice.frontier_id,
            origin=choice.origin.value,
        )
        try:
            self._job_queue.put_nowait((impulse, decision))
        except queue.Full:  # pragma: no cover - one episode in flight by design
            logger.warning("organism job queue full; dropping impulse")
        self._lifecycle = OrganismLifecycle.PROBING
        return impulse

    def _settle(self, outcome: ProbeOutcome, now: float) -> None:
        episode = self._store.get_episode(outcome.episode_id)
        if episode is None or episode.status is not EpisodeStatus.RUNNING:
            return

        payload = outcome.observation_after or outcome.error
        self._store.insert_probe(
            Probe(
                episode_id=outcome.episode_id,
                step=outcome.step,
                prediction_before=outcome.prediction_before,
                observation_after=outcome.observation_after,
                evidence_hash=outcome.evidence_hash or _hash_payload(payload),
                tool_receipt=outcome.tool_receipt,
                created_at=time.time(),
            )
        )
        self._record_discovery(episode, outcome)

        if self._paused:
            self._store.update_episode_status(
                outcome.episode_id, EpisodeStatus.CANCELLED, finished_at=now
            )
            self._record_timeline(
                "cancelled",
                "probe result arrived while paused; not settled",
                episode_id=outcome.episode_id,
            )
        elif outcome.timed_out:
            self._store.update_episode_status(
                outcome.episode_id, EpisodeStatus.TIMEOUT, finished_at=now
            )
            self._completed_total += 1
            self._record_timeline(
                "timeout",
                "probe exceeded its liveness timeout",
                episode_id=outcome.episode_id,
            )
        elif outcome.inconclusive:
            self._store.update_episode_status(
                outcome.episode_id, EpisodeStatus.COMPLETED, finished_at=now
            )
            self._completed_total += 1
            self._record_timeline(
                "inconclusive",
                _summarize_observation(outcome.observation_after)
                or "no executable question",
                episode_id=outcome.episode_id,
                action=episode.action.value,
                frontier_id=episode.frontier_id,
            )
        elif outcome.error:
            self._store.update_episode_status(
                outcome.episode_id, EpisodeStatus.FAILED, finished_at=now
            )
            self._completed_total += 1
            self._record_timeline(
                "failed", outcome.error, episode_id=outcome.episode_id
            )
        else:
            self._store.update_episode_status(
                outcome.episode_id, EpisodeStatus.COMPLETED, finished_at=now
            )
            self._completed_total += 1
            self._record_timeline(
                "observed",
                _summarize_observation(outcome.observation_after),
                episode_id=outcome.episode_id,
                action=episode.action.value,
                frontier_id=episode.frontier_id,
            )

        if not self._paused and not outcome.timed_out and not outcome.error:
            self._learn(episode, outcome)
        elif outcome.timed_out or outcome.error:
            observe_outcome = getattr(self._policy, "observe_outcome", None)
            if callable(observe_outcome):
                observe_outcome(episode.frontier_id, failed=True)

        self._last_settle_at = now
        self._last_outcome = outcome.as_dict()
        self._in_flight = None
        self._lifecycle = OrganismLifecycle.OBSERVING
        self._next_decision_at = now + self.decision_interval

    def _record_discovery(self, episode: Episode, outcome: ProbeOutcome) -> None:
        receipt = outcome.tool_receipt or {}
        question = str(receipt.get("question") or "").strip()
        if not question:
            return
        raw_status = str(receipt.get("status") or "pending")
        try:
            status = DiscoveryStatus(raw_status)
        except ValueError:
            status = DiscoveryStatus.PENDING
        evidence = tuple(
            str(ref) for ref in receipt.get("evidence_refs", []) if str(ref)
        )
        counterevidence = tuple(
            str(ref) for ref in receipt.get("counterevidence_refs", []) if str(ref)
        )
        theme = str(receipt.get("theme") or "").strip()
        existing = next(
            (
                item
                for item in self._store.list_discoveries(limit=200)
                if item.question == question
            ),
            None,
        )
        if existing is not None:
            return
        supersedes = None
        if theme:
            prior = next(
                (
                    item
                    for item in self._store.list_discoveries(limit=200)
                    if item.theme == theme
                    and item.question != question
                    and item.status is DiscoveryStatus.PENDING
                ),
                None,
            )
            if prior is not None:
                supersedes = prior.id
        self._store.insert_discovery(
            Discovery(
                question=question,
                status=status,
                evidence_refs=evidence,
                counterevidence_refs=counterevidence,
                theme=theme,
                supersedes=supersedes,
            )
        )
        follow_ups = [
            str(item).strip()
            for item in receipt.get("follow_up_questions", [])
            if str(item).strip()
        ]
        frontier = self._store.get_frontier(episode.frontier_id)
        if frontier is not None:
            task = dict(frontier.prediction_task)
            if theme:
                task["theme"] = theme
            if follow_ups:
                task["open_questions"] = follow_ups[:5]
            self._store.upsert_frontier(replace(frontier, prediction_task=task))
        self._record_timeline(
            "discovery",
            question[:200],
            episode_id=episode.id,
            frontier_id=episode.frontier_id,
        )

    def _resolve_learn_target(self):
        inner = getattr(self._policy, "policy", None)
        if inner is not None and hasattr(inner, "w_out"):
            return inner
        if hasattr(self._policy, "w_out"):
            return self._policy
        return None

    def _learn(self, episode: Episode, outcome: ProbeOutcome) -> None:
        """Compute measurement and apply one readout update for this episode."""
        frontier = self._store.get_frontier(episode.frontier_id)
        version = frontier.content_version if frontier else "v1"
        context = self._last_decision_context or {}
        features = tuple(context.get("slot_vector", ())) or tuple([0.0] * 16)
        receipt = outcome.tool_receipt or {}
        question = str(receipt.get("question") or "").strip()
        record = EvidenceRecord(
            frontier_id=episode.frontier_id,
            content_version=version,
            key=outcome.evidence_hash or episode.id,
            features=features,
            target=_evidence_target(outcome),
            source="fact",
            verified=str(receipt.get("status") or "") == "verified",
            question_id=(
                hashlib.sha256(question.encode("utf-8")).hexdigest()[:12]
                if question
                else ""
            ),
            evidence_hash=outcome.evidence_hash,
            observed_at=time.time(),
        )
        self._engine.observe(record)
        try:
            measurement = self._engine.measure(
                episode_id=episode.id,
                frontier_id=episode.frontier_id,
                records=[record],
                cost=0.0,
            )
        except Exception:  # noqa: BLE001 - measurement must not stop the loop
            logger.exception("organism measurement failed")
            return
        self._store.insert_measurement(measurement)
        self._last_measurement = measurement.as_dict()
        observe_outcome = getattr(self._policy, "observe_outcome", None)
        if callable(observe_outcome):
            open_questions = (
                len(frontier.prediction_task.get("open_questions", []))
                if frontier is not None
                else 0
            )
            observe_outcome(
                episode.frontier_id,
                lp=measurement.lp,
                prediction_loss=measurement.prediction_loss,
                uncertainty=1.0 - measurement.confidence,
                duplicate=measurement.d > 0.5,
                new_content=_evidence_target(outcome) > 0.5,
                unresolved=min(1.0, open_questions / 5.0),
            )
        if self._learn_target is None or not context:
            return
        update = self._learner.settle(
            episode_id=episode.id,
            policy=self._learn_target,
            rate=context.get("rate", ()),
            mask=context.get("mask", ()),
            sampled_action=int(context.get("index", 0)),
            reward=measurement.reward,
        )
        if update is not None:
            self._store.insert_update(update)
            self._record_timeline(
                "learning",
                f"reward={measurement.reward:.3f} baseline={self._learner.baseline:.3f}",
                episode_id=episode.id,
                action=episode.action.value,
                frontier_id=episode.frontier_id,
            )

    # --- worker thread ---------------------------------------------------

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                impulse, decision = self._job_queue.get(timeout=0.05)
            except queue.Empty:
                continue
            outcome = self._run_job(impulse, decision)
            self._result_queue.put(outcome)

    def _run_job(
        self, impulse: ExplorationImpulse, decision: Decision
    ) -> ProbeOutcome:
        executor = self._executor
        if executor is None:  # pragma: no cover - guarded by _enabled
            return ProbeOutcome(episode_id=impulse.episode_id, error="no executor")

        box: dict[str, Any] = {}

        def run() -> None:
            try:
                box["outcome"] = executor.execute(impulse, decision)
            except Exception as exc:  # noqa: BLE001 - surfaced as a failed episode
                box["outcome"] = ProbeOutcome(
                    episode_id=impulse.episode_id, error=f"{type(exc).__name__}: {exc}"
                )

        thread = threading.Thread(target=run, name="organism-probe", daemon=True)
        thread.start()
        thread.join(self.operation_timeout)
        if thread.is_alive():
            return ProbeOutcome(
                episode_id=impulse.episode_id,
                timed_out=True,
                error="operation timeout",
            )
        return box.get(
            "outcome", ProbeOutcome(episode_id=impulse.episode_id, error="no result")
        )

    # --- internals -------------------------------------------------------

    def _seed_frontiers(self) -> None:
        self._reseed_frontiers()

    def _reseed_frontiers(self) -> None:
        if self._executor is None:
            return
        try:
            frontiers = self._executor.initial_frontiers()
        except Exception:  # noqa: BLE001 - scanning must not break startup
            logger.exception("organism frontier scan failed")
            return
        scanned_refs = {frontier.source_ref for frontier in frontiers}
        for frontier in frontiers:
            self._store.upsert_frontier(frontier)
        for existing in self._store.list_frontiers():
            if (
                existing.status is FrontierStatus.ACTIVE
                and existing.source_ref not in scanned_refs
            ):
                self._store.upsert_frontier(
                    replace(existing, status=FrontierStatus.RETIRED)
                )

    def _record_timeline(self, kind: str, summary: str, **extra: Any) -> None:
        entry = {
            "at": time.time(),
            "kind": kind,
            "summary": summary,
            "clock": self._clock(),
            **extra,
        }
        self._timeline.appendleft(entry)

    def _refresh_snapshot(self, now: float) -> None:
        frontiers = [
            {
                "id": item.id,
                "source_ref": item.source_ref,
                "content_version": item.content_version,
                "slot_epoch": item.slot_epoch,
                "status": item.status.value,
            }
            for item in self._store.list_frontiers(status=FrontierStatus.ACTIVE)
        ]
        self._snapshot = {
            "mode": "organism",
            "implemented": True,
            "available": self._enabled,
            "adapter": self._executor.schema().get("adapter") if self._executor else None,
            "lifecycle": self._lifecycle.value,
            "paused": self._paused,
            "policy_version": self.policy_version,
            "scope": list(self._scope),
            "budget": self.budget.as_dict(),
            "budget_enforced": self.budget.enforced,
            "automatic_execution": self._enabled,
            "decisions": self._decision_seq,
            "episodes": {
                "total": self._episodes_total,
                "completed": self._completed_total,
                "in_flight": self._in_flight,
            },
            "frontiers": frontiers,
            "discoveries": [
                item.as_dict() for item in self._store.list_discoveries(limit=20)
            ],
            "learning": {
                "baseline": round(self._learner.baseline, 6),
                "updates": self._learner.updates,
                "last_measurement": self._last_measurement,
            },
            "last_impulse": self._last_impulse,
            "last_outcome": self._last_outcome,
            "timeline": list(self._timeline),
            "ticks": self._tick_count,
            "last_tick_at": self._last_tick_at,
            "next_decision_at": (
                None
                if self._paused
                else time.time() + max(0.0, self._next_decision_at - now)
            ),
            "updated_at": time.time(),
        }


__all__ = [
    "DecisionPolicy",
    "FrontierView",
    "OrganismService",
    "PolicyChoice",
    "ProbeExecutor",
    "ProbeOutcome",
    "RoundRobinPolicy",
]
