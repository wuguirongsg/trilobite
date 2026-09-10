"""Task1/3: full 档工具轮次读配置并 clamp；running 计划期间放宽到 100。"""

from __future__ import annotations

import os

import pytest


def test_full_max_tool_rounds_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INKNOTE_MAX_TOOL_ROUNDS", raising=False)
    from inknote_agent.agents.research_agent import _full_max_tool_rounds

    assert _full_max_tool_rounds() == 24


def test_full_max_tool_rounds_clamps(monkeypatch: pytest.MonkeyPatch) -> None:
    from inknote_agent.agents import research_agent as ra
    from inknote_agent.core.settings import AgentSettings

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "99")
    AgentSettings.model_config
    assert ra._full_max_tool_rounds() == 99

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "150")
    assert ra._full_max_tool_rounds() == 100

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "2")
    assert ra._full_max_tool_rounds() == 5


def test_chat_max_tool_rounds_uses_100_when_plan_running(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from inknote_agent.agents.research_agent import _chat_max_tool_rounds
    from inknote_agent.plans.storage import PlanStore

    PlanStore._instance = None
    store = PlanStore(db_path=tmp_path / "plans.db")
    PlanStore._instance = store
    monkeypatch.delenv("INKNOTE_MAX_TOOL_ROUNDS", raising=False)
    plan = store.create_plan_from_steps(
        conversation_id="conv-run",
        title="T",
        goal="G",
        rationale="R",
        mode="mixed",
        steps=[{"title": "a", "description": "d"}, {"title": "b", "description": "d"}],
    )
    assert _chat_max_tool_rounds("conv-run") == 24
    store.start_plan(plan.id)
    assert _chat_max_tool_rounds("conv-run") == 100
    PlanStore._instance = None


def test_tier_hard_caps_unchanged() -> None:
    from inknote_agent.agents.research_agent import (
        _LIGHT_MAX_TOOL_ROUNDS,
        _TINY_MAX_TOOL_ROUNDS,
    )

    assert _TINY_MAX_TOOL_ROUNDS == 2
    assert _LIGHT_MAX_TOOL_ROUNDS == 3


def test_raise_rounds_after_start_plan_success_raises_to_100() -> None:
    from inknote_agent.agents.research_agent import _raise_rounds_after_start_plan

    output = '{"ok": true, "plan_id": "p1", "status": "running"}'
    assert _raise_rounds_after_start_plan(24, "start_plan", output) == 100


def test_raise_rounds_after_start_plan_failure_stays_24() -> None:
    from inknote_agent.agents.research_agent import _raise_rounds_after_start_plan

    output = '{"ok": false, "plan_id": "p1", "error": "计划不存在或当前状态不可开始"}'
    assert _raise_rounds_after_start_plan(24, "start_plan", output) == 24


def test_raise_rounds_after_start_plan_ignores_other_tools() -> None:
    from inknote_agent.agents.research_agent import _raise_rounds_after_start_plan

    output = '{"ok": true}'
    assert _raise_rounds_after_start_plan(24, "mark_step_complete", output) == 24


def test_raise_rounds_after_start_plan_invalid_json_stays_24() -> None:
    from inknote_agent.agents.research_agent import _raise_rounds_after_start_plan

    assert _raise_rounds_after_start_plan(24, "start_plan", "not json") == 24
