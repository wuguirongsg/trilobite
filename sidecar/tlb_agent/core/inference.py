from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field


ReasoningEffort = Literal[
    "provider_default",
    "none",
    "auto",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
]
InvocationPurpose = Literal[
    "default",
    "tool_selection",
    "final_answer",
    "background",
]


class InferenceOptions(BaseModel):
    reasoning_effort: ReasoningEffort = "provider_default"
    max_output_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    # Display-only: it controls context accounting, never provider generation.
    context_window_tokens: int | None = Field(default=None, ge=1, le=10_000_000)
    # 工具轮（tool_selection / background）的推理策略：
    # - "auto"：可关闭的模型自动降为 none（省时延），不可关闭的降到最低档（历史默认行为）
    # - "follow"：沿用用户所选档位，不在工具轮降级（用户显式要求全程思考时使用）
    tool_selection_reasoning: Literal["auto", "follow"] = "follow"


@dataclass(frozen=True)
class ReasoningCapabilities:
    provider: str
    model: str
    supported: bool
    efforts: tuple[ReasoningEffort, ...] = ("provider_default",)
    default_effort: ReasoningEffort = "provider_default"
    can_disable: bool = False
    mandatory: bool = False
    stream_visibility: Literal["full", "summary", "none", "unknown"] = "unknown"
    budget_min: int | None = None
    budget_max: int | None = None

    def as_dict(self) -> dict:
        return {
            "provider": self.provider,
            "model": self.model,
            "supported": self.supported,
            "efforts": list(self.efforts),
            "default_effort": self.default_effort,
            "can_disable": self.can_disable,
            "mandatory": self.mandatory,
            "stream_visibility": self.stream_visibility,
            "budget_min": self.budget_min,
            "budget_max": self.budget_max,
        }


@dataclass
class ResolvedInference:
    requested: InferenceOptions
    effective_effort: ReasoningEffort
    capabilities: ReasoningCapabilities
    model_kwargs: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def as_event(self) -> dict:
        return {
            "type": "inference_config",
            "provider": self.capabilities.provider,
            "model": self.capabilities.model,
            "requested_effort": self.requested.reasoning_effort,
            "effective_effort": self.effective_effort,
            "tool_selection_reasoning": self.requested.tool_selection_reasoning,
            "max_output_tokens": self.requested.max_output_tokens,
            "temperature": self.requested.temperature,
            "stream_visibility": self.capabilities.stream_visibility,
            "warnings": self.warnings,
        }


_ALL_EFFORTS: tuple[ReasoningEffort, ...] = (
    "provider_default",
    "none",
    "auto",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)
_CLAUDE_STANDARD: tuple[ReasoningEffort, ...] = (
    "provider_default",
    "none",
    "auto",
    "low",
    "medium",
    "high",
)
_BOOLEAN_THINKING: tuple[ReasoningEffort, ...] = (
    "provider_default",
    "none",
    "auto",
)


def _version_at_least(model: str, major: int, minor: int) -> bool:
    match = re.search(r"(?:glm[-_]?|gemini[-_]?)(\d+)(?:[._-](\d+))?", model, re.I)
    if not match:
        return False
    found = (int(match.group(1)), int(match.group(2) or 0))
    return found >= (major, minor)


def _is_deepseek_variable_reasoning_model(model: str) -> bool:
    return bool(
        re.search(
            r"deepseek-(?:(?:v\d+(?:\.\d+)?)-)?(?:flash|pro)(?:-|$)",
            model,
            re.I,
        )
    )


def get_reasoning_capabilities(provider: str, model: str) -> ReasoningCapabilities:
    provider = provider.strip().lower()
    model_l = model.strip().lower()

    if provider == "anthropic" and re.search(r"claude-(?:sonnet|opus)-(?:4-[6-9]|[5-9])", model_l):
        efforts = _CLAUDE_STANDARD
        if "opus" in model_l:
            efforts = _ALL_EFFORTS
        return ReasoningCapabilities(
            provider, model, True, efforts, "auto", True, False, "summary"
        )

    if provider == "gemini" and "gemini-2.5" in model_l:
        mandatory = "pro" in model_l
        efforts = tuple(e for e in _ALL_EFFORTS if not (mandatory and e == "none"))
        return ReasoningCapabilities(
            provider,
            model,
            True,
            efforts,
            "auto",
            not mandatory,
            mandatory,
            "summary",
            128 if mandatory else 0,
            32768 if mandatory else 24576,
        )

    if provider == "gemini" and _version_at_least(model_l, 3, 0):
        # Gemini 3+ uses thinking_level. MINIMAL is not universal: 3.7 Flash and
        # 3.1 Pro reject it. Keep the lowest portable level as low.
        return ReasoningCapabilities(
            provider,
            model,
            True,
            ("provider_default", "low", "medium", "high"),
            "high",
            False,
            True,
            "summary",
        )

    if provider == "openai" and re.match(r"(?:o[134](?:-|$)|gpt-(?:5|6))", model_l):
        return ReasoningCapabilities(
            provider, model, True, _ALL_EFFORTS, "provider_default", True, False, "summary"
        )

    if provider == "deepseek":
        if _is_deepseek_variable_reasoning_model(model_l):
            return ReasoningCapabilities(
                provider,
                model,
                True,
                ("provider_default", "none", "low", "high", "max"),
                "high",
                True,
                False,
                "full",
            )
        if "deepseek-r1" in model_l:
            return ReasoningCapabilities(
                provider, model, True, ("provider_default", "high"), "high", False, True, "full"
            )

    if provider == "opencode" and _is_deepseek_variable_reasoning_model(model_l):
        nested_caps = get_reasoning_capabilities("deepseek", model)
        return ReasoningCapabilities(
            provider,
            model,
            nested_caps.supported,
            nested_caps.efforts,
            nested_caps.default_effort,
            nested_caps.can_disable,
            nested_caps.mandatory,
            nested_caps.stream_visibility,
            nested_caps.budget_min,
            nested_caps.budget_max,
        )

    if provider == "aliyun" and re.search(
        r"(?:qwen(?:3(?:\.\d+)?)?[-_]?(?:turbo|plus|max|flash)|qwen3[-_]|qwq)", model_l
    ):
        if "qwq" in model_l or "thinking" in model_l:
            return ReasoningCapabilities(
                provider, model, True, ("provider_default", "high"), "high", False, True, "full"
            )
        return ReasoningCapabilities(
            provider, model, True, _BOOLEAN_THINKING, "provider_default", True, False, "full"
        )

    if provider == "glm" and _version_at_least(model_l, 4, 5):
        if _version_at_least(model_l, 5, 3):
            return ReasoningCapabilities(
                provider,
                model,
                True,
                ("provider_default", "low", "high", "max"),
                "max",
                False,
                True,
                "full",
            )
        if _version_at_least(model_l, 5, 2):
            return ReasoningCapabilities(
                provider, model, True, _ALL_EFFORTS, "max", True, False, "full"
            )
        return ReasoningCapabilities(
            provider, model, True, _BOOLEAN_THINKING, "auto", True, False, "full"
        )

    if provider == "kimi" and ("thinking" in model_l or re.search(r"kimi-k2\.[6-9]", model_l)):
        # Kimi reasoning models may reason by default, but this integration has
        # no verified request field that controls high/max.  Keep the UI honest:
        # expose provider_default only until a provider-specific mapping exists.
        return ReasoningCapabilities(
            provider,
            model,
            True,
            ("provider_default",),
            "provider_default",
            False,
            True,
            "full",
        )

    if provider == "minimax" and re.search(r"minimax-m2\.[1-9]", model_l):
        return ReasoningCapabilities(
            provider, model, True, ("provider_default",), "provider_default", False, True, "full"
        )

    if provider == "openrouter":
        nested = model_l.removeprefix("~")
        if "/" in nested:
            owner, nested_model = nested.split("/", 1)
            nested_provider = {
                "google": "gemini",
                "anthropic": "anthropic",
                "openai": "openai",
                "deepseek": "deepseek",
            }.get(owner)
            if nested_provider:
                nested_caps = get_reasoning_capabilities(nested_provider, nested_model)
                if nested_caps.supported:
                    return ReasoningCapabilities(
                        provider,
                        model,
                        True,
                        nested_caps.efforts,
                        nested_caps.default_effort,
                        nested_caps.can_disable,
                        nested_caps.mandatory,
                        nested_caps.stream_visibility,
                        nested_caps.budget_min,
                        nested_caps.budget_max,
                    )

    local_thinking = re.search(r"(?:qwen3|deepseek-r1|qwq|qvq)", model_l)
    if provider == "ollama" and local_thinking:
        return ReasoningCapabilities(
            provider, model, True, _BOOLEAN_THINKING, "auto", True, False, "full"
        )
    if provider == "ollama" and "gpt-oss" in model_l:
        return ReasoningCapabilities(
            provider,
            model,
            True,
            ("provider_default", "low", "medium", "high"),
            "medium",
            False,
            True,
            "full",
        )

    return ReasoningCapabilities(provider, model, False)


def _gemini_25_budget(effort: ReasoningEffort, caps: ReasoningCapabilities) -> int:
    maximum = caps.budget_max or 24576
    mapping = {
        "minimal": 512,
        "low": 1024,
        "medium": 4096,
        "high": 8192,
        "xhigh": 16384,
        "max": maximum,
    }
    return min(mapping.get(effort, 4096), maximum)


def _merge_extra_body(kwargs: dict, extra: dict) -> None:
    current = kwargs.setdefault("extra_body", {})
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(current.get(key), dict):
            current[key] = {**current[key], **value}
        else:
            current[key] = value


# Claude thinking budget_tokens 按档位的映射值（token 数）。
# Opus 4.7+ 使用 adaptive 类型，不需要 budget_tokens；
# 其余模型（Sonnet 4.6、Opus 4.6 等）使用 enabled 类型 + budget_tokens。
_CLAUDE_BUDGET_TOKENS: dict[str, int] = {
    "low": 2000,
    "medium": 8000,
    "high": 16000,
    "xhigh": 32000,
    "max": 64000,
}
# Opus 4.7+ 起支持 adaptive 类型，该版本以下必须用 enabled+budget_tokens。
_CLAUDE_ADAPTIVE_PATTERN = re.compile(r"claude-opus-(?:4-[7-9]|[5-9])", re.I)


def _claude_thinking_param(model: str, effort: ReasoningEffort) -> dict:
    """构造 Anthropic thinking 参数。

    - Opus 4.7+ 支持 ``{"type": "adaptive"}``，模型自动控制思考预算。
    - 旧版本（包括 Sonnet 系列、Opus 4.6）必须用
      ``{"type": "enabled", "budget_tokens": N}``。
    """
    if _CLAUDE_ADAPTIVE_PATTERN.search(model):
        return {"type": "adaptive"}
    budget = _CLAUDE_BUDGET_TOKENS.get(effort, _CLAUDE_BUDGET_TOKENS["medium"])
    return {"type": "enabled", "budget_tokens": budget}


def _lowest_mandatory_effort(caps: ReasoningCapabilities) -> ReasoningEffort:
    """在 mandatory 模型的 efforts 中找最低可用的非 provider_default 档位。

    用于 tool_selection / background 降级时保证 mandatory 模型不发送空参数。
    """
    order: tuple[ReasoningEffort, ...] = (
        "minimal", "low", "medium", "high", "xhigh", "max", "auto", "provider_default",
    )
    for candidate in order:
        if candidate in caps.efforts:
            return candidate
    return "provider_default"


def resolve_inference_options(
    provider: str,
    model: str,
    options: InferenceOptions | None = None,
    *,
    purpose: InvocationPurpose = "default",
) -> ResolvedInference:
    requested = options or InferenceOptions()
    caps = get_reasoning_capabilities(provider, model)
    effort: ReasoningEffort = requested.reasoning_effort
    warnings: list[str] = []

    if (
        requested.tool_selection_reasoning == "auto"
        and purpose in {"tool_selection", "background"}
        and effort != "none"
    ):
        if caps.can_disable:
            effort = "none"
        elif caps.mandatory:
            # mandatory 模型不能关闭推理，降到最低可用档。
            if "low" in caps.efforts:
                effort = "low"
            else:
                effort = _lowest_mandatory_effort(caps)
        else:
            effort = "provider_default"
    elif effort not in caps.efforts:
        warnings.append(f"{provider}/{model} 不支持推理档位 {effort}，已使用 Provider 默认")
        effort = "provider_default"

    kwargs: dict = {}
    provider_l = provider.lower()
    model_l = model.lower()
    deepseek_style = provider_l == "deepseek" or (
        provider_l == "opencode" and _is_deepseek_variable_reasoning_model(model_l)
    )
    active = caps.supported and effort not in {"provider_default", "none"}

    if requested.max_output_tokens is not None:
        kwargs["max_output_tokens" if provider_l == "gemini" else "max_tokens"] = requested.max_output_tokens

    temperature_allowed = requested.temperature is not None
    if active and (provider_l in {"anthropic", "openai"} or deepseek_style):
        temperature_allowed = False
        warnings.append("当前推理模式由模型控制 temperature，已忽略自定义值")
    if temperature_allowed:
        kwargs["temperature"] = requested.temperature

    if not caps.supported or effort == "provider_default":
        return ResolvedInference(requested, effort, caps, kwargs, warnings)

    if provider_l == "anthropic":
        if effort != "none":
            kwargs["thinking"] = _claude_thinking_param(model, effort)
        return ResolvedInference(requested, effort, caps, kwargs, warnings)

    if provider_l == "gemini":
        if "gemini-2.5" in model_l:
            kwargs["thinking_budget"] = (
                0 if effort == "none" else (-1 if effort == "auto" else _gemini_25_budget(effort, caps))
            )
        else:
            # Gemini 3+ mandatory 模型不支持 none，此处 none 只能通过异常路径到达
            # （mandatory 模型在上方降级时已替换为最低档）。若仍出现则发出 warning 并改用 low。
            if effort == "none":
                warnings.append(
                    f"{provider}/{model} 是 mandatory 推理模型，不支持关闭推理，已降级为 low"
                )
                effort = "low"
            kwargs["thinking_level"] = {
                "auto": "medium",
                "minimal": "low",
                "low": "low",
                "medium": "medium",
                "high": "high",
                "xhigh": "high",
                "max": "high",
            }.get(effort, "medium")
        kwargs["include_thoughts"] = effort != "none"
        return ResolvedInference(requested, effort, caps, kwargs, warnings)

    if provider_l == "openai":
        mapped = "medium" if effort == "auto" else effort
        kwargs["reasoning"] = {"effort": mapped, "summary": "auto"}
        return ResolvedInference(requested, effort, caps, kwargs, warnings)

    if deepseek_style:
        _merge_extra_body(kwargs, {"thinking": {"type": "disabled" if effort == "none" else "enabled"}})
        if effort not in {"none", "auto"}:
            kwargs["reasoning_effort"] = effort
    elif provider_l == "aliyun":
        _merge_extra_body(kwargs, {"enable_thinking": effort != "none"})
    elif provider_l == "glm":
        _merge_extra_body(kwargs, {"thinking": {"type": "disabled" if effort == "none" else "enabled"}})
        if _version_at_least(model_l, 5, 2) and effort not in {"none", "auto"}:
            kwargs["reasoning_effort"] = effort
    elif provider_l == "openrouter":
        reasoning = {"effort": "medium" if effort == "auto" else effort}
        _merge_extra_body(kwargs, {"reasoning": reasoning})

    return ResolvedInference(requested, effort, caps, kwargs, warnings)
