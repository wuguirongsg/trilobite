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

from .actions import ActionCapabilities, ActionSpace
from .encoding import GlobalFeatures, OrganismEncoder, SlotFeatures
from .models import ActionKind, TriggerOrigin
from .policy import OrganismDependencyError, SnnPolicy, dependencies_available
from .service import FrontierView, PolicyChoice

VISIT_NORMALISE_SECONDS = 600.0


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
        self._attempts: dict[str, int] = {}
        self._last_visit: dict[str, float] = {}
        self._last: dict[str, object] | None = None

    def choose(self, frontiers: Sequence[FrontierView]) -> PolicyChoice | None:
        if not frontiers:
            return None
        self._bind([view.id for view in frontiers])
        for view in frontiers:
            self._epochs[view.id] = view.slot_epoch
        features = self.encoder.encode(
            [self._slot_features(frontier_id) for frontier_id in self._slots],
            GlobalFeatures(),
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
        self._attempts[frontier_id] = self._attempts.get(frontier_id, 0) + 1
        self._last_visit[frontier_id] = float(now if now is not None else self._clock())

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
        attempts = self._attempts.get(frontier_id, 0)
        last_visit = self._last_visit.get(frontier_id)
        if last_visit is None:
            time_since = 0.0
        else:
            time_since = min(
                1.0, max(0.0, (self._clock() - last_visit)) / VISIT_NORMALISE_SECONDS
            )
        return SlotFeatures(
            new_content_ratio=1.0 if attempts == 0 else 0.1,
            time_since_last_visit=time_since,
            attempts_log_scaled=min(1.0, math.log1p(attempts) / 5.0),
            adapter=_identity_dims(frontier_id),
        )


def _identity_dims(frontier_id: str) -> tuple[float, float, float, float]:
    digest = hashlib.sha256(frontier_id.encode("utf-8")).digest()
    return tuple(byte / 255.0 for byte in digest[:4])  # type: ignore[return-value]


__all__ = ["SnnDecisionPolicy"]
