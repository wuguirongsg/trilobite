"""目录表的路由矩阵：以 OpenCode Go 官方端点表为夹具。

夹具来源：https://opencode.ai/v2/docs/console/go#endpoints （2026-10-20 核对）
新增模型时先在此表补一行，再改 model_catalog。
"""

from __future__ import annotations

import pytest

from tlb_agent.core.model_catalog import (
    GATEWAY_TRANSPORT_ROOTS,
    catalog_entries,
    resolve_model_spec,
    transport_root,
)
from tlb_agent.core.provider_adapters import (
    opencode_endpoint,
    resolve_provider_adapter,
)

# 用户当前实际配置的地址（…/inference/go/openai/v1/）
INFERENCE_ROOT = "https://opencode.ai/inference/go/openai/v1"
# 旧 Zen 地址
ZEN_ROOT = "https://opencode.ai/zen/go/v1"

_OPENCODE_CHAT = (
    "glm-5.3-flash", "glm-5.3", "glm-5.2", "kimi-k3", "kimi-k2.7-code",
    "longcat-2.0", "deepseek-v4.1-flash", "deepseek-v4-pro",
    "mimo-v2.6-flash", "mimo-v2.6-pro", "mimo-v2.5", "mimo-v2.5-pro",
    "hy4-preview", "hy3", "minimax-m3.1-flash-free",
    "longcat-2.5-preview-free", "step-5-preview", "beam-free",
)
_OPENCODE_RESPONSES = (
    "grok-4.7", "gpt-6-luna", "gpt-5.6-luna",
    "muse-spark-1.3-contributor", "muse-spark-1.2-contributor",
)
_OPENCODE_MESSAGES = (
    "claude-haiku-5-5", "minimax-m3", "qwen3.8-max", "qwen3.8-flash", "qwen3.7-plus",
)
_OPENCODE_GOOGLE = ("gemini-4-argon-contributor",)


@pytest.mark.parametrize("model", _OPENCODE_CHAT)
def test_opencode_chat_models_use_openai_root(model):
    adapter = resolve_provider_adapter("opencode", model, INFERENCE_ROOT)
    assert adapter.protocol == "chat"
    assert opencode_endpoint(INFERENCE_ROOT, adapter.protocol) == (
        "https://opencode.ai/inference/go/openai/v1"
    )


@pytest.mark.parametrize("model", _OPENCODE_RESPONSES)
def test_opencode_responses_models_use_openai_root(model):
    adapter = resolve_provider_adapter("opencode", model, INFERENCE_ROOT)
    assert adapter.protocol == "responses"
    assert adapter.use_responses_api is True
    # openai 客户端在根地址后拼 /responses
    assert opencode_endpoint(INFERENCE_ROOT, adapter.protocol) == (
        "https://opencode.ai/inference/go/openai/v1"
    )


@pytest.mark.parametrize("model", _OPENCODE_MESSAGES)
def test_opencode_messages_models_use_anthropic_root(model):
    adapter = resolve_provider_adapter("opencode", model, INFERENCE_ROOT)
    assert adapter.protocol == "messages"
    assert adapter.client == "anthropic"
    # anthropic 客户端会剥掉结尾 /v1 再拼 /v1/messages
    assert opencode_endpoint(INFERENCE_ROOT, adapter.protocol) == (
        "https://opencode.ai/inference/go/anthropic/v1"
    )


@pytest.mark.parametrize("model", _OPENCODE_GOOGLE)
def test_opencode_gemini_uses_google_native_transport(model):
    """回归：gemini 被兜底成 chat → 网关 400 ModelProtocolUnsupported。"""
    adapter = resolve_provider_adapter("opencode", model, INFERENCE_ROOT)
    assert adapter.protocol == "google"
    assert adapter.client == "gemini"
    root = transport_root("opencode", "google")
    assert root is not None
    assert opencode_endpoint(INFERENCE_ROOT, "google") == root.base_url
    # google-genai 会拼接 /{api_version}/models/{model}:generateContent
    assert root.api_version == "v1beta"
    assert root.base_url.endswith("/inference/go/google")


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("minimax-m3", "messages"),
        ("minimax-m3-extra", "messages"),
        ("minimax-m2.7", "messages"),
        # 官方端点表明确写 chat/completions，不能被 minimax-m3 前缀吞掉
        ("minimax-m3.1-flash-free", "chat"),
    ],
)
def test_minimax_family_routes_per_endpoint_table(model, expected):
    assert resolve_model_spec("opencode", model).transport == expected


def test_zen_address_is_left_alone_for_derived_transports():
    for model in ("glm-5.3", "claude-haiku-5-5", "grok-4.7"):
        adapter = resolve_provider_adapter("opencode", model, ZEN_ROOT)
        assert opencode_endpoint(ZEN_ROOT, adapter.protocol) == ZEN_ROOT


def test_zen_address_cannot_serve_google_so_falls_back_to_documented_root():
    """Zen 没有 google 传输，只能指向文档记录的 google 根地址。"""
    root = transport_root("opencode", "google")
    assert opencode_endpoint(ZEN_ROOT, "google") == root.base_url


def test_unknown_opencode_model_is_marked_as_fallback_not_silently_guessed():
    resolved = resolve_model_spec("opencode", "totally-new-model-2030")
    assert resolved.transport == "chat"
    assert resolved.is_fallback is True
    assert "兜底" in resolved.spec.note


def test_known_model_is_not_marked_fallback():
    assert resolve_model_spec("opencode", "glm-5.3").is_fallback is False


def test_user_override_beats_builtin_entry():
    from tlb_agent.core.model_catalog import ModelSpec

    override = ModelSpec(
        provider="opencode",
        match="gemini-4-argon-contributor",
        transport="chat",
        source="user",
        note="用户实测该网关可用 chat",
    )
    resolved = resolve_model_spec(
        "opencode", "gemini-4-argon-contributor", overrides=(override,)
    )
    assert resolved.transport == "chat"
    assert resolved.spec.source == "user"


def test_catalog_entries_are_well_formed():
    allowed = {"chat", "messages", "responses", "google"}
    seen: set[tuple[str, str]] = set()
    for spec in catalog_entries():
        assert spec.transport in allowed, spec
        assert spec.match, spec
        assert spec.note, f"{spec.provider}/{spec.match} 缺少 note（依据来源）"
        key = (spec.provider, spec.match.lower())
        assert key not in seen, f"重复条目：{key}"
        seen.add(key)


def test_every_gateway_transport_root_is_absolute_https():
    for provider, roots in GATEWAY_TRANSPORT_ROOTS.items():
        for transport, root in roots.items():
            assert root.base_url.startswith("https://"), (provider, transport)
            assert not root.base_url.endswith("/"), (provider, transport)
