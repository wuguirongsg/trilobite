"""End-to-end participation verification through the service.

Historical spec: docs/archive/companion-pre-reset-2026-09-23/design/2026-09-12-organism-core-v1.md §14 and §15.

Real-workspace mode only claims *participation* and *traceability* in the MVP:
the SNN output takes part in the choice and produces a real, openable episode.
It does not claim that learning was measured in the live workspace.
"""

from __future__ import annotations

import time

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("snntorch")

from tlb_agent.autonomy.organism.models import Frontier  # noqa: E402
from tlb_agent.autonomy.organism.service import (  # noqa: E402
    OrganismService,
    ProbeOutcome,
    RoundRobinPolicy,
)
from tlb_agent.autonomy.organism.snn_policy import SnnDecisionPolicy  # noqa: E402


class _FakeExecutor:
    def initial_frontiers(self) -> list[Frontier]:
        return [
            Frontier(id=f"f{i}", source_ref=f"ws:f{i}") for i in range(3)
        ]

    def schema(self) -> dict:
        return {"adapter": "fake"}

    def execute(self, impulse, decision) -> ProbeOutcome:
        return ProbeOutcome(
            episode_id=impulse.episode_id,
            step=0,
            observation_after='{"value": 0.7}',
            evidence_hash="h1",
        )


def _wait_until(predicate, timeout: float = 3.0, interval: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def _run_one_episode(tmp_path) -> OrganismService:
    service = OrganismService(
        tmp_path,
        executor=_FakeExecutor(),
        policy=SnnDecisionPolicy(seed=3),
        tick_interval=0.01,
        decision_interval=0.0,
        operation_timeout=5.0,
    )
    service.start()
    try:
        assert _wait_until(lambda: service._store.list_episodes())
    finally:
        service._stop.set()
    return service


def test_verify_participation_returns_report(tmp_path) -> None:
    service = _run_one_episode(tmp_path)
    episode = service._store.list_episodes()[0]
    report = service.verify_participation(episode.id)
    assert report is not None
    assert report["episode_id"] == episode.id
    assert report["participation"], "a real decision must yield participation evidence"


def test_verify_participation_shows_spikes_matter(tmp_path) -> None:
    service = _run_one_episode(tmp_path)
    episode = service._store.list_episodes()[0]
    report = service.verify_participation(episode.id)
    spike_check = report["participation"][0]
    assert spike_check["name"] == "participation.spikes_change_choice"
    assert spike_check["distance"] > 0.0


def test_verify_participation_records_stored_distribution(tmp_path) -> None:
    service = _run_one_episode(tmp_path)
    episode = service._store.list_episodes()[0]
    report = service.verify_participation(episode.id)
    stored = report["stored_probabilities"]
    assert stored, "the sampled distribution must be persisted for audit"
    assert len(stored) == 33


def test_verify_participation_is_unknown_for_missing_episode(tmp_path) -> None:
    service = _run_one_episode(tmp_path)
    assert service.verify_participation("does-not-exist") is None


def test_verify_participation_none_without_learnable_readout(tmp_path) -> None:
    """The round-robin scaffold has no readout, so there is nothing to verify."""
    service = OrganismService(
        tmp_path,
        executor=_FakeExecutor(),
        policy=RoundRobinPolicy(),
        tick_interval=0.01,
        decision_interval=0.0,
    )
    service.start()
    try:
        assert _wait_until(lambda: service._store.list_episodes())
        episode = service._store.list_episodes()[0]
        assert service.verify_participation(episode.id) is None
    finally:
        service.stop()


def test_verify_participation_does_not_advance_network(tmp_path) -> None:
    """Verification must be pure: the reservoir step count is unchanged."""
    service = _run_one_episode(tmp_path)
    episode = service._store.list_episodes()[0]
    before = service._resolve_learn_target().steps
    service.verify_participation(episode.id)
    service.verify_participation(episode.id)
    after = service._resolve_learn_target().steps
    assert after == before, "verification must never advance the SNN"


def test_verify_participation_does_not_mutate_weights(tmp_path) -> None:
    service = _run_one_episode(tmp_path)
    episode = service._store.list_episodes()[0]
    inner = service._resolve_learn_target()
    before_w = inner.w_out.clone()
    before_b = inner.b_out.clone()
    service.verify_participation(episode.id)
    assert torch.equal(inner.w_out, before_w)
    assert torch.equal(inner.b_out, before_b)
