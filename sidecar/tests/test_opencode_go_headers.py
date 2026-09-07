from inknote_agent.core.llm import (
    _build_chat_model,
    _openai_compatible_kwargs,
)


def test_opencode_provider_sends_session_and_user_agent():
    kwargs = _openai_compatible_kwargs(
        "opencode",
        "deepseek-v4-flash",
        "sk-test",
        "https://opencode.ai/zen/go/v1",
        session_id="conv-123",
    )

    headers = kwargs["default_headers"]
    assert headers["x-opencode-session"] == "conv-123"
    assert headers["User-Agent"].startswith("trilobite/")


def test_opencode_chat_model_forwards_headers_to_openai_client():
    model = _build_chat_model(
        "opencode",
        "deepseek-v4-flash",
        "sk-test",
        "https://opencode.ai/zen/go/v1",
        session_id="conv-123",
    )

    headers = model.root_async_client.default_headers
    assert headers["x-opencode-session"] == "conv-123"
    assert headers["User-Agent"].startswith("trilobite/")


def test_opencode_go_url_via_deepseek_provider_also_sends_session():
    model = _build_chat_model(
        "deepseek",
        "deepseek-v4-flash",
        "sk-test",
        "https://opencode.ai/zen/go/v1",
        session_id="conv-456",
    )

    headers = model.default_headers or {}
    assert headers["x-opencode-session"] == "conv-456"
    assert headers["User-Agent"].startswith("trilobite/")


def test_opencode_without_session_id_still_sends_a_stable_fallback():
    kwargs = _openai_compatible_kwargs(
        "opencode",
        "deepseek-v4-flash",
        "sk-test",
        "https://opencode.ai/zen/go/v1",
    )

    session = kwargs["default_headers"]["x-opencode-session"]
    assert session
    again = _openai_compatible_kwargs(
        "opencode",
        "deepseek-v4-flash",
        "sk-test",
        "https://opencode.ai/zen/go/v1",
        session_id=session,
    )
    assert again["default_headers"]["x-opencode-session"] == session


def test_official_deepseek_endpoint_does_not_inject_opencode_headers():
    model = _build_chat_model(
        "deepseek",
        "deepseek-v4-flash",
        "sk-test",
        None,
    )

    headers = model.default_headers or {}
    assert "x-opencode-session" not in headers


def test_bound_llm_session_is_used_when_session_id_omitted():
    from inknote_agent.core.llm import bind_llm_session, reset_llm_session

    token = bind_llm_session("conv-bound")
    try:
        kwargs = _openai_compatible_kwargs(
            "opencode",
            "deepseek-v4-flash",
            "sk-test",
            "https://opencode.ai/zen/go/v1",
        )
        assert kwargs["default_headers"]["x-opencode-session"] == "conv-bound"
    finally:
        reset_llm_session(token)
