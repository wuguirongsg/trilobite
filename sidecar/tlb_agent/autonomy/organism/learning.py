"""Three-factor readout learning.

At decision time we store the log-policy derivative of the sampled action
(eligibility E). When the episode reward arrives, the advantage modulates E and
updates only the linear readout. This is policy-gradient eligibility, not STDP,
and it assumes a fixed reservoir so no surrogate gradient is needed.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .models import ReadoutUpdate

ETA = 0.01
GRADIENT_CLIP = 2.0
BASELINE_DECAY = 0.95
RATE_DECAY = 0.9
N_NEURONS = 128
OUTPUTS = 33


def eligibility(
    rate: list[float],
    probabilities: list[float],
    sampled_action: int,
    temperature: float = 1.0,
) -> tuple[list[list[float]], list[float]]:
    """Log-policy derivative E[j][i] and bias derivative E_bias[j]."""
    temp = max(float(temperature), 1e-6)
    e = [
        [
            ((1.0 if index == sampled_action else 0.0) - probabilities[index])
            * rate[neuron]
            / temp
            for neuron in range(len(rate))
        ]
        for index in range(len(probabilities))
    ]
    e_bias = [
        ((1.0 if index == sampled_action else 0.0) - probabilities[index]) / temp
        for index in range(len(probabilities))
    ]
    return e, e_bias


def advantage(reward: float, baseline: float) -> float:
    return max(-1.0, min(1.0, float(reward) - float(baseline)))


def distribution(
    policy,
    rate: list[float],
    mask: list[bool],
    temperature: float = 1.0,
) -> list[float]:
    """Pure masked-softmax over the stored rate; never advances the network."""
    torch = policy._torch
    r = torch.tensor(list(rate), dtype=torch.float32)
    logits = policy.w_out @ r + policy.b_out
    mask_tensor = torch.tensor(list(mask), dtype=torch.bool)
    logits = logits.masked_fill(~mask_tensor, -1e9) / max(float(temperature), 1e-6)
    probabilities = torch.softmax(logits, dim=0)
    return [float(value) for value in probabilities.tolist()]


def apply_readout_update(
    policy,
    e: list[list[float]],
    e_bias: list[float],
    adv: float,
    *,
    eta: float = ETA,
    clip: float = GRADIENT_CLIP,
) -> float:
    """Apply ``W += eta * A * E`` and ``b += eta * A * E_bias``; returns |dW|."""
    torch = policy._torch
    e_tensor = torch.tensor(e, dtype=torch.float32)
    e_bias_tensor = torch.tensor(e_bias, dtype=torch.float32)
    before_w = policy.w_out.clone()
    before_b = policy.b_out.clone()
    policy.w_out = torch.clamp(
        policy.w_out + eta * adv * e_tensor, -clip, clip
    )
    policy.b_out = torch.clamp(
        policy.b_out + eta * adv * e_bias_tensor, -clip, clip
    )
    return float((policy.w_out - before_w).norm()) + float(
        (policy.b_out - before_b).norm()
    )


def rate_bytes(rate: list[float]) -> bytes:
    return struct.pack(f"<{len(rate)}f", *[float(value) for value in rate])


def eligibility_bytes(e: list[list[float]]) -> bytes:
    flat = [value for row in e for value in row]
    return struct.pack(f"<{len(flat)}f", *flat)


@dataclass
class ReadoutLearner:
    """Single-settlement learner with a persistent reward baseline."""

    eta: float = ETA
    clip: float = GRADIENT_CLIP
    baseline_decay: float = BASELINE_DECAY
    baseline: float = 0.0
    applied: set[str] = field(default_factory=set)
    updates: int = 0

    def settle(
        self,
        *,
        episode_id: str,
        policy,
        rate: list[float],
        mask: list[bool],
        sampled_action: int,
        reward: float,
        temperature: float = 1.0,
    ) -> ReadoutUpdate | None:
        if episode_id in self.applied:
            return None
        before = distribution(policy, rate, mask, temperature)
        e, e_bias = eligibility(rate, before, sampled_action, temperature)
        adv = advantage(reward, self.baseline)
        version_before = f"v{self.updates}"
        delta = apply_readout_update(
            policy, e, e_bias, adv, eta=self.eta, clip=self.clip
        )
        after = distribution(policy, rate, mask, temperature)
        self.baseline = (
            self.baseline_decay * self.baseline
            + (1.0 - self.baseline_decay) * float(reward)
        )
        self.applied.add(episode_id)
        self.updates += 1
        return ReadoutUpdate(
            episode_id=episode_id,
            before_version=version_before,
            after_version=f"v{self.updates}",
            delta_norm=delta,
            counterfactual_probs=tuple(after),
        )


__all__ = [
    "BASELINE_DECAY",
    "ETA",
    "GRADIENT_CLIP",
    "ReadoutLearner",
    "advantage",
    "apply_readout_update",
    "distribution",
    "eligibility",
    "eligibility_bytes",
    "rate_bytes",
]
