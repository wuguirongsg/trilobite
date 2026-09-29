"""Participation and learning verification tests.

Historical spec: docs/archive/companion-pre-reset-2026-09-23/design/2026-09-12-organism-core-v1.md §14.

The causal chain under test is:

    input state -> spikes -> choice distribution -> sampled action -> tool run

These tests pin down that spikes and updates actually move the choice, that a
rendered raster is never treated as evidence, and that the two layers
(participation vs learning) stay separate.
"""

from __future__ import annotations

import pytest

from tlb_agent.autonomy.organism.participation import (
    NEGLIGIBLE_TV,
    ParticipationReport,
    total_variation,
    verify_idempotence,
    verify_learning_effect,
    verify_policy,
    verify_spike_participation,
)

torch = pytest.importorskip("torch")
pytest.importorskip("snntorch")

from tlb_agent.autonomy.organism.policy import SnnPolicy  # noqa: E402

N_NEURONS = 128
N_OUTPUTS = 33


def _policy(seed: int = 0) -> SnnPolicy:
    return SnnPolicy(seed=seed)


def _open_mask() -> list[bool]:
    return [True] * N_OUTPUTS


def _rate(seed: int = 0, value: float = 0.3) -> list[float]:
    generator = torch.Generator().manual_seed(seed)
    return [float(v) for v in torch.rand(N_NEURONS, generator=generator) * value]


def test_total_variation_is_zero_for_identical() -> None:
    a = [0.25, 0.25, 0.5]
    assert total_variation(a, a) == pytest.approx(0.0, abs=1e-12)


def test_total_variation_is_one_for_disjoint() -> None:
    assert total_variation([1.0, 0.0], [0.0, 1.0]) == pytest.approx(1.0)


def test_total_variation_rejects_different_supports() -> None:
    with pytest.raises(ValueError):
        total_variation([1.0], [1.0, 0.0])


def test_spikes_change_choice() -> None:
    """Removing the spike contribution must move the distribution."""
    policy = _policy(seed=1)
    check = verify_spike_participation(
        policy, rate=_rate(seed=1), mask=_open_mask()
    )
    assert check.passed, "spike contribution must affect the choice"
    assert check.distance > NEGLIGIBLE_TV


def test_participation_fails_for_zero_rate() -> None:
    """A degenerate all-zero rate has no spike contribution to remove."""
    policy = _policy(seed=2)
    check = verify_spike_participation(
        policy, rate=[0.0] * N_NEURONS, mask=_open_mask()
    )
    assert not check.passed
    assert check.distance <= NEGLIGIBLE_TV


def test_learning_update_changes_frozen_state_choice() -> None:
    policy = _policy(seed=3)
    before = (policy.w_out.clone(), policy.b_out.clone())
    with torch.no_grad():
        policy.w_out = policy.w_out + 0.05 * torch.ones_like(policy.w_out)
    check = verify_learning_effect(
        before, policy, rate=_rate(seed=3), mask=_open_mask()
    )
    assert check.passed
    assert check.distance > NEGLIGIBLE_TV


def test_no_update_means_no_change() -> None:
    """Without a weight change, learning verification must fail, not pass."""
    policy = _policy(seed=4)
    before = (policy.w_out.clone(), policy.b_out.clone())
    check = verify_learning_effect(
        before, policy, rate=_rate(seed=4), mask=_open_mask()
    )
    assert not check.passed
    assert check.distance <= NEGLIGIBLE_TV


def test_idempotence_is_stable() -> None:
    policy = _policy(seed=5)
    check = verify_idempotence(policy, rate=_rate(seed=5), mask=_open_mask())
    assert check.passed
    assert check.distance <= NEGLIGIBLE_TV


def test_verify_policy_separates_participation_and_idempotence() -> None:
    policy = _policy(seed=6)
    report = verify_policy(policy, rate=_rate(seed=6), mask=_open_mask())
    payload = report.as_dict()
    assert payload["participation"], "participation layer must be reported"
    assert payload["idempotence"], "idempotence layer must be reported"
    # No learning check ran, so the learning layer must be empty rather than
    # silently borrowing participation evidence.
    assert payload["learning"] == []


def test_report_passed_requires_all_checks() -> None:
    report = ParticipationReport()
    assert not report.passed, "an empty report is not a pass"
    policy = _policy(seed=7)
    report = verify_policy(policy, rate=_rate(seed=7), mask=_open_mask())
    assert report.passed


def test_masked_actions_have_zero_probability() -> None:
    """Masking is part of the causal chain: masked actions can never be chosen."""
    policy = _policy(seed=8)
    mask = _open_mask()
    mask[0] = False
    check = verify_spike_participation(
        policy, rate=_rate(seed=8), mask=mask
    )
    assert check.reference[0] == pytest.approx(0.0, abs=1e-12)
    assert check.ablated[0] == pytest.approx(0.0, abs=1e-12)


def test_check_carries_both_distributions() -> None:
    """Evidence must expose the two distributions, not just a boolean."""
    policy = _policy(seed=9)
    check = verify_spike_participation(
        policy, rate=_rate(seed=9), mask=_open_mask()
    )
    assert len(check.reference) == N_OUTPUTS
    assert len(check.ablated) == N_OUTPUTS
    assert check.name.startswith("participation")
    d = check.as_dict()
    assert "distance" in d
    assert isinstance(d["passed"], bool)


def test_participation_is_not_shown_by_raster_alone() -> None:
    """A raster-only claim cannot satisfy the check: distance must be positive.

    This encodes the spec rule that displaying spike waveforms does not count
    as evidence of participation.
    """
    policy = _policy(seed=10)
    check = verify_spike_participation(
        policy, rate=_rate(seed=10), mask=_open_mask()
    )
    assert check.distance > 0.0, (
        "without a measured distribution change, spike visuals prove nothing"
    )
