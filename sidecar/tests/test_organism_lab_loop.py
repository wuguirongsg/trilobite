from __future__ import annotations

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("snntorch")

from tlb_agent.autonomy.organism import lab_loop
from tlb_agent.autonomy.organism.lab_loop import (
    STRATEGIES,
    run_comparison,
    run_strategy,
)


def test_run_strategy_is_reproducible() -> None:
    first = run_strategy("learned", seed=3, max_probes=30)
    second = run_strategy("learned", seed=3, max_probes=30)

    assert first.probes == second.probes
    assert first.visits == second.visits
    assert first.mean_reward == pytest.approx(second.mean_reward)
    assert first.policy_delta == pytest.approx(second.policy_delta)


def test_learned_updates_readout_frozen_does_not() -> None:
    learned = run_strategy("learned", seed=4, max_probes=40)
    frozen = run_strategy("frozen", seed=4, max_probes=40)

    assert learned.policy_delta > 0.0
    assert frozen.policy_delta == 0.0


def test_all_strategies_share_environment_seed() -> None:
    results = run_comparison(seed=5, max_probes=30)

    assert [item.strategy for item in results] == list(STRATEGIES)
    for item in results:
        assert item.seed == 5
        assert isinstance(item.success, bool)
        assert item.probes == 30
        assert set(item.visits)  # object ids from the same lab


def test_failures_are_included_not_filtered(monkeypatch) -> None:
    original = lab_loop.run_strategy

    def broken(strategy, seed, **kwargs):
        if strategy == "linear":
            raise RuntimeError("simulated failure")
        return original(strategy, seed, **kwargs)

    monkeypatch.setattr(lab_loop, "run_strategy", broken)

    results = lab_loop.run_comparison(seed=1, max_probes=20)

    failed = [item for item in results if not item.success]
    assert [item.strategy for item in failed] == ["linear"]
    assert "simulated failure" in failed[0].error
    assert len(results) == len(STRATEGIES)
