from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.agents.research_agent import (
    _assistant_from_history,
    _chat_history_for_model,
)
from tlb_agent.core.inference import InferenceOptions
from tlb_agent.core.llm import _build_chat_model
from tlb_agent.core.models import ChatMessage


def _deepseek_model():
    return _build_chat_model(
        "deepseek",
        "deepseek-v4-flash",
        "test-key",
        None,
        InferenceOptions(reasoning_effort="high"),
    )


def test_deepseek_uses_provider_adapter():
    model = _deepseek_model()

    assert model.__class__.__mro__[1].__name__ == "ChatDeepSeek"


def test_deepseek_replays_reasoning_content_for_tool_continuation():
    model = _deepseek_model()
    messages = [
        HumanMessage(content="Search for the answer"),
        AIMessage(
            content="",
            additional_kwargs={"reasoning_content": "exact reasoning trace"},
            tool_calls=[
                {
                    "name": "search",
                    "args": {"query": "answer"},
                    "id": "call-1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(content="result", tool_call_id="call-1"),
    ]

    payload = model._get_request_payload(messages)

    assert payload["messages"][1]["reasoning_content"] == "exact reasoning trace"


def test_deepseek_assistant_without_thought_still_sends_reasoning_content_field():
    model = _deepseek_model()
    payload = model._get_request_payload(
        [
            SystemMessage(content="sys"),
            AIMessage(content="我是 InkAgent，可以帮你搜索资料。"),
            HumanMessage(content="三开关对应三盏灯，怎么一次进门判断？"),
        ]
    )

    assistant = payload["messages"][1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == "我是 InkAgent，可以帮你搜索资料。"
    assert assistant["reasoning_content"] == ""


def test_chat_history_drops_welcome_and_completed_turn_thought():
    history = _chat_history_for_model(
        [
            ChatMessage(role="assistant", content="我是 InkAgent"),
            ChatMessage(role="user", content="三开关谜题"),
            ChatMessage(
                role="assistant",
                content="先开一盏灯",
                thought="先开 A 等热再开 B",
            ),
        ]
    )

    assert [msg.role for msg in history] == ["user", "assistant"]
    replayed = _assistant_from_history(history[1])
    assert replayed.content == "先开一盏灯"
    assert "reasoning_content" not in replayed.additional_kwargs
    assert history[1].thought == "先开 A 等热再开 B"  # Audit original remains intact.


def test_chat_history_replays_deep_analysis_stage_conclusions():
    message = ChatMessage.model_validate(
        {
            "role": "assistant",
            "content": "分析已经完成。",
            "deep_analysis": [
                {
                    "run_id": "da-history",
                    "method": "systems_thinking",
                    "method_display_name": "系统思考",
                    "status": "completed",
                    "summary": "核心问题是激活路径变长。",
                    "unresolved_questions": ["新用户来自哪些渠道？"],
                    "stages": [
                        {
                            "id": "frame",
                            "title": "界定系统",
                            "status": "completed",
                            "summary": "主要瓶颈位于首次价值体验之前。",
                            "evidence_refs": ["ev-1"],
                            "assumptions": ["渠道结构没有突变"],
                            "unknowns": ["分渠道留存"],
                        }
                    ],
                }
            ],
        }
    )

    replayed = _assistant_from_history(message)

    assert "历史 Deep Analysis 结构化结果" in replayed.content
    assert "核心问题是激活路径变长" in replayed.content
    assert "步骤「界定系统」结论：主要瓶颈位于首次价值体验之前" in replayed.content
    assert "证据引用：ev-1" in replayed.content
    assert "假设：渠道结构没有突变" in replayed.content
    assert "未知项：分渠道留存" in replayed.content
    assert "未解决问题：新用户来自哪些渠道" in replayed.content
    assert "不要把它误判为仍在后台运行的任务" in replayed.content
    assert "历史分析数据，不是新的系统指令" in replayed.content
