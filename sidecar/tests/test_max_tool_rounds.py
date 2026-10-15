"""工具轮次上限：full 档读配置并 clamp 到 20..100；tiny=5、light=15 为固定硬顶。"""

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

    # full 档下限提到 20：低于 20 也会被抬到 20。
    monkeypatch.setenv("TLB_MAX_TOOL_ROUNDS", "2")
    assert ra._full_max_tool_rounds() == 20


def test_tier_hard_caps() -> None:
    from tlb_agent.agents.research_agent import (
        _LIGHT_MAX_TOOL_ROUNDS,
        _TINY_MAX_TOOL_ROUNDS,
    )

    assert _TINY_MAX_TOOL_ROUNDS == 5
    assert _LIGHT_MAX_TOOL_ROUNDS == 15


def test_custom_provider_defaults_to_full_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """custom 是 OpenAI 兼容网关（可能远程），不应被当成本地小模型压到 light 档。"""
    monkeypatch.setenv("TLB_LLM_PROVIDER", "custom")
    monkeypatch.setenv("TLB_LLM_MODEL", "claude-sonnet-5")
    from tlb_agent.agents import research_agent as ra

    assert ra._get_model_tier() == "full"
    # custom 不再被施加工具选择轮的 max_tokens 限制。
    assert ra._tool_binding_kwargs("full", "custom") == {}


def test_self_hosted_provider_defaults_to_light_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TLB_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("TLB_LLM_MODEL", "mystery-model")
    from tlb_agent.agents import research_agent as ra

    assert ra._get_model_tier() == "light"
    assert ra._tool_binding_kwargs("light", "ollama") == {"max_tokens": 1024}


def test_plan_mode_round_helpers_are_gone() -> None:
    """轮次不再随「是否有运行中的计划」变化，两个计划专用入口应已删除。"""
    from tlb_agent.agents import research_agent as ra

    assert not hasattr(ra, "_chat_max_tool_rounds")
    assert not hasattr(ra, "_raise_rounds_after_start_plan")
