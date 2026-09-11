from __future__ import annotations

from tlb_agent.autonomy.models import Drive, PerceptEvent
from tlb_agent.autonomy.reflex import ReflexConfig, ReflexState, RuleReflexEngine
from tlb_agent.autonomy.runtime import AutonomyRuntime


def test_failure_event_creates_one_candidate_then_cools_down() -> None:
    state = ReflexState(last_updated_at=100.0)
    engine = RuleReflexEngine(
        ReflexConfig(threshold=0.5, cooldown_seconds=60),
        state,
    )
    event = PerceptEvent(
        source="tool",
        kind="tool_failure",
        summary="browser timed out",
        salience=1,
        novelty=1,
        confidence=1,
        dedupe_key="browser-timeout",
        observed_at=100,
    )

    first = engine.ingest(event, now=100)
    second = engine.ingest(event, now=101)

    assert first is not None
    assert first.drive is Drive.FAILURE
    assert second is None
    assert state.seen_counts["browser-timeout"] == 2


def test_drive_pressure_decays_over_time() -> None:
    state = ReflexState(last_updated_at=100.0)
    state.drives[Drive.UNCERTAINTY] = 0.8
    engine = RuleReflexEngine(
        ReflexConfig(half_life_seconds=10),
        state,
    )

    engine.decay(now=110)

    assert abs(state.drives[Drive.UNCERTAINTY] - 0.4) < 0.0001


def test_runtime_persists_state_and_events(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
    )
    runtime.ingest(
        PerceptEvent(
            source="self",
            kind="task_blocked",
            summary="missing capability",
            salience=1,
            novelty=1,
            confidence=1,
            dedupe_key="missing-capability",
        )
    )

    restored = AutonomyRuntime(tmp_path)
    snapshot = restored.snapshot()

    assert not runtime.events_path.exists()
    assert restored.event_store.count() == 1
    assert snapshot["seen_event_keys"] == 1
    assert snapshot["drives"]["unfinished"] > 0
    assert snapshot["recent_events"][0]["summary"] == "missing capability"
    assert snapshot["goals"] == []
    assert snapshot["situation"]["recorded_count"] == 1
    assert snapshot["situation"]["facts"][0]["disposition"] == "recorded"
    assert snapshot["situation"]["facts"][0]["evidence_ref"] == (
        "event:" + snapshot["recent_events"][0]["id"]
    )


def test_runtime_merges_equivalent_candidates_into_one_goal(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0),
    )
    runtime.ingest(
        PerceptEvent(
            source="tool",
            kind="tool_failure",
            summary="browser timed out",
            salience=1,
            novelty=1,
            confidence=1,
            dedupe_key="test-run:browser-timeout",
            payload_ref="trace:100",
            observed_at=100.0,
        )
    )
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0),
    )
    runtime.ingest(
        PerceptEvent(
            source="tool",
            kind="tool_failure",
            summary="browser timed out",
            salience=1,
            novelty=1,
            confidence=1,
            dedupe_key="test-run:browser-timeout",
            payload_ref="trace:101",
            observed_at=101.0,
        )
    )

    snapshot = runtime.snapshot()

    assert len(snapshot["goals"]) == 1
    assert snapshot["goals"][0]["evidence_refs"] == ["trace:100", "trace:101"]
    assert len(snapshot["goals"][0]["candidate_ids"]) == 2
    assert snapshot["goals"][0]["budget"]["max_tool_calls"] == 5
    assert len(snapshot["goals"][0]["stop_conditions"]) >= 2


def test_goal_lifecycle_persists_pause_resume_and_dismiss(tmp_path) -> None:
    runtime = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))
    runtime.ingest(
        PerceptEvent(
            source="self",
            kind="task_blocked",
            summary="missing capability",
            salience=1,
            novelty=1,
            confidence=1,
            dedupe_key="test-run:missing-capability",
        )
    )
    goal_id = runtime.snapshot()["goals"][0]["id"]

    assert runtime.transition_goal(goal_id, "pause").status.value == "paused"
    assert AutonomyRuntime(tmp_path).snapshot()["goals"][0]["status"] == "paused"
    assert runtime.transition_goal(goal_id, "resume").status.value == "proposed"
    assert runtime.transition_goal(goal_id, "dismiss").status.value == "dismissed"
    assert AutonomyRuntime(tmp_path).snapshot()["goals"][0]["status"] == "dismissed"


def test_dismissed_goal_is_not_recreated_by_equivalent_event(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5, cooldown_seconds=0),
    )
    event = PerceptEvent(
        source="tool",
        kind="tool_failure",
        summary="browser timed out",
        salience=1,
        novelty=1,
        confidence=1,
        dedupe_key="test-run:browser-timeout",
    )
    runtime.ingest(event)
    goal_id = runtime.snapshot()["goals"][0]["id"]
    runtime.transition_goal(goal_id, "dismiss")

    runtime.ingest(event)

    goals = runtime.snapshot()["goals"]
    assert len(goals) == 1
    assert goals[0]["status"] == "dismissed"
    assert len(goals[0]["candidate_ids"]) == 2


def test_goal_agenda_is_sorted_by_explainable_utility(tmp_path) -> None:
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.1, cooldown_seconds=0),
    )
    for key, cost in (("costly", 0.8), ("cheap", 0.0)):
        runtime.ingest(
            PerceptEvent(
                source="tool",
                kind="tool_failure",
                summary=key,
                salience=1,
                novelty=1,
                confidence=1,
                cost=cost,
                dedupe_key=f"test-run:{key}",
            )
        )

    restored = AutonomyRuntime(tmp_path)
    goals = restored.snapshot()["goals"]
    utilities = [
        goal["expected_value"] + goal["urgency"] - goal["estimated_cost"]
        for goal in goals
    ]

    assert len(goals) == 2
    assert utilities == sorted(utilities, reverse=True)


def test_runtime_recent_events_are_newest_first_and_bounded(tmp_path) -> None:
    runtime = AutonomyRuntime(tmp_path)
    for index in range(25):
        runtime.ingest(
            PerceptEvent(
                source="test",
                kind="tool_result",
                summary=f"event-{index}",
                dedupe_key=f"event-{index}",
            )
        )

    recent = runtime.snapshot()["recent_events"]

    assert len(recent) == 20
    assert recent[0]["summary"] == "event-24"
    assert recent[-1]["summary"] == "event-5"
