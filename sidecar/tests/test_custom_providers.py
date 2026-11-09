"""自定义第三方 LLM 平台：协议声明与传输解析。"""

from __future__ import annotations

import json

import pytest

from tlb_agent.core.model_catalog import custom_provider_ids, resolve_model_spec
from tlb_agent.core.provider_adapters import inference_provider, resolve_provider_adapter

COMMANDCODE = "https://api.commandcode.ai/provider/v1"


def _apply(monkeypatch, items):
    monkeypatch.setenv("TLB_LLM_CUSTOM_PROVIDERS", json.dumps(items))


def test_auto_protocol_routes_claude_to_messages(monkeypatch):
    _apply(monkeypatch, [{"id": "commandcode", "base_url": COMMANDCODE}])
    assert custom_provider_ids() == frozenset({"commandcode"})
    assert resolve_model_spec("commandcode", "claude-opus-4-6").transport == "messages"
    assert resolve_model_spec("commandcode", "gpt-5.1").transport == "chat"


def test_platform_default_beats_model_name(monkeypatch):
    _apply(monkeypatch, [{"id": "allopenai", "protocol": "openai"}])
    assert resolve_model_spec("allopenai", "claude-opus-4-6").transport == "chat"


def test_model_override_beats_platform_default(monkeypatch):
    _apply(monkeypatch, [{"id": "commandcode", "protocol": "anthropic",
                          "models": {"gpt-5.1": "chat"}}])
    assert resolve_model_spec("commandcode", "claude-opus-4-6").transport == "messages"
    assert resolve_model_spec("commandcode", "gpt-5.1").transport == "chat"


def test_unregistered_provider_keeps_global_fallback(monkeypatch):
    _apply(monkeypatch, [{"id": "commandcode"}])
    resolved = resolve_model_spec("someone-else", "claude-opus-4-6")
    assert resolved.transport == "chat"
    assert resolved.is_fallback is True


def test_malformed_env_is_ignored(monkeypatch):
    monkeypatch.setenv("TLB_LLM_CUSTOM_PROVIDERS", "{not json")
    assert custom_provider_ids() == frozenset()


def test_adapter_and_inference_identity(monkeypatch):
    _apply(monkeypatch, [{"id": "commandcode", "base_url": COMMANDCODE}])
    claude = resolve_provider_adapter("commandcode", "claude-opus-4-6", COMMANDCODE)
    gpt = resolve_provider_adapter("commandcode", "gpt-5.1", COMMANDCODE)
    assert (claude.client, claude.protocol) == ("anthropic", "messages")
    assert (gpt.client, gpt.protocol) == ("openai_compatible", "chat")
    assert inference_provider("commandcode", "claude-opus-4-6", claude) == "anthropic"
    assert inference_provider("commandcode", "gpt-5.1", gpt) == "openai"


def test_inference_identity_does_not_cross_protocol(monkeypatch):
    _apply(monkeypatch, [{"id": "commandcode", "models": {"gemini-3-flash": "chat"}}])
    adapter = resolve_provider_adapter("commandcode", "gemini-3-flash", COMMANDCODE)
    assert adapter.protocol == "chat"
    assert inference_provider("commandcode", "gemini-3-flash", adapter) == "commandcode"


def test_teamorouter_behaviour_unchanged(monkeypatch):
    _apply(monkeypatch, [])
    adapter = resolve_provider_adapter("teamorouter", "claude-sonnet-4-6",
                                       "https://teamorouter.com/v1")
    assert adapter.client == "anthropic"
    assert inference_provider("teamorouter", "claude-sonnet-4-6", adapter) == "anthropic"
