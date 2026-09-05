"""Task1: full 档工具轮次读配置并 clamp。"""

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
    AgentSettings.model_config  # touch
    # pydantic-settings 读 env：需要新实例
    assert ra._full_max_tool_rounds() == 50

    monkeypatch.setenv("INKNOTE_MAX_TOOL_ROUNDS", "2")
    # AgentSettings() 每次新建，应读到新 env
    assert ra._full_max_tool_rounds() == 5


def test_tier_hard_caps_unchanged() -> None:
    from inknote_agent.agents.research_agent import (
        _LIGHT_MAX_TOOL_ROUNDS,
        _TINY_MAX_TOOL_ROUNDS,
    )

    assert _TINY_MAX_TOOL_ROUNDS == 2
    assert _LIGHT_MAX_TOOL_ROUNDS == 3
