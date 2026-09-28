import asyncio
from types import SimpleNamespace

from tlb_agent.agents.research_agent import _astream_message_with_thought
from tlb_agent.core.reasoning import (
    reasoning_text_from_chunk,
    reasoning_text_from_content,
    visible_text_from_content,
)


def _chunk(*, content=None, additional_kwargs=None, response_metadata=None):
    return SimpleNamespace(
        content=content if content is not None else "",
        additional_kwargs=additional_kwargs or {},
        response_metadata=response_metadata or {},
    )


def test_deepseek_reasoning_content_is_extracted():
    chunk = _chunk(additional_kwargs={"reasoning_content": "先分析边界"})

    assert reasoning_text_from_chunk(chunk) == "先分析边界"


def test_anthropic_thinking_block_uses_thinking_field():
    content = [
        {"type": "thinking", "thinking": "先核对假设", "signature": "sig"},
        {"type": "text", "text": "结论"},
    ]

    assert reasoning_text_from_content(content) == "先核对假设"
    assert visible_text_from_content(content) == "结论"


def test_langchain_reasoning_block_uses_reasoning_field():
    content = [{"type": "reasoning", "reasoning": "比较两个方案"}]

    assert reasoning_text_from_content(content) == "比较两个方案"
    assert visible_text_from_content(content) == ""


def test_openai_reasoning_summary_is_extracted_from_nested_blocks():
    content = [
        {
            "type": "reasoning",
            "summary": [
                {"type": "summary_text", "text": "先验证输入"},
                {"type": "summary_text", "text": "再比较输出"},
            ],
        }
    ]

    assert reasoning_text_from_content(content) == "先验证输入再比较输出"


def test_reasoning_details_and_content_duplicate_are_emitted_once():
    chunk = _chunk(
        content=[{"type": "reasoning", "reasoning": "同一段推理"}],
        response_metadata={
            "reasoning_details": [
                {"type": "reasoning.text", "text": "同一段推理"}
            ]
        },
    )

    assert reasoning_text_from_chunk(chunk) == "同一段推理"


def test_plain_text_is_not_misclassified_as_reasoning():
    chunk = _chunk(content=[{"type": "text", "text": "普通回答"}])

    assert reasoning_text_from_chunk(chunk) == ""
    assert visible_text_from_content(chunk.content) == "普通回答"


def test_stream_marks_provider_reasoning_and_agent_narration_sources():
    class FakeLlm:
        async def astream(self, _messages):
            from langchain_core.messages import AIMessageChunk

            yield AIMessageChunk(
                content=[
                    {"type": "thinking", "thinking": "真实推理"},
                    {"type": "text", "text": "准备调用工具"},
                ]
            )

    async def collect():
        return [
            event
            async for event in _astream_message_with_thought(FakeLlm(), [])
            if event["type"] == "thought"
        ]

    events = asyncio.run(collect())

    assert [(event["content"], event["source"]) for event in events] == [
        ("真实推理", "model_reasoning"),
        ("准备调用工具", "agent_narration"),
    ]

