import pytest
from pydantic import ValidationError

from tlb_agent.core.inference import (
    InferenceOptions,
    get_reasoning_capabilities,
    resolve_inference_options,
)


@pytest.mark.parametrize(
    ("provider", "model", "expected"),
    [
        ("anthropic", "claude-sonnet-4-6", True),
        ("gemini", "gemini-2.5-flash", True),
        ("openai", "gpt-5.2", True),
        ("openai", "gpt-4o-mini", False),
        ("deepseek", "deepseek-v4-flash", True),
        ("deepseek", "deepseek-flash", True),
        ("opencode", "deepseek-v4-flash", True),
        ("aliyun", "qwen-turbo", True),
        ("glm", "glm-4.5", True),
        ("glm", "glm-5.3-flash", True),
        ("ollama", "qwen3:8b", True),
    ],
)
def test_detects_reasoning_capabilities(provider, model, expected):
    assert get_reasoning_capabilities(provider, model).supported is expected


def test_deepseek_max_maps_to_thinking_and_effort():
    resolved = resolve_inference_options(
        "deepseek",
        "deepseek-v4-flash",
        InferenceOptions(reasoning_effort="max", temperature=0.4),
    )

    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "enabled"
    assert resolved.model_kwargs["reasoning_effort"] == "max"
    assert "temperature" not in resolved.model_kwargs
    assert resolved.warnings


def test_opencode_deepseek_maps_effort_to_compatible_request_fields():
    resolved = resolve_inference_options(
        "opencode",
        "deepseek-v4-flash",
        InferenceOptions(reasoning_effort="high", temperature=0.4),
    )

    assert resolved.capabilities.supported is True
    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "enabled"
    assert resolved.model_kwargs["reasoning_effort"] == "high"
    assert "temperature" not in resolved.model_kwargs


def test_kimi_does_not_advertise_unmapped_effort_controls():
    caps = get_reasoning_capabilities("kimi", "kimi-k2.6")
    resolved = resolve_inference_options(
        "kimi",
        "kimi-k2.6",
        InferenceOptions(reasoning_effort="high"),
    )

    assert caps.supported is True
    assert caps.efforts == ("provider_default",)
    assert resolved.effective_effort == "provider_default"
    assert resolved.model_kwargs == {}
    assert resolved.warnings


def test_qwen_turbo_uses_enable_thinking():
    resolved = resolve_inference_options(
        "aliyun",
        "qwen-turbo",
        InferenceOptions(reasoning_effort="auto"),
    )

    assert resolved.model_kwargs["extra_body"]["enable_thinking"] is True


def test_gemini_25_maps_effort_to_bounded_budget():
    resolved = resolve_inference_options(
        "gemini",
        "gemini-2.5-flash",
        InferenceOptions(reasoning_effort="max", max_output_tokens=4096),
    )

    assert resolved.model_kwargs["thinking_budget"] == 24576
    assert resolved.model_kwargs["include_thoughts"] is True
    assert resolved.model_kwargs["max_output_tokens"] == 4096


def test_gemini_25_flash_tool_selection_disables_thinking():
    resolved = resolve_inference_options(
        "gemini",
        "gemini-2.5-flash",
        InferenceOptions(reasoning_effort="high", tool_selection_reasoning="auto"),
        purpose="tool_selection",
    )

    assert resolved.effective_effort == "none"
    assert resolved.model_kwargs["thinking_budget"] == 0
    assert resolved.model_kwargs["include_thoughts"] is False


def test_gemini_3_maps_high_effort_to_thinking_level():
    resolved = resolve_inference_options(
        "gemini",
        "gemini-3-pro",
        InferenceOptions(reasoning_effort="high"),
    )

    assert resolved.effective_effort == "high"
    assert resolved.model_kwargs["thinking_level"] == "high"


def test_gemini_3_unsupported_max_falls_back_to_provider_default():
    resolved = resolve_inference_options(
        "gemini",
        "gemini-3-pro",
        InferenceOptions(reasoning_effort="max"),
    )

    assert resolved.effective_effort == "provider_default"
    assert "thinking_level" not in resolved.model_kwargs
    assert resolved.warnings


def test_gemini_37_flash_does_not_expose_minimal_or_disable():
    caps = get_reasoning_capabilities("gemini", "gemini-3.7-flash")

    assert caps.supported is True
    assert caps.efforts == ("provider_default", "low", "medium", "high")
    assert caps.default_effort == "high"
    assert caps.can_disable is False
    assert caps.mandatory is True


def test_gemini_37_flash_tool_selection_uses_low_not_minimal():
    resolved = resolve_inference_options(
        "gemini",
        "gemini-3.7-flash",
        InferenceOptions(reasoning_effort="high", tool_selection_reasoning="auto"),
        purpose="tool_selection",
    )

    assert resolved.effective_effort == "low"
    assert resolved.model_kwargs["thinking_level"] == "low"
    assert resolved.model_kwargs["include_thoughts"] is True
    assert resolved.model_kwargs.get("thinking_level") != "minimal"


def test_gemini_20_flash_does_not_send_thinking_level():
    resolved = resolve_inference_options(
        "gemini",
        "gemini-2.0-flash",
        InferenceOptions(reasoning_effort="none"),
        purpose="tool_selection",
    )

    assert resolved.capabilities.supported is False
    assert "thinking_level" not in resolved.model_kwargs
    assert "thinking_budget" not in resolved.model_kwargs


def test_glm_53_flash_exposes_only_low_high_max():
    caps = get_reasoning_capabilities("glm", "glm-5.3-flash")

    assert caps.efforts == ("provider_default", "low", "high", "max")
    assert caps.default_effort == "max"
    assert caps.can_disable is False
    assert caps.mandatory is True


def test_glm_53_flash_rejects_disable_and_clamps_tool_selection_to_low():
    resolved = resolve_inference_options(
        "glm",
        "glm-5.3-flash",
        InferenceOptions(reasoning_effort="xhigh", tool_selection_reasoning="auto"),
        purpose="tool_selection",
    )

    assert resolved.effective_effort == "low"
    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "enabled"
    assert resolved.model_kwargs["reasoning_effort"] == "low"


def test_glm_53_flash_maps_supported_effort():
    resolved = resolve_inference_options(
        "glm",
        "glm-5.3-flash",
        InferenceOptions(reasoning_effort="high"),
    )

    assert resolved.effective_effort == "high"
    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "enabled"
    assert resolved.model_kwargs["reasoning_effort"] == "high"


def test_tool_selection_disables_optional_reasoning_with_auto_policy():
    """auto 策略下，可关闭的模型在工具轮降级为 none（省时延）。"""
    resolved = resolve_inference_options(
        "deepseek",
        "deepseek-v4-flash",
        InferenceOptions(reasoning_effort="max", tool_selection_reasoning="auto"),
        purpose="tool_selection",
    )

    assert resolved.effective_effort == "none"
    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "disabled"


def test_tool_selection_follows_requested_effort_by_default():
    """默认 follow 策略：工具轮不降级，沿用用户所选档位（DeepSeek thinking 可全程开启）。

    依据：实测 https://api.deepseek.com 下 thinking:{type:enabled} + tools + tool_choice
    均可返回 200 且产生 reasoning_content，故工具轮无需强制关闭推理。
    """
    resolved = resolve_inference_options(
        "deepseek",
        "deepseek-v4-flash",
        InferenceOptions(reasoning_effort="high"),
        purpose="tool_selection",
    )

    assert resolved.effective_effort == "high"
    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "enabled"
    assert resolved.model_kwargs["reasoning_effort"] == "high"


def test_unsupported_effort_falls_back_without_sending_reasoning_fields():
    resolved = resolve_inference_options(
        "anthropic",
        "claude-sonnet-4-6",
        InferenceOptions(reasoning_effort="max"),
    )

    assert resolved.effective_effort == "provider_default"
    assert "thinking" not in resolved.model_kwargs
    assert resolved.warnings


# ── Claude thinking 参数修复测试 ──────────────────────────────────────────────


def test_claude_sonnet_uses_enabled_with_budget_tokens():
    """Sonnet 4.6（pre-4.7）必须用 enabled+budget_tokens，不能用 adaptive。"""
    resolved = resolve_inference_options(
        "anthropic",
        "claude-sonnet-4-6",
        InferenceOptions(reasoning_effort="high"),
    )

    assert resolved.effective_effort == "high"
    thinking = resolved.model_kwargs["thinking"]
    assert thinking["type"] == "enabled"
    assert thinking["budget_tokens"] > 0
    assert "effort" not in resolved.model_kwargs


def test_claude_opus_46_uses_enabled_with_budget_tokens():
    """Opus 4.6（非 4.7+）同样用 enabled+budget_tokens。"""
    resolved = resolve_inference_options(
        "anthropic",
        "claude-opus-4-6",
        InferenceOptions(reasoning_effort="medium"),
    )

    thinking = resolved.model_kwargs["thinking"]
    assert thinking["type"] == "enabled"
    assert thinking["budget_tokens"] > 0
    assert "effort" not in resolved.model_kwargs


def test_claude_opus_47_uses_adaptive():
    """Opus 4.7+ 支持 adaptive 类型。"""
    resolved = resolve_inference_options(
        "anthropic",
        "claude-opus-4-7",
        InferenceOptions(reasoning_effort="high"),
    )

    thinking = resolved.model_kwargs["thinking"]
    assert thinking["type"] == "adaptive"
    assert "budget_tokens" not in thinking
    assert "effort" not in resolved.model_kwargs


def test_claude_thinking_none_effort_does_not_send_thinking_param():
    """effort=none 时不应发送任何 thinking 参数。"""
    resolved = resolve_inference_options(
        "anthropic",
        "claude-sonnet-4-6",
        InferenceOptions(reasoning_effort="none"),
    )

    assert resolved.effective_effort == "none"
    assert "thinking" not in resolved.model_kwargs


def test_claude_budget_scales_with_effort():
    """不同 effort 档位对应不同 budget_tokens。"""
    from tlb_agent.core.inference import _CLAUDE_BUDGET_TOKENS

    for effort, expected_budget in _CLAUDE_BUDGET_TOKENS.items():
        resolved = resolve_inference_options(
            "anthropic",
            "claude-sonnet-4-6",
            InferenceOptions(reasoning_effort=effort),  # type: ignore[arg-type]
        )
        if resolved.effective_effort != "provider_default":
            thinking = resolved.model_kwargs.get("thinking", {})
            if thinking.get("type") == "enabled":
                assert thinking["budget_tokens"] == expected_budget, (
                    f"effort={effort} 预期 budget={expected_budget}，"
                    f"实际={thinking['budget_tokens']}"
                )


# ── Gemini 3.x none 映射修复测试 ─────────────────────────────────────────────


def test_gemini_3_mandatory_none_via_tool_selection_gets_low_not_silent():
    """Gemini 3 mandatory 模型在 tool_selection 降级时，effective_effort 为 low，
    不再静默映射为 thinking_level=low 而是有明确的 effort 值。"""
    resolved = resolve_inference_options(
        "gemini",
        "gemini-3-pro",
        InferenceOptions(reasoning_effort="high", tool_selection_reasoning="auto"),
        purpose="tool_selection",
    )

    assert resolved.effective_effort == "low"
    assert resolved.model_kwargs["thinking_level"] == "low"
    # 不应有 none 被静默转成 low 的情况：effective_effort 本身是 low
    assert "none" not in str(resolved.effective_effort)


# ── mandatory 模型无 low 档位的降级测试 ──────────────────────────────────────


def test_minimax_m2_tool_selection_gets_lowest_available_effort():
    """Minimax M2（mandatory，只有 provider_default）在 tool_selection 时
    _lowest_mandatory_effort 应返回 provider_default，但不走错误路径。"""
    resolved = resolve_inference_options(
        "minimax",
        "minimax-m2.1",
        InferenceOptions(reasoning_effort="auto"),
        purpose="tool_selection",
    )

    # Minimax M2 efforts = (provider_default,)，最低档即 provider_default
    assert resolved.effective_effort == "provider_default"


def test_deepseek_r1_tool_selection_cannot_disable_uses_lowest():
    """DeepSeek-R1（mandatory，efforts=(provider_default, high)）在 tool_selection
    时没有 low，_lowest_mandatory_effort 选 high。"""
    resolved = resolve_inference_options(
        "deepseek",
        "deepseek-r1",
        InferenceOptions(reasoning_effort="high"),
        purpose="tool_selection",
    )

    # R1 不支持 none 也不支持 low，最低可用为 high（唯一非 provider_default 档）
    assert resolved.effective_effort == "high"
    assert resolved.model_kwargs["extra_body"]["thinking"]["type"] == "enabled"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_output_tokens": 0},
        {"temperature": -0.1},
        {"temperature": 2.1},
    ],
)
def test_inference_options_validate_ranges(kwargs):
    with pytest.raises(ValidationError):
        InferenceOptions(**kwargs)
