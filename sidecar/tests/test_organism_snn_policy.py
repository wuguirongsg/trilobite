from __future__ import annotations

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("snntorch")

from tlb_agent.autonomy.organism.adapters.lab import LabEnvironment, LabExecutor
from tlb_agent.autonomy.organism.models import ActionKind, EpisodeStatus, TriggerOrigin
from tlb_agent.autonomy.organism.policy import SnnPolicy
from tlb_agent.autonomy.organism.service import (
    FrontierView,
    OrganismService,
    ProbeOutcome,
)
from tlb_agent.autonomy.organism.snn_policy import SnnDecisionPolicy


def _frontiers(count: int = 2) -> list[FrontierView]:
    return [
        FrontierView(id=f"f{index}", slot_epoch=0, source_ref=f"lab:{index}")
        for index in range(count)
    ]


def test_choose_returns_snn_masked_choices() -> None:
    policy = SnnDecisionPolicy(seed=5)

    choices = [policy.choose(_frontiers()) for _ in range(30)]

    assert all(choice is not None for choice in choices)
    assert all(choice.origin is TriggerOrigin.SNN for choice in choices)
    assert any(choice.action is not ActionKind.WAIT for choice in choices)
    # COMPARE has no matched object, so it is never valid here.
    assert all(choice.action is not ActionKind.COMPARE for choice in choices)
    assert {choice.frontier_id for choice in choices if choice.action is not ActionKind.WAIT} <= {
        "f0",
        "f1",
    }


def test_wait_choice_has_no_frontier() -> None:
    policy = SnnDecisionPolicy(seed=1, policy=SnnPolicy(seed=1, wait_bias=20.0))

    choices = [policy.choose(_frontiers()) for _ in range(40)]
    waits = [choice for choice in choices if choice.action is ActionKind.WAIT]

    assert waits
    assert all(choice.frontier_id == "" for choice in waits)


def test_reset_slot_clears_readout_and_binding() -> None:
    policy = SnnDecisionPolicy(seed=2)
    policy.choose(_frontiers())
    before = policy.policy.w_out[0:4].clone()
    assert not torch.allclose(before, torch.zeros_like(before))

    policy.reset_slot(0)

    assert torch.allclose(policy.policy.w_out[0:4], torch.zeros_like(before))
    assert policy.visible_slots()[0] is None


def test_observe_outcome_feeds_motivational_features() -> None:
    policy = SnnDecisionPolicy(seed=0)
    policy.note_sampled("f0", now=0.0)
    before = policy._slot_features("f0")

    policy.observe_outcome(
        "f0",
        lp=0.5,
        prediction_loss=0.8,
        uncertainty=0.9,
        duplicate=True,
        new_content=False,
        unresolved=1.0,
    )

    after = policy._slot_features("f0")
    assert after.positive_learning_progress > before.positive_learning_progress
    assert after.recent_prediction_loss > 0.0
    assert after.recent_repeat_ratio > 0.0
    assert after.unresolved_proposition_ratio == 1.0
    assert after.recent_tool_failure_rate == 0.0


def test_global_context_is_clamped_and_stored() -> None:
    policy = SnnDecisionPolicy(seed=0)

    policy.set_global_context(
        unserved_frontier_ratio=0.5,
        execution_busy=2.0,
        new_external_event=-1.0,
    )

    assert policy._global["unserved_frontier_ratio"] == 0.5
    assert policy._global["execution_busy"] == 1.0
    assert policy._global["new_external_event"] == 0.0


def test_service_with_snn_policy_produces_snn_episode(tmp_path) -> None:
    service = OrganismService(
        tmp_path,
        executor=LabExecutor(LabEnvironment(seed=0)),
        policy=SnnDecisionPolicy(seed=0),
        enabled=True,
        tick_interval=0.01,
        decision_interval=0.0,
    )
    impulse = None
    for _ in range(20):
        impulse = service.next_decision()
        if impulse is not None:
            break

    assert impulse is not None
    assert impulse["trigger_origin"] == "snn"
    assert impulse["action_kind"] in {action.value for action in ActionKind}

    service.complete_probe(
        ProbeOutcome(episode_id=impulse["episode_id"], observation_after="ok")
    )
    assert service._store.get_episode(impulse["episode_id"]).status is EpisodeStatus.COMPLETED
