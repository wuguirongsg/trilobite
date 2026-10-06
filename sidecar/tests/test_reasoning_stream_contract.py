import asyncio
import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage

from tlb_agent.agents.research_agent import (
    _astream_filtered_events,
    _astream_message_with_thought,
)
from tlb_agent.core.inference import InferenceOptions
from tlb_agent.core.llm import _build_chat_model
from tlb_agent.core.reasoning import reasoning_text_from_chunk

_FIXTURES = Path(__file__).parent / "fixtures" / "reasoning"


def _fixture(name: str) -> dict:
    return json.loads((_FIXTURES / name).read_text(encoding="utf-8"))


def _convert_raw_chat_chunk(provider: str, model: str, fixture: str):
    chat_model = _build_chat_model(
        provider,
        model,
        "test-key",
        "https://opencode.ai/zen/go/v1",
        InferenceOptions(reasoning_effort="high"),
        session_id="contract-session",
    )
    converted = chat_model._convert_chunk_to_generation_chunk(
        _fixture(fixture), AIMessageChunk, None
    )
    assert converted is not None
    return chat_model, converted.message


def test_raw_deepseek_chunk_preserves_reasoning_and_tool_call():
    model, chunk = _convert_raw_chat_chunk(
        "opencode",
        "deepseek-v4.1-flash",
        "deepseek_reasoning_tool_call.json",
    )

    assert reasoning_text_from_chunk(chunk) == "先确认项目文件，再调用读取工具。"
    assert chunk.tool_calls[0]["name"] == "read_file"
    assert chunk.tool_calls[0]["args"] == {"path": "README.md"}

    payload = model._get_request_payload(
        [
            HumanMessage(content="read it"),
            chunk,
        ]
    )
    assert payload["messages"][1]["reasoning_content"] == (
        "先确认项目文件，再调用读取工具。"
    )


def test_raw_openai_compatible_chunk_preserves_reasoning_and_visible_text():
    _, chunk = _convert_raw_chat_chunk(
        "opencode",
        "glm-5.3",
        "openai_compatible_reasoning.json",
    )

    assert reasoning_text_from_chunk(chunk) == "先比较当前配置与目标配置。"
    assert chunk.content == "准备检查依赖。"


@pytest.mark.parametrize(
    ("fixture", "reasoning", "visible"),
    [
        (
            "anthropic_thinking_chunk.json",
            "先验证工具结果是否完整。",
            "验证完成。",
        ),
        (
            "gemini_reasoning_chunk.json",
            "先检查约束，再生成答案。",
            "答案已生成。",
        ),
        (
            "openai_responses_summary_chunk.json",
            "先识别冲突。再选择最小修改。",
            "",
        ),
    ],
)
def test_structured_sdk_chunks_follow_canonical_contract(fixture, reasoning, visible):
    data = _fixture(fixture)
    chunk = AIMessageChunk(content=data["content"])

    assert reasoning_text_from_chunk(chunk) == reasoning
    from tlb_agent.core.reasoning import visible_text_from_content

    assert visible_text_from_content(chunk.content) == visible


def test_unknown_provider_fields_do_not_leak_into_reasoning():
    data = _fixture("unknown_reasoning_chunk.json")
    chunk = AIMessageChunk(
        content=data["content"],
        additional_kwargs=data["additional_kwargs"],
    )

    assert reasoning_text_from_chunk(chunk) == ""


def test_tool_selection_stream_keeps_reasoning_source_and_tool_call():
    _, chunk = _convert_raw_chat_chunk(
        "opencode",
        "deepseek-v4.1-flash",
        "deepseek_reasoning_tool_call.json",
    )

    class FakeLlm:
        async def astream(self, _messages):
            yield chunk

    async def collect():
        return [event async for event in _astream_message_with_thought(FakeLlm(), [])]

    events = asyncio.run(collect())
    thoughts = [event for event in events if event["type"] == "thought"]
    message = next(event["message"] for event in events if event["type"] == "__message__")

    assert thoughts == [
        {
            "type": "thought",
            "content": "先确认项目文件，再调用读取工具。",
            "source": "model_reasoning",
        }
    ]
    assert message.tool_calls[0]["name"] == "read_file"


def test_final_answer_stream_separates_reasoning_from_tokens():
    data = _fixture("anthropic_thinking_chunk.json")
    chunk = AIMessageChunk(content=data["content"])

    class FakeLlm:
        async def astream(self, _messages):
            yield chunk

    async def collect():
        return [event async for event in _astream_filtered_events(FakeLlm(), [])]

    events = asyncio.run(collect())

    assert [event["content"] for event in events if event["type"] == "thought"] == [
        "先验证工具结果是否完整。"
    ]
    assert [event["content"] for event in events if event["type"] == "token"] == [
        "验证完成。"
    ]


def test_reasoning_only_final_answer_does_not_become_result_text():
    class FakeLlm:
        async def astream(self, _messages):
            yield AIMessageChunk(
                content="",
                additional_kwargs={"reasoning_content": "Let me call read_file first."},
            )

    async def collect():
        return [event async for event in _astream_filtered_events(FakeLlm(), [])]

    events = asyncio.run(collect())
    assert [event["content"] for event in events if event["type"] == "thought"] == [
        "Let me call read_file first."
    ]
    assert [event["content"] for event in events if event["type"] == "token"] == [
        "模型未返回可展示的答复，请重试。"
    ]
