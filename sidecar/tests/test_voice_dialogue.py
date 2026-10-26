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
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService


def request():
    return DialogueRequest(request_id="reply-1", window_id="companion-control",
                           messages=[{"role": "user", "content": "你好"}])


@pytest.fixture
def service(monkeypatch):
    settings = AgentSettings(tlb_voice_config='{"enabled":true}', tlb_voice_allowed=True,
                             tlb_voice_doubao_api_key="private", tlb_voice_session_token="voice-token")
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
        first = await anext(events)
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
        assert [e["type"] for e in events] == ["sentence", "audio", "audio", "sentence_end", "done"]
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
        assert json.loads(await anext(stream))["type"] == "sentence"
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
        first = await anext(events)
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
