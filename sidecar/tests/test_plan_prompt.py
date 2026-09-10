from types import SimpleNamespace

from inknote_agent.agents.research_agent import _FULL_TIER_POLICY, _build_capability_guidance


def test_plan_policy_requires_user_confirmation() -> None:
    assert "start_plan" in _FULL_TIER_POLICY
    assert "write_file" in _FULL_TIER_POLICY
    assert "等待用户确认" in _FULL_TIER_POLICY
    assert "完整 plan_id" in _FULL_TIER_POLICY
    assert "禁止截断" in _FULL_TIER_POLICY


def test_capability_guidance_mentions_start_plan() -> None:
    text = _build_capability_guidance([
        SimpleNamespace(name="create_plan"),
        SimpleNamespace(name="start_plan"),
        SimpleNamespace(name="write_file"),
    ])
    assert "start_plan" in text
    assert "等待用户确认" in text
