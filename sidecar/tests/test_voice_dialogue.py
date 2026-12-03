import asyncio
import base64
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import tlb_agent.voice.dialogue as module
import tlb_agent.voice.routes as routes
import tlb_agent.voice.service as service_module
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import DialogueRequest, TurnRequest, SessionRequest, QueryResultsRequest, QueryCancelRequest, PlaybackAck
from tlb_agent.voice.tool_tasks import QueryScope
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.models import VoiceError


@pytest.mark.parametrize("partial,recover", [(False, True), (False, False), (True, False)])
def test_tts_timeout_retries_only_before_audio_and_failure_is_recoverable(service, monkeypatch, partial, recover):
    calls = []
    async def astream(_messages): yield SimpleNamespace(content="第一步。")
    async def audio(*_args, **_kwargs):
        calls.append(1)
        if partial or recover and len(calls) == 2: yield b"\x01\x00"
        if not (recover and len(calls) == 2): raise VoiceError("timeout", "语音合成超时", 504)
    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
    monkeypatch.setattr(module, "synthesize_stream", audio)
    async def exercise():
        async with asyncio.timeout(2):
            events = [json.loads(event) async for event in module.encoded_reply(request(), service)]
        assert len(calls) == (1 if partial else 2)
        if recover:
            assert events[-1]["type"] == "done"
            assert len([e for e in events if e["type"] == "sentence"]) == 1
        else:
            assert events[-1]["type"] == "error" and events[-1]["recoverable"] is True
            assert not any(e["type"] in {"done", "sentence_end"} for e in events)
    asyncio.run(exercise())


async def first_speech(events):
    """跳过情绪快照（REQ-EMO-2）：它先于任何语音到达，但不是可朗读内容。

    这些用例测的是 TTS 时序（首句多快开播、客户端复用、超时重试），
    情绪事件不该混进它们的断言里；协议顺序本身由 http 用例与
    test_voice_dialogue_emotion 单独钉住。
    """
    while True:
        event = await anext(events)
        if event.get("type") != "emotion":
            return event


def request():
    return DialogueRequest(request_id="reply-1", window_id="companion-control",
                           messages=[{"role": "user", "content": "你好"}])


@pytest.fixture
def service(monkeypatch, tmp_path):
    settings = AgentSettings(tlb_voice_config='{"enabled":true}', tlb_voice_allowed=True,
                             tlb_voice_doubao_api_key="private", tlb_voice_session_token="voice-token",
                             tlb_app_data_dir=str(tmp_path))
    instance = VoiceService(settings)
    monkeypatch.setattr(service_module, "_service", instance)
    return instance


def test_audio_starts_before_llm_finishes_and_only_public_text_is_spoken(service, monkeypatch):
    async def exercise():
        allow_finish = asyncio.Event()
        closed = []
        async def astream(messages):
            assert "尚未连接" in messages[0].content
            yield SimpleNamespace(content=[{"type": "thinking", "thinking": "SECRET"}, {"type": "text", "text": "你好。"}])
            await allow_finish.wait()
            yield SimpleNamespace(content="有什么需要讨论的？")
        def get_llm(settings, inference, **kwargs):
            assert settings is service.settings
            assert inference.reasoning_effort == "none"
            return SimpleNamespace(astream=astream)
        monkeypatch.setattr(module, "get_llm", get_llm)
        async def audio(_key, _config, text, **_kwargs):
            assert "SECRET" not in text
            try:
                yield b"\x01\x00"
            finally:
                closed.append(text)
        monkeypatch.setattr(module, "synthesize_stream", audio)
        events = module.reply_events(request(), service)
        first = await first_speech(events)
        assert first["type"] == "sentence" and first["text"] == "你好。"
        pcm = await anext(events)
        assert pcm["type"] == "audio" and base64.b64decode(pcm["pcm"]) == b"\x01\x00"
        assert not allow_finish.is_set()
        allow_finish.set()
        rest = [event async for event in events]
        assert rest[-1]["type"] == "done"
        assert len([e for e in rest if e["type"] == "sentence"]) == 1
        assert closed == ["你好。", "有什么需要讨论的？"]
    asyncio.run(exercise())


def test_fragmented_formatting_is_cleaned_before_captions_and_tts_without_waiting_for_completion(service, monkeypatch):
    async def exercise():
        finish = asyncio.Event()
        async def astream(_messages):
            for text in ('*', '*你', '好', '**', '⭐⭐', '。'):
                yield SimpleNamespace(content=text)
            await finish.wait()
            yield SimpleNamespace(content='第二句正常。')
        monkeypatch.setattr(module, 'get_llm', lambda *_args, **_kwargs: SimpleNamespace(astream=astream))
        spoken = []
        async def audio(_key, _config, text, **_kwargs):
            spoken.append(text)
            yield b'\x01\x00'
        monkeypatch.setattr(module, 'synthesize_stream', audio)
        stream = module.reply_events(request(), service)
        first = await first_speech(stream)
        assert first['type'] == 'sentence' and first['text'] == '你好。'
        assert not finish.is_set()
        assert (await anext(stream))['type'] == 'audio'
        finish.set()
        events = [event async for event in stream]
        assert spoken == ['你好。', '第二句正常。']
        assert events[-1]['type'] == 'done'
    asyncio.run(exercise())


def test_decoration_only_phrase_never_reaches_tts_and_math_stays_intact(service, monkeypatch):
    async def exercise():
        async def astream(_messages):
            for text in ('***\n', '⭐' * 30 + '\n', '说明' * 11 + '2', '*', '3=6。'):
                yield SimpleNamespace(content=text)
        monkeypatch.setattr(module, 'get_llm', lambda *_args, **_kwargs: SimpleNamespace(astream=astream))
        spoken = []
        async def audio(_key, _config, text, **_kwargs):
            spoken.append(text)
            yield b'\x01\x00'
        monkeypatch.setattr(module, 'synthesize_stream', audio)
        events = [event async for event in module.reply_events(request(), service)]
        assert '2乘以3=6' in ''.join(spoken)
        assert all('*' not in text and '⭐' not in text for text in spoken)
        assert [event['text'] for event in events if event['type'] == 'sentence'] == spoken
        assert events[-1]['type'] == 'done'
    asyncio.run(exercise())


@pytest.mark.parametrize("stage", ["llm", "tts"])
def test_cancellation_closes_both_streams_including_blocked_workers(service, monkeypatch, stage):
    async def exercise():
        llm_closed, tts_closed, entered = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def astream(_messages):
            try:
                yield SimpleNamespace(content="第一句。")
                if stage == "llm":
                    entered.set()
                    await asyncio.Event().wait()
                else:
                    yield SimpleNamespace(content="后续。" * 100)
            finally:
                llm_closed.set()
        async def audio(*_args, **_kwargs):
            try:
                yield b"\x01\x00"
                if stage == "tts":
                    entered.set()
                    await asyncio.Event().wait()
            finally:
                tts_closed.set()
        monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
        monkeypatch.setattr(module, "synthesize_stream", audio)
        stream = module.reply_events(request(), service)
        while (await anext(stream))["type"] != "audio":
            pass
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.wait_for(stream.aclose(), 1)
        assert llm_closed.is_set() and tts_closed.is_set()
    asyncio.run(exercise())


def test_model_failure_does_not_hang_tts_waiting_for_sentence(service, monkeypatch, caplog):
    async def astream(_messages):
        raise RuntimeError("private-key-provider-body")
        yield
    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
    async def exercise():
        async with asyncio.timeout(1):
            events = [json.loads(event) async for event in module.encoded_reply(request(), service)]
        assert events[0]["type"] == "error"
        assert "private" not in str(events)
    asyncio.run(exercise())
    record = next(r for r in caplog.records if "Voice reply failed" in r.message)
    assert record.run_id == "reply-1"
    assert "RuntimeError" in record.message
    assert "private-key-provider-body" not in caplog.text


def test_dialogue_http_auth_stream_shape_and_lease_release(service, monkeypatch):
    async def astream(_messages):
        yield SimpleNamespace(content="你好。")
    async def audio(*_args, **_kwargs):
        yield b"\x01\x00"
        yield b"\x02\x00"
    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
    monkeypatch.setattr(module, "synthesize_stream", audio)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        assert client.post("/voice/dialogue", json=request().model_dump()).status_code == 401
        response = client.post("/voice/dialogue", json=request().model_dump(), headers={"Authorization": "Bearer voice-token"})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        events = [json.loads(line) for line in response.text.splitlines()]
        assert events[0]["type"] == "emotion", "情绪快照应先于语音到达"
        assert [e["type"] for e in events if e["type"] != "emotion"] == ["sentence", "audio", "audio", "sentence_end", "done"]
        assert not service.jobs
        service.jobs["other"] = object()
        assert client.post("/voice/dialogue", json=request().model_dump(), headers={"Authorization": "Bearer voice-token"}).status_code == 409


def test_sentence_split_bounds_and_history_contract():
    assert module.take_sentence("先看看，后半句") == ("", "先看看，后半句")
    assert module.take_sentence("你好。后续") == ("你好。", "后续")
    assert len(module.take_sentence("长" * 100)[0]) == 80
    assert len(module.take_sentence("长" * 100, first=True)[0]) == 24
    assert module.take_sentence("你好，接着回答", first=True) == ("你好，", "接着回答")
    assert module.take_sentence("尾句", final=True) == ("尾句", "")
    with pytest.raises(ValueError):
        DialogueRequest(request_id="r", window_id="main", messages=[{"role": "system", "content": "增权"}])


def test_stream_cancel_releases_reserved_job_and_closes_upstream(service, monkeypatch):
    async def exercise():
        closed = asyncio.Event()
        async def astream(_messages):
            try:
                yield SimpleNamespace(content="第一句。")
                await asyncio.Event().wait()
            finally:
                closed.set()
        async def audio(*_args, **_kwargs):
            yield b"\x01\x00"
        monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
        monkeypatch.setattr(module, "synthesize_stream", audio)
        response = await routes.dialogue(request())
        assert request().request_id in service.jobs
        stream = response.body_iterator
        head = json.loads(await anext(stream))
        if head["type"] == "emotion":
            head = json.loads(await anext(stream))
        assert head["type"] == "sentence"
        await routes.cancel(request())
        assert closed.is_set() and not service.jobs
        await stream.aclose()
    asyncio.run(exercise())


def test_first_short_phrase_starts_tts_before_full_sentence_and_reuses_client(service, monkeypatch):
    async def exercise():
        finish = asyncio.Event()
        clients = []
        phrase = "这" * 30
        async def astream(_messages):
            yield SimpleNamespace(content=phrase)
            await finish.wait()
            yield SimpleNamespace(content="。")
        async def audio(_key, _config, text, *, client):
            clients.append(client)
            yield b"\x01\x00"
        monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
        monkeypatch.setattr(module, "synthesize_stream", audio)
        events = module.reply_events(request(), service)
        first = await first_speech(events)
        assert first["type"] == "sentence" and first["text"] == phrase[:24]
        assert first["model_first_token_ms"] is not None
        audio_event = await anext(events)
        assert audio_event["type"] == "audio" and audio_event["tts_elapsed_ms"] >= 0
        assert not finish.is_set()
        finish.set()
        rest = [event async for event in events]
        assert rest[-1]["type"] == "done"
        assert len(clients) == 2 and clients[0] is clients[1] and clients[0].is_closed
    asyncio.run(exercise())


def test_disabling_background_narration_does_not_cancel_foreground_dialogue(service):
    async def exercise():
        task = asyncio.create_task(asyncio.sleep(60))
        service.jobs["foreground"] = task
        service.dialogue_jobs.add("foreground")
        service.control(True, False)
        assert not task.cancelling()
        service.control(False, False)
        assert task.cancelling()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(exercise())


def test_interrupting_response_preserves_query_and_next_turn_consumes_result(service, monkeypatch):
    async def exercise():
        manager = service.tool_tasks
        manager.open("session", "companion-control")
        started, finish, response_closed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        ids = []
        async def query():
            started.set()
            await finish.wait()
            return "query evidence"
        async def encoded(req, _service):
            try:
                if req.request_id == "reply-1":
                    ids.append(manager.submit(req.session_id, req.window_id, req.request_id,
                        req.turn_revision, "search", QueryScope(), query))
                    await manager.wait(req.session_id, req.window_id, ids[0])
                yield json.dumps({"type": "done", "request_id": req.request_id}) + "\n"
            finally:
                response_closed.set()
        monkeypatch.setattr(routes, "encoded_reply", encoded)
        req = request().model_copy(update={"session_id": "session", "turn_revision": 1})
        old_response = await routes.dialogue(req)
        await started.wait()
        await routes.interrupt(TurnRequest(request_id=req.request_id, window_id=req.window_id,
                                          session_id="session", turn_revision=2))
        assert response_closed.is_set()
        assert not service.jobs  # Query did not retain the synthesis lease.
        assert manager.snapshot("session", req.window_id, ids[0])["status"] == "running"
        # Already-buffered/late HTTP output cannot resume the invalidated turn.
        assert [chunk async for chunk in old_response.body_iterator] == []
        new_req = req.model_copy(update={"request_id": "reply-2", "turn_revision": 3})
        response = await routes.dialogue(new_req)
        assert [json.loads(chunk)["type"] async for chunk in response.body_iterator] == ["done"]
        finish.set()
        await manager.wait("session", req.window_id, ids[0])
        result = await routes.query_results(QueryResultsRequest(request_id="reply-2", window_id=req.window_id,
            session_id="session", turn_revision=3))
        assert result["events"][0]["result"] == "query evidence"
        assert result["events"][0]["origin_turn_id"] == "reply-1"
        await routes.close_session(SessionRequest(request_id="close", window_id=req.window_id, session_id="session"))
        assert not manager.sessions
    asyncio.run(exercise())


def test_interrupt_tombstone_rejects_late_request_and_does_not_cancel_new_answer(service, monkeypatch):
    async def exercise():
        manager = service.tool_tasks
        manager.open("session", "companion-control")
        req = request().model_copy(update={"session_id": "session", "turn_revision": 1})
        # Interrupt arrives before the corresponding dialogue POST.
        await routes.interrupt(TurnRequest(request_id="reply-1", window_id=req.window_id,
                                          session_id="session", turn_revision=2))
        with pytest.raises(routes.HTTPException) as error:
            await routes.dialogue(req)
        assert error.value.detail["code"] == "stale_turn"
        async def encoded(_req, _service):
            await asyncio.Event().wait()
            yield
        monkeypatch.setattr(routes, "encoded_reply", encoded)
        response = await routes.dialogue(req.model_copy(update={"request_id": "new", "turn_revision": 3}))
        new_worker = service.jobs["new"]
        await routes.interrupt(TurnRequest(request_id="reply-1", window_id=req.window_id,
                                          session_id="session", turn_revision=2))
        assert not new_worker.cancelling()
        await service.close_session("session", req.window_id)
        assert not service.jobs
        await response.body_iterator.aclose()
    asyncio.run(exercise())


def test_response_disconnect_and_explicit_query_cancel_have_separate_scopes(service, monkeypatch):
    async def exercise():
        manager = service.tool_tasks
        manager.open("session", "companion-control")
        started, cleaned = asyncio.Event(), asyncio.Event()
        ids = []
        async def query():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.set()
        async def encoded(req, _service):
            ids.append(manager.submit("session", req.window_id, req.request_id, 1, "read", QueryScope(), query))
            yield json.dumps({"type": "sentence", "request_id": req.request_id, "text": "查询中"}) + "\n"
            await asyncio.Event().wait()
        monkeypatch.setattr(routes, "encoded_reply", encoded)
        req = request().model_copy(update={"session_id": "session", "turn_revision": 1})
        response = await routes.dialogue(req)
        await anext(response.body_iterator)
        await started.wait()
        await response.body_iterator.aclose()
        assert not cleaned.is_set() and not service.jobs
        result = await routes.cancel_query(QueryCancelRequest(request_id="cancel-query", window_id=req.window_id,
                                            session_id="session", tool_task_id=ids[0]))
        assert result["status"] == "cancelled" and cleaned.is_set()
        await service.shutdown()
    asyncio.run(exercise())


def test_new_routes_require_token_and_scoped_session_not_client_selected_permissions(service):
    app = FastAPI()
    app.include_router(routes.router)
    body = {"request_id": "t", "window_id": "companion-control", "session_id": "unknown",
            "turn_revision": 1, "tool_task_id": "unknown"}
    with TestClient(app) as client:
        for path in ("/interrupt", "/queries/results", "/queries/cancel", "/session/close"):
            assert client.post("/voice" + path, json=body).status_code == 401
        for path in ("/interrupt", "/queries/results", "/queries/cancel"):
            response = client.post("/voice" + path, json=body, headers={"Authorization": "Bearer voice-token"})
            assert response.status_code == 409
        assert client.post("/voice/queries/submit", json=body,
                           headers={"Authorization": "Bearer voice-token"}).status_code == 404


def test_scoped_dialogue_events_carry_turn_and_session_identity(service, monkeypatch):
    async def events(req, _service):
        yield {"type": "done", "request_id": req.request_id}
    monkeypatch.setattr(module, "reply_events", events)
    async def exercise():
        req = request().model_copy(update={"session_id": "session", "turn_revision": 4})
        records = [json.loads(data) async for data in module.encoded_reply(req, service)]
        assert records[0]["session_id"] == "session" and records[0]["turn_revision"] == 4
    asyncio.run(exercise())


def test_simultaneous_interrupt_and_http_close_do_not_cancel_provider_cleanup_twice(service, monkeypatch):
    async def exercise():
        service.tool_tasks.open("session", "companion-control")
        cleaning, finish = asyncio.Event(), asyncio.Event()
        async def encoded(req, _service):
            try:
                yield json.dumps({"type": "sentence", "request_id": req.request_id}) + "\n"
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await finish.wait()
        monkeypatch.setattr(routes, "encoded_reply", encoded)
        req = request().model_copy(update={"session_id": "session", "turn_revision": 1})
        response = await routes.dialogue(req)
        await anext(response.body_iterator)
        worker = service.jobs[req.request_id]
        interrupted = asyncio.create_task(routes.interrupt(TurnRequest(request_id=req.request_id,
            window_id=req.window_id, session_id="session", turn_revision=2)))
        await cleaning.wait()
        closed = asyncio.create_task(response.body_iterator.aclose())
        await asyncio.sleep(0)
        assert worker.cancelling() == 1 and not worker.done()
        finish.set()
        await asyncio.gather(interrupted, closed)
        assert not service.jobs
        await service.shutdown()
    asyncio.run(exercise())


def test_scoped_tool_query_streams_status_audio_before_completion_then_final_evidence(service, monkeypatch):
    from langchain_core.messages import AIMessageChunk, ToolMessage
    from tlb_agent.voice import read_tools

    async def exercise():
        finish = asyncio.Event()
        spoken = []
        async def worker(*_args):
            await finish.wait()
            return '{"ok":true,"data":{"results":["verified evidence"]}}'
        monkeypatch.setattr(read_tools, "run_worker", worker)
        class Model:
            def bind_tools(self, *_args, **_kwargs):
                return self
            async def astream(self, messages):
                tools = [m for m in messages if isinstance(m, ToolMessage)]
                if not tools:
                    yield AIMessageChunk(content="", tool_calls=[{"name": "web_search", "args": {"query": "topic"}, "id": "search", "type": "tool_call"}])
                else:
                    result = json.loads(tools[-1].content)
                    assert result["status"] == "succeeded" and "verified evidence" in result["result"]
                    yield AIMessageChunk(content="查到了，结果有依据。")
        async def audio(_key, _config, text, **_kwargs):
            spoken.append(text)
            yield b"\x01\x00"
        monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: Model())
        monkeypatch.setattr(module, "synthesize_stream", audio)
        service.tool_tasks.open("session", "companion-control")
        req = request().model_copy(update={"session_id": "session", "turn_revision": 1})
        response = await routes.dialogue(req)
        events = []
        async for line in response.body_iterator:
            event = json.loads(line)
            events.append(event)
            if event["type"] == "audio" and event["kind"] == "status" and not finish.is_set():
                assert not finish.is_set()
                finish.set()
            if event["type"] == "sentence_end" and event.get("playback_id"):
                await routes.playback_ack(PlaybackAck(request_id=req.request_id, window_id=req.window_id,
                    session_id=req.session_id, turn_revision=req.turn_revision,
                    playback_id=event["playback_id"], playback_completed=True))
        assert events[-1]["type"] == "done"
        assert any(e["type"] == "audio" and e["kind"] == "answer" for e in events)
        assert all(e["session_id"] == "session" and e["turn_revision"] == 1 for e in events)
        assert "检索资料" in "".join(spoken) and "有依据" in "".join(spoken)
        assert "verified evidence" not in "".join(spoken) and "tool_task_id" not in "".join(spoken)
        assert not service.jobs
        await service.shutdown()
    asyncio.run(exercise())


def test_b_notification_uses_server_evidence_without_react_or_model(service, monkeypatch):
    from tlb_agent.core.companion_messages import CompanionMessageStore
    from tlb_agent.voice.b_bridge import VoiceBBridge
    from tlb_agent.voice.models import BNotificationAck
    async def exercise():
        bridge = VoiceBBridge(service.tool_tasks.journal.parent / "b-test.db",
                              CompanionMessageStore(service.tool_tasks.journal.parent / "b-ledger.db"))
        service._b_bridge = bridge
        service.tool_tasks.open("b-session", "companion-control")
        with bridge.connect() as db:
            db.execute("INSERT INTO delegations VALUES(?,?,?,?,?)", ("handle", "companion:b:voice:test", "p1", "查日志", 1))
        bridge.subscribe("b-session", "handle", new=True)
        message = bridge.store.append_agent(conversation_id="companion:b:voice:test", task_id=None,
            channel="user_b", sender="agent_b", kind="reply", content="日志检查完毕。", idempotency_key="reply")
        monkeypatch.setattr(module, "get_llm", lambda *a, **k: pytest.fail("notification must not start a model or tool loop"))
        spoken = []
        async def audio(_key, _config, text, **_kwargs):
            spoken.append(text)
            yield b"\x01\x00"
        monkeypatch.setattr(module, "synthesize_stream", audio)
        req = DialogueRequest(request_id="notice-turn", window_id="companion-control", session_id="b-session", turn_revision=1,
                              notification_id=message["message_id"], messages=[{"role": "user", "content": "占位"}])
        response = await routes.dialogue(req)
        events = [json.loads(line) async for line in response.body_iterator]
        assert events[-1]["type"] == "done" and "日志检查完毕" in "".join(spoken)
        assert bridge.events("b-session")  # server generation is not playback ack
        await routes.b_notification_ack(BNotificationAck(request_id="ack", window_id="companion-control", session_id="b-session", notification_id=message["message_id"]))
        assert not bridge.events("b-session")
        await service.close_session("b-session", "companion-control")
    asyncio.run(exercise())


def test_user_attachment_is_injected_once_for_the_current_turn(service, monkeypatch, tmp_path):
    """用户发来的文件要在这一轮的模型输入里（REQ-COMP-ATTACH），而不是界面上加了个图标。"""
    note = tmp_path / "预算.txt"
    note.write_text("预算 120 万", encoding="utf-8")
    seen = []

    async def astream(messages):
        seen.append(list(messages))
        yield SimpleNamespace(content="预算是一百二十万。")

    async def audio(_key, _config, _text, **_kwargs):
        yield b"\x01\x00"

    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
    monkeypatch.setattr(module, "synthesize_stream", audio)
    req = DialogueRequest(
        request_id="attach-turn", window_id="companion-control",
        messages=[{"role": "user", "content": "预算多少", "attachments": [
            {"path": str(note), "name": "预算.txt", "mime_type": "text/plain"}]}],
    )

    async def exercise():
        async with asyncio.timeout(3):
            events = [json.loads(event) async for event in module.encoded_reply(req, service)]
        assert events[-1]["type"] == "done"
        await service.shutdown()

    asyncio.run(exercise())
    assert seen, "本轮没有发起模型调用"
    turn = seen[0]
    # 附件内容只出现一次（历史轮次不再重读），进的是系统消息，
    # 并且贴在用户这句话前面——它是这句的上下文，不是追加在末尾的一页附录。
    carrier = [index for index, message in enumerate(turn) if "预算 120 万" in str(message.content)]
    assert len(carrier) == 1
    assert turn[carrier[0]].type == "system"
    assert carrier[0] == len(turn) - 2
    # 用户原话一字不改地留在最后一条：附件不该把提问本身改写掉。
    assert turn[-1].type == "human"
    assert turn[-1].content == "预算多少"


# ---- 模型流瞬时断连的重试（REQ-311）-----------------------------------------
# 现场证据：voice 日志里的失败都是 APIConnectionError，一次网络抖动就让整轮
# 语音作废，并被笼统说成「请检查模型配置」。这三个用例钉住重试边界与文案。


class _Transient(Exception):
    """名字命中 llm_retry 的瞬时类名白名单（APIConnectionError 的实际类名）。"""


_Transient.__name__ = "APIConnectionError"


def test_transient_model_failure_is_retried_before_any_chunk(service, monkeypatch):
    attempts = []

    async def astream(_messages):
        attempts.append(1)
        if len(attempts) == 1:
            raise _Transient("connection reset by peer")
        yield SimpleNamespace(content="我回来了。")

    async def audio(_key, _config, _text, **_kwargs):
        yield b"\x01\x00"

    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
    monkeypatch.setattr(module, "synthesize_stream", audio)

    async def exercise():
        async with asyncio.timeout(20):
            events = [json.loads(event) async for event in module.encoded_reply(request(), service)]
        await service.shutdown()
        return events

    events = asyncio.run(exercise())
    assert len(attempts) == 2, "一次瞬时断连应当自动重发"
    assert not [event for event in events if event["type"] == "error"]
    assert events[-1]["type"] == "done"
    # 重试必须看得见：静默退避和「卡死」在用户侧无法区分。
    retries = [event for event in events if event["type"] == "tool_progress"
               and event.get("tool") == "model_retry"]
    assert retries, "重试没有进进度事件，用户只会看到画面不动"
    assert "重试" in retries[0]["label"]


def test_transient_failure_after_audio_chunk_is_reported_not_replayed(service, monkeypatch):
    attempts = []

    async def astream(_messages):
        attempts.append(1)
        yield SimpleNamespace(content="第一段。")
        raise _Transient("stream interrupted")

    async def audio(_key, _config, _text, **_kwargs):
        yield b"\x01\x00"

    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))
    monkeypatch.setattr(module, "synthesize_stream", audio)

    async def exercise():
        async with asyncio.timeout(20):
            events = [json.loads(event) async for event in module.encoded_reply(request(), service)]
        await service.shutdown()
        return events

    events = asyncio.run(exercise())
    # 已经吐出过内容就不重放：重读一遍开头比失败更糟。
    assert len(attempts) == 1
    error = events[-1]
    assert error["type"] == "error"
    assert error["recoverable"] is True, "网络问题不该让整个语音会话停止"
    assert "模型服务暂时连不上" in error["message"]
    assert "配置" not in error["message"], "网络抖动不该被说成用户把配置写错了"


def test_deterministic_model_error_still_points_at_configuration(service, monkeypatch):
    class AuthenticationError(Exception):
        status_code = 401

    async def astream(_messages):
        raise AuthenticationError("invalid api key")
        yield SimpleNamespace(content="")  # pragma: no cover - 只是让它成为异步生成器

    monkeypatch.setattr(module, "get_llm", lambda *_a, **_k: SimpleNamespace(astream=astream))

    async def exercise():
        async with asyncio.timeout(20):
            events = [json.loads(event) async for event in module.encoded_reply(request(), service)]
        await service.shutdown()
        return events

    events = asyncio.run(exercise())
    error = events[-1]
    assert error["type"] == "error"
    # 凭据/模型名写错时重发无意义：必须直指配置，且不假装可恢复。
    assert error["recoverable"] is False
    assert "配置" in error["message"]
