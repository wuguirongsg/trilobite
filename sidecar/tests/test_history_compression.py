"""裁掉老回合之后，请求仍必须是合法的 provider payload。

P3 起不再调模型写摘要：台账按回合记着「用户要什么 → 结论是什么」，它就是被删
回合的摘要。这里守的是结构约束——工具批次不切断、当前请求不丢、可被各 provider
序列化、原列表不被就地改。
"""
import copy
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.agents import research_agent as agent
from tlb_agent.core.llm import _build_chat_model

# 32K 窗口扣掉 8K 输出后按小窗口档位留一半 ≈ 12K token；一段 6 万字符的旧回答
# 足够把它撑破，用来稳定触发裁剪。
_TIGHT_WINDOW = 32_768


def history(with_context=False):
    messages = [SystemMessage(content="System rules")]
    if with_context:
        messages.append(SystemMessage(content="Project context"))
    messages += [
        HumanMessage(content=f"Question {i}") if i % 2 == 0
        else AIMessage(content=f"Answer {i}")
        for i in range(42)
    ]
    # A complete recent tool exchange must survive trimming and serialization.
    messages += [
        HumanMessage(content="Read the file"),
        AIMessage(content="", tool_calls=[{"id": "t1", "name": "read_file", "args": {}}]),
        ToolMessage(content="File evidence", tool_call_id="t1"),
        HumanMessage(content="Continue"),
    ]
    return messages


def _bloated(with_context=False):
    messages = history(with_context)
    messages[4] = AIMessage(content="旧发现" * 20_000)
    return messages


@pytest.mark.parametrize("with_context", [False, True])
@pytest.mark.parametrize("provider,model,url", [
    ("anthropic", "claude-haiku-5-5", None),
    ("custom", "claude-haiku-5-5", "https://api.teamorouter.cn/v1"),
    ("opencode", "qwen3.8-flash", "https://opencode.ai/inference/go/v1"),
    ("opencode", "minimax-m3", "https://opencode.ai/inference/go/v1"),
    ("openai", "gpt-5.2", None),
])
def test_trimmed_history_serializes_with_context_and_tools(provider, model, url, with_context):
    original = _bloated(with_context)
    snapshot = copy.deepcopy(original)

    messages, trimmed = agent._trim_old_exchanges(
        original, _TIGHT_WINDOW, ledger_injected=True,
    )

    assert trimmed > 0
    assert original == snapshot           # 不改动调用方的列表
    assert messages[0] is original[0]
    assert messages[-8:] == original[-8:]
    client = _build_chat_model(provider, model, "test-key", url)
    payload = client._get_request_payload(messages)
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "File evidence" in serialized
    assert "t1" in serialized
    first_turn = next(i for i, m in enumerate(payload["messages"]) if m["role"] != "system")
    assert all(m["role"] != "system" for m in payload["messages"][first_turn:])


def test_without_ledger_nothing_is_dropped():
    original = _bloated()
    snapshot = copy.deepcopy(original)

    messages, trimmed = agent._trim_old_exchanges(original, _TIGHT_WINDOW)

    assert trimmed == 0
    assert messages is original
    assert original == snapshot


def test_large_window_does_not_trim_small_history_for_message_count():
    messages = history()

    result, trimmed = agent._trim_old_exchanges(
        messages, 1_048_576, ledger_injected=True,
    )

    assert trimmed == 0
    assert result is messages


def test_repeated_trimming_stays_valid_and_is_idempotent():
    first, trimmed = agent._trim_old_exchanges(
        _bloated(True), _TIGHT_WINDOW, ledger_injected=True,
    )
    assert trimmed > 0

    second, again = agent._trim_old_exchanges(first, _TIGHT_WINDOW, ledger_injected=True)

    assert again == 0          # 已经进了预算，不再动
    assert second is first


def test_trim_aligns_tail_with_parallel_tool_batch():
    messages = history()[:31]
    messages += [
        AIMessage(content="", tool_calls=[{"id": f"c{i}", "name": "read_file", "args": {}}
                                         for i in range(3)]),
        *[ToolMessage(content="old evidence", tool_call_id=f"c{i}") for i in range(3)],
        HumanMessage(content="next question"), AIMessage(content="answer"),
        HumanMessage(content="current"), AIMessage(content="last answer"),
        HumanMessage(content="continue"),
    ]
    # Force trimming with a bulk older answer.
    messages[3] = HumanMessage(content="证" * 60_000)

    trimmed_messages, trimmed = agent._trim_old_exchanges(
        messages, _TIGHT_WINDOW, ledger_injected=True,
    )

    assert trimmed > 0
    calls = {c["id"] for m in trimmed_messages if isinstance(m, AIMessage) for c in m.tool_calls}
    results = {m.tool_call_id for m in trimmed_messages if isinstance(m, ToolMessage)}
    assert calls == results == {"c0", "c1", "c2"}
    assert trimmed_messages[-2:] == messages[-2:]


def test_current_request_and_later_hints_survive_trimming():
    current = HumanMessage(content="用户真正的要求")
    hint = HumanMessage(content="运行时提示：继续核验")
    messages = [SystemMessage(content="rules"), HumanMessage(content="初始"),
                AIMessage(content="初始答复"), current]
    for i in range(10):
        messages += [
            AIMessage(content="", tool_calls=[{"id": str(i), "name": "read_file", "args": {}}]),
            ToolMessage(content="证" * 3_000, tool_call_id=str(i)),
        ]
    messages.append(hint)

    result, trimmed = agent._trim_old_exchanges(
        messages, _TIGHT_WINDOW, current_user=current, ledger_injected=True,
    )

    assert trimmed > 0
    assert any(m is current for m in result)
    assert any(m is hint for m in result)
    calls = {c["id"] for m in result if isinstance(m, AIMessage) for c in m.tool_calls}
    results = {m.tool_call_id for m in result if isinstance(m, ToolMessage)}
    assert calls == results
