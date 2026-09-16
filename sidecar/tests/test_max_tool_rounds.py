"""full 档工具轮次读配置并 clamp 到 5..100；不再按计划模式区分。"""

from __future__ import annotations

import pytest


def test_full_max_tool_rounds_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TLB_MAX_TOOL_ROUNDS", raising=False)
    from tlb_agent.agents.research_agent import _full_max_tool_rounds

    assert _full_max_tool_rounds() == 100


def test_full_max_tool_rounds_clamps(monkeypatch: pytest.MonkeyPatch) -> None:
    from tlb_agent.agents import research_agent as ra

    monkeypatch.setenv("TLB_MAX_TOOL_ROUNDS", "99")
    assert ra._full_max_tool_rounds() == 99

    monkeypatch.setenv("TLB_MAX_TOOL_ROUNDS", "150")
    assert ra._full_max_tool_rounds() == 100

    monkeypatch.setenv("TLB_MAX_TOOL_ROUNDS", "2")
    assert ra._full_max_tool_rounds() == 5


def test_tier_hard_caps_unchanged() -> None:
    from tlb_agent.agents.research_agent import (
        _LIGHT_MAX_TOOL_ROUNDS,
        _TINY_MAX_TOOL_ROUNDS,
    )

    assert _TINY_MAX_TOOL_ROUNDS == 2
    assert _LIGHT_MAX_TOOL_ROUNDS == 3


def test_plan_mode_round_helpers_are_gone() -> None:
    """轮次不再随「是否有运行中的计划」变化，两个计划专用入口应已删除。"""
    from tlb_agent.agents import research_agent as ra

    assert not hasattr(ra, "_chat_max_tool_rounds")
    assert not hasattr(ra, "_raise_rounds_after_start_plan")
