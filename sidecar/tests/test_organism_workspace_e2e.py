from __future__ import annotations

import json

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("snntorch")

from tlb_agent.autonomy.organism.adapters.workspace import WorkspaceExecutor
from tlb_agent.autonomy.organism.explorer import InvestigationPlan
from tlb_agent.autonomy.organism.models import (
    ActionKind,
    BudgetPolicy,
    Decision,
    ExplorationImpulse,
    TriggerOrigin,
)
from tlb_agent.autonomy.organism.service import OrganismService
from tlb_agent.autonomy.organism.snn_policy import SnnDecisionPolicy


class FakePlanner:
    def __init__(self, plan: InvestigationPlan) -> None:
        self.plan_value = plan

    def plan(self, *, object_ref, excerpt, evidence_refs=(), open_questions=()):
        return self.plan_value


def _workspace(tmp_path):
    root = tmp_path / "ws"
    (root / "docs").mkdir(parents=True)
    (root / "README.md").write_text("# Readme\nrun mode A\n", encoding="utf-8")
    (root / "docs" / "a.md").write_text("path A\nmode: local\n", encoding="utf-8")
    (root / "docs" / "b.md").write_text("path B\nmode: managed\n", encoding="utf-8")
    return root


def _rebuild(impulse: dict) -> ExplorationImpulse:
    return ExplorationImpulse(
        id=impulse["id"],
        episode_id=impulse["episode_id"],
        frontier_id=impulse["frontier_id"],
        slot_epoch=impulse["slot_epoch"],
        action_kind=ActionKind(impulse["action_kind"]),
        trigger_origin=TriggerOrigin(impulse["trigger_origin"]),
        policy_version=impulse["policy_version"],
        decision_seq=impulse["decision_seq"],
        evidence_refs=tuple(impulse.get("evidence_refs", ())),
        budget=BudgetPolicy(),
    )


def test_real_workspace_e2e_produces_openable_evidence(tmp_path) -> None:
    root = _workspace(tmp_path)
    plan = InvestigationPlan(
        question="Do these two paths describe different run modes?",
        prediction="They differ",
        probe_steps=("docs/a.md", "docs/b.md"),
    )
    executor = WorkspaceExecutor(root, planner=FakePlanner(plan))
    service = OrganismService(
        tmp_path / "data",
        executor=executor,
        policy=SnnDecisionPolicy(seed=1),
        enabled=True,
        tick_interval=0.01,
        decision_interval=0.0,
    )

    assert service.snapshot()["adapter"] == "organism-workspace"

    investigated = False
    for _ in range(200):
        impulse = service.next_decision()
        if impulse is None:
            continue
        outcome = executor.execute(_rebuild(impulse), Decision(seq=impulse["decision_seq"]))
        service.complete_probe(outcome)
        if impulse["action_kind"] == ActionKind.INVESTIGATE.value:
            investigated = True
            break

    assert investigated, "SNN never chose INVESTIGATE in the workspace"
    discoveries = service._store.list_discoveries()
    assert discoveries
    assert discoveries[0].question == plan.question
    assert discoveries[0].evidence_refs
    for ref in discoveries[0].evidence_refs:
        assert (root / ref).is_file()

    episodes = service._store.list_episodes()
    probes = service._store.list_probes(episodes[0].id)
    assert probes
    payload = json.loads(probes[0].observation_after)
    assert payload.get("source_ref")
    assert (root / payload["source_ref"]).is_file()

    # Learning is wired into the live loop: measurement + readout update exist.
    completed = [
        item
        for item in service._store.list_episodes()
        if item.status.value == "completed"
    ]
    measured = [
        item
        for item in completed
        if service._store.get_measurement(item.id) is not None
    ]
    assert measured
    assert any(
        service._store.get_update(item.id) is not None for item in measured
    )
    assert service.snapshot()["learning"]["updates"] >= 1
    # Motivational features are fed back into the SNN input.
    assert service._policy._stats
    assert any(stats.attempts > 0 for stats in service._policy._stats.values())

    # The same question is not recorded twice.
    for _ in range(40):
        impulse = service.next_decision()
        if impulse is None:
            continue
        outcome = executor.execute(
            _rebuild(impulse), Decision(seq=impulse["decision_seq"])
        )
        service.complete_probe(outcome)
        if impulse["action_kind"] == ActionKind.INVESTIGATE.value:
            break
    questions = [item.question for item in service._store.list_discoveries()]
    assert questions.count(plan.question) == 1
