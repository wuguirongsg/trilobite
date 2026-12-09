"""Historical tool evidence must not become the answer target of a new turn."""
import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import react
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.tool_context import VoiceToolContext

OLD_TURN = "5b89ebe7-c17d-442c-b4cf-095750d999df"
NEW_TURN = "8cb75514-5915-43cb-892d-d00bb15c68aa"
OLD_INTENT = "操作Codex，打开一个新会话，问它它的智商是多少"
WEATHER = "你帮我查一下明天深圳天气怎么样吧？"
CORRECTION = "我没有问他，我是说问你，我是说你觉得你自己的智商是多少？"


@pytest.mark.parametrize("latest", [WEATHER, CORRECTION, "好了，不用说了。"])
def test_new_user_question_is_after_all_old_tool_evidence(tmp_path, monkeypatch, latest):
    async def exercise():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        session = service.tool_tasks.open("session", "companion-control")
        service.tool_tasks.begin_turn("session", "companion-control", NEW_TURN, 1)
        session.tool_thread_id = "thread"
        context = session.tool_context = VoiceToolContext(react._SCOPED_EVIDENCE)
        context.append([{"name": "mcp_desktop__refresh", "id": "old-result", "args": {"pid": 83690}}],
                       [{"ok": True, "origin_turn_id": OLD_TURN, "result": "Codex回答智商问题：没有可对应人类的智商分数"}])
        req = DialogueRequest(request_id=NEW_TURN, session_id="session", window_id="companion-control",
                              turn_revision=1, thread_id="thread", messages=[{"role": "user", "content": latest}])
        class Model:
            def bind_tools(self, *args, **kwargs): return self
            async def astream(self, messages):
                assert isinstance(messages[-1], HumanMessage), "旧工具回执不能排在最新用户问题之后"
                assert messages[-1].content == latest
                assert any(isinstance(m, ToolMessage) and m.tool_call_id == "old-result" for m in messages)
                assert sum(isinstance(m, HumanMessage) and m.content == latest for m in messages) == 1
                yield AIMessageChunk(content="收到当前问题。")
        inputs = [SystemMessage(content=""), HumanMessage(content=OLD_INTENT), AIMessage(content="任务已完成。"), HumanMessage(content=latest)]
        assert "".join([f.text async for f in react.react_text(req, service, Model(), inputs)]) == "收到当前问题。"
        assert len(context.records) == 1  # Fix ordering without deleting old evidence.
        await service.shutdown()
    asyncio.run(exercise())


def test_current_weather_tool_result_follows_current_question_while_old_codex_result_precedes_it(tmp_path, monkeypatch):
    async def exercise():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        session = service.tool_tasks.open("session", "companion-control")
        service.tool_tasks.begin_turn("session", "companion-control", NEW_TURN, 1)
        session.tool_thread_id = "thread"
        context = session.tool_context = VoiceToolContext(react._SCOPED_EVIDENCE)
        context.begin_turn(OLD_TURN, OLD_INTENT)
        context.append([{"name": "mcp_desktop__refresh", "id": "old-result", "args": {"pid": 83690}}],
                       [{"ok": True, "result": "Codex回答智商问题"}])
        queries = []
        async def invoke(self, name, args, call_id):
            assert name == "web_search"
            queries.append(args["query"])
            return {"ok": True, "result": "WEATHER-FIXTURE-RECEIPT"}
        monkeypatch.setattr(react.VoiceReadTools, "invoke", invoke)
        req = DialogueRequest(request_id=NEW_TURN, session_id="session", window_id="companion-control",
                              turn_revision=1, thread_id="thread", messages=[{"role": "user", "content": WEATHER}])
        class Model:
            def bind_tools(self, *args, **kwargs): return self
            async def astream(self, messages):
                latest = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
                old = next(i for i, m in enumerate(messages) if isinstance(m, ToolMessage) and m.tool_call_id == "old-result")
                assert old < latest and messages[latest].content == WEATHER
                if not queries:
                    assert latest == len(messages) - 1
                    yield AIMessageChunk(content="", tool_calls=[{"name": "web_search", "args": {"query": "明天深圳天气"}, "id": "weather", "type": "tool_call"}])
                else:
                    assert isinstance(messages[-1], ToolMessage) and messages[-1].tool_call_id == "weather"
                    assert "WEATHER-FIXTURE-RECEIPT" in messages[-1].content
                    yield AIMessageChunk(content="已按当前天气问题查询。")
        result = "".join([f.text async for f in react.react_text(req, service, Model(),
                            [SystemMessage(content=""), HumanMessage(content=WEATHER)])])
        assert result == "已按当前天气问题查询。" and queries == ["明天深圳天气"]
        assert [r.turn_id for r in context.records] == [OLD_TURN, NEW_TURN]
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("late_first", [True, False])
def test_late_old_result_stays_historical_even_if_appended_after_new_round_starts(late_first):
    context = VoiceToolContext(set())
    context.begin_turn(OLD_TURN, OLD_INTENT)
    context.begin_turn(NEW_TURN, WEATHER)
    late = ({"name": "mcp_desktop__refresh", "args": {"pid": 83690}, "id": "late-old"}, {"ok": True, "result": "OLD-CODEX"})
    current = ({"name": "web_search", "args": {"query": "深圳天气"}, "id": "current"}, {"ok": True, "result": "CURRENT-WEATHER"})
    for call, result, origin in ([(*late, OLD_TURN), (*current, NEW_TURN)] if late_first else [(*current, NEW_TURN), (*late, OLD_TURN)]):
        context.append([call], [result], turn_id=origin)
    messages, _, _ = context.assemble([SystemMessage(content=""), HumanMessage(content=WEATHER)],
                                      turn_id=NEW_TURN, scope_revision=1)
    latest = next(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    positions = {m.tool_call_id: i for i, m in enumerate(messages) if isinstance(m, ToolMessage)}
    assert positions["late-old"] < latest < positions["current"]
    assert any(OLD_TURN in str(m.content) and OLD_INTENT in str(m.content) for m in messages[:latest])
    assert messages[-1].tool_call_id == "current"


def test_restored_query_completion_keeps_origin_and_explicit_current_lookup_is_current():
    context = VoiceToolContext(set())
    context.begin_turn(OLD_TURN, OLD_INTENT)
    context.append([{"name": "read_file", "args": {"path": "old.txt"}, "id": "old-job-call"}],
                   [{"tool_task_id": "job", "status": "running"}])
    context.begin_turn(NEW_TURN, WEATHER)
    context.receipts([{"tool_task_id": "job", "origin_turn_id": OLD_TURN, "status": "succeeded", "result": "OLD-FILE-RECEIPT"}], "initial")
    context.receipts([{"tool_task_id": "restored", "origin_turn_id": OLD_TURN, "status": "succeeded", "result": "RESTORED-OLD"},
                      {"tool_task_id": "legacy", "status": "succeeded", "result": "UNKNOWN-ORIGIN"}], "initial")
    # An explicit lookup requested in the new turn is a genuinely new tool call.
    context.append([{"name": "query_status", "args": {"tool_task_id": "job"}, "id": "explicit-lookup"}],
                   [{"tool_task_id": "job", "origin_turn_id": OLD_TURN, "result": "OLD-FILE-RECEIPT"}], turn_id=NEW_TURN)
    messages, _, _ = context.assemble([SystemMessage(content=""), HumanMessage(content=WEATHER)], turn_id=NEW_TURN, scope_revision=1)
    latest = next(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    assert context.records[0].turn_id == OLD_TURN
    assert all("OLD-FILE-RECEIPT" not in str(m.content) or getattr(m, "tool_call_id", "") == "explicit-lookup" for m in messages[latest + 1:])
    assert messages[-1].tool_call_id == "explicit-lookup"
    assert "RESTORED-OLD" in str(messages[:latest]) and "UNKNOWN-ORIGIN" in str(messages[:latest])


def test_compressed_current_records_keep_readback_index_before_latest_question():
    context = VoiceToolContext(set())
    context.begin_turn(NEW_TURN, WEATHER)
    for n in range(10):
        context.append([{"name": "web_search", "args": {"query": str(n)}, "id": str(n)}],
                       [{"ok": True, "result": "evidence " * 1000}])
    _, through, signature = context.compression_input(40000)
    assert context.apply_summary("Earlier weather sources were checked; current query remains.", through, signature)
    messages, indexed, _ = context.assemble([SystemMessage(content=""), HumanMessage(content=WEATHER)],
                                           turn_id=NEW_TURN, scope_revision=1)
    latest = next(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    assert indexed
    for record_id, _ in signature:
        assert record_id in str(messages[:latest])
        assert context.read(record_id, "result", 0)["ok"]
    assert messages[-1].tool_call_id == "9"
