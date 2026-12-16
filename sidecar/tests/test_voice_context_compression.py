"""Window-triggered compression never replaces raw evidence on failure."""
import asyncio

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.context_usage import estimate_prompt_tokens
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import react
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.tool_context import VoiceToolContext
from tlb_agent.voice.read_tools import VOICE_CORE_TOOLS, tool_schemas
from tlb_agent.voice.task_routing import ROUTING_PROMPT


def setup_context(tmp_path, monkeypatch, *, ample=False):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    session = service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(request_id="turn", session_id="session", window_id="companion-control", turn_revision=1,
                          messages=[{"role": "user", "content": "接着做"}])
    context = session.tool_context = VoiceToolContext(react._SCOPED_EVIDENCE)
    session.tool_thread_id = req.session_id
    for n in range(10):
        context.append([{"name": "calculator", "args": {"expression": str(n)}, "id": str(n)}],
                       [{"ok": True, "result": f"SOURCE-{n}-" + "calculation evidence " * 700}])
    # Derive the fixture window from the actual prompt/schema overhead too;
    # adding permanent routing tools must not accidentally turn this failure-
    # preservation test into an insufficient-context-window test.
    raw_tokens = estimate_prompt_tokens(
        [SystemMessage(content=react.TOOL_PROMPT + ROUTING_PROMPT), *context.model_messages()[0]],
        tool_schemas(names=VOICE_CORE_TOOLS | {"read_voice_tool_context"}))
    window = int(raw_tokens * (5 if ample else 1.3))
    monkeypatch.setattr(react, "resolve_context_window", lambda *a, **k: (window, "manual"))
    return service, session, req, context


@pytest.mark.parametrize("mode", ["success", "empty", "error", "tool_call"])
def test_compression_only_at_window_threshold_and_preserves_raw_records(tmp_path, monkeypatch, mode):
    async def run():
        service, session, req, context = setup_context(tmp_path, monkeypatch)
        raw = [(r.record_id, r.arguments, r.result) for r in context.records]

        class Model:
            compression_calls = 0
            def bind_tools(self, schemas, **kwargs):
                self.names = {s["function"]["name"] for s in schemas}
                return self

            async def astream(self, messages):
                if str(messages[0].content).startswith("为语音智能体压缩"):
                    self.compression_calls += 1
                    if mode == "error":
                        raise TimeoutError("fixture timeout")
                    if mode == "tool_call":
                        yield AIMessageChunk(content="", tool_calls=[{"name": "calculator", "args": {"expression": "1+1"}, "id": "not-executable"}])
                    else:
                        yield AIMessageChunk(content="Earlier evidence verified; continue checking." if mode == "success" else "")
                    return
                assert "read_voice_tool_context" in self.names
                if mode == "success":
                    assert any("较早工具历史摘要" in str(m.content) for m in messages)
                else:
                    results = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
                    assert set(str(n) for n in range(10)) <= results
                yield AIMessageChunk(content="继续完成。")

        model = Model()
        text = "".join([f.text async for f in react.react_text(req, service, model,
                        [SystemMessage(content=""), HumanMessage(content="接着做")])])
        assert text == "继续完成。"
        assert model.compression_calls == (2 if mode == "error" else 1)
        assert bool(context.summary) == (mode == "success")
        assert [(r.record_id, r.arguments, r.result) for r in context.records] == raw
        assert context.read(raw[0][0], "result", 0)["ok"]
        await service.shutdown()
    asyncio.run(run())


def test_no_compression_with_room_even_after_ten_batches(tmp_path, monkeypatch):
    async def run():
        service, _, req, context = setup_context(tmp_path, monkeypatch, ample=True)
        class Model:
            def bind_tools(self, *args, **kwargs): return self
            async def astream(self, messages):
                assert not str(messages[0].content).startswith("为语音智能体压缩")
                assert {m.tool_call_id for m in messages if isinstance(m, ToolMessage)} == set(str(n) for n in range(10))
                yield AIMessageChunk(content="继续完成。")
        text = "".join([f.text async for f in react.react_text(req, service, Model(),
                        [SystemMessage(content=""), HumanMessage(content="接着做")])])
        assert text == "继续完成。" and not context.summary
        await service.shutdown()
    asyncio.run(run())


def test_interrupt_during_compression_preserves_original_evidence(tmp_path, monkeypatch):
    async def run():
        service, _, req, context = setup_context(tmp_path, monkeypatch)
        raw = [r.result for r in context.records]
        entered = asyncio.Event()
        class Model:
            def bind_tools(self, *args, **kwargs): return self
            async def astream(self, messages):
                assert str(messages[0].content).startswith("为语音智能体压缩")
                entered.set()
                await asyncio.Future()
                yield AIMessageChunk(content="unreachable")
        async def consume():
            return [f async for f in react.react_text(req, service, Model(),
                        [SystemMessage(content=""), HumanMessage(content="接着做")])]
        task = asyncio.create_task(consume())
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not context.summary and [r.result for r in context.records] == raw
        await service.shutdown()
    asyncio.run(run())
