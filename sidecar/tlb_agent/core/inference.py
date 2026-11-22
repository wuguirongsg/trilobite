from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from .model_catalog import (
    CLAUDE_STANDARD,
    PARAM_STYLE_OVERRIDES,
    ParamStyle,
    ReasoningEffort,
    ReasoningSpec,
    resolve_model_spec,
)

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


# Claude thinking budget_tokens 按档位的映射值（token 数），来源是目录表的
# CLAUDE_STANDARD，确保「表」与「测试/诊断」使用同一份数据。
_CLAUDE_BUDGET_TOKENS: dict[str, int] = dict(CLAUDE_STANDARD.budget_map or {})

# 聚合网关：模型名形如 "anthropic/claude-…"、"google/gemini-…"，
# 能力取自上游 provider，请求编码由 PARAM_STYLE_OVERRIDES 决定。
_OPENROUTER_OWNERS: dict[str, str] = {
    "google": "gemini",
    "anthropic": "anthropic",
    "openai": "openai",
    "deepseek": "deepseek",
}


def _openrouter_nested_capabilities(model: str) -> ReasoningCapabilities | None:
    nested = model.strip().lower().removeprefix("~")
    if "/" not in nested:
        return None
    owner, nested_model = nested.split("/", 1)
    nested_provider = _OPENROUTER_OWNERS.get(owner)
    if not nested_provider:
        return None
    nested_caps = get_reasoning_capabilities(nested_provider, nested_model)
    return nested_caps if nested_caps.supported else None


def get_reasoning_capabilities(provider: str, model: str) -> ReasoningCapabilities:
    """查表。签名与返回结构保持不变，能力数据全部来自 model_catalog。"""
    provider = provider.strip().lower()

    if provider == "openrouter":
        nested_caps = _openrouter_nested_capabilities(model)
        if nested_caps is not None:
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

    spec = resolve_model_spec(provider, model).reasoning
    if spec is None:
        return ReasoningCapabilities(provider, model, False)
    return ReasoningCapabilities(
        provider,
        model,
        True,
        spec.efforts,
        spec.default_effort,
        spec.can_disable,
        spec.mandatory,
        spec.stream_visibility,
        spec.budget_min,
        spec.budget_max,
    )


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


def _claude_thinking_param(
    reasoning: ReasoningSpec | None, effort: ReasoningEffort
) -> dict:
    """构造 Anthropic thinking 参数。

    - ``adaptive=True``（Opus 4.7+）：模型自动控制思考预算。
    - 其余（Sonnet 系列、Opus 4.6 等）必须用 ``enabled + budget_tokens``。
    """
    if reasoning is not None and reasoning.adaptive:
        return {"type": "adaptive"}
    mapping = (reasoning.budget_map if reasoning else None) or _CLAUDE_BUDGET_TOKENS
    budget = mapping.get(effort, mapping.get("medium", 8000))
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


def _apply_param_style(
    param_style: ParamStyle,
    reasoning: ReasoningSpec | None,
    effort: ReasoningEffort,
    caps: ReasoningCapabilities,
    model: str,
    kwargs: dict,
    warnings: list[str],
) -> ReasoningEffort:
    """把「机制 + 档位」翻译成 SDK kwargs。表只选机制，翻译只在这里发生。"""
    if param_style == "anthropic_thinking":
        if effort != "none":
            kwargs["thinking"] = _claude_thinking_param(reasoning, effort)
    elif param_style == "gemini_budget":
        kwargs["thinking_budget"] = (
            0 if effort == "none" else (-1 if effort == "auto" else _gemini_25_budget(effort, caps))
        )
        kwargs["include_thoughts"] = effort != "none"
    elif param_style == "gemini_level":
        if effort == "none":
            # Gemini 3+ 是 mandatory 模型，不支持关闭推理；此处只可能经异常路径到达。
            warnings.append(
                f"{caps.provider}/{model} 是 mandatory 推理模型，不支持关闭推理，已降级为 low"
            )
            effort = "low"
        level_map = (reasoning.level_map if reasoning else None) or {}
        kwargs["thinking_level"] = level_map.get(effort, "medium")
        kwargs["include_thoughts"] = effort != "none"
    elif param_style == "openai_reasoning":
        kwargs["reasoning"] = {
            "effort": "medium" if effort == "auto" else effort,
            "summary": "auto",
        }
    elif param_style == "thinking_toggle":
        _merge_extra_body(
            kwargs, {"thinking": {"type": "disabled" if effort == "none" else "enabled"}}
        )
        if reasoning is not None and reasoning.effort_field and effort not in {"none", "auto"}:
            kwargs["reasoning_effort"] = effort
    elif param_style == "enable_thinking":
        _merge_extra_body(kwargs, {"enable_thinking": effort != "none"})
    elif param_style == "chat_template_thinking":
        # llama.cpp 系运行时只认模板变量：实测顶层 enable_thinking 被忽略，模型
        # 照旧把预算烧在 reasoning_content 上，正文为空。模板没有该变量时
        # （Gemma/Llama 常规模板）由 llm._strip_unsupported_template_thinking 探测量身决定。
        _merge_extra_body(
            kwargs, {"chat_template_kwargs": {"enable_thinking": effort != "none"}}
        )
    elif param_style == "openrouter_reasoning":
        _merge_extra_body(
            kwargs, {"reasoning": {"effort": "medium" if effort == "auto" else effort}}
        )
    return effort


def resolve_inference_options(
    provider: str,
    model: str,
    options: InferenceOptions | None = None,
    *,
    purpose: InvocationPurpose = "default",
) -> ResolvedInference:
    requested = options or InferenceOptions()
    caps = get_reasoning_capabilities(provider, model)
    resolved_spec = resolve_model_spec(provider.strip().lower(), model)
    reasoning = resolved_spec.reasoning
    param_style: ParamStyle = PARAM_STYLE_OVERRIDES.get(
        provider.strip().lower(),
        reasoning.param_style if reasoning else "none",
    )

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

    if param_style == "chat_template_thinking" and effort == "provider_default":
        # 本地模板默认开思考，小模型会把预算全花在 reasoning_content 上、正文为空。
        # 本地路径的「Provider 默认」因此按不思考处理；要思考显式选 auto。
        effort = "none"

    kwargs: dict = {}
    active = caps.supported and effort not in {"provider_default", "none"}

    if requested.max_output_tokens is not None:
        kwargs[
            "max_output_tokens" if resolved_spec.transport == "google" else "max_tokens"
        ] = requested.max_output_tokens

    temperature_allowed = requested.temperature is not None
    if active and reasoning is not None and reasoning.locks_temperature:
        temperature_allowed = False
        warnings.append("当前推理模式由模型控制 temperature，已忽略自定义值")
    if temperature_allowed:
        kwargs["temperature"] = requested.temperature

    if not caps.supported or effort == "provider_default":
        return ResolvedInference(requested, effort, caps, kwargs, warnings)

    effort = _apply_param_style(
        param_style, reasoning, effort, caps, model, kwargs, warnings
    )
    return ResolvedInference(requested, effort, caps, kwargs, warnings)
