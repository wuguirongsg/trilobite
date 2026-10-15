from tlb_agent.core.llm import _openai_compatible_kwargs


def test_local_qwen_requests_are_bounded_and_non_greedy():
    kwargs = _openai_compatible_kwargs(
        "llamacpp",
        "tlb-qwen3-4b-q4km",
        None,
        "http://127.0.0.1:8080/v1",
    )

    assert kwargs["api_key"] == "local"
    assert kwargs["max_tokens"] == 2048
    assert kwargs["timeout"] == 120
    assert kwargs["max_retries"] == 0
    assert kwargs["temperature"] == 0.7
    assert kwargs["top_p"] == 0.8
    assert kwargs["presence_penalty"] == 1.5


def test_cloud_openai_compatible_provider_keeps_provider_defaults():
    kwargs = _openai_compatible_kwargs(
        "openai",
        "gpt-example",
        "secret",
        None,
    )

    assert kwargs == {"model": "gpt-example", "api_key": "secret"}


def test_custom_gateway_is_not_treated_as_local():
    """REQ-87：custom 是远端 OpenAI 兼容网关，不能注入占位凭据，也不套本地有界默认值。

    缺 Key 时若仍按本地处理，会把字面量 "local" 当 Bearer 发给远端网关，
    得到难懂的 401 invalid_bearer_token（真实故障）。
    """
    kwargs = _openai_compatible_kwargs(
        "custom",
        "claude-sonnet-5",
        None,
        "https://api.teamorouter.cn/v1",
    )

    assert kwargs == {
        "model": "claude-sonnet-5",
        "base_url": "https://api.teamorouter.cn/v1",
    }


def test_custom_gateway_keeps_provider_defaults_with_key():
    """custom 带 Key 时直连，且不施加本地 max_tokens / timeout 限制。"""
    kwargs = _openai_compatible_kwargs(
        "custom",
        "claude-sonnet-5",
        "sk-custom",
        "https://api.teamorouter.cn/v1",
    )

    assert kwargs == {
        "model": "claude-sonnet-5",
        "api_key": "sk-custom",
        "base_url": "https://api.teamorouter.cn/v1",
    }
