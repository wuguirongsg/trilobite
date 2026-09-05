from __future__ import annotations

from inknote_agent.autonomy.models import Drive, PerceptEvent
from inknote_agent.autonomy.reflex import ReflexConfig, ReflexState, RuleReflexEngine
from inknote_agent.autonomy.runtime import AutonomyRuntime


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

    assert runtime.events_path.exists()
    assert restored.snapshot()["seen_event_keys"] == 1
    assert restored.snapshot()["drives"]["unfinished"] > 0
    assert restored.snapshot()["recent_events"][0]["summary"] == "missing capability"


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
