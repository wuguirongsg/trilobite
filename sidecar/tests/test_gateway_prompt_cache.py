"""Wire-contract tests: no paid requests or credentials are needed."""
import asyncio
import copy
import json

import httpx
import pytest
from anthropic import Anthropic, AsyncAnthropic
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.context_usage import ContextUsageTracker, cache_usage_metadata
from tlb_agent.core.llm import _build_chat_model, bind_llm_session, reset_llm_session
from tlb_agent.core.prompt_cache import apply_prompt_cache
from tlb_agent.core.provider_adapters import resolve_provider_adapter


TOOLS = [{"name": "read_file", "description": "Read", "input_schema": {"type": "object", "properties": {}}}]


def history():
    return [
        SystemMessage(content="Stable system " * 1000),
        HumanMessage(content="Read the file"),
        AIMessage(content="Reading", tool_calls=[{"id": "t1", "name": "read_file", "args": {}}]),
        ToolMessage(content="file content", tool_call_id="t1"),
    ]


def markers(value):
    if isinstance(value, dict):
        return int("cache_control" in value) + sum(markers(v) for v in value.values())
    if isinstance(value, list):
        return sum(markers(v) for v in value)
    return 0


@pytest.mark.parametrize("provider,url", [
    ("anthropic", "https://native.example/v1"),
    ("custom", "https://api.teamorouter.com/v1"),
    ("custom", "https://api.teamorouter.cn/v1/"),
    ("opencode", "https://opencode.ai/zen/go/v1"),
    ("custom", "https://opencode.ai/zen/go/v1"),
])
def test_messages_cache_survives_tool_binding_without_mutating_history(provider, url):
    model = _build_chat_model(provider, "claude-sonnet-5", "test-key", url, session_id="conv-1")
    messages = history()
    original = copy.deepcopy(messages)
    tools = copy.deepcopy(TOOLS)
    bound = model.bind_tools(tools)
    payload = model._get_request_payload(messages, **bound.kwargs)
    assert markers(payload) == 4
    assert payload["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert payload["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert payload["messages"][-1]["content"][-1]["type"] == "tool_result"
    assert messages == original
    assert tools == TOOLS
    assert model._get_request_payload(messages, **bound.kwargs) == payload
    assert model.anthropic_api_url == url.rstrip("/").removesuffix("/v1")


@pytest.mark.parametrize("provider,url", [
    ("openrouter", None),
    ("custom", "https://openrouter.ai/api/v1"),
    ("openai", "https://openrouter.ai/api/v1"),
])
def test_openrouter_uses_chat_breakpoints_and_sticky_bound_session(provider, url):
    token = bind_llm_session("conv-router")
    try:
        model = _build_chat_model(provider, "anthropic/claude-sonnet-5", "test-key", url)
    finally:
        reset_llm_session(token)
    payload = model._get_request_payload(history())
    assert markers(payload) == 3
    assert payload["messages"][-1]["role"] == "tool"
    assert model.default_headers["x-session-id"] == "conv-router"
    assert model.stream_usage is True
    assert str(model.root_client.base_url).rstrip("/") == "https://openrouter.ai/api/v1"


@pytest.mark.parametrize("model,expected", [
    ("qwen/qwen3-coder-plus", True),
    ("qwen/qwen3.6-plus:nitro", True),
    ("qwen/qwen3.5-plus-02-15", False),
    ("openai/gpt-5.2", False),
    ("deepseek/deepseek-v4-flash", False),
])
def test_openrouter_explicit_cache_is_limited_to_supported_models(model, expected):
    client = _build_chat_model("openrouter", model, "test-key", None)
    payload = client._get_request_payload(history())
    assert bool(markers(payload)) is expected


@pytest.mark.parametrize("url", ["http://localhost:8000/v1", "https://api.teamorouter.com.attacker.example/v1", "https://unknown.example/v1"])
def test_unknown_openai_gateway_not_guessed_from_claude_model(url):
    client = _build_chat_model("custom", "claude-sonnet-5", "test-key", url)
    assert resolve_provider_adapter("custom", "claude-sonnet-5", url).protocol == "chat"
    assert markers(client._get_request_payload(history())) == 0


@pytest.mark.parametrize("model,transport", [("claude-haiku-5-5", "anthropic"), ("minimax-m3", "anthropic"), ("qwen3.8-flash", "anthropic"), ("deepseek-v4.1-flash", "openai"), ("grok-4.7", "openai")])
def test_new_opencode_inference_root_selects_documented_transport(model, transport):
    client = _build_chat_model("custom", model, "test-key", "https://opencode.ai/inference/go/v1", session_id="go-conv")
    if transport == "anthropic":
        assert client.anthropic_api_url == "https://opencode.ai/inference/go/anthropic"
        assert markers(client._get_request_payload(history())) > 0
    else:
        assert str(client.root_client.base_url).rstrip("/") == "https://opencode.ai/inference/go/openai/v1"
        assert client.stream_usage is True
    assert client.default_headers["x-opencode-session"] == "go-conv"


def test_manual_cache_policy_and_thinking_blocks_are_preserved():
    payload = {"system": "system", "messages": [{"role": "assistant", "content": [{"type": "thinking", "thinking": "x", "signature": "sig"}]}]}
    cached = apply_prompt_cache(payload, messages_api=True)
    assert "cache_control" not in cached["messages"][0]["content"][0]
    for manual in (
        {"cache_control": {"type": "ephemeral"}, **payload},
        {"messages": [{"role": "user", "content": [{"type": "text", "text": "x", "cache_control": {"type": "ephemeral", "ttl": "1h"}}]}]},
    ):
        assert apply_prompt_cache(manual, messages_api=True) == manual


def test_openrouter_stream_usage_chunk_preserves_reads_and_writes():
    client = _build_chat_model("openrouter", "anthropic/claude-sonnet-5", "test-key", None)
    chunk = client._convert_chunk_to_generation_chunk({"choices": [], "usage": {"prompt_tokens": 12000, "completion_tokens": 20, "total_tokens": 12020, "prompt_tokens_details": {"cached_tokens": 8000, "cache_write_tokens": 3000}}}, AIMessageChunk, None)
    assert cache_usage_metadata(chunk.message) == (8000, 3000)
    assert chunk.message.usage_metadata["input_tokens"] == 12000


def test_deepseek_automatic_cache_usage_does_not_label_misses_as_writes():
    client = _build_chat_model("opencode", "deepseek-v4.1-flash", "test-key", None)
    chunk = client._convert_chunk_to_generation_chunk({"choices": [], "usage": {"prompt_tokens": 12000, "completion_tokens": 20, "total_tokens": 12020, "prompt_cache_hit_tokens": 8000, "prompt_cache_miss_tokens": 4000}}, AIMessageChunk, None)
    assert cache_usage_metadata(chunk.message) == (8000, None)


def test_usage_projection_accumulates_cache_without_double_counting_input():
    tracker = ContextUsageTracker(window_tokens=100000)
    for read, write in [(0, 9000), (8000, 1000)]:
        tracker.begin("tools", history())
        event = tracker.finish("tools", AIMessage(content="ok", usage_metadata={"input_tokens": 12000, "output_tokens": 20, "total_tokens": 12020, "input_token_details": {"cache_read": read, "cache_creation": 0, "ephemeral_5m_input_tokens": write, "ephemeral_1h_input_tokens": 0}}))
        assert event["current"]["cache_write_tokens"] == write
    final = tracker.final()
    assert final["run_total"]["cache_read_tokens"] == 8000
    assert final["run_total"]["cache_write_tokens"] == 10000
    assert final["run_total"]["input_tokens"] == 24000
    tracker.begin("unknown", history())
    tracker.finish("unknown", AIMessage(content="missing usage"))
    assert "cache_read_tokens" not in tracker.final()["run_total"]


@pytest.mark.parametrize("stream", [False, True])
def test_openrouter_actual_sdk_wire_request_and_usage(stream):
    import openai
    requests = []
    usage = {"prompt_tokens": 12000, "completion_tokens": 2, "total_tokens": 12002, "prompt_tokens_details": {"cached_tokens": 9000, "cache_write_tokens": 2000}}

    def handle(req):
        body = json.loads(req.content)
        requests.append((req, body))
        if stream:
            assert body["stream_options"] == {"include_usage": True}
            chunks = [{"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "anthropic/claude-sonnet-5", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "ok"}, "finish_reason": None}]}, {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "anthropic/claude-sonnet-5", "choices": [], "usage": usage}]
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n")
        return httpx.Response(200, json={"id": "c1", "object": "chat.completion", "created": 0, "model": "anthropic/claude-sonnet-5", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}], "usage": usage})

    client = _build_chat_model("openrouter", "anthropic/claude-sonnet-5", "test-key", None, session_id="wire-conv")
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        root = openai.OpenAI(api_key="test-key", base_url="https://openrouter.ai/api/v1", http_client=http, default_headers=client.default_headers)
        client.client = root.chat.completions
        if stream:
            output = list(client.stream(history()))
            message = output[0]
            for chunk in output[1:]:
                message += chunk
        else:
            message = client.invoke(history())
    assert cache_usage_metadata(message) == (9000, 2000)
    assert str(requests[0][0].url) == "https://openrouter.ai/api/v1/chat/completions"
    assert requests[0][0].headers["x-session-id"] == "wire-conv"
    assert markers(requests[0][1]) == 3


@pytest.mark.parametrize("async_call", [False, True])
def test_anthropic_sdk_wire_url_cache_and_usage(async_call):
    requests = []

    def handle(req):
        requests.append((req, json.loads(req.content)))
        return httpx.Response(200, json={"id": "msg1", "type": "message", "role": "assistant", "model": "claude-sonnet-5", "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 2, "cache_read_input_tokens": 8000, "cache_creation_input_tokens": 3000}})

    client = _build_chat_model("custom", "claude-sonnet-5", "test-key", "https://api.teamorouter.com/v1")
    if async_call:
        async def invoke():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
                client._async_client = AsyncAnthropic(api_key="test-key", base_url=client.anthropic_api_url, http_client=http)
                return await client.ainvoke(history())
        message = asyncio.run(invoke())
    else:
        with httpx.Client(transport=httpx.MockTransport(handle)) as http:
            client._client = Anthropic(api_key="test-key", base_url=client.anthropic_api_url, http_client=http)
            message = client.invoke(history())
    assert str(requests[0][0].url) == "https://api.teamorouter.com/v1/messages"
    assert markers(requests[0][1]) > 0
    assert message.usage_metadata["input_tokens"] == 12000
    assert cache_usage_metadata(message) == (8000, 3000)


def test_service_tier_cache_usage_is_not_counted_twice():
    client = _build_chat_model("openrouter", "anthropic/claude-sonnet-5", "test-key", None)
    chunk = client._convert_chunk_to_generation_chunk({"service_tier": "flex", "choices": [], "usage": {"prompt_tokens": 10000, "completion_tokens": 2, "completion_tokens_details": {"reasoning_tokens": 0}, "prompt_tokens_details": {"cached_tokens": 8000, "cache_write_tokens": 1000}}}, AIMessageChunk, None)
    assert cache_usage_metadata(chunk.message) == (8000, 1000)


@pytest.mark.parametrize("async_call", [False, True])
@pytest.mark.parametrize("complete_final_usage", [False, True])
def test_anthropic_stream_through_real_agent_usage_aggregation(async_call, complete_final_usage):
    from tlb_agent.agents.research_agent import _astream_message_with_thought
    requests = []
    raw_events = [
        {"type": "message_start", "message": {"id": "msg1", "type": "message", "role": "assistant", "model": "claude-sonnet-5", "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 0, "cache_read_input_tokens": 8000, "cache_creation_input_tokens": 3000}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 2}},
        {"type": "message_stop"},
    ]

    if complete_final_usage:
        raw_events[-2]["usage"].update({"input_tokens": 1000, "cache_read_input_tokens": 8000, "cache_creation_input_tokens": 3000})

    def handle(req):
        requests.append(json.loads(req.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="".join("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n" for event in raw_events))

    async def run():
        client = _build_chat_model("custom", "claude-sonnet-5", "test-key", "https://api.teamorouter.com/v1")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            client._async_client = AsyncAnthropic(api_key="test-key", base_url=client.anthropic_api_url, http_client=http)
            events = [event async for event in _astream_message_with_thought(client, history())]
        return next(event["message"] for event in events if event["type"] == "__usage__")

    if async_call:
        message = asyncio.run(run())
    else:
        client = _build_chat_model("custom", "claude-sonnet-5", "test-key", "https://api.teamorouter.com/v1")
        with httpx.Client(transport=httpx.MockTransport(handle)) as http:
            client._client = Anthropic(api_key="test-key", base_url=client.anthropic_api_url, http_client=http)
            chunks = list(client.stream(history()))
        message = chunks[0]
        for chunk in chunks[1:]:
            message += chunk
    assert requests[0]["stream"] is True
    assert markers(requests[0]) > 0
    assert message.usage_metadata["input_tokens"] == 12000
    assert message.usage_metadata["output_tokens"] == 2
    assert cache_usage_metadata(message) == (8000, 3000)
