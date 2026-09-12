"""Headless closed-loop lab: learned vs frozen SNN vs random vs linear.

All strategies share the same deterministic environment, frontier set,
predictor and (disabled) budget. The harness reports failures honestly rather
than cherry-picking a winning seed; statistical superiority is a later gate.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .actions import ActionCapabilities, ActionSpace
from .adapters.lab import LabEnvironment, LabExecutor
from .encoding import FEATURE_DIM, OrganismEncoder, SlotFeatures
from .evaluator import EvidenceRecord, MeasurementEngine
from .learning import ReadoutLearner
from .models import ActionKind, TriggerOrigin
from .policy import READOUT_OUTPUTS, WAIT_INDEX
from .service import FrontierView, PolicyChoice
from .snn_policy import SnnDecisionPolicy, _identity_dims

STRATEGIES = ("learned", "frozen", "linear", "random")


@dataclass
class LabRunResult:
    strategy: str
    seed: int
    probes: int = 0
    steps: int = 0
    visits: dict[str, int] = field(default_factory=dict)
    rewards: list[float] = field(default_factory=list)
    mean_reward: float = 0.0
    lp_last: float = 0.0
    policy_delta: float = 0.0
    success: bool = False
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "seed": self.seed,
            "probes": self.probes,
            "steps": self.steps,
            "visits": dict(self.visits),
            "mean_reward": round(self.mean_reward, 6),
            "lp_last": round(self.lp_last, 6),
            "policy_delta": round(self.policy_delta, 6),
            "success": self.success,
            "error": self.error,
        }


class LinearActionPolicy:
    """Linear readout over the same 136-dim features, no reservoir."""

    def __init__(
        self,
        *,
        seed: int = 0,
        encoder: OrganismEncoder | None = None,
        action_space: ActionSpace | None = None,
        wait_bias: float = 2.0,
        temperature: float = 1.0,
    ) -> None:
        import torch

        self._torch = torch
        self.encoder = encoder or OrganismEncoder()
        self.space = action_space or ActionSpace()
        self.temperature = float(temperature)
        generator = torch.Generator().manual_seed(int(seed))
        self.w_out = torch.randn((READOUT_OUTPUTS, FEATURE_DIM), generator=generator) * 0.01
        self.b_out = torch.zeros(READOUT_OUTPUTS)
        self.b_out[WAIT_INDEX] = float(wait_bias)
        self._sampler = torch.Generator().manual_seed(int(seed) ^ 0x9E3779B9)
        self._slots: list[str | None] = [None] * self.space.n_slots
        self._epochs: dict[str, int] = {}
        self._last: dict[str, object] | None = None

    def choose(self, frontiers: Sequence[FrontierView]) -> PolicyChoice | None:
        if not frontiers:
            return None
        self._bind([view.id for view in frontiers])
        for view in frontiers:
            self._epochs[view.id] = view.slot_epoch
        features = self.encoder.encode(
            [
                SlotFeatures(adapter=_identity_dims(frontier_id))
                if frontier_id
                else SlotFeatures()
                for frontier_id in self._slots
            ]
        )
        x = self._torch.tensor(features, dtype=self._torch.float32)
        capabilities = {
            frontier_id: ActionCapabilities()
            for frontier_id in self._slots
            if frontier_id
        }
        mask = self.space.mask(self._slots, capabilities)
        mask_tensor = self._torch.tensor(mask, dtype=self._torch.bool)
        logits = (self.w_out @ x + self.b_out).masked_fill(
            ~mask_tensor, -1e9
        ) / max(self.temperature, 1e-6)
        probabilities = self._torch.softmax(logits, dim=0)
        index = int(
            self._torch.multinomial(probabilities, 1, generator=self._sampler).item()
        )
        self._last = {
            "rate": features,
            "mask": mask,
            "index": index,
            "probabilities": [float(value) for value in probabilities.tolist()],
        }
        target = self.space.decode(index, self._slots)
        if target.is_wait:
            return PolicyChoice("", ActionKind.WAIT, origin=TriggerOrigin.SNN)
        return PolicyChoice(
            frontier_id=target.frontier_id or "",
            action=target.action,
            slot_epoch=self._epochs.get(target.frontier_id or "", 0),
            origin=TriggerOrigin.SNN,
        )

    def last_decision(self) -> dict[str, object] | None:
        return self._last

    def note_sampled(self, frontier_id: str, now: float | None = None) -> None:
        del now
        if not frontier_id:
            return
        self._epochs[frontier_id] = self._epochs.get(frontier_id, 0)

    def _bind(self, active_ids: Sequence[str]) -> None:
        active = set(active_ids)
        for index, frontier_id in enumerate(self._slots):
            if frontier_id is not None and frontier_id not in active:
                self._slots[index] = None
        bound = {frontier_id for frontier_id in self._slots if frontier_id}
        for frontier_id in active_ids:
            if frontier_id in bound:
                continue
            try:
                slot = self._slots.index(None)
            except ValueError:
                break
            self._slots[slot] = frontier_id
            bound.add(frontier_id)


def run_strategy(
    strategy: str,
    seed: int,
    *,
    max_probes: int = 60,
    max_step_factor: int = 6,
) -> LabRunResult:
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy: {strategy}")
    environment = LabEnvironment(seed=seed)
    lab = LabExecutor(environment)
    frontiers = [
        FrontierView(id=item.id, slot_epoch=item.slot_epoch, source_ref=item.source_ref)
        for item in lab.initial_frontiers()
    ]
    engine = MeasurementEngine(kind="continuous", n_features=4)
    learner = ReadoutLearner() if strategy in ("learned", "linear") else None
    policy: SnnDecisionPolicy | LinearActionPolicy | None
    if strategy == "random":
        policy = None
    elif strategy == "linear":
        policy = LinearActionPolicy(seed=seed)
    else:
        policy = SnnDecisionPolicy(seed=seed)

    result = LabRunResult(
        strategy=strategy, seed=seed, visits={item.id: 0 for item in frontiers}
    )
    rng = random.Random(seed)
    inputs = LabExecutor.INPUT_CYCLE
    learn_target = (
        policy.policy if isinstance(policy, SnnDecisionPolicy) else policy
    )
    weights_before = (
        learn_target.w_out.clone() if learn_target is not None else None
    )
    max_steps = max(1, max_probes * max_step_factor)
    probes = 0
    while probes < max_probes and result.steps < max_steps:
        result.steps += 1
        if strategy == "random":
            view = frontiers[rng.randrange(len(frontiers))]
            value = inputs[rng.randrange(len(inputs))]
            sample_key = f"r{probes}"
        else:
            assert policy is not None
            choice = policy.choose(frontiers)
            if choice is None:
                break
            if choice.action is ActionKind.WAIT:
                continue
            view = next(
                (item for item in frontiers if item.id == choice.frontier_id), None
            )
            if view is None:
                continue
            value = inputs[probes % len(inputs)]
            sample_key = f"{view.id}:{result.visits[view.id]}"

        observation = environment.probe(view.id, value)
        record = EvidenceRecord(
            frontier_id=view.id,
            content_version="v1",
            key=sample_key,
            features=(value, result.visits[view.id] / 10.0, probes / 50.0, 1.0),
            target=observation.value,
            evidence_hash=hashlib.sha256(
                f"{view.id}:{observation.probe_index}".encode("utf-8")
            ).hexdigest(),
        )
        engine.observe(record)
        measurement = engine.measure(
            episode_id=sample_key, frontier_id=view.id, records=[record]
        )
        result.rewards.append(measurement.reward)
        result.lp_last = measurement.lp
        result.visits[view.id] += 1
        probes += 1

        if policy is not None:
            policy.note_sampled(view.id, probes)
        if learner is not None and policy is not None and learn_target is not None:
            last = policy.last_decision()
            if last is not None:
                learner.settle(
                    episode_id=sample_key,
                    policy=learn_target,
                    rate=last["rate"],  # type: ignore[arg-type]
                    mask=last["mask"],  # type: ignore[arg-type]
                    sampled_action=last["index"],  # type: ignore[arg-type]
                    reward=measurement.reward,
                )

    result.probes = probes
    if result.rewards:
        result.mean_reward = sum(result.rewards) / len(result.rewards)
    if learn_target is not None and weights_before is not None:
        result.policy_delta = float((learn_target.w_out - weights_before).norm())
    result.success = probes >= max_probes and result.steps <= max_steps
    return result


def run_comparison(
    seed: int,
    *,
    max_probes: int = 60,
) -> list[LabRunResult]:
    """Run every strategy on the same seed; failures are kept, not hidden."""
    results: list[LabRunResult] = []
    for strategy in STRATEGIES:
        try:
            results.append(run_strategy(strategy, seed, max_probes=max_probes))
        except Exception as exc:  # noqa: BLE001 - reported as a failed run
            results.append(
                LabRunResult(
                    strategy=strategy,
                    seed=seed,
                    success=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return results


__all__ = [
    "STRATEGIES",
    "LabRunResult",
    "LinearActionPolicy",
    "run_comparison",
    "run_strategy",
]
