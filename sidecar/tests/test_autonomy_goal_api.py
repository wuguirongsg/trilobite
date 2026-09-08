from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from inknote_agent import server
from inknote_agent.autonomy.models import PerceptEvent
from inknote_agent.autonomy.reflex import ReflexConfig
from inknote_agent.autonomy.runtime import AutonomyRuntime


def _runtime_with_goal(tmp_path) -> AutonomyRuntime:
    runtime = AutonomyRuntime(tmp_path, config=ReflexConfig(threshold=0.5))
    runtime.ingest(
        PerceptEvent(
            source="tool",
            kind="tool_failure",
            summary="browser timed out",
            salience=1,
            novelty=1,
            confidence=1,
            dedupe_key="test-run:browser-timeout",
        )
    )
    return runtime


def test_goal_lifecycle_endpoint_returns_updated_snapshot(tmp_path, monkeypatch) -> None:
    runtime = _runtime_with_goal(tmp_path)
    monkeypatch.setattr(server, "get_autonomy_runtime", lambda: runtime)
    goal_id = runtime.snapshot()["goals"][0]["id"]

    paused = asyncio.run(server.pause_autonomy_goal(goal_id))
    resumed = asyncio.run(server.resume_autonomy_goal(goal_id))
    dismissed = asyncio.run(server.dismiss_autonomy_goal(goal_id))

    assert paused["goal"]["status"] == "paused"
    assert paused["state"]["goals"][0]["status"] == "paused"
    assert resumed["goal"]["status"] == "proposed"
    assert dismissed["goal"]["status"] == "dismissed"


def test_goal_lifecycle_endpoint_reports_missing_goal(tmp_path, monkeypatch) -> None:
    runtime = AutonomyRuntime(tmp_path)
    monkeypatch.setattr(server, "get_autonomy_runtime", lambda: runtime)

    with pytest.raises(HTTPException) as error:
        asyncio.run(server.pause_autonomy_goal("missing"))

    assert error.value.status_code == 404


def test_goal_lifecycle_endpoint_rejects_invalid_transition(tmp_path, monkeypatch) -> None:
    runtime = _runtime_with_goal(tmp_path)
    monkeypatch.setattr(server, "get_autonomy_runtime", lambda: runtime)
    goal_id = runtime.snapshot()["goals"][0]["id"]
    asyncio.run(server.dismiss_autonomy_goal(goal_id))

    with pytest.raises(HTTPException) as error:
        asyncio.run(server.pause_autonomy_goal(goal_id))

    assert error.value.status_code == 409
