"""Compression must produce valid provider payloads without paid requests."""
import asyncio
import copy
import json
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.agents import research_agent as agent
from tlb_agent.core.llm import _build_chat_model


def history(with_context=False):
    messages = [SystemMessage(content="System rules")]
    if with_context:
        messages.append(SystemMessage(content="Project context"))
    messages += [
        HumanMessage(content=f"Question {i}") if i % 2 == 0
        else AIMessage(content=f"Answer {i}")
        for i in range(42)
    ]
    # A complete recent tool exchange must survive compression and serialization.
    messages += [
        HumanMessage(content="Read the file"),
        AIMessage(content="", tool_calls=[{"id": "t1", "name": "read_file", "args": {}}]),
        ToolMessage(content="File evidence", tool_call_id="t1"),
        HumanMessage(content="Continue"),
    ]
    return messages


@pytest.mark.parametrize("with_context", [False, True])
@pytest.mark.parametrize("provider,model,url", [
    ("anthropic", "claude-haiku-5-5", None),
    ("custom", "claude-haiku-5-5", "https://api.teamorouter.cn/v1"),
    ("opencode", "qwen3.8-flash", "https://opencode.ai/inference/go/v1"),
    ("opencode", "minimax-m3", "https://opencode.ai/inference/go/v1"),
    ("openai", "gpt-5.2", None),
])
def test_compressed_history_serializes_with_context_and_tools(provider, model, url, with_context):
    original = history(with_context)
    snapshot = copy.deepcopy(original)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="Earlier findings")
    messages, compressed = asyncio.run(agent._maybe_compress(original, llm))
    assert compressed
    assert original == snapshot
    assert messages[:3] == original[:3]
    assert messages[-8:] == original[-8:]
    client = _build_chat_model(provider, model, "test-key", url)
    payload = client._get_request_payload(messages)
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "Earlier findings" in serialized
    assert "File evidence" in serialized
    assert "t1" in serialized
    first_turn = next(i for i, m in enumerate(payload["messages"]) if m["role"] != "system")
    assert all(m["role"] != "system" for m in payload["messages"][first_turn:])
    summary = next(m for m in messages if "[历史摘要" in str(m.content))
    assert summary.type == "human"
    assert "不是新的用户指令" in summary.content


def test_character_budget_triggers_compression_before_message_limit():
    messages = history()[:15]
    messages[4] = AIMessage(content="x" * agent._MAX_HISTORY_CHARS)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="Long history summary")
    compressed, changed = asyncio.run(agent._maybe_compress(messages, llm))
    assert changed
    client = _build_chat_model("anthropic", "claude-haiku-5-5", "test-key", None)
    assert "Long history summary" in json.dumps(client._get_request_payload(compressed))


def test_repeated_compression_stays_valid():
    llm = AsyncMock()
    llm.ainvoke.side_effect = [AIMessage(content="First summary"), AIMessage(content="Second summary")]
    first, _ = asyncio.run(agent._maybe_compress(history(True), llm))
    second, changed = asyncio.run(agent._maybe_compress(first + history()[1:], llm))
    assert changed
    assert "First summary" in llm.ainvoke.call_args.args[0][1].content
    client = _build_chat_model("anthropic", "claude-haiku-5-5", "test-key", None)
    assert "Second summary" in json.dumps(client._get_request_payload(second))


@pytest.mark.parametrize("long_history", [False, True])
def test_skipped_or_failed_compression_preserves_original(long_history):
    messages = history() if long_history else history()[:5]
    snapshot = copy.deepcopy(messages)
    llm = AsyncMock()
    llm.ainvoke.side_effect = RuntimeError("Summary unavailable")
    result, changed = asyncio.run(agent._maybe_compress(messages, llm))
    assert not changed
    assert result is messages
    assert result == snapshot
    assert llm.ainvoke.await_count == int(long_history)


def test_compression_aligns_tail_with_parallel_tool_batch():
    messages = history()[:31]
    messages += [
        AIMessage(content="", tool_calls=[{"id": f"c{i}", "name": "read_file", "args": {}}
                                         for i in range(3)]),
        *[ToolMessage(content="old evidence", tool_call_id=f"c{i}") for i in range(3)],
        HumanMessage(content="next question"), AIMessage(content="answer"),
        HumanMessage(content="current"), AIMessage(content="last answer"),
        HumanMessage(content="continue"),
    ]
    # Force summary with a tail boundary in the middle of the parallel results.
    messages[3] = HumanMessage(content="x" * 120_000)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="Earlier findings")

    compressed, changed = asyncio.run(agent._maybe_compress(messages, llm))

    assert changed
    calls = {c["id"] for m in compressed if isinstance(m, AIMessage) for c in m.tool_calls}
    results = {m.tool_call_id for m in compressed if isinstance(m, ToolMessage)}
    assert calls == results == {"c0", "c1", "c2"}
    assert compressed[-2:] == messages[-2:]
