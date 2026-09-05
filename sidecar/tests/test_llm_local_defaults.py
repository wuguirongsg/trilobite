from inknote_agent.core.llm import _openai_compatible_kwargs


def test_local_qwen_requests_are_bounded_and_non_greedy():
    kwargs = _openai_compatible_kwargs(
        "llamacpp",
        "inknote-qwen3-4b-q4km",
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
