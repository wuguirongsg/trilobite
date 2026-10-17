"""Provider/protocol routing metadata for LangChain chat model adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

ClientKind = Literal[
    "anthropic",
    "gemini",
    "deepseek",
    "openai",
    "openai_compatible",
]
ProtocolKind = Literal["messages", "responses", "chat"]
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


# OpenCode Go publishes the protocol per model. Prefixes intentionally cover
# documented version families while allowing short aliases used by profiles.
_OPENCODE_MESSAGES_PREFIXES: tuple[str, ...] = (
    "claude-",
    "union-alpha",
    "minimax-",
    "qwen3.6-plus",
    "qwen3.7-",
    "qwen3.8-",
)
_OPENCODE_RESPONSES_PREFIXES: tuple[str, ...] = (
    "grok-",
    "gpt-5.6-luna",
    "gpt-6-luna",
    "muse-spark-",
)


def opencode_protocol(model: str) -> ProtocolKind:
    model_l = model.strip().lower()
    if model_l.startswith(_OPENCODE_MESSAGES_PREFIXES):
        return "messages"
    if model_l.startswith(_OPENCODE_RESPONSES_PREFIXES):
        return "responses"
    return "chat"


def is_opencode_deepseek_chat_model(model: str) -> bool:
    return opencode_protocol(model) == "chat" and model.strip().lower().startswith(
        "deepseek-"
    )


def opencode_messages_base_url(base_url: str | None) -> str:
    url = (base_url or "https://opencode.ai/zen/go/v1/").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


def opencode_endpoint(base_url: str, protocol: ProtocolKind) -> str:
    """Accept both legacy Zen URLs and the documented inference Go roots."""
    url = base_url.rstrip("/")
    host = (urlsplit(url).hostname or "").lower()
    if host != "opencode.ai" or "/inference/go" not in urlsplit(url).path:
        return url
    root, suffix = url.split("/inference/go", 1)
    if suffix not in {"", "/v1", "/openai/v1", "/anthropic/v1", "/anthropic"}:
        return url
    transport = "anthropic" if protocol == "messages" else "openai"
    return f"{root}/inference/go/{transport}/v1"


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


def resolve_provider_adapter(
    provider: str, model: str, base_url: str | None = None,
) -> ProviderAdapterSpec:
    """Resolve the SDK client and response contract without instantiating it."""
    provider_l = gateway_provider(provider, base_url)

    if provider_l == "anthropic" or (
        provider_l == "teamorouter" and model.lower().startswith("claude-")
    ):
        return ProviderAdapterSpec("anthropic", "messages", "anthropic_blocks")
    if provider_l == "gemini":
        return ProviderAdapterSpec("gemini", "chat", "gemini_blocks")
    if provider_l == "deepseek":
        return ProviderAdapterSpec(
            "deepseek", "chat", "deepseek_content", replay_reasoning=True
        )
    if provider_l == "openai":
        return ProviderAdapterSpec("openai", "chat", "openai_blocks")

    if provider_l == "opencode":
        protocol = opencode_protocol(model)
        if protocol == "messages":
            return ProviderAdapterSpec(
                "anthropic", "messages", "anthropic_blocks"
            )
        if protocol == "responses":
            return ProviderAdapterSpec(
                "openai",
                "responses",
                "openai_blocks",
                use_responses_api=True,
            )
        if is_opencode_deepseek_chat_model(model):
            return ProviderAdapterSpec(
                "deepseek", "chat", "deepseek_content", replay_reasoning=True
            )
        return ProviderAdapterSpec(
            "openai_compatible", "chat", "openai_compatible"
        )

    return ProviderAdapterSpec(
        "openai_compatible", "chat", "openai_compatible"
    )

