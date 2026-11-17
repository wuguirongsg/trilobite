import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import user_response, routes
from tlb_agent.voice.models import DialogueRequest, PlaybackAck, VoiceError
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.speech import VoiceSpeech
from tlb_agent.voice.user_response import UserResponseInput, UserResponseWait, WaitForUserArgs


def setup_wait(tmp_path, emit):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    req = DialogueRequest(request_id="r", session_id="s", turn_revision=1, window_id="companion-control",
                          messages=[{"role": "user", "content": "每一步等我确认，没回答等20秒继续"}])
    service.tool_tasks.open("s", req.window_id)
    service.tool_tasks.begin_turn("s", req.window_id, "r", 1)
    speech_queue = asyncio.Queue()
    async def speak(text, identity, tone):
        speech_queue.put_nowait(identity)
    speech = VoiceSpeech(req, service.tool_tasks, speak)
    waiter = UserResponseWait(req, speech, emit, None)
    return service, req, speech, waiter, speech_queue


def input_for(req, waiter, action="reply", text="我没听懂", **updates):
    return UserResponseInput(**(req.model_dump(include={"request_id", "session_id", "turn_revision", "window_id"}) |
                               {"wait_id": waiter.wait_id, "input_id": "u1", "action": action, "text": text} | updates))


def test_wait_begins_after_playback_and_response_is_idempotent_and_turn_scoped(tmp_path, monkeypatch):
    async def exercise():
        clock = [100.0]
        monkeypatch.setattr(user_response, "time", SimpleNamespace(monotonic=lambda: clock[0]))
        events = []
        started = asyncio.Event()
        async def emit(event):
            events.append(event)
            if event["phase"] == "waiting": started.set()
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("这一步懂了吗？", 20, "ask"))
        identity = await pending.get()
        assert events[0]["phase"] == "prompting" and waiter.deadline == 0
        clock[0] += 30  # The question taking 30s cannot consume the 20s reply window.
        speech.synthesized(identity, True, "")
        speech.acknowledge(PlaybackAck(**req.model_dump(include={"request_id", "session_id", "turn_revision", "window_id"}),
                                      playback_id=identity, playback_completed=True))
        await asyncio.wait_for(started.wait(), 1)
        assert waiter.deadline == 150
        for updates in [{"wait_id": "old"}, {"request_id": "other"}, {"window_id": "main"}, {"turn_revision": 2}]:
            with pytest.raises(VoiceError): waiter.submit(input_for(req, waiter, **updates))
        first, fresh = waiter.submit(input_for(req, waiter))
        duplicate, fresh_duplicate = waiter.submit(input_for(req, waiter))
        assert first == duplicate and fresh and not fresh_duplicate
        result = await task
        assert result["response_text"] == "我没听懂" and result["status"] == "responded"
        assert result["confirmed"] is False
        assert await waiter.wait("这一步懂了吗？", 20, "ask") == result
        with pytest.raises(VoiceError): await waiter.wait("更换了问题？", 20, "ask")
        assert pending.empty()  # Duplicate tool execution never asks a second time.
        with pytest.raises(VoiceError): waiter.submit(input_for(req, waiter, input_id="late"))
        assert events[-1]["phase"] == "finished"
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("seconds", [10, 20])
def test_silence_times_out_once_and_does_not_fabricate_confirmation(tmp_path, monkeypatch, seconds):
    async def exercise():
        clock = [100.0]
        monkeypatch.setattr(user_response, "time", SimpleNamespace(monotonic=lambda: clock[0]))
        async def emit(event):
            if event["phase"] == "waiting": clock[0] += seconds
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("懂了吗？", seconds, "ask"))
        identity = await pending.get()
        speech.finish(identity, True, "test player ended")
        async with asyncio.timeout(2): result = await task
        assert result["status"] == "timed_out" and result["confirmed"] is False
        assert result["waited_ms"] >= seconds * 1000
        with pytest.raises(VoiceError): waiter.submit(input_for(req, waiter))
        await service.shutdown()
    asyncio.run(exercise())


def test_speech_near_deadline_holds_for_final_asr_without_renewing_grace(tmp_path, monkeypatch):
    async def exercise():
        clock = [100.0]
        monkeypatch.setattr(user_response, "time", SimpleNamespace(monotonic=lambda: clock[0]))
        ready = asyncio.Event()
        async def emit(event):
            if event["phase"] == "waiting": ready.set()
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("懂了吗？", 10, "ask"))
        speech.finish(await pending.get(), True, "ended")
        await ready.wait()
        clock[0] = 109.9
        waiter.submit(input_for(req, waiter, "speech_start", ""))
        hold = waiter.hold_until
        clock[0] = 115
        waiter.submit(input_for(req, waiter, "speech_start", ""))
        assert waiter.hold_until == hold  # duplicate VAD cannot keep the wait alive forever
        waiter.submit(input_for(req, waiter, text="为什么这两个角相等？"))
        assert (await task)["status"] == "responded"
        await service.shutdown()
    asyncio.run(exercise())


def test_bystander_releases_hold_and_cancel_never_accepts_late_input(tmp_path):
    async def exercise():
        ready = asyncio.Event()
        async def emit(event):
            if event["phase"] == "waiting": ready.set()
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("懂了吗？", 20, "ask"))
        speech.finish(await pending.get(), True, "ended")
        await ready.wait()
        waiter.submit(input_for(req, waiter, "speech_start", ""))
        waiter.submit(input_for(req, waiter, "ignore", "旁人说话"))
        assert not waiter.result.done() and not waiter.hold_until
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        with pytest.raises(VoiceError): waiter.submit(input_for(req, waiter))
        await service.shutdown()
    asyncio.run(exercise())


def test_unfinished_speech_exceeding_asr_grace_pauses_instead_of_talking_over_user(tmp_path, monkeypatch):
    async def exercise():
        clock = [100.0]
        monkeypatch.setattr(user_response, "time", SimpleNamespace(monotonic=lambda: clock[0]))
        ready = asyncio.Event()
        async def emit(event):
            if event["phase"] == "waiting": ready.set()
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("懂了吗？", 10, "ask"))
        speech.finish(await pending.get(), True, "ended")
        await ready.wait()
        clock[0] = 109
        waiter.submit(input_for(req, waiter, "speech_start", ""))
        clock[0] = 125
        async with asyncio.timeout(2): result = await task
        assert result["status"] == "cancelled" and result["error"] == "response_incomplete"
        assert not result["ok"]
        await service.shutdown()
    asyncio.run(exercise())


def test_wait_route_requires_token_and_no_wait_does_not_create_one(tmp_path, monkeypatch):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path), tlb_voice_session_token="token"))
    monkeypatch.setattr(routes, "get_voice_service", lambda: service)
    app = FastAPI()
    app.include_router(routes.router)
    body = dict(request_id="r", session_id="s", window_id="companion-control", turn_revision=1,
                wait_id="w", input_id="u", action="reply", text="继续")
    with TestClient(app) as client:
        assert client.post("/voice/response-wait/input", json=body).status_code == 401
        assert client.post("/voice/response-wait/input", json=body, headers={"Authorization": "Bearer token"}).status_code == 409
    assert not service.user_response_waits
    with pytest.raises(ValueError): WaitForUserArgs(question="明白了吗？", timeout_seconds=600)


def test_failed_question_never_starts_countdown_or_auto_continues(tmp_path):
    async def exercise():
        events = []
        async def emit(event): events.append(event)
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("懂了吗？", 10, "ask"))
        speech.finish(await pending.get(), False, "playback failed")
        result = await task
        assert result["status"] == "cancelled" and not result["ok"]
        assert not any(e["phase"] == "waiting" for e in events)
        await service.shutdown()
    asyncio.run(exercise())


def test_reply_at_playback_ack_boundary_is_retained_but_never_skips_playback(tmp_path):
    async def exercise():
        async def emit(event): pass
        service, req, speech, waiter, pending = setup_wait(tmp_path, emit)
        task = asyncio.create_task(waiter.wait("懂了吗？", 20, "ask"))
        playback_id = await pending.get()
        waiter.submit(input_for(req, waiter, "speech_start", ""))
        waiter.submit(input_for(req, waiter, text="听懂了，继续"))
        assert not task.done() and not waiter.deadline
        speech.finish(playback_id, True, "player ack")
        assert (await task)["response_text"] == "听懂了，继续"
        await service.shutdown()
    asyncio.run(exercise())
