"""Restart-recovery tests for OrganismCore.

Historical spec: docs/archive/companion-pre-reset-2026-09-23/design/2026-09-12-organism-core-v1.md §12.3 and §15.4.

Crash points covered:
1. after a decision was persisted but before the probe result arrived;
2. after the probe result arrived but before it was settled;
3. around the learning checkpoint (update already persisted).

Invariants asserted: no re-execution of cancelled work, no double weighting,
no fabricated learning progress, and only idempotent read-only actions may be
retried exactly once after a restart.
"""

from __future__ import annotations

import threading
import time

import pytest

from tlb_agent.autonomy.organism.models import (
    ActionKind,
    EpisodeStatus,
    Frontier,
    Probe,
    ReadoutUpdate,
)
from tlb_agent.autonomy.organism.service import (
    OrganismService,
    ProbeOutcome,
    RoundRobinPolicy,
)

IDEMPOTENT = (ActionKind.SAMPLE, ActionKind.COMPARE, ActionKind.REVISIT)


def _wait_until(predicate, timeout: float = 3.0, interval: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class ControlledExecutor:
    """Executor whose single probe can be parked to simulate a crash."""

    def __init__(self, *, block: threading.Event | None = None, value: str = "0.5"):
        self.block = block
        self.value = value
        self.calls = 0

    def initial_frontiers(self) -> list[Frontier]:
        return [Frontier(id="f1", source_ref="ws:f1")]

    def schema(self) -> dict:
        return {"adapter": "fake"}

    def execute(self, impulse, decision) -> ProbeOutcome:
        self.calls += 1
        if self.block is not None:
            self.block.wait(5.0)
        return ProbeOutcome(
            episode_id=impulse.episode_id,
            step=0,
            observation_after=f'{{"value": {self.value}}}',
            evidence_hash=f"h{self.calls}",
        )


def _crash_after_decision(tmp_path, action: ActionKind) -> str:
    """Run a service until exactly one episode is in flight, then 'crash'."""
    block = threading.Event()
    executor = ControlledExecutor(block=block)
    service = OrganismService(
        tmp_path,
        executor=executor,
        policy=RoundRobinPolicy(action),
        tick_interval=0.01,
        decision_interval=0.0,
    )
    service.start()
    try:
        assert _wait_until(
            lambda: service._store.list_episodes(status=EpisodeStatus.RUNNING)
        ), "no episode was started"
        running = service._store.list_episodes(status=EpisodeStatus.RUNNING)
        return running[0].id
    finally:
        # Simulate a crash: stop the control thread, never settle the probe.
        service._stop.set()
        block.set()


def test_restart_marks_running_episode_interrupted(tmp_path) -> None:
    """"Interruption before the result arrives" leaves nothing in running."""
    episode_id = _crash_after_decision(tmp_path, ActionKind.COMPARE)

    restarted = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    episode = restarted._store.get_episode(episode_id)
    assert episode is not None
    assert episode.status is EpisodeStatus.INTERRUPTED
    assert restarted._recovered_episodes == 1


def test_interrupted_episode_is_not_left_running(tmp_path) -> None:
    _crash_after_decision(tmp_path, ActionKind.SAMPLE)
    restarted = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    assert restarted._store.list_episodes(status=EpisodeStatus.RUNNING) == []


def test_idempotent_action_is_queued_for_retry(tmp_path) -> None:
    _crash_after_decision(tmp_path, ActionKind.REVISIT)
    restarted = OrganismService(
        tmp_path,
        executor=ControlledExecutor(),
        policy=RoundRobinPolicy(ActionKind.REVISIT),
    )
    assert len(restarted._pending_retries) == 1


def test_investigate_is_never_retried(tmp_path) -> None:
    """INVESTIGATE delegates to an LLM; it must not be replayed."""
    _crash_after_decision(tmp_path, ActionKind.INVESTIGATE)
    restarted = OrganismService(
        tmp_path,
        executor=ControlledExecutor(),
        policy=RoundRobinPolicy(ActionKind.INVESTIGATE),
    )
    assert restarted._pending_retries == []


def test_already_learned_episode_is_never_retried(tmp_path) -> None:
    """Crash after the readout update was written: retry must not double-weight."""
    episode_id = _crash_after_decision(tmp_path, ActionKind.SAMPLE)
    # The previous process had already written the update.
    from tlb_agent.autonomy.organism.store import OrganismStore

    store = OrganismStore(tmp_path / "organism.db")
    store.insert_update(
        ReadoutUpdate(
            episode_id=episode_id,
            before_version="v0",
            after_version="v1",
            delta_norm=0.1,
        )
    )
    restarted = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    assert restarted._pending_retries == []
    assert restarted._store.get_episode(episode_id).status is EpisodeStatus.INTERRUPTED


def test_episode_with_existing_probe_is_never_retried(tmp_path) -> None:
    """Crash after the result arrived: the probe already exists, do not replay."""
    episode_id = _crash_after_decision(tmp_path, ActionKind.SAMPLE)
    from tlb_agent.autonomy.organism.store import OrganismStore

    store = OrganismStore(tmp_path / "organism.db")
    store.insert_probe(Probe(episode_id=episode_id, step=0, observation_after="x"))
    restarted = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    assert restarted._pending_retries == []


def test_retry_executes_exactly_once(tmp_path) -> None:
    _crash_after_decision(tmp_path, ActionKind.SAMPLE)
    executor = ControlledExecutor()
    restarted = OrganismService(
        tmp_path,
        executor=executor,
        policy=RoundRobinPolicy(ActionKind.SAMPLE),
        tick_interval=0.01,
        decision_interval=999.0,
    )
    restarted.start()
    try:
        assert _wait_until(lambda: executor.calls >= 1)
        assert _wait_until(
            lambda: restarted._store.list_episodes(status=EpisodeStatus.COMPLETED)
        )
        time.sleep(0.1)
        assert executor.calls == 1, "interrupted read-only probe must replay once"
        assert restarted._store.has_probe(restarted._store.list_episodes()[0].id)
    finally:
        restarted.stop()


def test_late_result_is_discarded_after_recovery(tmp_path) -> None:
    """A result arriving for an interrupted episode writes no probe and learns nothing."""
    episode_id = _crash_after_decision(tmp_path, ActionKind.INVESTIGATE)
    restarted = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    restarted._settle(
        ProbeOutcome(
            episode_id=episode_id,
            observation_after='{"value": 0.1}',
            evidence_hash="late",
        ),
        restarted._clock(),
    )
    assert restarted._store.list_probes(episode_id) == []
    assert restarted._store.get_update(episode_id) is None


def test_restart_without_previous_episodes_is_a_noop(tmp_path) -> None:
    restarted = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    assert restarted._recovered_episodes == 0
    assert restarted._pending_retries == []


def test_paused_flag_survives_restart_with_recovery(tmp_path) -> None:
    """Recovery must not silently auto-resume a paused service."""
    episode_id = _crash_after_decision(tmp_path, ActionKind.SAMPLE)
    from tlb_agent.autonomy.organism.store import OrganismStore

    store = OrganismStore(tmp_path / "organism.db")
    store.set_meta("paused", "true")

    restarted = OrganismService(
        tmp_path,
        executor=ControlledExecutor(),
        policy=RoundRobinPolicy(),
        enabled=True,
    )
    assert restarted.paused is True
    # Recovery still ran: the interrupted episode was reclassified.
    assert restarted._store.get_episode(episode_id).status is EpisodeStatus.INTERRUPTED


def test_corrupt_checkpoint_falls_back_to_previous(tmp_path) -> None:
    from tlb_agent.autonomy.organism.store import OrganismStore

    store = OrganismStore(tmp_path / "organism.db")
    store.save_checkpoint(b"checkpoint-1")
    latest = store.save_checkpoint(b"checkpoint-2")
    from pathlib import Path

    Path(latest["file_path"]).write_bytes(b"corrupted")

    loaded = store.load_active_checkpoint()
    assert loaded is not None
    assert loaded["payload"] == b"checkpoint-1"


def test_recovery_is_idempotent_across_two_restarts(tmp_path) -> None:
    """A second restart must not re-reclassify already interrupted episodes."""
    _crash_after_decision(tmp_path, ActionKind.COMPARE)
    first = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    assert first._recovered_episodes == 1
    second = OrganismService(
        tmp_path, executor=ControlledExecutor(), policy=RoundRobinPolicy()
    )
    assert second._recovered_episodes == 0
    assert len(second._pending_retries) == 0


@pytest.mark.parametrize("action", IDEMPOTENT)
def test_all_idempotent_actions_are_retryable(tmp_path, action: ActionKind) -> None:
    _crash_after_decision(tmp_path, action)
    restarted = OrganismService(
        tmp_path,
        executor=ControlledExecutor(),
        policy=RoundRobinPolicy(action),
    )
    assert len(restarted._pending_retries) == 1
    episode = restarted._store.list_episodes()[0]
    assert episode.action in IDEMPOTENT
