"""Cross-turn capability/evidence and acknowledgement boundaries."""
import asyncio
import json
import time

from langchain_core.messages import AIMessageChunk, ToolMessage

from test_voice_react import Model, call, messages, setup
from tlb_agent.voice import react, read_tools
from tlb_agent.voice.tool_tasks import QueryScope


def test_tool_only_reply_acknowledges_once_before_any_execution(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        spoken = []
        class Speech:
            async def speak(self, text, identity, **kwargs):
                assert not service.trace_dialogue(req.request_id)
                spoken.append((text, identity, kwargs))
                return {"playback_completed": True}
        service.speech_replies[req.request_id] = Speech()
        async def planner(history):
            if not any(isinstance(m, ToolMessage) for m in history):
                yield call("calculator", {"expression": "2+3"}, "calc")
            else:
                yield AIMessageChunk(content="答案是五。")
        await consume(req, service, Model(planner))
        assert len(spoken) == 1 and "核对计算" in spoken[0][0]
        assert spoken[0][2] == {"kind": "status"}
        assert service.trace_dialogue(req.request_id)[0]["name"] == "calculator"
        await service.shutdown()
    asyncio.run(exercise())


def test_failed_acknowledgement_does_not_start_tools(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        class Speech:
            async def speak(self, *_args, **_kwargs):
                return {"playback_completed": False}
        service.speech_replies[req.request_id] = Speech()
        async def planner(_):
            yield call("calculator", {"expression": "2+3"}, "calc")
        await consume(req, service, Model(planner))
        assert not service.trace_dialogue(req.request_id)
        assert not service.tool_tasks.sessions[req.session_id].jobs
        await service.shutdown()
    asyncio.run(exercise())


def test_plain_chat_does_not_get_an_extra_acknowledgement(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        class Speech:
            async def speak(self, *_args, **_kwargs):
                raise AssertionError("plain chat should answer directly")
        service.speech_replies[req.request_id] = Speech()
        async def planner(_): yield AIMessageChunk(content="你好，今天想聊什么？")
        parts = await consume(req, service, Model(planner))
        assert "".join(p.text for p in parts) == "你好，今天想聊什么？"
        await service.shutdown()
    asyncio.run(exercise())


def test_model_opening_is_not_duplicated_and_upstream_context_survives(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        class Speech:
            async def speak(self, *_args, **_kwargs):
                raise AssertionError("model already acknowledged the request")
        service.speech_replies[req.request_id] = Speech()
        async def planner(history):
            assert "ATTACHMENT-CONTEXT" in history[0].content
            if not any(isinstance(m, ToolMessage) for m in history):
                yield AIMessageChunk(content="好，我先核对计算。")
                yield call("calculator", {"expression": "2+3"}, "calc")
            else:
                yield AIMessageChunk(content="答案是五。")
        history = messages()
        history[0].content = "ATTACHMENT-CONTEXT"
        text = "".join([f.text async for f in react.react_text(req, service, Model(planner), history)])
        assert text.count("好，我先核对计算。") == 1
        await service.shutdown()
    asyncio.run(exercise())


def test_app_and_file_tools_coexist_and_resume_without_loading_again(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        async def planner(history):
            receipts = [m for m in history if isinstance(m, ToolMessage)]
            if len(receipts) < 2:
                yield call("load_tool_pack", {"pack": "app" if not receipts else "files"}, str(len(receipts)))
            else:
                yield AIMessageChunk(content="就绪。")
        model = Model(planner)
        await consume(req, service, model)
        assert {"open_workspace_file", "document_control", "read_pptx", "read_file"} <= {
            s["function"]["name"] for s in model.schemas}
        assert len(model.schemas) <= 40
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "next", 2)
        next_req = req.model_copy(update={"request_id": "next", "turn_revision": 2})
        async def continuing(_): yield AIMessageChunk(content="继续。")
        model = Model(continuing)
        await consume(next_req, service, model)
        assert {"document_control", "read_file"} <= {s["function"]["name"] for s in model.schemas}
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "other", 3)
        other = next_req.model_copy(update={"request_id": "other", "turn_revision": 3, "thread_id": "other-thread"})
        model = Model(continuing)
        await consume(other, service, model)
        assert "document_control" not in {s["function"]["name"] for s in model.schemas}
        await service.shutdown()
    asyncio.run(exercise())


def test_file_evidence_metadata_and_open_receipt_survive_reads_and_body_expiry(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        manager = service.tool_tasks
        session = manager.sessions[req.session_id]
        async def result():
            return json.dumps({"ok": True, "data": {"path": "deck.script.md", "content": "PRIVATE-CONTENT",
                "content_hash": "hash", "next_line": None}})
        for index in range(10):
            manager.submit(req.session_id, req.window_id, req.request_id, req.turn_revision, str(index),
                session.scope, result, tool_name="open_workspace_file" if index == 0 else "read_file",
                scope_sensitive=index > 0, arguments={"path": "deck.script.md", "offset": index + 1})
        await asyncio.gather(*(job.worker for job in session.jobs.values()))
        for job in session.jobs.values(): job.finished_at = time.time() - 121
        receipts = await read_tools.VoiceReadTools(req, service).receipts()
        assert any(r["tool_name"] == "open_workspace_file" for r in receipts)
        read = next(r for r in receipts if r["tool_name"] == "read_file")
        assert read["arguments"]["path"] == "deck.script.md"
        assert read["content_metadata"]["content_chars"] == len("PRIVATE-CONTENT")
        assert read["content_metadata"]["next_line"] is None
        assert "PRIVATE-CONTENT" not in str(receipts)
        session.scope = QueryScope(revision=2, project_id="other")
        receipts = await read_tools.VoiceReadTools(req, service).receipts()
        assert all(not r["arguments"] and not r["content_metadata"] for r in receipts if r["tool_name"] == "read_file")
        await service.shutdown()
    asyncio.run(exercise())


async def consume(req, service, model):
    return [f async for f in react.react_text(req, service, model, messages())]
