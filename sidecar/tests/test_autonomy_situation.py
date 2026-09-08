from __future__ import annotations

from inknote_agent.autonomy.models import PerceptEvent
from inknote_agent.autonomy.reflex import ReflexConfig
from inknote_agent.autonomy.runtime import AutonomyRuntime
from inknote_agent.autonomy.situation import compile_situation


def test_compile_situation_groups_repeats_and_marks_unplugged_channels() -> None:
    events = [
        {
            "id": "e1",
            "source": "tool",
            "kind": "tool_result",
            "summary": "search_files found 50 matches",
            "dedupe_key": "tool:search_files:result",
            "payload_ref": "chat:1",
            "observed_at": 100.0,
        },
        {
            "id": "e2",
            "source": "tool",
            "kind": "tool_result",
            "summary": "search_files found 50 matches",
            "dedupe_key": "tool:search_files:result",
            "payload_ref": "chat:1",
            "observed_at": 120.0,
        },
        {
            "id": "e3",
            "source": "process",
            "kind": "tool_failure",
            "summary": "pytest tests/test_foo.py failed",
            "dedupe_key": "test-run:pytest tests/test_foo.py",
            "payload_ref": "test-log:1",
            "observed_at": 130.0,
        },
    ]

    situation = compile_situation(events, now=130.0, window_seconds=86_400)

    assert situation["recorded_count"] == 2
    by_key = {fact["dedupe_key"]: fact for fact in situation["facts"]}
    assert by_key["tool:search_files:result"]["occurrences"] == 2
    assert by_key["tool:search_files:result"]["disposition"] == "recorded"
    assert by_key["test-run:pytest tests/test_foo.py"]["disposition"] == "investigable"
    coverage = {item["source"]: item["coverage"] for item in situation["channels"]}
    assert coverage["tool"] == "active"
    assert coverage["process"] == "active"
    assert coverage["web"] == "unplugged"
    assert coverage["filesystem"] == "unplugged"
    assert coverage["physical"] == "unplugged"
    assert situation["gap_count"] == 3


def test_chat_noise_is_recorded_but_does_not_enter_the_agenda(tmp_path) -> None:
    runtime = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))
    runtime.ingest(
        PerceptEvent(
            source="tool",
            kind="tool_failure",
            summary="search_files: error",
            salience=1,
            novelty=1,
            confidence=1,
            dedupe_key="tool:search_files:failure",
            payload_ref="chat:abc",
        )
    )

    snapshot = runtime.snapshot()
    assert snapshot["goals"] == []
    assert snapshot["candidates"] == []
    assert snapshot["situation"]["facts"][0]["disposition"] == "recorded"
    assert snapshot["situation"]["facts"][0]["channel"] == "tool"
    assert snapshot["drives"]["failure"] > 0
