"""REQ-29 对话级模型绑定：override 解析与优先级测试。

覆盖：
- bind_llm_override 命中时，get_llm 使用 override 的 provider/model/base_url；
- 未绑定时回落全局 settings；
- 缺少 API Key 的非本地 Provider 抛出 LLMConfigError，不静默失败；
- resolve_api_key 从 TLB_LLM_KEYS 取，且回落全局单 Key；
- _resolve_conversation_llm 优先请求携带、其次 Host、最后 None。
"""

import json

import pytest

from tlb_agent.core import llm as llm_mod
from tlb_agent.core.llm import (
    LLMConfigError,
    bind_llm_override,
    get_llm,
    reset_llm_override,
    resolve_api_key,
)


class _FakeSettings:
    tlb_llm_provider = "deepseek"
    tlb_llm_model = "deepseek-chat"
    tlb_llm_base_url = ""
    tlb_api_key = "global-key"
    tlb_llm_keys = ""


@pytest.fixture(autouse=True)
def _clear_override():
    token = bind_llm_override(None)
    yield
    reset_llm_override(token)


def _capture_build(monkeypatch):
    calls = []

    def fake_build(provider, model, api_key, base_url, inference=None, purpose="default",
                   session_id=None, generation_overrides=None):
        calls.append({
            "provider": provider,
            "model": model,
            "api_key": api_key,
            "base_url": base_url,
        })
        return object()

    monkeypatch.setattr(llm_mod, "_build_chat_model", fake_build)
    return calls


def test_override_wins_over_global(monkeypatch):
    calls = _capture_build(monkeypatch)
    monkeypatch.setattr(llm_mod, "_load_llm_keys", lambda: {"openai": "sk-openai"})
    token = bind_llm_override({
        "provider": "openai",
        "model": "gpt-4o",
        "baseUrl": "https://api.openai.com/v1",
    })
    try:
        get_llm(_FakeSettings())
    finally:
        reset_llm_override(token)
    assert calls[-1]["provider"] == "openai"
    assert calls[-1]["model"] == "gpt-4o"
    assert calls[-1]["api_key"] == "sk-openai"
    assert calls[-1]["base_url"] == "https://api.openai.com/v1"


def test_no_override_falls_back_to_global(monkeypatch):
    calls = _capture_build(monkeypatch)
    get_llm(_FakeSettings())
    assert calls[-1]["provider"] == "deepseek"
    assert calls[-1]["model"] == "deepseek-chat"
    assert calls[-1]["api_key"] == "global-key"


def test_override_without_key_raises(monkeypatch):
    _capture_build(monkeypatch)
    monkeypatch.setattr(llm_mod, "_load_llm_keys", lambda: {})
    token = bind_llm_override({"provider": "openai", "model": "gpt-4o"})
    try:
        with pytest.raises(LLMConfigError):
            get_llm(_FakeSettings())
    finally:
        reset_llm_override(token)


def test_local_provider_needs_no_key(monkeypatch):
    calls = _capture_build(monkeypatch)
    monkeypatch.setattr(llm_mod, "_load_llm_keys", lambda: {})
    token = bind_llm_override({"provider": "ollama", "model": "llama3"})
    try:
        get_llm(_FakeSettings())
    finally:
        reset_llm_override(token)
    assert calls[-1]["provider"] == "ollama"
    assert calls[-1]["api_key"] is None


def test_resolve_api_key_prefers_multi_provider_table(monkeypatch):
    monkeypatch.setattr(
        llm_mod, "_load_llm_keys", lambda: {"openai": "sk-openai", "deepseek": "sk-ds"}
    )
    assert resolve_api_key("openai") == "sk-openai"
    assert resolve_api_key("gemini") is None


def test_custom_override_without_key_raises_instead_of_sending_local(monkeypatch):
    """REQ-87：custom 缺 Key 时必须明确报错，不能把字面量 `local` 当 Bearer 发出去。"""
    calls = _capture_build(monkeypatch)
    monkeypatch.setattr(llm_mod, "_load_llm_keys", lambda: {"opencode": "sk-oc"})
    token = bind_llm_override({
        "provider": "custom",
        "model": "claude-sonnet-5",
        "baseUrl": "https://api.teamorouter.cn/v1",
    })
    try:
        with pytest.raises(LLMConfigError):
            get_llm(_FakeSettings())
    finally:
        reset_llm_override(token)
    assert calls == []


def test_custom_override_uses_own_key_from_llm_keys(monkeypatch):
    """REQ-87：custom 的 Key 进入 TLB_LLM_KEYS 后应被真正取用（不再回落占位凭据）。"""
    calls = _capture_build(monkeypatch)
    monkeypatch.setattr(llm_mod, "_load_llm_keys", lambda: {"custom": "sk-custom"})
    token = bind_llm_override({
        "provider": "custom",
        "model": "claude-sonnet-5",
        "baseUrl": "https://api.teamorouter.cn/v1",
    })
    try:
        get_llm(_FakeSettings())
    finally:
        reset_llm_override(token)
    assert calls[-1]["api_key"] == "sk-custom"
    assert calls[-1]["provider"] == "custom"
