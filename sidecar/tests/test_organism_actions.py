from __future__ import annotations

from tlb_agent.autonomy.organism.actions import (
    OUTPUTS,
    WAIT_INDEX,
    ActionCapabilities,
    ActionSpace,
    build_impulse,
)
from tlb_agent.autonomy.organism.models import ActionKind, TriggerOrigin


def test_decode_slot_and_action() -> None:
    space = ActionSpace()
    slots = [f"f{index}" for index in range(8)]
    index = space.index_for(3, ActionKind.COMPARE)

    target = space.decode(index, slots)

    assert target.frontier_id == "f3"
    assert target.slot == 3
    assert target.action is ActionKind.COMPARE
    assert not target.is_wait


def test_decode_wait() -> None:
    space = ActionSpace()

    target = space.decode(WAIT_INDEX, [None] * 8)

    assert target.is_wait
    assert target.frontier_id is None
    assert target.slot is None


def test_mask_derives_from_state_and_permissions() -> None:
    space = ActionSpace()
    slots: list[str | None] = ["f0", None, "f2", None, None, None, None, None]
    capabilities = {
        "f0": ActionCapabilities(sample=True, compare=False),
        "f2": ActionCapabilities(sample=True, compare=True),
    }

    mask = space.mask(slots, capabilities)

    assert len(mask) == OUTPUTS
    assert mask[WAIT_INDEX] is True
    assert mask[space.index_for(0, ActionKind.SAMPLE)] is True
    assert mask[space.index_for(0, ActionKind.COMPARE)] is False
    assert mask[space.index_for(2, ActionKind.COMPARE)] is True
    for slot in (1, 3, 4, 5, 6, 7):
        assert not any(mask[space.index_for(slot, action)] for action in ActionKind if action is not ActionKind.WAIT)


def test_mask_does_not_depend_on_model_state() -> None:
    space = ActionSpace()
    slots: list[str | None] = ["f0"] + [None] * 7
    caps = {"f0": ActionCapabilities(compare=True)}

    assert space.mask(slots, caps) == space.mask(slots, caps)
    assert space.mask(slots, {}) != space.mask(slots, caps)
    assert space.mask(slots, caps)[space.index_for(0, ActionKind.COMPARE)] is True
    assert space.mask(slots, {})[space.index_for(0, ActionKind.COMPARE)] is False


def test_build_impulse_projects_fields() -> None:
    target = ActionSpace().decode(0, ["frontier-1"] + [None] * 7)

    impulse = build_impulse(
        episode_id="ep-1",
        target=target,
        slot_epoch=2,
        policy_version="v1",
        decision_seq=4,
        trigger_origin=TriggerOrigin.SNN,
        evidence_refs=("workspace:README.md",),
    )

    assert impulse.episode_id == "ep-1"
    assert impulse.frontier_id == "frontier-1"
    assert impulse.slot_epoch == 2
    assert impulse.action_kind is ActionKind.SAMPLE
    assert impulse.trigger_origin is TriggerOrigin.SNN
    assert impulse.decision_seq == 4
    assert impulse.evidence_refs == ("workspace:README.md",)
    assert impulse.budget.enforced is False
    assert impulse.id


def test_build_impulse_wait_has_no_frontier() -> None:
    target = ActionSpace().decode(WAIT_INDEX, [None] * 8)

    impulse = build_impulse(episode_id="ep-2", target=target)

    assert impulse.action_kind is ActionKind.WAIT
    assert impulse.frontier_id == ""
