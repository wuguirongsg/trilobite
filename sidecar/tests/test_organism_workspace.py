from __future__ import annotations

import json

import pytest

from tlb_agent.autonomy.organism.adapters.workspace import WorkspaceExecutor
from tlb_agent.autonomy.organism.explorer import (
    InvestigationPlan,
    parse_plan,
)
from tlb_agent.autonomy.organism.models import (
    ActionKind,
    Decision,
    ExplorationImpulse,
)
from tlb_agent.autonomy.organism.frontiers import WorkspaceScanner


class FakePlanner:
    def __init__(self, plan: InvestigationPlan | None) -> None:
        self.plan_value = plan
        self.calls = 0
        self.open_questions_calls: list[tuple[str, ...]] = []

    def plan(self, *, object_ref, excerpt, evidence_refs=(), open_questions=()):
        self.calls += 1
        self.open_questions_calls.append(tuple(open_questions))
        return self.plan_value


def _workspace(tmp_path):
    root = tmp_path / "ws"
    (root / "docs").mkdir(parents=True)
    (root / "README.md").write_text("# Readme\nline two\n", encoding="utf-8")
    (root / "docs" / "a.md").write_text("alpha\nbeta\n", encoding="utf-8")
    (root / "docs" / "b.md").write_text("alpha\ngamma\n", encoding="utf-8")
    (root / "secret.md").write_text("token=abc", encoding="utf-8")
    (root / "pic.png").write_bytes(b"\x89PNG")
    return root


def _impulse(frontier_id: str, action: ActionKind) -> ExplorationImpulse:
    return ExplorationImpulse(
        episode_id="ep1",
        frontier_id=frontier_id,
        slot_epoch=0,
        action_kind=action,
    )


def _decision() -> Decision:
    return Decision(seq=0)


def test_read_scoped_text_returns_excerpt_and_hash(tmp_path) -> None:
    executor = WorkspaceExecutor(_workspace(tmp_path))

    read = executor.read_scoped_text("docs/a.md")

    assert read["availability"] == "ok"
    assert "alpha" in read["content"]
    assert read["evidence_hash"]
    assert read["line_count"] >= 2


def test_read_scoped_text_denies_escape_and_secrets(tmp_path) -> None:
    executor = WorkspaceExecutor(_workspace(tmp_path))

    assert executor.read_scoped_text("../outside.md")["availability"] == "denied"
    assert executor.read_scoped_text("/etc/passwd")["availability"] == "denied"
    assert executor.read_scoped_text("secret.md")["availability"] == "denied"
    assert executor.read_scoped_text("pic.png")["availability"] == "denied"


def test_sample_does_not_call_planner(tmp_path) -> None:
    planner = FakePlanner(None)
    executor = WorkspaceExecutor(_workspace(tmp_path), planner=planner)
    frontiers = executor.initial_frontiers()
    target = next(item for item in frontiers if item.source_ref == "README.md")

    outcome = executor.execute(
        _impulse(target.id, ActionKind.SAMPLE), _decision()
    )

    assert outcome.inconclusive is False
    assert planner.calls == 0
    payload = json.loads(outcome.observation_after)
    assert payload["source_ref"] == "README.md"


def test_investigate_uses_planner_but_keeps_selected_object(tmp_path) -> None:
    plan = InvestigationPlan(
        question="Do the two paths describe different modes?",
        prediction="They differ",
        probe_steps=("docs/a.md", "docs/b.md"),
    )
    planner = FakePlanner(plan)
    executor = WorkspaceExecutor(_workspace(tmp_path), planner=planner)
    frontiers = executor.initial_frontiers()
    target = next(item for item in frontiers if item.source_ref == "README.md")

    outcome = executor.execute(
        _impulse(target.id, ActionKind.INVESTIGATE), _decision()
    )

    assert outcome.inconclusive is False
    payload = json.loads(outcome.observation_after)
    assert payload["source_ref"] == "README.md"
    assert payload["question"] == plan.question
    assert outcome.tool_receipt["verification"] == "unverified"
    assert outcome.tool_receipt["evidence_refs"] == ["docs/a.md", "docs/b.md"]


def test_investigate_is_inconclusive_without_executable_steps(tmp_path) -> None:
    executor = WorkspaceExecutor(_workspace(tmp_path), planner=FakePlanner(None))
    frontiers = executor.initial_frontiers()
    target = frontiers[0]

    outcome = executor.execute(
        _impulse(target.id, ActionKind.INVESTIGATE), _decision()
    )

    assert outcome.inconclusive is True


def test_investigate_cannot_escape_scope(tmp_path) -> None:
    plan = InvestigationPlan(
        question="Leak?",
        prediction="",
        probe_steps=("../etc/passwd", "secret.md"),
    )
    executor = WorkspaceExecutor(_workspace(tmp_path), planner=FakePlanner(plan))
    target = executor.initial_frontiers()[0]

    outcome = executor.execute(
        _impulse(target.id, ActionKind.INVESTIGATE), _decision()
    )

    assert outcome.inconclusive is True


def test_compare_reports_differences(tmp_path) -> None:
    executor = WorkspaceExecutor(_workspace(tmp_path))

    comparison = executor.compare_structured_values("docs/a.md", "docs/b.md")

    assert comparison["availability"] == "ok"
    assert comparison["same_lines"] >= 1
    assert comparison["different_lines"] >= 2


def test_parse_plan_rejects_empty_or_malformed() -> None:
    assert parse_plan("not json") is None
    assert parse_plan('{"question":"q","probe_steps":[]}') is None
    plan = parse_plan(
        'noise {"question":"q","prediction":"p","probe_steps":["a.md","b.md","c.md","d.md"]} tail'
    )
    assert plan is not None
    assert plan.probe_steps == ("a.md", "b.md", "c.md")


def test_parse_plan_reads_theme_and_follow_ups() -> None:
    plan = parse_plan(
        '{"theme":"run modes","question":"q","probe_steps":["a.md"],'
        '"follow_up_questions":["next?"]}'
    )

    assert plan is not None
    assert plan.theme == "run modes"
    assert plan.follow_up_questions == ("next?",)


def test_investigate_carries_open_questions_between_rounds(tmp_path) -> None:
    plan = InvestigationPlan(
        question="Do the two paths differ?",
        prediction="yes",
        probe_steps=("docs/a.md",),
        theme="run modes",
        follow_up_questions=("Which mode is current?",),
    )
    planner = FakePlanner(plan)
    executor = WorkspaceExecutor(_workspace(tmp_path), planner=planner)
    target = next(
        item for item in executor.initial_frontiers() if item.source_ref == "README.md"
    )

    first = executor.execute(_impulse(target.id, ActionKind.INVESTIGATE), _decision())
    executor.execute(_impulse(target.id, ActionKind.INVESTIGATE), _decision())

    payload = json.loads(first.observation_after)
    assert payload["theme"] == "run modes"
    assert payload["follow_up_questions"] == ["Which mode is current?"]
    assert planner.open_questions_calls[0] == ()
    assert planner.open_questions_calls[1] == ("Which mode is current?",)


def test_scanner_scope_filters_paths(tmp_path) -> None:
    scanner = WorkspaceScanner(_workspace(tmp_path), scope=("docs",))

    refs = {frontier.source_ref for frontier in scanner.scan()}

    assert refs == {"docs/a.md", "docs/b.md"}


def test_executor_exposes_world_event_frontiers(tmp_path) -> None:
    events = [
        {
            "id": "ev1",
            "source": "web",
            "summary": "AI summit opens",
            "payload_ref": "https://example.com/1",
            "dedupe_key": "web:1",
        }
    ]
    executor = WorkspaceExecutor(
        _workspace(tmp_path), event_source=lambda: events
    )
    frontiers = executor.initial_frontiers()
    refs = {item.source_ref for item in frontiers}
    assert "event:ev1" in refs
    event_frontier = next(item for item in frontiers if item.source_ref == "event:ev1")

    read = executor.read_scoped_text("event:ev1")
    assert read["availability"] == "ok"
    assert "AI summit opens" in read["content"]
    outcome = executor.execute(
        _impulse(event_frontier.id, ActionKind.SAMPLE), _decision()
    )
    payload = json.loads(outcome.observation_after)
    assert payload["source_ref"] == "event:ev1"


def test_set_scope_reseeds_without_duplicates(tmp_path) -> None:
    pytest.importorskip("torch")
    pytest.importorskip("snntorch")
    from tlb_agent.autonomy.organism.service import OrganismService
    from tlb_agent.autonomy.organism.snn_policy import SnnDecisionPolicy

    executor = WorkspaceExecutor(_workspace(tmp_path))
    service = OrganismService(
        tmp_path / "data",
        executor=executor,
        policy=SnnDecisionPolicy(seed=0),
        enabled=True,
    )

    service.set_scope(["docs"])
    first = {item["source_ref"] for item in service.snapshot()["frontiers"]}
    service.set_scope(["docs"])
    second = {item["source_ref"] for item in service.snapshot()["frontiers"]}

    assert first == second == {"docs/a.md", "docs/b.md"}
