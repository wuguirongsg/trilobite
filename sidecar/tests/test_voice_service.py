import asyncio
import json
import gzip
import struct
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import tlb_agent.voice.routes as routes
import tlb_agent.voice.service as module
import tlb_agent.voice.expression as expression
from tlb_agent.voice.expression import SpokenExpression
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import NarrationRequest, VoiceError
from tlb_agent.voice.providers import wav_bytes
from tlb_agent.voice.service import VoiceService


@pytest.fixture
def service(monkeypatch, tmp_path):
    settings = AgentSettings(tlb_voice_config=json.dumps({"enabled": True, "narration_enabled": True}),
                             tlb_voice_doubao_api_key="private-key", tlb_voice_session_token="instance-token",
                             tlb_app_data_dir=str(tmp_path))
    instance = VoiceService(settings)
    monkeypatch.setattr(module, "_service", instance)
    return instance


def make_request(**changes):
    return NarrationRequest(**({"request_id": "q1", "window_id": "main", "run_id": "r1",
                               "conversation_id": "c1", "source_seq": 4, "kind": "done"} | changes))


def test_status_no_credentials_and_old_config_disabled(service):
    value = json.dumps(service.status())
    assert "private-key" not in value and "instance-token" not in value
    assert not VoiceService(AgentSettings(tlb_voice_config="{}")).enabled
    isolated = VoiceService(AgentSettings(tlb_voice_allowed=False, tlb_voice_config='{"enabled":true}', tlb_voice_doubao_api_key="key"))
    with pytest.raises(VoiceError):
        isolated.require_ready()


def test_http_voice_token_independent_and_required(service, monkeypatch):
    app = FastAPI(); app.include_router(routes.router)
    speech = AsyncMock(return_value=wav_bytes(b"\x01\x00"))
    monkeypatch.setattr(service, "tts", speech)
    with TestClient(app) as client:
        for token in ("", "host-token", "old-instance-token"):
            assert client.post("/voice/tts", json={"request_id": "q", "window_id": "main", "text": "hello"},
                               headers={"Authorization": f"Bearer {token}"}).status_code == 401
        assert not speech.called
        response = client.get("/voice/status", headers={"Authorization": "Bearer instance-token"})
        assert response.status_code == 200
        assert "private-key" not in response.text


@pytest.mark.parametrize("tone", [None, "自然", "疑问", "惊喜", "轻松", "认真"])
def test_http_tts_audition_accepts_only_named_tones_and_defaults_to_natural(service, monkeypatch, tone):
    app = FastAPI(); app.include_router(routes.router)
    audio = wav_bytes(b"\x01\x00")
    speech = AsyncMock(return_value=audio)
    monkeypatch.setattr(service, "tts", speech)
    body = {"request_id": "audition", "window_id": "main", "text": "原来是这样，我再核对一下。"}
    if tone is not None:
        body["tone"] = tone
    with TestClient(app) as client:
        response = client.post("/voice/tts", json=body, headers={"Authorization": "Bearer instance-token"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["cache-control"] == "no-store"
    assert response.content == audio
    speech.assert_awaited_once_with(body["text"], tone=tone or "自然")
    assert not service.jobs


@pytest.mark.parametrize("tone", ["自定义指令", "", None, {"语气": "惊喜"}])
def test_http_tts_audition_rejects_invalid_tones_before_synthesis(service, monkeypatch, tone):
    app = FastAPI(); app.include_router(routes.router)
    speech = AsyncMock(); monkeypatch.setattr(service, "tts", speech)
    with TestClient(app) as client:
        response = client.post("/voice/tts", json={"request_id": "q", "window_id": "main", "text": "你好", "tone": tone},
                               headers={"Authorization": "Bearer instance-token"})
    assert response.status_code == 422
    speech.assert_not_called()
    assert not service.jobs


def test_narration_uses_run_snapshot_and_only_public_final_block(service, monkeypatch):
    async def exercise():
        override = {"provider": "deepseek", "model": "run-model"}
        req = SimpleNamespace(origin="user", run_id="r1", llm_override=override,
                              messages=[SimpleNamespace(role="user", content="分析当前项目")])
        service.remember_run(req, service.settings)
        override["model"] = "later-change"
        events = [{"seq": 1, "type": "thought", "content": "private reasoning"},
                  {"seq": 2, "type": "tool_end", "output": "private tool result"},
                  {"seq": 3, "type": "token", "content": "公开结果：找到两个待验证问题。"},
                  {"seq": 4, "type": "done"}]
        supervisor = SimpleNamespace(get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="completed"),
                                     inner_run_events=lambda *_args, **_kwargs: events)
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: supervisor)
        bound = []; monkeypatch.setattr(expression, "bind_llm_override", lambda value: bound.append(value.copy()))
        monkeypatch.setattr(expression, "reset_llm_override", lambda _: None)
        llm = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content='{"text":"哦，发现两个问题，还需要验证。细节在文字里。","tone":"认真"}')))
        monkeypatch.setattr(expression, "get_llm", lambda *_args, **_kwargs: llm)
        speech = AsyncMock(return_value=b"wav"); monkeypatch.setattr(service, "tts", speech)
        assert await service.narration(make_request()) == ("哦，发现两个问题，还需要验证。细节在文字里。", b"wav", "认真")
        assert bound[0]["model"] == "run-model"
        prompt = str(llm.ainvoke.call_args)
        assert "公开结果" in prompt and "private reasoning" not in prompt and "private tool result" not in prompt
        assert await service.narration(make_request()) is None
        assert await service.narration(make_request(run_id="historical")) is None
        assert await service.narration(make_request(source_seq=3)) is None
        assert await service.narration(make_request(conversation_id="other")) is None
        assert speech.await_count == 1
    asyncio.run(exercise())


def test_narration_cancel_is_silent_and_disable_cancels_jobs(service, monkeypatch):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=True)))
        speech = AsyncMock(); monkeypatch.setattr(service, "tts", speech)
        assert await service.narration(make_request()) is None
        assert not speech.called
        task = asyncio.create_task(asyncio.sleep(100))
        service.jobs["q"] = task
        service.control(False, False)
        await asyncio.gather(task, return_exceptions=True)
        assert task.cancelled()
    asyncio.run(exercise())


def test_commentary_uses_authoritative_progress_for_isolated_expression(service, monkeypatch):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        run = SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="running")
        event = {"seq": 4500, "type": "commentary", "content": "我先核对配置，再检查启动流程。",
                 "tone": "惊喜", "created_at_ms": int(time.time() * 1000)}
        supervisor = SimpleNamespace(get_run=lambda _: run, get_run_event=lambda _run, seq: event if seq == 4500 else None)
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: supervisor)
        llm = AsyncMock(return_value=SpokenExpression(text="好的，我看看配置和启动流程。", tone="疑问")); monkeypatch.setattr(module, "generate_expression", llm)
        speech = AsyncMock(return_value=b"wav"); monkeypatch.setattr(service, "tts", speech)
        request = make_request(kind="commentary", source_seq=4500)
        assert await service.narration(request) == ("好的，我看看配置和启动流程。", b"wav", "疑问")
        assert await service.narration(request) is None
        assert await service.narration(make_request(kind="commentary", source_seq=4499)) is None
        assert await service.narration(make_request(kind="commentary", source_seq=4500, conversation_id="other")) is None
        llm.assert_awaited_once()
        assert llm.call_args.kwargs["progress"] == event["content"]
        assert llm.call_args.kwargs["task"] == "task"
        assert llm.call_args.kwargs["previous"] == ""
        assert speech.await_count == 1
        speech.assert_awaited_once_with("好的，我看看配置和启动流程。", tone="疑问")
    asyncio.run(exercise())


@pytest.mark.parametrize("tone", [None, "任意供应商指令", {"语气": "惊喜"}, ["疑问"], "自然", "疑问", "惊喜", "轻松", "认真"])
def test_commentary_tone_comes_from_expression_not_raw_event_or_client(service, monkeypatch, tone):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        event = {"type": "commentary", "content": "我再核对一下这里。", "tone": tone,
                 "created_at_ms": int(time.time() * 1000)}
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="running"),
            get_run_event=lambda *_: event))
        synthesize = AsyncMock(return_value=b"wav"); monkeypatch.setattr(module, "synthesize", synthesize)
        llm = AsyncMock(return_value=SpokenExpression(text="好的，我看看配置和启动流程。", tone="疑问")); monkeypatch.setattr(module, "generate_expression", llm)
        # Raw event metadata and extra client fields cannot replace the validated script's tone.
        result = await service.narration(make_request(kind="commentary", tone="惊喜"))
        assert result == ("好的，我看看配置和启动流程。", b"wav", "疑问")
        synthesize.assert_awaited_once_with("private-key", service.config.doubao, result[0], tone="疑问")
        llm.assert_awaited_once()
    asyncio.run(exercise())


@pytest.mark.parametrize("kind", ["error", "auth_required"])
def test_attention_narration_uses_calm_serious_delivery_without_summary_llm(service, monkeypatch, kind):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="running"),
            inner_run_events=lambda *_args, **_kwargs: [{"type": kind, "seq": 4}]))
        speech = AsyncMock(return_value=b"wav"); monkeypatch.setattr(service, "tts", speech)
        llm = AsyncMock(return_value=SpokenExpression(text="好的，我看看配置和启动流程。", tone="疑问")); monkeypatch.setattr(module, "generate_expression", llm)
        text, _, tone = await service.narration(make_request(kind=kind))
        assert tone == "认真"
        speech.assert_awaited_once_with(text, tone="认真")
        llm.assert_not_called()
    asyncio.run(exercise())


def test_summary_accidental_tone_tag_is_removed_from_speech(service, monkeypatch):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "这个任务处理一下")
        events = [{"type": "token", "seq": 3, "content": "公开结果：仍有两处需要确认。"}, {"type": "done", "seq": 4}]
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="completed"),
            inner_run_events=lambda *_args, **_kwargs: events))
        llm = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content='{"text":"[ 语气:轻松]还有两处需要确认。","tone":"轻松"}')))
        monkeypatch.setattr(expression, "get_llm", lambda *_args, **_kwargs: llm)
        speech = AsyncMock(return_value=b"wav"); monkeypatch.setattr(service, "tts", speech)
        result = await service.narration(make_request())
        assert result == ("结果整理好了，你可以看看文字里的详细内容。", b"wav", "自然")
        speech.assert_awaited_once_with(result[0], tone="自然")
    asyncio.run(exercise())


@pytest.mark.parametrize("changes, status", [
    ({"type": "thought", "source": "model_reasoning"}, "running"),
    ({"type": "token"}, "running"),
    ({"created_at_ms": 1}, "running"),
    ({"content": "完整回答" * 100}, "running"),
    ({}, "completed"),
])
def test_commentary_rejects_reasoning_answers_expired_and_finished_runs(service, monkeypatch, changes, status):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        event = {"type": "commentary", "content": "我再检查一下启动流程。", "created_at_ms": int(time.time() * 1000)} | changes
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status=status),
            get_run_event=lambda *_: event))
        speech = AsyncMock(); monkeypatch.setattr(service, "tts", speech)
        generator = AsyncMock(); monkeypatch.setattr(module, "generate_expression", generator)
        assert await service.narration(make_request(kind="commentary")) is None
        generator.assert_not_called()
        speech.assert_not_called()
    asyncio.run(exercise())


@pytest.mark.parametrize("stage", ["expression", "tts"])
@pytest.mark.parametrize("change", ["completed", "cancelled", "disabled", "expired"])
def test_late_script_or_audio_is_discarded_when_progress_is_no_longer_current(service, monkeypatch, stage, change):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        run = SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="running")
        event = {"type": "commentary", "content": "准备读取任务内容。", "created_at_ms": int(time.time() * 1000)}
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: run, get_run_event=lambda *_: event))
        def invalidate():
            if change == "completed":
                run.status = "completed"
            elif change == "cancelled":
                run.cancel_requested = True
            elif change == "disabled":
                service.narration_enabled = False
            else:
                event["created_at_ms"] = 1
        async def express(**_kwargs):
            if stage == "expression":
                invalidate()
            return SpokenExpression(text="好的，我看看这些任务。", tone="自然")
        async def tts(*_args, **_kwargs):
            if stage == "tts":
                invalidate()
            return b"wav"
        speech = AsyncMock(side_effect=tts)
        monkeypatch.setattr(module, "generate_expression", express)
        monkeypatch.setattr(service, "tts", speech)
        assert await service.narration(make_request(kind="commentary")) is None
        assert speech.await_count == (1 if stage == "tts" else 0)
        assert "r1" not in service.previous_scripts
    asyncio.run(exercise())


def test_expression_rate_limit_previous_script_and_no_paid_retry(service, monkeypatch):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "task")
        event = {"type": "commentary", "content": "准备读取任务内容。", "created_at_ms": 100000}
        clock = SimpleNamespace(time=lambda: 100, monotonic=lambda: 10)
        monkeypatch.setattr(module, "time", clock)
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="running"),
            get_run_event=lambda *_: event))
        generator = AsyncMock(side_effect=[SpokenExpression(text="好的，我看看这些任务。", tone="自然"), None])
        speech = AsyncMock(return_value=b"wav")
        monkeypatch.setattr(module, "generate_expression", generator)
        monkeypatch.setattr(service, "tts", speech)
        assert await service.narration(make_request(kind="commentary")) is not None
        assert await service.narration(make_request(kind="commentary", source_seq=5)) is None
        assert generator.await_count == 1
        clock.monotonic = lambda: 18
        assert await service.narration(make_request(kind="commentary", source_seq=5)) is None
        assert generator.call_args.kwargs["previous"] == "好的，我看看这些任务。"
        assert await service.narration(make_request(kind="commentary", source_seq=5)) is None
        assert generator.await_count == 2 and speech.await_count == 1
    asyncio.run(exercise())


def test_narration_api_caption_tone_and_audio_use_one_script(service, monkeypatch):
    service.snapshots["r1"] = (None, service.settings, "task")
    event = {"type": "commentary", "content": "找到任务 ID，准备读取内容。", "created_at_ms": int(time.time() * 1000)}
    monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
        get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False, status="running"),
        get_run_event=lambda *_: event))
    monkeypatch.setattr(module, "generate_expression", AsyncMock(return_value=SpokenExpression(
        text="**哦，找到了**，我再看看具体内容。⭐", tone="轻松")))
    speech = AsyncMock(return_value=b"wav"); monkeypatch.setattr(service, "tts", speech)
    app = FastAPI(); app.include_router(routes.router)
    with TestClient(app) as client:
        response = client.post("/voice/narration", json=make_request(kind="commentary").model_dump(),
                               headers={"Authorization": "Bearer instance-token"})
    assert response.status_code == 200
    result = response.json()
    assert result["speech_text"] == "哦，找到了，我再看看具体内容。" and result["tone"] == "轻松"
    speech.assert_awaited_once_with(result["speech_text"], tone=result["tone"])


def test_asr_auth_and_audio_validation_before_upstream(service, monkeypatch):
    connection = AsyncMock(); monkeypatch.setattr(routes.DoubaoAsr, "connection", connection)
    app = FastAPI(); app.include_router(routes.router)
    start = {"type": "start", "token": "instance-token", "capture_id": "c", "window_id": "main", "conversation_id": "c1",
             "audio": {"sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le"}}
    with TestClient(app) as client:
        for changes, code in [({"token": "host-token"}, "permission_denied"), ({"audio": {"sample_rate": 48000}}, "invalid_audio")]:
            with client.websocket_connect("/voice/asr") as socket:
                socket.send_json(start | changes)
                assert socket.receive_json()["code"] == code
    assert not connection.called


def test_asr_full_replacement_waits_for_negative_tail_and_closes(service, monkeypatch):
    class Upstream:
        def __init__(self):
            self.results = None
            self.closed = False
            self.sequences = []
        async def __aenter__(self):
            self.results = asyncio.Queue()
            return self
        async def __aexit__(self, *_args):
            self.closed = True
        async def send(self, data):
            sequence = struct.unpack(">i", data[4:8])[0]
            self.sequences.append(sequence)
            if sequence < 0:
                await self.results.put(frame("最终结果", True))
            else:
                await self.results.put(frame("中间结果", False))
        async def recv(self):
            return await self.results.get()
        def __aiter__(self):
            return self
        async def __anext__(self):
            return await self.results.get()
    def frame(text, last):
        payload = gzip.compress(json.dumps({"result": {"text": text}}).encode())
        return bytes((0x11, 0x93 if last else 0x91, 0x11, 0)) + struct.pack(">iI", -2 if last else 1, len(payload)) + payload
    upstreams = []
    def connection(_self):
        upstream = Upstream(); upstreams.append(upstream); return upstream
    monkeypatch.setattr(routes.DoubaoAsr, "connection", connection)
    app = FastAPI(); app.include_router(routes.router)
    start = {"type": "start", "token": "instance-token", "capture_id": "capture", "window_id": "main", "conversation_id": "c1",
             "audio": {"sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le"}}
    with TestClient(app) as client:
        with client.websocket_connect("/voice/asr") as socket:
            socket.send_json(start); assert socket.receive_json()["type"] == "ready"
            socket.send_bytes(b"\x01\x00" * 3200)
            socket.send_json({"type": "finish"})
            result = socket.receive_json()
            assert result["text"] == "最终结果"
            assert result["duration_ms"] == 200
        with client.websocket_connect("/voice/asr") as socket:
            socket.send_json(start); assert socket.receive_json()["type"] == "ready"
            socket.send_json({"type": "cancel"})
        with client.websocket_connect("/voice/asr") as socket:
            socket.send_json(start); assert socket.receive_json()["type"] == "ready"
            socket.send_bytes(b"too large" * 800)
            assert socket.receive_json()["code"] == "invalid_audio"
    assert upstreams[0].sequences == [1, 2, -3]
    assert all(upstream.closed for upstream in upstreams)
    assert not service.asr_lock.locked()


def test_continuous_asr_keeps_one_connection_across_final_utterances(service, monkeypatch):
    class Upstream:
        def __init__(self):
            self.queue = None
            self.closed = False
            self.config = None
        async def __aenter__(self):
            self.queue = asyncio.Queue()
            return self
        async def __aexit__(self, *_args):
            self.closed = True
        async def send(self, data):
            seq = struct.unpack(">i", data[4:8])[0]
            if seq == 1:
                self.config = json.loads(gzip.decompress(data[12:]))
                payload = {"result": {}}
            elif seq in (2, 3):
                payload = {"result": {"utterances": [{"text": "第一句话。", "definite": True, "end_time": 200}]}}
            else:
                payload = {"result": {"utterances": [
                    {"text": "第一句话。", "definite": True, "end_time": 200},
                    {"text": "第二句话。", "definite": True, "end_time": 400},
                    {"text": "还没说完", "definite": False, "end_time": 450}]}}
            encoded = gzip.compress(json.dumps(payload).encode())
            await self.queue.put(bytes((0x11, 0x91, 0x11, 0)) + struct.pack(">iI", seq, len(encoded)) + encoded)
        async def recv(self):
            return await self.queue.get()
        def __aiter__(self):
            return self
        async def __anext__(self):
            return await self.queue.get()
    upstream = Upstream()
    monkeypatch.setattr(routes.DoubaoAsr, "connection", lambda _: upstream)
    app = FastAPI(); app.include_router(routes.router)
    start = {"type": "start", "token": "instance-token", "capture_id": "capture", "window_id": "main", "conversation_id": "voice-session",
             "continuous": True, "audio": {"sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le"}}
    with TestClient(app) as client:
        with client.websocket_connect("/voice/asr") as socket:
            socket.send_json(start)
            ready = socket.receive_json()
            assert ready["type"] == "ready" and ready["session_id"]
            socket.send_bytes(b"\x01\x00" * 800)
            assert socket.receive_json()["text"] == "第一句话。"
            socket.send_bytes(b"\x01\x00" * 800)  # repeated full result must not redeliver
            socket.send_bytes(b"\x01\x00" * 800)
            assert socket.receive_json()["text"] == "第二句话。"
            partial = socket.receive_json()
            assert partial["type"] == "partial" and partial["text"] == "还没说完"
            socket.send_json({"type": "cancel"})
    assert upstream.config["request"]["enable_nonstream"] is True
    assert upstream.config["request"]["show_utterances"] is True
    assert upstream.closed and not service.asr_lock.locked()
    assert not service.tool_tasks.sessions



def test_done_fallback_follows_english_question(service, monkeypatch):
    async def exercise():
        service.snapshots["r1"] = (None, service.settings, "What did you find?")
        events = [{"type": "token", "seq": 3, "content": "Two spots still need confirmation."},
                  {"type": "done", "seq": 4}]
        monkeypatch.setattr(module, "get_chat_supervisor", lambda: SimpleNamespace(
            get_run=lambda _: SimpleNamespace(run_id="r1", conversation_id="c1", cancel_requested=False,
                                              status="completed"),
            inner_run_events=lambda *_args, **_kwargs: events))
        llm = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
            content='{"text":"[ 语气:natural]Two spots still need confirmation.","tone":"natural"}')))
        monkeypatch.setattr(expression, "get_llm", lambda *_args, **_kwargs: llm)
        speech = AsyncMock(return_value=b"wav")
        monkeypatch.setattr(service, "tts", speech)
        result = await service.narration(make_request())
        assert result == ("All set — the details are in the text.", b"wav", "自然")
    asyncio.run(exercise())

def test_local_engine_python_follows_platform_venv_layout(service):
    """venv 解释器布局按平台：Windows 在 ``Scripts/python.exe``，其余在 ``bin/python``。

    状态检测（``model_status``）与安装后检查读的是同一个属性；两边不一致就会出现
    「一键安装完成了却仍显示未安装」。
    """
    venv = service.local_root / "venv"
    expected = venv / "Scripts" / "python.exe" if sys.platform == "win32" else venv / "bin" / "python"
    assert service.local_engine_python == str(expected)
    assert service.model_status()["engine_python"] == str(expected)


def test_configured_engine_python_overrides_platform_layout(service):
    """手配 ``engine_python`` 仍然优先于平台默认布局。"""
    config = service.config.model_copy(deep=True)
    config.local.engine_python = "/custom/engine/python"
    service.config = config
    assert service.local_engine_python == "/custom/engine/python"
