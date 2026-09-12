from __future__ import annotations

import math

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("snntorch")

from tlb_agent.autonomy.organism.learning import (
    ReadoutLearner,
    advantage,
    apply_readout_update,
    distribution,
    eligibility,
)
from tlb_agent.autonomy.organism.policy import READOUT_OUTPUTS as OUTPUTS, SnnPolicy


def _rate(policy: SnnPolicy) -> list[float]:
    return [((index % 7) + 1) / 10.0 for index in range(policy.n_neurons)]


def test_eligibility_matches_finite_difference() -> None:
    policy = SnnPolicy(seed=4)
    rate = _rate(policy)
    mask = [True] * OUTPUTS
    probs = distribution(policy, rate, mask)
    sampled = 3
    e, e_bias = eligibility(rate, probs, sampled)

    for neuron in (0, 5, 40, 127):
        eps = 1e-4
        probe = policy.clone()
        probe.w_out[sampled, neuron] += eps
        perturbed = distribution(probe, rate, mask)
        finite = (math.log(perturbed[sampled]) - math.log(probs[sampled])) / eps
        assert abs(finite - e[sampled][neuron]) < 1e-3

    delta_bias = 1e-4
    probe = policy.clone()
    probe.b_out[sampled] += delta_bias
    perturbed = distribution(probe, rate, mask)
    finite = (math.log(perturbed[sampled]) - math.log(probs[sampled])) / delta_bias
    assert abs(finite - e_bias[sampled]) < 1e-3


def test_positive_advantage_raises_sampled_probability() -> None:
    policy = SnnPolicy(seed=6)
    rate = _rate(policy)
    mask = [True] * OUTPUTS
    sampled = 10
    before = distribution(policy, rate, mask)
    e, e_bias = eligibility(rate, before, sampled)

    apply_readout_update(policy, e, e_bias, advantage(0.8, 0.0))

    after = distribution(policy, rate, mask)
    assert after[sampled] > before[sampled]


def test_negative_advantage_lowers_sampled_probability() -> None:
    policy = SnnPolicy(seed=6)
    rate = _rate(policy)
    mask = [True] * OUTPUTS
    sampled = 10
    before = distribution(policy, rate, mask)
    e, e_bias = eligibility(rate, before, sampled)

    apply_readout_update(policy, e, e_bias, advantage(-0.8, 0.0))

    after = distribution(policy, rate, mask)
    assert after[sampled] < before[sampled]


def test_same_episode_settles_once() -> None:
    policy = SnnPolicy(seed=7)
    rate = _rate(policy)
    mask = [True] * OUTPUTS
    learner = ReadoutLearner()

    first = learner.settle(
        episode_id="e1",
        policy=policy,
        rate=rate,
        mask=mask,
        sampled_action=2,
        reward=0.5,
    )
    weights_after_first = policy.w_out.clone()
    second = learner.settle(
        episode_id="e1",
        policy=policy,
        rate=rate,
        mask=mask,
        sampled_action=2,
        reward=0.5,
    )

    assert first is not None
    assert second is None
    assert learner.updates == 1
    assert torch.equal(policy.w_out, weights_after_first)


def test_counterfactual_does_not_advance_real_network() -> None:
    policy = SnnPolicy(seed=8)
    rate = _rate(policy)
    policy.forward([0.1] * policy.feature_dim)
    steps = policy.steps
    real_rate = policy.rate.clone()
    real_weights = policy.w_out.clone()

    before = distribution(policy, rate, [True] * OUTPUTS)
    clone = policy.clone()
    clone.forward([0.9] * policy.feature_dim)
    after = distribution(clone, rate, [True] * OUTPUTS)

    assert policy.steps == steps
    assert torch.equal(policy.rate, real_rate)
    assert torch.equal(policy.w_out, real_weights)
    assert len(before) == len(after) == OUTPUTS


def test_baseline_tracks_reward() -> None:
    policy = SnnPolicy(seed=9)
    learner = ReadoutLearner()
    learner.settle(
        episode_id="e1",
        policy=policy,
        rate=_rate(policy),
        mask=[True] * OUTPUTS,
        sampled_action=1,
        reward=1.0,
    )

    assert learner.baseline == pytest.approx(0.05)


def test_advantage_is_clipped() -> None:
    assert advantage(5.0, 0.0) == 1.0
    assert advantage(-5.0, 0.0) == -1.0
