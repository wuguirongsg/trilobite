"""声明式模型目录：wire protocol、网关地址、推理能力与生成参数的唯一事实来源。

设计意图（见 docs/design/2026-10-20-model-catalog-and-transport-table.md）：
新增/修正一个模型只改本文件的一行数据，不改分支逻辑。判断顺序为
「先命中先返回」，因此同一 provider 内具体条目要写在宽泛条目前面。

匹配使用 :func:`fnmatch.fnmatchcase`（`*`、`?`、`[seq]`），刻意不使用正则：
表要能被肉眼 diff 和核对。已知限制：无法表达「版本号 >= 5.3 且 5.10 也算」
这类算术比较，遇到需要时应在表里显式补一行，而不是回到正则。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from functools import lru_cache
from typing import Any, Literal, Mapping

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

Transport = Literal["chat", "messages", "responses", "google"]

# 参数机制：表只选「用哪种机制」，机制如何翻译成 kwargs 留在 inference.py。
ParamStyle = Literal[
    "none",
    "anthropic_thinking",
    "gemini_budget",
    "gemini_level",
    "openai_reasoning",
    "thinking_toggle",
    "enable_thinking",
    "chat_template_thinking",
    "openrouter_reasoning",
]

StreamVisibility = Literal["full", "summary", "none", "unknown"]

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


@dataclass(frozen=True)
class ReasoningSpec:
    """一个模型的推理能力面。字段与 ReasoningCapabilities 一一对应，多出的是参数机制。"""

    efforts: tuple[ReasoningEffort, ...] = ("provider_default",)
    default_effort: ReasoningEffort = "provider_default"
    can_disable: bool = False
    mandatory: bool = False
    stream_visibility: StreamVisibility = "unknown"
    param_style: ParamStyle = "none"
    # anthropic_thinking：各档对应的 budget_tokens；adaptive=True 时改用 {"type": "adaptive"}
    budget_map: Mapping[str, int] | None = None
    adaptive: bool = False
    # gemini_budget：budget 的边界（用于 UI 与钳制）
    budget_min: int | None = None
    budget_max: int | None = None
    # gemini_level：effort -> thinking_level
    level_map: Mapping[str, str] | None = None
    # thinking_toggle：是否额外发送顶层 reasoning_effort（DeepSeek / GLM 5.2+）
    effort_field: bool = False
    # 推理激活时由模型控制 temperature，自定义值应被忽略
    locks_temperature: bool = False


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    match: str
    transport: Transport
    reasoning: ReasoningSpec | None = None
    # 该模型专属地址（最高优先）；None 表示用网关传输根表或 provider 默认地址
    base_url: str | None = None
    max_output_tokens: int | None = None
    context_window_tokens: int | None = None
    temperature: float | None = None
    supports_vision: bool = False
    # True 表示这是 provider 的兜底条目（未收录模型）
    fallback: bool = False
    source: Literal["builtin", "user"] = "builtin"
    note: str = ""


@dataclass(frozen=True)
class TransportRoot:
    """网关的传输根地址。google 的客户端会自行拼接 /{api_version}/models/…"""

    base_url: str
    api_version: str | None = None


# 网关：同一 provider 的不同传输走不同根地址。显式表 > URL 模板字符串。
GATEWAY_TRANSPORT_ROOTS: Mapping[str, Mapping[Transport, TransportRoot]] = {
    "opencode": {
        # https://opencode.ai/v2/docs/console/go#endpoints（2026-10-20 核对）
        "chat": TransportRoot("https://opencode.ai/inference/go/openai/v1"),
        "responses": TransportRoot("https://opencode.ai/inference/go/openai/v1"),
        "messages": TransportRoot("https://opencode.ai/inference/go/anthropic/v1"),
        "google": TransportRoot(
            "https://opencode.ai/inference/go/google", api_version="v1beta"
        ),
    },
}

# OpenCode Go 要求稳定的会话头，否则 google 传输会返回 400 MissingSessionID。
# 证据：2026-10-20 实测（无该头 → 400 MissingSessionID；补该头 → 200）。
OPENCODE_GO_SESSION_HEADER = "x-opencode-session"


# ── 推理能力常量 ────────────────────────────────────────────────────────────

CLAUDE_STANDARD = ReasoningSpec(
    efforts=_CLAUDE_STANDARD,
    default_effort="auto",
    can_disable=True,
    stream_visibility="summary",
    param_style="anthropic_thinking",
    budget_map={"low": 2000, "medium": 8000, "high": 16000, "xhigh": 32000, "max": 64000},
    locks_temperature=True,
)
CLAUDE_OPUS_BUDGET = replace(CLAUDE_STANDARD, efforts=_ALL_EFFORTS)
CLAUDE_OPUS_ADAPTIVE = replace(CLAUDE_OPUS_BUDGET, adaptive=True)

GEMINI_25_FLASH = ReasoningSpec(
    efforts=_ALL_EFFORTS,
    default_effort="auto",
    can_disable=True,
    stream_visibility="summary",
    param_style="gemini_budget",
    budget_min=0,
    budget_max=24576,
)
GEMINI_25_PRO = replace(
    GEMINI_25_FLASH,
    efforts=tuple(e for e in _ALL_EFFORTS if e != "none"),
    can_disable=False,
    mandatory=True,
    budget_min=128,
    budget_max=32768,
)
GEMINI_3 = ReasoningSpec(
    # Gemini 3+ 用 thinking_level；MINIMAL 并不通用（3.7 Flash / 3.1 Pro 拒绝），
    # 因此最低可移植档位取 low。
    efforts=("provider_default", "low", "medium", "high"),
    default_effort="high",
    can_disable=False,
    mandatory=True,
    stream_visibility="summary",
    param_style="gemini_level",
    level_map={
        "auto": "medium",
        "minimal": "low",
        "low": "low",
        "medium": "medium",
        "high": "high",
        "xhigh": "high",
        "max": "high",
    },
)

OPENAI_REASONING = ReasoningSpec(
    efforts=_ALL_EFFORTS,
    default_effort="provider_default",
    can_disable=True,
    stream_visibility="summary",
    param_style="openai_reasoning",
    locks_temperature=True,
)

DEEPSEEK_VARIABLE = ReasoningSpec(
    efforts=("provider_default", "none", "low", "high", "max"),
    default_effort="high",
    can_disable=True,
    stream_visibility="full",
    param_style="thinking_toggle",
    effort_field=True,
    locks_temperature=True,
)
DEEPSEEK_R1 = replace(
    DEEPSEEK_VARIABLE,
    efforts=("provider_default", "high"),
    can_disable=False,
    mandatory=True,
)

ALIYUN_QWEN = ReasoningSpec(
    efforts=_BOOLEAN_THINKING,
    default_effort="provider_default",
    can_disable=True,
    stream_visibility="full",
    param_style="enable_thinking",
)
# QwQ / thinking 变体：档位只能开/关，请求字段仍是 enable_thinking（与既有行为一致）
ALIYUN_QWQ = replace(
    ALIYUN_QWEN,
    efforts=("provider_default", "high"),
    default_effort="high",
    can_disable=False,
    mandatory=True,
)

GLM_53 = ReasoningSpec(
    efforts=("provider_default", "low", "high", "max"),
    default_effort="max",
    can_disable=False,
    mandatory=True,
    stream_visibility="full",
    param_style="thinking_toggle",
    effort_field=True,
)
GLM_52 = ReasoningSpec(
    efforts=_ALL_EFFORTS,
    default_effort="max",
    can_disable=True,
    stream_visibility="full",
    param_style="thinking_toggle",
    effort_field=True,
)
GLM_LEGACY = ReasoningSpec(
    efforts=_BOOLEAN_THINKING,
    default_effort="auto",
    can_disable=True,
    stream_visibility="full",
    param_style="thinking_toggle",
)

# Kimi 推理模型默认会思考，但本集成没有经验证的请求字段控制 high/max，
# 因此只暴露 provider_default，界面保持诚实。
KIMI_THINKING = ReasoningSpec(
    efforts=("provider_default",),
    can_disable=False,
    mandatory=True,
    stream_visibility="full",
)
MINIMAX_M2 = ReasoningSpec(
    efforts=("provider_default",),
    can_disable=False,
    mandatory=True,
    stream_visibility="full",
)

OLLAMA_BOOLEAN = ReasoningSpec(
    efforts=_BOOLEAN_THINKING,
    default_effort="auto",
    can_disable=True,
    stream_visibility="full",
)
OLLAMA_GPT_OSS = ReasoningSpec(
    efforts=("provider_default", "low", "medium", "high"),
    default_effort="medium",
    can_disable=False,
    mandatory=True,
    stream_visibility="full",
)

# llama.cpp 系本地运行时：思考由 GGUF 自带 Jinja 模板里的 `enable_thinking`
# 变量控制，只能经 `chat_template_kwargs` 传入（实测顶层 `enable_thinking`
# 被 llama-server 忽略，模型照样把预算烧在 reasoning_content 上、正文为空）。
#
# 模板没有该变量时（Gemma 3、Llama 3.x 常规模板）该参数无意义，因此请求前
# 会按 `GET /props` 返回的 chat_template 探测一次，明确不含该变量才不注入
# （见 llm._strip_unsupported_template_thinking）。不按模型名判断，正因为
# 本地跑的不止 Qwen：同一个 provider 下可以是 Gemma、Llama 或任何自定义 GGUF。
LOCAL_TEMPLATE_THINKING = ReasoningSpec(
    efforts=_BOOLEAN_THINKING,
    # 本地运行时模板默认开思考；4B 级模型把 2048 token 全花在思考上就再也
    # 出不来正文。因此「Provider 默认」在本地路径取「不思考」，要思考就显式选 auto。
    default_effort="none",
    can_disable=True,
    stream_visibility="full",
    param_style="chat_template_thinking",
)


# 网关级的参数编码：同一模型换个网关，能力不变但请求字段要换。
# openrouter 把推理档位放在 extra_body.reasoning，而能力仍取自上游模型。
PARAM_STYLE_OVERRIDES: Mapping[str, ParamStyle] = {
    "openrouter": "openrouter_reasoning",
}


def _fallback(provider: str, transport: Transport, note: str) -> ModelSpec:
    return ModelSpec(
        provider=provider,
        match="*",
        transport=transport,
        fallback=True,
        note=note,
    )


_OPENCODE_DOC = "https://opencode.ai/v2/docs/console/go#endpoints（2026-10-20 核对）"

# 单一表：先命中先返回。
_CATALOG: tuple[ModelSpec, ...] = (
    # ── anthropic ──────────────────────────────────────────────────────────
    ModelSpec("anthropic", "claude-opus-4-[7-9]*", "messages", CLAUDE_OPUS_ADAPTIVE,
              note="Opus 4.7+ 支持 adaptive thinking"),
    ModelSpec("anthropic", "claude-opus-[5-9]*", "messages", CLAUDE_OPUS_ADAPTIVE,
              note="Opus 5+ 支持 adaptive thinking"),
    ModelSpec("anthropic", "claude-opus-4-6*", "messages", CLAUDE_OPUS_BUDGET,
              note="Opus 4.6 需 enabled+budget_tokens"),
    ModelSpec("anthropic", "claude-sonnet-4-[6-9]*", "messages", CLAUDE_STANDARD),
    ModelSpec("anthropic", "claude-sonnet-[5-9]*", "messages", CLAUDE_STANDARD),
    _fallback("anthropic", "messages", "兜底：Messages 协议，推理档位未核实"),
    # ── gemini（官方 API）───────────────────────────────────────────────────
    ModelSpec("gemini", "gemini-2.5-pro*", "google", GEMINI_25_PRO),
    ModelSpec("gemini", "gemini-2.5-*", "google", GEMINI_25_FLASH),
    ModelSpec("gemini", "gemini-[3-9]*", "google", GEMINI_3),
    _fallback("gemini", "google", "兜底：Google 原生协议，推理档位未核实"),
    # ── openai（官方 API）──────────────────────────────────────────────────
    ModelSpec("openai", "o[134]*", "chat", OPENAI_REASONING),
    ModelSpec("openai", "gpt-[56]*", "chat", OPENAI_REASONING),
    _fallback("openai", "chat", "兜底：Chat Completions"),
    # ── deepseek（官方 API）────────────────────────────────────────────────
    ModelSpec("deepseek", "deepseek*flash*", "chat", DEEPSEEK_VARIABLE,
              context_window_tokens=1_048_576,
              note="1,048,576 = 2^20，官方模型卡/技术报告确认（2026-10-17 V4.1 Flash 更新）"),
    ModelSpec("deepseek", "deepseek*pro*", "chat", DEEPSEEK_VARIABLE),
    ModelSpec("deepseek", "deepseek-r1*", "chat", DEEPSEEK_R1),
    _fallback("deepseek", "chat", "兜底：Chat Completions"),
    # ── opencode Go（传输按模型不同，见 docs 端点表）────────────────────────
    ModelSpec("opencode", "grok-*", "responses", note=_OPENCODE_DOC),
    ModelSpec("opencode", "gpt-6-luna*", "responses", note=_OPENCODE_DOC),
    ModelSpec("opencode", "gpt-5.6-luna*", "responses", note=_OPENCODE_DOC),
    ModelSpec("opencode", "muse-spark-*", "responses", note=_OPENCODE_DOC),
    ModelSpec("opencode", "gemini-*", "google", note=_OPENCODE_DOC + "（@ai-sdk/google）"),
    ModelSpec("opencode", "claude-*", "messages", note=_OPENCODE_DOC),
    ModelSpec("opencode", "minimax-m3", "messages", note=_OPENCODE_DOC),
    ModelSpec("opencode", "minimax-m3-*", "messages", note=_OPENCODE_DOC),
    ModelSpec("opencode", "minimax-m2*", "messages", note="历史条目：M2 系列走 Anthropic Messages"),
    # minimax-m3.1-flash-free 走 chat/completions，不能被 minimax-m3 前缀吞掉
    ModelSpec("opencode", "qwen3.6-plus*", "messages", note=_OPENCODE_DOC),
    ModelSpec("opencode", "qwen3.7-*", "messages", note=_OPENCODE_DOC),
    ModelSpec("opencode", "qwen3.8-*", "messages", note=_OPENCODE_DOC),
    ModelSpec("opencode", "union-alpha*", "messages", note="历史条目，官方端点表已不再列出"),
    ModelSpec("opencode", "deepseek*flash*", "chat", DEEPSEEK_VARIABLE,
              context_window_tokens=1_048_576, note=_OPENCODE_DOC),
    ModelSpec("opencode", "deepseek*pro*", "chat", DEEPSEEK_VARIABLE, note=_OPENCODE_DOC),
    # 以下 chat 模型按官方端点表逐个列出：新模型若未收录，应显式走兜底而不是被
    # 宽泛通配符悄悄当成 chat（这正是 gemini 那次 400 的成因）。
    *(ModelSpec("opencode", m, "chat", note=_OPENCODE_DOC) for m in (
        "glm-5.3-flash", "glm-5.3", "glm-5.2",
        "kimi-k3", "kimi-k2.7-code",
        "longcat-2.0", "longcat-2.5-preview-free",
        "mimo-v2.6-flash", "mimo-v2.6-pro", "mimo-v2.5", "mimo-v2.5-pro",
        "minimax-m3.1-flash-free",
        "step-5-preview", "beam-free", "hy3", "hy4-preview",
    )),
    _fallback("opencode", "chat", "兜底：Chat Completions（未收录在该网关端点表）"),
    # ── openrouter（聚合网关，协议随上游模型）──────────────────────────────
    _fallback("openrouter", "chat", "兜底：聚合网关默认 Chat Completions"),
    # ── teamorouter（聚合网关）─────────────────────────────────────────────
    # 注意：teamorouter + Claude 的推理能力由 llm.py 以 anthropic 身份解析，
    # 这里只负责选协议，避免两处都能定义能力。
    ModelSpec("teamorouter", "claude-*", "messages", note="Claude 走 Anthropic Messages"),
    _fallback("teamorouter", "chat", "兜底：聚合网关默认 Chat Completions"),
    # ── aliyun ─────────────────────────────────────────────────────────────
    ModelSpec("aliyun", "qwq*", "chat", ALIYUN_QWQ),
    ModelSpec("aliyun", "*thinking*", "chat", ALIYUN_QWQ),
    ModelSpec("aliyun", "qwen3*", "chat", ALIYUN_QWEN),
    ModelSpec("aliyun", "qwen-turbo*", "chat", ALIYUN_QWEN),
    ModelSpec("aliyun", "qwen-plus*", "chat", ALIYUN_QWEN),
    ModelSpec("aliyun", "qwen-max*", "chat", ALIYUN_QWEN),
    ModelSpec("aliyun", "qwen-flash*", "chat", ALIYUN_QWEN),
    _fallback("aliyun", "chat", "兜底：Chat Completions"),
    # ── glm ────────────────────────────────────────────────────────────────
    ModelSpec("glm", "glm-5.[3-9]*", "chat", GLM_53),
    ModelSpec("glm", "glm-5.2*", "chat", GLM_52),
    ModelSpec("glm", "glm-[5-9]*", "chat", GLM_LEGACY),
    ModelSpec("glm", "glm-4.[5-9]*", "chat", GLM_LEGACY),
    _fallback("glm", "chat", "兜底：Chat Completions"),
    # ── kimi ───────────────────────────────────────────────────────────────
    ModelSpec("kimi", "*thinking*", "chat", KIMI_THINKING),
    ModelSpec("kimi", "kimi-k2.[6-9]*", "chat", KIMI_THINKING),
    _fallback("kimi", "chat", "兜底：Chat Completions"),
    # ── minimax ────────────────────────────────────────────────────────────
    ModelSpec("minimax", "minimax-m2.[1-9]*", "chat", MINIMAX_M2),
    _fallback("minimax", "chat", "兜底：Chat Completions"),
    # ── 自托管 ─────────────────────────────────────────────────────────────
    ModelSpec("ollama", "qwen3*", "chat", OLLAMA_BOOLEAN),
    ModelSpec("ollama", "*deepseek-r1*", "chat", OLLAMA_BOOLEAN),
    ModelSpec("ollama", "qwq*", "chat", OLLAMA_BOOLEAN),
    ModelSpec("ollama", "qvq*", "chat", OLLAMA_BOOLEAN),
    ModelSpec("ollama", "gpt-oss*", "chat", OLLAMA_GPT_OSS),
    _fallback("ollama", "chat", "兜底：Chat Completions"),
    # llama.cpp 系运行时（Host 受管的 llama-server 与外部 llama.cpp 兼容端点）。
    # 思考开关走模板变量，模型可以是 Qwen、Gemma、Llama 或任意自定义 GGUF，
    # 因此这里按 provider 声明机制、按模型模板探测能力，不按模型名写死。
    ModelSpec(
        "llamacpp", "*", "chat", LOCAL_TEMPLATE_THINKING,
        note="模板级思考开关（chat_template_kwargs.enable_thinking），请求前按 /props 探测",
    ),
    ModelSpec("llama_cpp", "*", "chat", LOCAL_TEMPLATE_THINKING),
    ModelSpec("local", "*", "chat", LOCAL_TEMPLATE_THINKING),
)

_BY_PROVIDER: dict[str, tuple[ModelSpec, ...]] = {}
for _spec in _CATALOG:  # noqa: PLW0127 - 一次性建索引
    _BY_PROVIDER.setdefault(_spec.provider, ())
    _BY_PROVIDER[_spec.provider] += (replace(
        _spec,
        # 没有单独写证据来源的条目，坦白标注它是从既有实现迁移而来，
        # 而不是外部端点表核对过的结论。
        note=_spec.note or f"{_spec.provider} 既有规则迁移（未经外部端点表核实）",
    ),)

_GLOBAL_FALLBACK = _fallback("*", "chat", "兜底：未知 provider 按 Chat Completions")

# ── 用户自定义平台 ────────────────────────────────────────────────────────
# Host 在 spawn 时把「设置页里添加的第三方平台」下发到
# `TLB_LLM_CUSTOM_PROVIDERS`（只含非敏感字段：id / 名称 / Base URL / 协议）。
# 这些 provider id 不在内置表里，若不加这一步会被全局兜底成 Chat Completions，
# 让 Claude 模型打到 /chat/completions 得到 400。协议声明在这里解析，而不是在
# 适配器里再猜一次模型名。
_CUSTOM_PROVIDER_ENV = "TLB_LLM_CUSTOM_PROVIDERS"

_PROTOCOL_TO_TRANSPORT: Mapping[str, Transport] = {
    "anthropic": "messages",
    "messages": "messages",
    "claude": "messages",
    "openai": "chat",
    "chat": "chat",
    "responses": "responses",
    "google": "google",
}


@dataclass(frozen=True)
class CustomProviderDecl:
    """一个用户添加的第三方平台声明（协议 + 逐模型覆盖）。"""

    id: str
    label: str = ""
    base_url: str | None = None
    protocol: str = "auto"
    models: Mapping[str, str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.models is None:
            object.__setattr__(self, "models", {})


@lru_cache(maxsize=8)
def _parse_custom_providers(raw: str) -> tuple[CustomProviderDecl, ...]:
    try:
        data = json.loads(raw) if raw.strip() else []
    except (json.JSONDecodeError, TypeError):
        return ()
    if not isinstance(data, list):
        return ()
    decls: list[CustomProviderDecl] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        provider_id = str(item.get("id") or "").strip().lower()
        if not provider_id:
            continue
        models = item.get("models")
        decls.append(
            CustomProviderDecl(
                id=provider_id,
                label=str(item.get("label") or ""),
                base_url=(str(item.get("base_url")) if item.get("base_url") else None),
                protocol=str(item.get("protocol") or "auto").strip().lower(),
                models={
                    str(name).strip().lower(): str(proto).strip().lower()
                    for name, proto in (models or {}).items()
                    if isinstance(name, str) and isinstance(proto, str)
                }
                if isinstance(models, dict)
                else {},
            )
        )
    return tuple(decls)


def custom_providers() -> tuple[CustomProviderDecl, ...]:
    """当前生效的自定义平台声明（读 Host 注入的环境变量，带解析缓存）。"""
    return _parse_custom_providers(os.environ.get(_CUSTOM_PROVIDER_ENV, "") or "")


def custom_provider_ids() -> frozenset[str]:
    return frozenset(decl.id for decl in custom_providers())


def custom_provider(provider: str) -> CustomProviderDecl | None:
    provider_l = (provider or "").strip().lower()
    if not provider_l:
        return None
    for decl in custom_providers():
        if decl.id == provider_l:
            return decl
    return None


def transport_for_protocol(protocol: str, model: str) -> Transport:
    """把平台声明的协议翻译成 wire protocol。

    `auto` 是 teamorouter / commandcode 这类聚合平台的真实形态：同一域名下
    Claude 只认 `/v1/messages`，其余模型走 `/chat/completions`。因此 auto 按
    模型族推断，其余取值按声明走，不做二次猜测。
    """
    protocol_l = (protocol or "auto").strip().lower()
    if protocol_l in {"", "auto"}:
        model_l = (model or "").strip().lower()
        return "messages" if model_l.startswith(("claude", "anthropic")) else "chat"
    return _PROTOCOL_TO_TRANSPORT.get(protocol_l, "chat")


def resolve_custom_transport(provider: str, model: str) -> Transport | None:
    """自定义平台的传输；模型级声明优先于平台默认协议。"""
    decl = custom_provider(provider)
    if decl is None:
        return None
    model_l = (model or "").strip().lower()
    protocol = decl.models.get(model_l) or decl.protocol
    return transport_for_protocol(protocol, model)


@dataclass(frozen=True)
class ResolvedModelSpec:
    provider: str
    model: str
    spec: ModelSpec
    transport: Transport
    # True 表示命中的是 provider 兜底条目或全局兜底——调用方应把它显式暴露出来
    is_fallback: bool

    @property
    def reasoning(self) -> ReasoningSpec | None:
        return self.spec.reasoning

    @property
    def base_url(self) -> str | None:
        return self.spec.base_url


def _matches(pattern: str, model_l: str) -> bool:
    return fnmatchcase(model_l, pattern.lower())


def resolve_model_spec(
    provider: str,
    model: str,
    *,
    overrides: tuple[ModelSpec, ...] = (),
) -> ResolvedModelSpec:
    """按「用户覆盖（精确）→ 用户覆盖（通配）→ 内置（先命中先返回）」解析。"""
    provider_l = (provider or "").strip().lower()
    model_l = (model or "").strip().lower()

    chosen: ModelSpec | None = None
    for override in overrides:
        if override.match.lower() == model_l:
            chosen = override
            break
    if chosen is None:
        for override in overrides:
            if _matches(override.match, model_l):
                chosen = override
                break
    if chosen is None:
        custom_transport = resolve_custom_transport(provider_l, model_l)
        if custom_transport is not None:
            chosen = ModelSpec(
                provider=provider_l,
                match=model_l or "*",
                transport=custom_transport,
                source="user",
                note="用户在设置里添加的第三方平台（协议由平台声明或模型级覆盖决定）",
            )
    if chosen is None:
        for spec in _BY_PROVIDER.get(provider_l, ()):
            if _matches(spec.match, model_l):
                chosen = spec
                break
    if chosen is None:
        chosen = _GLOBAL_FALLBACK

    is_fallback = bool(chosen.fallback) or chosen.provider == "*"
    return ResolvedModelSpec(
        provider=provider_l,
        model=model,
        spec=chosen,
        transport=chosen.transport,
        is_fallback=is_fallback,
    )


def transport_root(provider: str, transport: Transport) -> TransportRoot | None:
    return GATEWAY_TRANSPORT_ROOTS.get((provider or "").strip().lower(), {}).get(transport)


def catalog_entries() -> tuple[ModelSpec, ...]:
    """只读快照（已补齐 note），供测试与诊断使用。"""
    return tuple(spec for specs in _BY_PROVIDER.values() for spec in specs)
