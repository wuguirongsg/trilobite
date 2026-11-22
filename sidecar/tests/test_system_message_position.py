"""system 消息位置归一：本地 llama.cpp 模板硬性要求 system 在第一位。

背景：绑定项目后 ``_build_context_message`` 曾作为第二条 SystemMessage 追加，
而 llama.cpp 加载的 Qwen 模板第 84 行是
``{%- if not loop.first %}{{ raise_exception('System message must be at the beginning.') }}``，
于是每次绑定项目后的对话都直接 400（实测 system+system+user 必炸，与 tools 无关）。
"""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from tlb_agent.agents.research_agent import (
    _merge_into_system,
    _normalize_system_messages,
)


def test_merge_into_system_appends_to_existing_system():
    messages = [SystemMessage(content="主提示"), HumanMessage(content="你好")]

    _merge_into_system(messages, "项目上下文")

    assert len(messages) == 2
    assert isinstance(messages[0], SystemMessage)
    assert messages[0].content == "主提示\n\n项目上下文"
    assert isinstance(messages[1], HumanMessage)


def test_merge_into_system_inserts_when_absent():
    messages = [HumanMessage(content="你好")]

    _merge_into_system(messages, "项目上下文")

    assert isinstance(messages[0], SystemMessage)
    assert messages[0].content == "项目上下文"
    assert len(messages) == 2


def test_merge_into_system_ignores_empty_text():
    messages = [SystemMessage(content="主提示")]

    _merge_into_system(messages, "")

    assert messages[0].content == "主提示"


def test_normalize_folds_second_system_into_first():
    messages = [
        SystemMessage(content="主提示"),
        SystemMessage(content="项目上下文"),
        HumanMessage(content="你看一下这个项目"),
    ]

    normalized = _normalize_system_messages(messages)

    assert len(normalized) == 2
    assert isinstance(normalized[0], SystemMessage)
    assert normalized[0].content == "主提示\n\n项目上下文"
    assert isinstance(normalized[1], HumanMessage)


def test_normalize_folds_mid_conversation_system():
    messages = [
        SystemMessage(content="主提示"),
        HumanMessage(content="第一问"),
        AIMessage(content="第一答"),
        SystemMessage(content="切换后的项目上下文"),
        HumanMessage(content="第二问"),
    ]

    normalized = _normalize_system_messages(messages)

    assert [type(m) for m in normalized] == [
        SystemMessage,
        HumanMessage,
        AIMessage,
        HumanMessage,
    ]
    assert "切换后的项目上下文" in normalized[0].content
    assert normalized[-1].content == "第二问"


def test_normalize_is_noop_for_single_system():
    messages = [SystemMessage(content="主提示"), HumanMessage(content="你好")]

    assert _normalize_system_messages(messages) is messages


def test_normalize_handles_system_only():
    messages = [SystemMessage(content="主提示")]

    assert _normalize_system_messages(messages) is messages
