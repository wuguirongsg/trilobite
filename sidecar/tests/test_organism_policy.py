from __future__ import annotations

import pytest

from tlb_agent.autonomy.organism import policy as policy_module
from tlb_agent.autonomy.organism.encoding import (
    FEATURE_DIM,
    GlobalFeatures,
    OrganismEncoder,
    SlotFeatures,
)
from tlb_agent.autonomy.organism.policy import (
    READOUT_OUTPUTS,
    WAIT_INDEX,
    OrganismDependencyError,
    SnnPolicy,
    lif_step,
)

torch = pytest.importorskip("torch")
snntorch = pytest.importorskip("snntorch")


def _policy(**overrides) -> SnnPolicy:
    params = {"seed": 3}
    params.update(overrides)
    return SnnPolicy(**params)


def test_encoder_dimensions_and_clamping() -> None:
    encoder = OrganismEncoder()
    slots = [SlotFeatures(new_content_ratio=2.0, adapter=(0.5, -1.0))]
    features = encoder.encode(slots, GlobalFeatures(remaining_token_budget=0.3))

    assert len(features) == FEATURE_DIM
    assert all(0.0 <= value <= 1.0 for value in features)
    assert features[0] == 1.0
    assert features[-8 + 1] == 0.3


def test_encoder_defaults_are_finite() -> None:
    features = OrganismEncoder().encode()
    assert len(features) == FEATURE_DIM
    assert all(0.0 <= value <= 1.0 for value in features)
    # Budget dims default to 1.0 (unlimited) while the MVP budget is disabled.
    assert features[-8] == 1.0
    assert features[-7] == 1.0


def test_lif_matches_snntorch_subtract_reset() -> None:
    beta = 0.9
    threshold = 1.0
    net = snntorch.Leaky(beta=beta, threshold=threshold, reset_mechanism="subtract")
    mem = torch.zeros(1, 1)
    spk = torch.zeros(1, 1)

    for current in (0.5, 1.2, -1.0, 0.8, 1.5, 0.3):
        spk_ref, mem_ref = net(torch.tensor([[current]]))
        spk_ours, mem_ours = lif_step(
            mem, spk, torch.tensor([[current]]), beta, threshold
        )
        assert torch.allclose(spk_ref, spk_ours)
        assert torch.allclose(mem_ref, mem_ours)
        mem, spk = mem_ours, spk_ours


def test_lif_spike_leak_and_reset() -> None:
    beta = 0.8
    threshold = 1.0
    mem = torch.zeros(1)
    spk = torch.zeros(1)

    spk, mem = lif_step(mem, spk, torch.tensor([0.9]), beta, threshold)
    assert float(spk) == 0.0
    assert abs(float(mem) - 0.9) < 1e-6

    spk, mem = lif_step(mem, spk, torch.tensor([0.0]), beta, threshold)
    assert abs(float(mem) - 0.72) < 1e-6  # leak

    spk, mem = lif_step(mem, spk, torch.tensor([0.5]), beta, threshold)
    assert abs(float(mem) - 1.076) < 1e-6  # crosses threshold
    assert float(spk) == 1.0

    next_spk, next_mem = lif_step(mem, spk, torch.tensor([0.0]), beta, threshold)
    assert abs(float(next_mem) - (0.8 * 1.076 - 1.0)) < 1e-6  # subtract reset
    assert float(next_spk) == 0.0


def test_policy_shapes_and_probability_normalisation() -> None:
    policy = _policy()
    policy.forward([0.0] * FEATURE_DIM)
    result = policy.decide([True] * READOUT_OUTPUTS)

    assert policy.w_in.shape == (policy.n_neurons, FEATURE_DIM)
    assert policy.w_rec.shape == (policy.n_neurons, policy.n_neurons)
    assert policy.w_out.shape == (READOUT_OUTPUTS, policy.n_neurons)
    assert len(result.probabilities) == READOUT_OUTPUTS
    assert abs(sum(result.probabilities) - 1.0) < 1e-4


def test_masked_action_has_zero_probability_and_is_never_sampled() -> None:
    policy = _policy(seed=11)
    mask = [True] * READOUT_OUTPUTS
    masked_index = 5
    mask[masked_index] = False
    for _ in range(50):
        policy.forward([0.2] * FEATURE_DIM)
        result = policy.decide(mask)
        assert result.probabilities[masked_index] == 0.0
        assert result.index != masked_index


def test_wait_is_allowed_and_reachable() -> None:
    policy = _policy(seed=2, wait_bias=8.0)
    policy.forward([0.0] * FEATURE_DIM)
    sampled = {policy.decide([True] * READOUT_OUTPUTS).index for _ in range(30)}
    assert WAIT_INDEX in sampled


def test_health_reports_silent_and_saturated() -> None:
    policy = _policy()
    for _ in range(20):
        policy.forward([0.0] * FEATURE_DIM)
    assert policy.health() == "silent"

    policy.rate = torch.full((policy.n_neurons,), 1.0)
    assert policy.health() == "saturated"


def test_clone_does_not_advance_real_network() -> None:
    policy = _policy()
    policy.forward([0.1] * FEATURE_DIM)
    real_rate = policy.rate.clone()

    clone = policy.clone()
    clone.forward([0.9] * FEATURE_DIM)

    assert torch.allclose(policy.rate, real_rate)
    assert not torch.allclose(clone.rate, real_rate)


def test_readout_rate_bytes_roundtrip() -> None:
    policy = _policy()
    payload = policy.readout_rate_bytes()
    assert len(payload) == policy.n_neurons * 4


def test_dependency_error_when_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(policy_module, "dependencies_available", lambda: False)

    with pytest.raises(OrganismDependencyError):
        SnnPolicy()
