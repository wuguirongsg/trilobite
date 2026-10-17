import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage

from tlb_agent.core.inference import InferenceOptions
from tlb_agent.core.llm import (
    _build_chat_model,
    _is_opencode_deepseek_chat_model,
    _openai_compatible_kwargs,
    _opencode_messages_base_url,
    _opencode_protocol,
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


def test_opencode_deepseek_forwards_headers_to_provider_client():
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


def test_opencode_deepseek_uses_provider_adapter_and_preserves_reasoning_chunk():
    model = _build_chat_model(
        "opencode",
        "deepseek-v4.1-flash",
        "sk-test",
        "https://opencode.ai/zen/go/v1",
        InferenceOptions(reasoning_effort="high"),
        session_id="conv-reasoning",
    )

    assert model.__class__.__mro__[1].__name__ == "ChatDeepSeek"
    payload = model._get_request_payload([HumanMessage(content="Solve it")])
    assert payload["extra_body"]["thinking"] == {"type": "enabled"}
    assert payload["reasoning_effort"] == "high"

    raw_chunk = {
        "id": "chunk-1",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "deepseek-v4.1-flash",
        "choices": [
            {
                "index": 0,
                "delta": {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "先分析工具边界",
                },
                "finish_reason": None,
            }
        ],
    }
    converted = model._convert_chunk_to_generation_chunk(
        raw_chunk, AIMessageChunk, None
    )

    assert converted is not None
    assert converted.message.additional_kwargs["reasoning_content"] == "先分析工具边界"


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
    from tlb_agent.core.llm import bind_llm_session, reset_llm_session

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


# --- 协议路由：OpenCode Go 按模型分发到 messages / responses / chat 三种端点 ---


@pytest.mark.parametrize(
    "model",
    [
        "union-alpha",
        "claude-haiku-5-5",
        "minimax-m3",
        "minimax-m2.7",
        "minimax-m2.5",
        "qwen3.6-plus",
        "qwen3.7-max",
        "qwen3.7-plus",
        "qwen3.8-flash",
        "qwen3.8-max",
    ],
)
def test_opencode_messages_protocol_models(model):
    assert _opencode_protocol(model) == "messages"


@pytest.mark.parametrize(
    "model",
    ["grok-4.6", "gpt-5.6-luna", "muse-spark-1.3-contributor", "muse-spark-1.2-contributor"],
)
def test_opencode_responses_protocol_models(model):
    assert _opencode_protocol(model) == "responses"


@pytest.mark.parametrize(
    "model",
    [
        "deepseek-flash",
        "deepseek-v4-flash",
        "glm-5.3",
        "kimi-k3",
        "mimo-v2.5",
        "longcat-2.0",
        "hy3",
        "hy4-preview",
    ],
)
def test_opencode_chat_protocol_models(model):
    assert _opencode_protocol(model) == "chat"


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("deepseek-flash", True),
        ("deepseek-v4.1-flash", True),
        ("glm-5.3", False),
        ("grok-4.6", False),
    ],
)
def test_opencode_deepseek_adapter_selection_is_narrow(model, expected):
    assert _is_opencode_deepseek_chat_model(model) is expected


def test_union_alpha_builds_anthropic_client_not_openai():
    """回归：union-alpha 曾因走 OpenAI 兼容端点触发 500。"""
    from langchain_anthropic import ChatAnthropic

    model = _build_chat_model(
        "opencode",
        "union-alpha",
        "sk-test",
        "https://opencode.ai/zen/go/v1/",
        session_id="conv-123",
    )

    assert isinstance(model, ChatAnthropic)
    # SDK 会在 base_url 之后拼接 /v1/messages，故 base_url 需剥掉结尾 /v1
    assert getattr(model, "anthropic_api_url", None) == "https://opencode.ai/zen/go"
    headers = model.default_headers or {}
    assert headers["x-opencode-session"] == "conv-123"
    assert headers["User-Agent"].startswith("trilobite/")


def test_non_deepseek_chat_protocol_models_still_build_openai_client():
    from langchain_openai import ChatOpenAI

    model = _build_chat_model(
        "opencode",
        "glm-5.3",
        "sk-test",
        "https://opencode.ai/zen/go/v1/",
        session_id="conv-123",
    )

    assert isinstance(model, ChatOpenAI)


def test_messages_base_url_normalization():
    assert _opencode_messages_base_url("https://opencode.ai/zen/go/v1/") == "https://opencode.ai/zen/go"
    assert _opencode_messages_base_url("https://opencode.ai/zen/go/v1") == "https://opencode.ai/zen/go"
    assert _opencode_messages_base_url("https://opencode.ai/zen/go") == "https://opencode.ai/zen/go"
    # 未配置时回落到 OpenCode Go 默认主机
    assert _opencode_messages_base_url(None) == "https://opencode.ai/zen/go"


def test_non_opencode_provider_unaffected_by_protocol_routing():
    """非 opencode provider 的 union-alpha 之类名字不应被误路由到 Anthropic。"""
    from langchain_openai import ChatOpenAI

    model = _build_chat_model(
        "custom",
        "union-alpha",
        "sk-test",
        "http://localhost:8000/v1",
    )

    assert isinstance(model, ChatOpenAI)


def test_responses_protocol_models_enable_responses_api():
    """回归：grok-4.6 等走 chat/completions 会报 401「not supported for format oa-compat」。"""
    from langchain_openai import ChatOpenAI

    model = _build_chat_model(
        "opencode",
        "grok-4.6",
        "sk-test",
        "https://opencode.ai/zen/go/v1/",
        session_id="conv-123",
    )

    assert isinstance(model, ChatOpenAI)
    assert getattr(model, "use_responses_api", None) is True
    # base_url 保持 …/v1/，由 SDK 拼出 …/v1/responses
    assert str(model.root_client.base_url).rstrip("/") == "https://opencode.ai/zen/go/v1"


def test_chat_protocol_models_do_not_enable_responses_api():
    """chat 协议模型不应被误加上 use_responses_api。"""
    from langchain_openai import ChatOpenAI

    model = _build_chat_model(
        "opencode",
        "glm-5.3",
        "sk-test",
        "https://opencode.ai/zen/go/v1/",
    )

    assert isinstance(model, ChatOpenAI)
    assert not getattr(model, "use_responses_api", False)


def test_non_opencode_provider_does_not_enable_responses_api():
    """非 opencode 的 grok-x 之类名字不应被误加 use_responses_api。"""
    from langchain_openai import ChatOpenAI

    model = _build_chat_model(
        "custom",
        "grok-4.6",
        "sk-test",
        "http://localhost:8000/v1",
    )

    assert isinstance(model, ChatOpenAI)
    assert not getattr(model, "use_responses_api", False)



def test_responses_models_disable_server_store_and_drop_reasoning_replay():
    """回归：OpenCode Go 无状态网关在工具轮后回放 reasoning item id 会报
    400「Referenced reasoning item 'rs_…' was not found or has expired」，
    导致 ReAct 循环一轮即断。responses 协议模型应设 store=False 剔除回放，
    且该改动不得外溢到其他协议模型。"""
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_openai import ChatOpenAI

    responses_model = _build_chat_model(
        "opencode",
        "muse-spark-1.3-contributor",
        "sk-test",
        "https://opencode.ai/zen/go/v1/",
        session_id="conv-123",
    )
    assert isinstance(responses_model, ChatOpenAI)
    assert getattr(responses_model, "store", None) is False

    # chat 协议模型（glm-5.3）不受影响：不应被强制 store=False
    chat_model = _build_chat_model(
        "opencode",
        "glm-5.3",
        "sk-test",
        "https://opencode.ai/zen/go/v1/",
    )
    assert getattr(chat_model, "store", None) is not False

    # 工具轮后的回放载荷不应再包含带 id 的 reasoning item / 消息 id
    ai = AIMessage(
        content=[
            {
                "type": "reasoning",
                "id": "rs_deadbeef",
                "summary": [{"type": "summary_text", "text": "thinking"}],
            },
            {"type": "text", "text": "reading", "id": "msg_abc"},
        ],
        tool_calls=[{"name": "read_file", "args": {"path": "x"}, "id": "call_1"}],
    )
    ai.id = "msg_abc"
    payload = responses_model._get_request_payload(
        [ai, ToolMessage(content="ok", tool_call_id="call_1")]
    )
    assert "reasoning" not in [item.get("type") for item in payload["input"]]
    assert payload.get("store") is False
