"""Action space, validity mask and impulse projection.

The readout has 33 outputs: 8 slots x 4 actions + a global WAIT. The mask is
derived purely from object state and permissions (never from how interested the
model is), so an invalid action can never be sampled.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .models import ActionKind, BudgetPolicy, ExplorationImpulse, TriggerOrigin

ACTION_ORDER: tuple[ActionKind, ...] = (
    ActionKind.SAMPLE,
    ActionKind.COMPARE,
    ActionKind.INVESTIGATE,
    ActionKind.REVISIT,
)
ACTION_INDEX: dict[ActionKind, int] = {
    action: index for index, action in enumerate(ACTION_ORDER)
}

N_SLOTS = 8
N_ACTIONS = len(ACTION_ORDER)
WAIT_INDEX = N_SLOTS * N_ACTIONS
OUTPUTS = WAIT_INDEX + 1


@dataclass(frozen=True)
class ActionCapabilities:
    sample: bool = True
    compare: bool = False
    investigate: bool = True
    revisit: bool = True

    def allows(self, action: ActionKind) -> bool:
        if action is ActionKind.SAMPLE:
            return self.sample
        if action is ActionKind.COMPARE:
            return self.compare
        if action is ActionKind.INVESTIGATE:
            return self.investigate
        if action is ActionKind.REVISIT:
            return self.revisit
        return False


@dataclass(frozen=True)
class ActionTarget:
    frontier_id: str | None
    slot: int | None
    action: ActionKind

    @property
    def is_wait(self) -> bool:
        return self.action is ActionKind.WAIT

    def as_dict(self) -> dict[str, object]:
        return {
            "frontier_id": self.frontier_id,
            "slot": self.slot,
            "action": self.action.value,
        }


class ActionSpace:
    """Maps the 33-way readout to (slot, action) or WAIT."""

    n_slots = N_SLOTS
    n_actions = N_ACTIONS
    wait_index = WAIT_INDEX
    outputs = OUTPUTS

    def index_for(self, slot: int, action: ActionKind) -> int:
        return int(slot) * N_ACTIONS + ACTION_INDEX[action]

    def mask(
        self,
        slots: Sequence[str | None],
        capabilities: Mapping[str, ActionCapabilities] | None = None,
    ) -> list[bool]:
        caps = capabilities or {}
        mask: list[bool] = []
        for slot in range(N_SLOTS):
            frontier_id = slots[slot] if slot < len(slots) else None
            allowed = caps.get(frontier_id) if frontier_id else None
            for action in ACTION_ORDER:
                mask.append(bool(frontier_id and allowed and allowed.allows(action)))
        mask.append(True)  # WAIT is always available
        assert len(mask) == OUTPUTS
        return mask

    def decode(self, index: int, slots: Sequence[str | None]) -> ActionTarget:
        if index == WAIT_INDEX:
            return ActionTarget(frontier_id=None, slot=None, action=ActionKind.WAIT)
        if not 0 <= index < WAIT_INDEX:
            raise ValueError(f"index out of range: {index}")
        slot = index // N_ACTIONS
        action = ACTION_ORDER[index % N_ACTIONS]
        frontier_id = slots[slot] if slot < len(slots) else None
        return ActionTarget(frontier_id=frontier_id, slot=slot, action=action)


def build_impulse(
    *,
    episode_id: str,
    target: ActionTarget,
    slot_epoch: int = 0,
    policy_version: str = "",
    decision_seq: int = 0,
    trigger_origin: TriggerOrigin = TriggerOrigin.SNN,
    evidence_refs: Sequence[str] = (),
    budget: BudgetPolicy | None = None,
) -> ExplorationImpulse:
    """Project a chosen action into a persisted, observable impulse."""
    return ExplorationImpulse(
        episode_id=episode_id,
        frontier_id=target.frontier_id or "",
        slot_epoch=slot_epoch,
        action_kind=target.action,
        trigger_origin=trigger_origin,
        policy_version=policy_version,
        decision_seq=decision_seq,
        evidence_refs=tuple(evidence_refs),
        budget=budget or BudgetPolicy(),
    )


__all__ = [
    "ACTION_INDEX",
    "ACTION_ORDER",
    "N_ACTIONS",
    "N_SLOTS",
    "OUTPUTS",
    "WAIT_INDEX",
    "ActionCapabilities",
    "ActionSpace",
    "ActionTarget",
    "build_impulse",
]
