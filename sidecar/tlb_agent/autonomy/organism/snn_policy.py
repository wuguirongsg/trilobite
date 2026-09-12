"""Bridge from the SNN readout to the service's DecisionPolicy contract.

Binds active frontiers to the 8 visible slots, encodes per-slot features,
advances the reservoir, and samples a masked (slot, action) or WAIT. This is
the component that makes exploration SNN-driven rather than rule-driven.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .actions import ActionCapabilities, ActionSpace
from .encoding import GlobalFeatures, OrganismEncoder, SlotFeatures
from .models import ActionKind, TriggerOrigin
from .policy import OrganismDependencyError, SnnPolicy, dependencies_available
from .service import FrontierView, PolicyChoice

VISIT_NORMALISE_SECONDS = 600.0


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


@dataclass
class FrontierStats:
    """Per-frontier motivational state fed back into the SNN input."""

    new_content_ratio: float = 1.0
    prediction_loss: float = 0.0
    uncertainty: float = 0.0
    positive_lp: float = 0.0
    negative_lp: float = 0.0
    repeat_ratio: float = 0.0
    failure_rate: float = 0.0
    unresolved_ratio: float = 0.0
    attempts: int = 0
    last_visit: float | None = None


class SnnDecisionPolicy:
    """DecisionPolicy backed by :class:`SnnPolicy` and :class:`ActionSpace`."""

    def __init__(
        self,
        *,
        seed: int = 0,
        encoder: OrganismEncoder | None = None,
        policy: SnnPolicy | None = None,
        action_space: ActionSpace | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not dependencies_available():
            raise OrganismDependencyError("SNN policy dependencies are unavailable")
        self.policy = policy or SnnPolicy(seed=seed)
        self.encoder = encoder or OrganismEncoder()
        self.space = action_space or ActionSpace()
        self._clock = clock
        self._slots: list[str | None] = [None] * self.space.n_slots
        self._epochs: dict[str, int] = {}
        self._stats: dict[str, FrontierStats] = {}
        self._global: dict[str, float] = {}
        self._last: dict[str, object] | None = None

    def set_global_context(self, **values: float) -> None:
        for key, value in values.items():
            self._global[key] = _clamp(value)

    def observe_outcome(
        self,
        frontier_id: str,
        *,
        lp: float = 0.0,
        prediction_loss: float = 0.0,
        uncertainty: float = 0.0,
        duplicate: bool = False,
        failed: bool = False,
        new_content: bool = False,
        unresolved: float = 0.0,
    ) -> None:
        """Update the motivational state that the encoder feeds back."""
        if not frontier_id:
            return
        stats = self._stats.setdefault(frontier_id, FrontierStats())
        stats.prediction_loss = 0.5 * stats.prediction_loss + 0.5 * max(
            0.0, float(prediction_loss)
        )
        stats.uncertainty = 0.5 * stats.uncertainty + 0.5 * _clamp(uncertainty)
        stats.positive_lp = 0.7 * stats.positive_lp + 0.3 * max(0.0, float(lp))
        stats.negative_lp = 0.7 * stats.negative_lp + 0.3 * max(0.0, -float(lp))
        stats.repeat_ratio = 0.6 * stats.repeat_ratio + 0.4 * (
            1.0 if duplicate else 0.0
        )
        stats.failure_rate = 0.6 * stats.failure_rate + 0.4 * (
            1.0 if failed else 0.0
        )
        stats.new_content_ratio = 0.5 * stats.new_content_ratio + 0.5 * (
            1.0 if new_content else 0.0
        )
        stats.unresolved_ratio = _clamp(unresolved)

    def choose(self, frontiers: Sequence[FrontierView]) -> PolicyChoice | None:
        if not frontiers:
            return None
        self._bind([view.id for view in frontiers])
        for view in frontiers:
            self._epochs[view.id] = view.slot_epoch
        features = self.encoder.encode(
            [self._slot_features(frontier_id) for frontier_id in self._slots],
            GlobalFeatures(
                unserved_frontier_ratio=self._global.get("unserved_frontier_ratio", 0.0),
                time_since_active_observation=self._global.get(
                    "time_since_active_observation", 0.0
                ),
                recent_invalid_action_ratio=self._global.get(
                    "recent_invalid_action_ratio", 0.0
                ),
                execution_busy=self._global.get("execution_busy", 0.0),
                user_busy=self._global.get("user_busy", 0.0),
                new_external_event=self._global.get("new_external_event", 0.0),
            ),
        )
        self.policy.forward(features)
        capabilities = {
            frontier_id: ActionCapabilities()
            for frontier_id in self._slots
            if frontier_id
        }
        mask = self.space.mask(self._slots, capabilities)
        result = self.policy.decide(mask)
        self._last = {
            "rate": result.rate,
            "mask": mask,
            "index": result.index,
            "probabilities": result.probabilities,
        }
        target = self.space.decode(result.index, self._slots)
        if target.slot is not None:
            start = target.slot * 16
            self._last["slot_vector"] = list(features[start : start + 16])
        else:
            self._last["slot_vector"] = [0.0] * 16
        if target.is_wait:
            return PolicyChoice(
                frontier_id="", action=ActionKind.WAIT, origin=TriggerOrigin.SNN
            )
        frontier_id = target.frontier_id or ""
        return PolicyChoice(
            frontier_id=frontier_id,
            action=target.action,
            slot_epoch=self._epochs.get(frontier_id, 0),
            origin=TriggerOrigin.SNN,
        )

    def note_sampled(self, frontier_id: str, now: float | None = None) -> None:
        if not frontier_id:
            return
        stats = self._stats.setdefault(frontier_id, FrontierStats())
        stats.attempts += 1
        stats.last_visit = float(now if now is not None else self._clock())

    def reset_slot(self, slot: int) -> None:
        self.policy.reset_readout_slot(slot)
        if 0 <= slot < len(self._slots):
            self._slots[slot] = None

    def visible_slots(self) -> list[str | None]:
        return list(self._slots)

    def health(self) -> str:
        return self.policy.health()

    def last_decision(self) -> dict[str, object] | None:
        return self._last

    # --- internals -------------------------------------------------------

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

    def _slot_features(self, frontier_id: str | None) -> SlotFeatures:
        if frontier_id is None:
            return SlotFeatures()
        stats = self._stats.get(frontier_id, FrontierStats())
        last_visit = stats.last_visit
        if last_visit is None:
            time_since = 0.0
        else:
            time_since = min(
                1.0, max(0.0, (self._clock() - last_visit)) / VISIT_NORMALISE_SECONDS
            )
        return SlotFeatures(
            new_content_ratio=stats.new_content_ratio,
            recent_prediction_loss=stats.prediction_loss,
            prediction_uncertainty=stats.uncertainty,
            positive_learning_progress=stats.positive_lp,
            negative_learning_progress=stats.negative_lp,
            time_since_last_visit=time_since,
            unresolved_proposition_ratio=stats.unresolved_ratio,
            recent_repeat_ratio=stats.repeat_ratio,
            recent_tool_failure_rate=stats.failure_rate,
            attempts_log_scaled=min(1.0, math.log1p(stats.attempts) / 5.0),
            adapter=_identity_dims(frontier_id),
        )


def _identity_dims(frontier_id: str) -> tuple[float, float, float, float]:
    digest = hashlib.sha256(frontier_id.encode("utf-8")).digest()
    return tuple(byte / 255.0 for byte in digest[:4])  # type: ignore[return-value]


__all__ = ["SnnDecisionPolicy"]
