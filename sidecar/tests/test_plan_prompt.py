from types import SimpleNamespace

from tlb_agent.agents.research_agent import _FULL_TIER_POLICY, _build_capability_guidance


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


def test_spoken_intent_guidance_only_when_speech_is_available() -> None:
    text = _build_capability_guidance([SimpleNamespace(name="speak_text")])
    assert "边操作边讲" in text and "必须调用 speak_text" in text
    assert "仅写讲稿" in text and "停止" in text
    assert "speak_text" not in _build_capability_guidance([])
