"""Participation and learning verification for OrganismCore.

Historical spec: docs/archive/companion-pre-reset-2026-09-23/design/2026-09-12-organism-core-v1.md §14.

The claim to justify is a causal chain:

    input state -> spikes -> choice distribution -> sampled action -> tool run

A rendered spike raster is *not* evidence. What counts is that removing the
spike contribution changes the choice distribution under an otherwise identical
input state, and that a readout update changes that distribution while the
input, slots and neural state are frozen.

All checks here are pure: they recompute distributions from stored tensors and
never call ``SnnPolicy.forward`` (the network is never advanced).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .learning import distribution

# Two distributions below this total-variation distance are treated as equal:
# the check is about presence/absence of a causal effect, not its magnitude.
NEGLIGIBLE_TV = 1e-9


def total_variation(a: list[float], b: list[float]) -> float:
    """Total-variation distance between two distributions over the same support."""
    if len(a) != len(b):
        raise ValueError("distributions must share a support")
    return 0.5 * sum(abs(float(x) - float(y)) for x, y in zip(a, b))


@dataclass(frozen=True)
class ParticipationCheck:
    name: str
    passed: bool
    reference: list[float]
    ablated: list[float]
    distance: float
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "passed": self.passed,
            "distance": round(self.distance, 6),
            "note": self.note,
        }


@dataclass
class ParticipationReport:
    checks: list[ParticipationCheck] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(check.passed for check in self.checks)

    def add(self, check: ParticipationCheck) -> None:
        self.checks.append(check)

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            # "participation" and "learning" are reported separately on
            # purpose: a one-off probability shift is never sold as a durable
            # capability.
            "participation": [c.as_dict() for c in self.checks if c.name.startswith("participation")],
            "learning": [c.as_dict() for c in self.checks if c.name.startswith("learning")],
            "idempotence": [c.as_dict() for c in self.checks if c.name.startswith("idempotence")],
        }


def verify_spike_participation(
    policy,
    *,
    rate: list[float],
    mask: list[bool],
    temperature: float = 1.0,
) -> ParticipationCheck:
    """Spikes must matter: zeroing the spike contribution must change the choice.

    Reference uses the real rate (the accumulated spikes). Ablated uses an
    all-zero rate, i.e. the same input state with the spike contribution
    removed. If the two distributions are identical, the readout bias — not the
    SNN — was making the choice.
    """
    reference = distribution(policy, rate, mask, temperature)
    ablated = distribution(policy, [0.0] * len(rate), mask, temperature)
    distance = total_variation(reference, ablated)
    passed = distance > NEGLIGIBLE_TV
    return ParticipationCheck(
        name="participation.spikes_change_choice",
        passed=passed,
        reference=reference,
        ablated=ablated,
        distance=distance,
        note=(
            "spike contribution changes the choice distribution"
            if passed
            else "choice distribution is invariant to spikes; SNN may be decorative"
        ),
    )


def verify_learning_effect(
    policy_before_weights: tuple,
    policy_after,
    *,
    rate: list[float],
    mask: list[bool],
    temperature: float = 1.0,
) -> ParticipationCheck:
    """A readout update must change the distribution under a frozen state.

    ``policy_before_weights`` is a snapshot of ``(w_out, b_out)`` taken before
    the update; ``policy_after`` is the live policy after it. Input, slots and
    rate are identical, so any distribution change is attributable to learning.
    """

    class _Frozen:
        pass

    frozen = _Frozen()
    frozen._torch = policy_after._torch
    w_out, b_out = policy_before_weights
    frozen.w_out = w_out
    frozen.b_out = b_out

    before = distribution(frozen, rate, mask, temperature)
    after = distribution(policy_after, rate, mask, temperature)
    distance = total_variation(before, after)
    passed = distance > NEGLIGIBLE_TV
    return ParticipationCheck(
        name="learning.update_changes_choice",
        passed=passed,
        reference=before,
        ablated=after,
        distance=distance,
        note=(
            "readout update changes the frozen-state choice distribution"
            if passed
            else "readout update left the distribution unchanged"
        ),
    )


def verify_idempotence(
    policy,
    *,
    rate: list[float],
    mask: list[bool],
    temperature: float = 1.0,
) -> ParticipationCheck:
    """Recomputing from the same state must return the same distribution.

    Two calls with identical inputs bracket the store's per-episode UNIQUE
    guarantee: a repeated result cannot re-weight the readout.
    """
    first = distribution(policy, rate, mask, temperature)
    second = distribution(policy, rate, mask, temperature)
    distance = total_variation(first, second)
    return ParticipationCheck(
        name="idempotence.repeat_is_stable",
        passed=distance <= NEGLIGIBLE_TV,
        reference=first,
        ablated=second,
        distance=distance,
        note="recomputation from an unchanged state is stable",
    )


def verify_policy(
    policy,
    *,
    rate: list[float],
    mask: list[bool],
    temperature: float = 1.0,
) -> ParticipationReport:
    """Run the participation and idempotence checks that need no weight history."""
    report = ParticipationReport()
    report.add(
        verify_spike_participation(
            policy, rate=rate, mask=mask, temperature=temperature
        )
    )
    report.add(
        verify_idempotence(policy, rate=rate, mask=mask, temperature=temperature)
    )
    return report


__all__ = [
    "NEGLIGIBLE_TV",
    "ParticipationCheck",
    "ParticipationReport",
    "total_variation",
    "verify_idempotence",
    "verify_learning_effect",
    "verify_policy",
    "verify_spike_participation",
]
