"""Provider/protocol routing metadata for LangChain chat model adapters.

协议、地址与推理能力的**事实**都在 ``model_catalog``；本模块只负责把
「命中的 ModelSpec」翻译成「用哪个 SDK 客户端 + 哪个响应契约」，
以及把网关地址解析成最终 base URL。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from .model_catalog import (
    Transport,
    custom_provider,
    resolve_model_spec,
    transport_root,
)

ClientKind = Literal[
    "anthropic",
    "gemini",
    "deepseek",
    "openai",
    "openai_compatible",
]
ProtocolKind = Transport
ReasoningTransport = Literal[
    "anthropic_blocks",
    "gemini_blocks",
    "deepseek_content",
    "openai_blocks",
    "openai_compatible",
]


@dataclass(frozen=True)
class ProviderAdapterSpec:
    client: ClientKind
    protocol: ProtocolKind
    reasoning_transport: ReasoningTransport
    replay_reasoning: bool = False
    use_responses_api: bool = False


def opencode_protocol(model: str) -> ProtocolKind:
    """OpenCode Go 的 wire protocol，来自目录表。"""
    return resolve_model_spec("opencode", model).transport


def is_opencode_deepseek_chat_model(model: str) -> bool:
    return opencode_protocol(model) == "chat" and model.strip().lower().startswith(
        "deepseek-"
    )


def opencode_messages_base_url(base_url: str | None) -> str:
    url = (base_url or "https://opencode.ai/zen/go/v1/").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


# 已知的传输根后缀：只有这些形态才适合按协议改写，其他自定义路径一律原样保留。
_OPENCODE_TRANSPORT_SUFFIXES = frozenset(
    {
        "",
        "/v1",
        "/openai",
        "/openai/v1",
        "/anthropic",
        "/anthropic/v1",
        "/google",
        "/google/v1beta",
    }
)


def opencode_endpoint(base_url: str, protocol: ProtocolKind) -> str:
    """Accept both legacy Zen URLs and the documented inference Go roots."""
    url = base_url.rstrip("/")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host != "opencode.ai":
        return url

    root = transport_root("opencode", protocol)
    if "/inference/go" in parts.path:
        if root is None:
            return url
        prefix, suffix = url.split("/inference/go", 1)
        if suffix not in _OPENCODE_TRANSPORT_SUFFIXES:
            return url
        # 用目录表里的段，但保留调用方前缀（支持自建反代路径）。
        segment = urlsplit(root.base_url).path.split("/inference/go", 1)[1]
        return f"{prefix}/inference/go{segment}"

    # 旧 Zen 地址：messages/chat/responses 由客户端自行拼接，原样返回。
    # google 在 Zen 上没有对应传输，只能指向文档记录的 google 根地址。
    if protocol == "google" and root is not None:
        return root.base_url
    return url


def gateway_provider(provider: str, base_url: str | None = None) -> str:
    """Recognize documented gateways without guessing from a model name alone."""
    provider = provider.strip().lower()
    host = (urlsplit(base_url or "").hostname or "").lower()
    if provider in {"custom", "openai"}:
        for domain, gateway in (
            ("teamorouter.com", "teamorouter"),
            ("teamorouter.cn", "teamorouter"),
            ("openrouter.ai", "openrouter"),
            ("opencode.ai", "opencode"),
        ):
            if host == domain or host.endswith("." + domain):
                return gateway
    return provider


# 聚合网关：同一个 UI Provider 下挂的是别家模型的「转发壳」，推理参数必须按
# 实际模型族解析，不能按壳子的身份解析（否则 Claude 的 thinking 参数会发给
# OpenAI 协议，或反过来）。
_GATEWAY_PROVIDERS = frozenset({"teamorouter", "openrouter", "oneapi", "litellm", "custom"})

# 模型名前缀 → 推理机制所属的目录 provider。只用于「复用参数机制」，
# 不参与协议判定（协议由目录/平台声明决定）。
_MODEL_FAMILIES: tuple[tuple[str, str], ...] = (
    ("claude", "anthropic"),
    ("gemini", "gemini"),
    ("deepseek", "deepseek"),
    ("gpt-", "openai"),
    ("o1", "openai"),
    ("o3", "openai"),
    ("o4", "openai"),
    ("glm", "glm"),
    ("kimi", "kimi"),
    ("qwen", "aliyun"),
)


def model_family_provider(model: str) -> str | None:
    model_l = (model or "").strip().lower()
    for prefix, provider in _MODEL_FAMILIES:
        if model_l.startswith(prefix):
            return provider
    return None


def inference_provider(
    provider: str,
    model: str,
    adapter: ProviderAdapterSpec,
) -> str:
    """推理参数的「身份」：决定用哪一族的 thinking / temperature 机制。

    - Anthropic Messages 传输一律按 anthropic 解析（Claude 的 budget_tokens 机制）；
    - 聚合网关（含用户自己添加的平台）按模型族解析，但**仅当该族在该模型上的
      传输与实际使用的传输一致**，避免把 A 协议的参数发到 B 协议上；
    - 其余 provider 保持自身身份。
    """
    provider_l = (provider or "").strip().lower()
    if adapter.client == "anthropic":
        return "anthropic"
    is_gateway = (
        provider_l in _GATEWAY_PROVIDERS or custom_provider(provider_l) is not None
    )
    if not is_gateway:
        return provider_l
    family = model_family_provider(model)
    if family is None:
        return provider_l
    if resolve_model_spec(family, model).transport != adapter.protocol:
        return provider_l
    return family


def resolve_provider_adapter(
    provider: str, model: str, base_url: str | None = None,
) -> ProviderAdapterSpec:
    """Resolve the SDK client and response contract without instantiating it."""
    provider_l = gateway_provider(provider, base_url)
    transport = resolve_model_spec(provider_l, model).transport

    if transport == "messages":
        return ProviderAdapterSpec("anthropic", "messages", "anthropic_blocks")
    if transport == "responses":
        return ProviderAdapterSpec(
            "openai", "responses", "openai_blocks", use_responses_api=True
        )
    if transport == "google":
        return ProviderAdapterSpec("gemini", "google", "gemini_blocks")

    # chat：客户端由 provider 决定（同一 wire protocol 可以用不同 SDK）。
    if provider_l == "deepseek":
        return ProviderAdapterSpec(
            "deepseek", "chat", "deepseek_content", replay_reasoning=True
        )
    if provider_l == "openai":
        return ProviderAdapterSpec("openai", "chat", "openai_blocks")
    if provider_l == "opencode" and is_opencode_deepseek_chat_model(model):
        return ProviderAdapterSpec(
            "deepseek", "chat", "deepseek_content", replay_reasoning=True
        )
    return ProviderAdapterSpec("openai_compatible", "chat", "openai_compatible")
