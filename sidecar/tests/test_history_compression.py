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


def test_token_budget_triggers_compression_before_message_limit():
    messages = history()[:15]
    messages[4] = AIMessage(content="证" * agent._FALLBACK_HISTORY_TOKENS)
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
    messages[3] = HumanMessage(content="证" * agent._FALLBACK_HISTORY_TOKENS)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="Earlier findings")

    compressed, changed = asyncio.run(agent._maybe_compress(messages, llm))

    assert changed
    calls = {c["id"] for m in compressed if isinstance(m, AIMessage) for c in m.tool_calls}
    results = {m.tool_call_id for m in compressed if isinstance(m, ToolMessage)}
    assert calls == results == {"c0", "c1", "c2"}
    assert compressed[-2:] == messages[-2:]


def test_large_window_does_not_summarize_small_history_just_for_message_count():
    llm = AsyncMock()
    messages = history()
    result, changed = asyncio.run(agent._maybe_compress(messages, llm, 1_048_576))
    assert not changed
    assert result is messages
    llm.ainvoke.assert_not_awaited()


@pytest.mark.parametrize("extra", ["reasoning", "schema", "arguments"])
def test_full_prompt_budget_triggers_summary_when_visible_history_is_short(extra):
    from langchain_core.tools import StructuredTool

    messages = history()[:21]
    tools = []
    if extra == "reasoning":
        messages[8] = AIMessage(content="重要发现", additional_kwargs={"reasoning_content": "证" * 25_000})
    elif extra == "schema":
        tools = [StructuredTool.from_function(lambda: "ok", name="big", description="述" * 25_000)]
    else:
        messages[8:9] = [
            AIMessage(content="", tool_calls=[{"id": "c1", "name": "write_file",
                                              "args": {"content": "字" * 25_000}}]),
            ToolMessage(content="已写入", tool_call_id="c1"),
        ]
    current = HumanMessage(content="当前问题")
    messages.append(current)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="旧发现")

    result, changed = asyncio.run(agent._maybe_compress(messages, llm, 32_768, tools))

    assert changed
    assert any(m is current for m in result)
    assert any("[历史摘要" in str(m.content) for m in result)
    assert llm.ainvoke.await_count >= 1


def test_current_request_and_later_hints_survive_long_tool_turn_summary():
    current = HumanMessage(content="用户真正的要求")
    hint = HumanMessage(content="运行时提示：继续核验")
    messages = [SystemMessage(content="rules"), HumanMessage(content="初始"),
                AIMessage(content="初始答复"), current, hint]
    for i in range(10):
        messages += [
            AIMessage(content="", tool_calls=[{"id": str(i), "name": "read_file", "args": {}}]),
            ToolMessage(content="证" * 3_000, tool_call_id=str(i)),
        ]
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content="早期文件已读，保留后续核验")
    result, changed = asyncio.run(agent._maybe_compress(messages, llm, 32_768, current_user=current))
    assert changed
    assert any(m is current for m in result)
    assert any(m is hint for m in result)
    assert result[-2:] == messages[-2:]  # Keep latest complete batch; shrink oversized tail.
    calls = {c["id"] for m in result if isinstance(m, AIMessage) for c in m.tool_calls}
    results = {m.tool_call_id for m in result if isinstance(m, ToolMessage)}
    assert calls == results
    assert "0" not in calls  # Older tools in the current turn can be summarized.
    assert "9" in calls


@pytest.mark.parametrize("response", ["", " " * 10, "字" * 100_000])
def test_empty_or_larger_summary_does_not_replace_history(response):
    messages = history()
    snapshot = copy.deepcopy(messages)
    llm = AsyncMock()
    llm.ainvoke.return_value = AIMessage(content=response)
    result, changed = asyncio.run(agent._maybe_compress(messages, llm))
    assert not changed
    assert result is messages
    assert messages == snapshot


def test_summary_failure_logs_safe_diagnostic_without_history_or_exception_text(caplog):
    llm = AsyncMock()
    llm.ainvoke.side_effect = RuntimeError("SECRET_CREDENTIAL_IN_PROVIDER_ERROR")
    result, changed = asyncio.run(agent._maybe_compress(history(), llm))
    assert not changed
    assert "history compression failed (RuntimeError)" in caplog.text
    assert "SECRET_CREDENTIAL" not in caplog.text
