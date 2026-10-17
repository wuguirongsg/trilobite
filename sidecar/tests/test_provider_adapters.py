import pytest

from tlb_agent.core.provider_adapters import (
    opencode_messages_base_url,
    opencode_protocol,
    resolve_provider_adapter,
)


@pytest.mark.parametrize(
    ("model", "client", "protocol", "transport", "responses"),
    [
        ("deepseek-v4.1-flash", "deepseek", "chat", "deepseek_content", False),
        ("minimax-m3", "anthropic", "messages", "anthropic_blocks", False),
        ("qwen3.8-max", "anthropic", "messages", "anthropic_blocks", False),
        ("claude-haiku-5-5", "anthropic", "messages", "anthropic_blocks", False),
        ("grok-4.7", "openai", "responses", "openai_blocks", True),
        ("gpt-6-luna", "openai", "responses", "openai_blocks", True),
        ("muse-spark-1.3-contributor", "openai", "responses", "openai_blocks", True),
        ("glm-5.3", "openai_compatible", "chat", "openai_compatible", False),
        ("kimi-k3", "openai_compatible", "chat", "openai_compatible", False),
        ("mimo-v2.6-flash", "openai_compatible", "chat", "openai_compatible", False),
        ("longcat-2.0", "openai_compatible", "chat", "openai_compatible", False),
    ],
)
def test_opencode_adapter_matrix(model, client, protocol, transport, responses):
    spec = resolve_provider_adapter("opencode", model)

    assert spec.client == client
    assert spec.protocol == protocol
    assert spec.reasoning_transport == transport
    assert spec.use_responses_api is responses


@pytest.mark.parametrize(
    ("provider", "model", "client", "transport"),
    [
        ("anthropic", "claude-sonnet-4-6", "anthropic", "anthropic_blocks"),
        ("gemini", "gemini-3-pro", "gemini", "gemini_blocks"),
        ("deepseek", "deepseek-v4-flash", "deepseek", "deepseek_content"),
        ("openai", "gpt-5.2", "openai", "openai_blocks"),
        ("custom", "local-model", "openai_compatible", "openai_compatible"),
    ],
)
def test_direct_provider_adapter_matrix(provider, model, client, transport):
    spec = resolve_provider_adapter(provider, model)

    assert spec.client == client
    assert spec.reasoning_transport == transport


def test_opencode_protocol_and_messages_url_are_centralized():
    assert opencode_protocol("gpt-6-luna") == "responses"
    assert opencode_protocol("qwen3.8-flash") == "messages"
    assert opencode_protocol("deepseek-v4.1-flash") == "chat"
    assert opencode_messages_base_url("https://opencode.ai/zen/go/v1/") == (
        "https://opencode.ai/zen/go"
    )

