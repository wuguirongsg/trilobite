import asyncio
import json

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessageChunk, ToolMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import dialogue, react, routes
from tlb_agent.voice.app_tools import host_client
from tlb_agent.voice.models import DialogueRequest, PlaybackAck, TurnRequest, VoiceError
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.speech import VoiceSpeech
from tlb_agent.voice.user_response import UserResponseInput


@pytest.fixture
def voice(monkeypatch, tmp_path):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path), tlb_voice_allowed=True,
        tlb_voice_session_token="test-token", tlb_voice_doubao_api_key="test-key",
        tlb_voice_config='{"enabled":true}'))
    service.tool_tasks.open("session", "companion-control")
    req = DialogueRequest(request_id="demo", window_id="companion-control", session_id="session",
                          turn_revision=1, messages=[{"role": "user", "content": "连续演示三个页面并讲解"}])
    monkeypatch.setattr(routes, "get_voice_service", lambda: service)
    monkeypatch.setattr(routes, "record_dialogue_turn", lambda *a, **kw: None)
    monkeypatch.setattr(dialogue, "_history_block", lambda: "")
    monkeypatch.setattr(react, "_history_block", lambda: "")
    return service, req


def ack(req, playback_id, **updates):
    return PlaybackAck(**(req.model_dump(include={"request_id", "window_id", "session_id", "turn_revision"})
                          | {"playback_id": playback_id, "playback_completed": True} | updates))


def test_playback_identity_ready_gate_and_duplicate_segment_do_not_replay(voice):
    service, req = voice
    async def exercise():
        service.tool_tasks.begin_turn(req.session_id, req.window_id, req.request_id, req.turn_revision)
        emitted = []
        async def emit(*args): emitted.append(args)
        speech = VoiceSpeech(req, service.tool_tasks, emit)
        service.speech_replies[req.request_id] = speech
        first = asyncio.create_task(speech.speak("这里是工作区。", "workspace"))
        duplicate = asyncio.create_task(speech.speak("这里是工作区。", "workspace"))
        await asyncio.sleep(0)
        assert len(emitted) == 1 and not first.done()
        identity = emitted[0][1]
        with pytest.raises(VoiceError, match="尚未生成"):
            speech.acknowledge(ack(req, identity))
        speech.synthesized(identity, True, "")
        for changed in [{"window_id": "main"}, {"session_id": "other"}, {"turn_revision": 2}]:
            with pytest.raises(VoiceError, match="不属于"):
                speech.acknowledge(ack(req, identity, **changed))
        result = await routes.playback_ack(ack(req, identity))
        assert result["playback_completed"]
        assert await first == await duplicate == await speech.speak("这里是工作区。", "workspace")
        assert len(emitted) == 1
        assert await routes.playback_ack(ack(req, identity)) == result
        with pytest.raises(VoiceError, match="更换内容"):
            await speech.speak("换一段话。", "workspace")
        service.tool_tasks.interrupt(req.session_id, req.window_id, 2)
        with pytest.raises(HTTPException) as stale:
            await routes.playback_ack(ack(req, identity))
        assert stale.value.status_code == 409
        speech.close()
        await service.shutdown()
    asyncio.run(exercise())


class DemoModel:
    def __init__(self, final_text="演示完成。"):
        self.final_text = final_text

    def bind_tools(self, schemas, **kwargs):
        assert "speak_text" in {x["function"]["name"] for x in schemas}
        return self

    async def astream(self, messages):
        if any(isinstance(m, ToolMessage) for m in messages):
            yield AIMessageChunk(content=self.final_text)
        else:
            calls = []
            for page in ["workspace", "gallery", "projects"]:
                calls.extend([
                    {"name": "open_view", "args": {"view": page, "reason": "用户要求连续演示"}, "id": page},
                    {"name": "speak_text", "args": {"text": f"这是{page}页面。", "segment_id": page}, "id": f"speak-{page}"},
                ])
            yield AIMessageChunk(content="", tool_calls=calls)


@pytest.mark.parametrize("reply, wait_armed", [("没听懂，再解释一下", True), ("不用一直问我，直接讲", False)])
def test_user_reply_resumes_same_lesson_and_discards_precomputed_next_step(voice, monkeypatch, reply, wait_armed):
    service, req = voice
    req.messages[-1].content = "讲一步，我先确认一下，你再讲下一步。"
    recorded = []
    recorded_ids = []
    def record(record_req, role, text, *a, **kw):
        recorded.append((role, text))
        recorded_ids.append((record_req.request_id, role))
    monkeypatch.setattr(routes, "record_dialogue_turn", record)
    class LessonModel(DemoModel):
        round = 0
        def bind_tools(self, schemas, **kwargs):
            assert ("wait_for_user_response" in {x["function"]["name"] for x in schemas}) == (
                self.round == 0 or wait_armed)
            return super().bind_tools(schemas, **kwargs)

        async def astream(self, messages):
            self.round += 1
            if self.round == 1:
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "speak_text", "args": {"text": "先看这个直角。", "segment_id": "step1"}, "id": "explain"},
                    {"name": "wait_for_user_response", "args": {"question": "这一步明白了吗？", "timeout_seconds": 20}, "id": "ask"},
                    {"name": "open_view", "args": {"view": "gallery", "reason": "预生成动作"}, "id": "unsafe-next"},
                    {"name": "speak_text", "args": {"text": "预生成下一步。", "segment_id": "step2"}, "id": "unsafe-speech"},
                ])
            elif self.round == 2:
                results = {m.tool_call_id: json.loads(m.content) for m in messages if isinstance(m, ToolMessage)}
                assert results["ask"]["response_text"] == reply
                assert results["unsafe-next"]["skipped"] and results["unsafe-speech"]["skipped"]
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "speak_text", "args": {"text": "好，我们再看这一步。", "segment_id": "repeat1"}, "id": "repeat"}])
            else:
                yield AIMessageChunk(content="")
    async def exercise():
        opened, events, endings, collector = await start_demo(voice, monkeypatch, model=LessonModel())
        async with asyncio.timeout(3):
            for _ in range(2):
                ending = await endings.get()
                await routes.playback_ack(ack(req, ending["playback_id"]))
            waiter = service.user_response_waits[req.request_id]
            while waiter.phase != "waiting": await asyncio.sleep(0)
            identity = req.model_dump(include={"request_id", "session_id", "window_id", "turn_revision"})
            result = await routes.response_wait_input(UserResponseInput(**identity, wait_id=waiter.wait_id,
                input_id="spoken", action="reply", text=reply))
            assert result["accepted"]
            ending = await endings.get()
            await routes.playback_ack(ack(req, ending["playback_id"]))
            await collector
        assert not opened
        assert not service.user_response_waits
        assert [e["text"] for e in events if e["type"] == "sentence"] == [
            "先看这个直角。", "这一步明白了吗？", "好，我们再看这一步。"]
        assert recorded[-3:] == [("assistant", "先看这个直角。这一步明白了吗？"),
                                 ("user", reply), ("assistant", "好，我们再看这一步。")]
        assert recorded_ids[-3] == (req.request_id, "assistant")
        assert recorded_ids[-1][0] != req.request_id  # Split follow-up never overwrites the first result's turn.
        await service.shutdown()
    asyncio.run(exercise())


async def start_demo(voice, monkeypatch, *, empty_audio=False, navigation_status="completed", model=None,
                     acknowledge_opening=True):
    service, req = voice
    opened, actions = [], {}
    def submit(action, **kwargs):
        opened.append(action["args"]["view"])
        actions[action["id"]] = {"status": navigation_status, "actionId": action["id"]}
        return actions[action["id"]]
    monkeypatch.setattr(host_client, "submit_app_action", submit)
    monkeypatch.setattr(host_client, "get_app_action", lambda identity, **kw: actions[identity])
    class OpeningModel:
        # These tests script executor rounds and playback barriers. Exercise the
        # empty-decision fallback here; task-specific first replies have their
        # own integration tests in test_voice_first_response.py.
        def bind_tools(self, *_args, **_kwargs):
            return self
        async def astream(self, _messages):
            yield AIMessageChunk(content="")
    monkeypatch.setattr(dialogue, "get_llm", lambda settings, options, **kw:
                        OpeningModel() if options.max_output_tokens == 512 else model or DemoModel())
    async def tts(key, config, text, **kwargs):
        if not empty_audio or not text.startswith("这是"):
            yield b"\x00\x00" * 24
    monkeypatch.setattr(dialogue, "synthesize_stream", tts)
    response = await routes.dialogue(req)
    endings = asyncio.Queue()
    events = []
    async def collect():
        async for line in response.body_iterator:
            event = json.loads(line)
            events.append(event)
            if event["type"] == "sentence_end" and event.get("playback_id"):
                if (acknowledge_opening and service.speech_replies[req.request_id].segment(
                        event["playback_id"]).kind == "status"):
                    await routes.playback_ack(ack(req, event["playback_id"]))
                    continue
                await endings.put(event)
    collector = asyncio.create_task(collect())
    return opened, events, endings, collector


@pytest.mark.parametrize("interrupt", [False, True])
def test_runtime_progress_uses_the_real_speech_pipeline_during_a_slow_tool(voice, monkeypatch, interrupt):
    from tlb_agent.voice import progress
    monkeypatch.setattr(progress, "PROGRESS_INTERVAL_SECONDS", .02)
    async def exercise():
        service, req = voice
        release = asyncio.Event()
        class SlowTools:
            referenced = set()
            presentation_loaded = False
            def current(self): return None
            async def receipts(self): return []
            async def invoke(self, *args, **kwargs):
                await release.wait()
                return {"ok": True, "result": "screen read"}
        class Model(DemoModel):
            count = 0
            async def astream(self, messages):
                self.count += 1
                if self.count == 1:
                    yield AIMessageChunk(content="", tool_calls=[{"name": "inspect_screen", "args": {}, "id": "screen-1"}])
                else:
                    yield AIMessageChunk(content="识别完成。")
        model = Model()
        monkeypatch.setattr(react, "VoiceReadTools", lambda *_: SlowTools())
        async def allow(*_args, **_kwargs): return None
        monkeypatch.setattr(react, "_authorize", allow)
        _opened, events, endings, collector = await start_demo(voice, monkeypatch, model=model,
                                                              acknowledge_opening=False)
        try:
            end = await asyncio.wait_for(endings.get(), 2)
            spoken = [e for e in events if e["type"] == "sentence"]
            assert spoken[0]["kind"] == "status" and "识别屏幕" in spoken[0]["text"]
            assert model.count == 1 and not release.is_set()  # No extra model call, tool still runs.
            assert any(e["type"] == "tool_progress" and e["tool"] == "inspect_screen" for e in events)
            if interrupt:
                collector.cancel()
                await asyncio.gather(collector, return_exceptions=True)
                count = len(events)
                await asyncio.sleep(.05)
                assert len(events) == count and req.request_id not in service.speech_replies
            else:
                await routes.playback_ack(ack(req, end["playback_id"]))
                release.set()
                await asyncio.wait_for(collector, 2)
                assert events[-1]["type"] == "done" and model.count == 2
                assert req.request_id not in service.speech_replies
        finally:
            collector.cancel()
            await asyncio.gather(collector, return_exceptions=True)
            await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("final_text", ["演示完成。", ""])
def test_real_robot_loop_waits_for_each_player_ack_before_opening_next_page(voice, monkeypatch, final_text):
    async def exercise():
        service, req = voice
        recorded = []
        monkeypatch.setattr(routes, "record_dialogue_turn", lambda *a, **kw: recorded.append(kw))
        opened, events, endings, collector = await start_demo(voice, monkeypatch, model=DemoModel(final_text))
        try:
            for index in range(3):
                event = await asyncio.wait_for(endings.get(), 2)
                await asyncio.sleep(.02)
                assert opened == ["workspace", "gallery", "projects"][:index + 1]
                assert not collector.done()  # sentence_end is synthesis, not playback completion.
                assert (await routes.playback_ack(ack(req, event["playback_id"])))["playback_completed"]
            await asyncio.wait_for(collector, 2)
            assert events[-1]["type"] == "done"
            assert not any("没有生成可朗读" in e.get("text", "") for e in events)
            assert not service.speech_replies and not service.dialogue_jobs
            spoken = [x for x in recorded[-1]["tools"] if x["name"] == "speak_text"]
            assert len(spoken) == 3 and all(x["ok"] and json.loads(x["output"])["playback_completed"] for x in spoken)
        finally:
            collector.cancel()
            await asyncio.gather(collector, return_exceptions=True)
            await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("cause", ["interrupt", "close"])
def test_barge_in_cancels_pending_speech_and_never_opens_later_pages(voice, monkeypatch, cause):
    async def exercise():
        service, req = voice
        opened, _, endings, collector = await start_demo(voice, monkeypatch)
        event = await asyncio.wait_for(endings.get(), 2)
        stop = TurnRequest(request_id="interrupt", window_id=req.window_id, session_id=req.session_id, turn_revision=2)
        if cause == "interrupt":
            await routes.interrupt(stop)
        else:
            await routes.close_session(stop)
        await asyncio.wait_for(collector, 2)
        assert opened == ["workspace"] and not service.speech_replies
        with pytest.raises(HTTPException) as stale:
            await routes.playback_ack(ack(req, event["playback_id"]))
        assert stale.value.status_code == 409
        await service.shutdown()
    asyncio.run(exercise())


def test_playback_ack_uses_existing_auth_and_never_revives_an_old_request(voice):
    app = FastAPI()
    app.include_router(routes.router)
    payload = ack(voice[1], "no-active-playback").model_dump()
    with TestClient(app) as client:
        assert client.post("/voice/playback/ack", json=payload).status_code == 401
        headers = {"Authorization": "Bearer test-token"}
        assert client.post("/voice/playback/ack", json=payload, headers=headers).status_code == 409
        assert client.post("/voice/playback/ack", json=payload | {"playback_id": ""}, headers=headers).status_code == 422


@pytest.mark.parametrize("many_at_once", [True, False])
def test_long_demonstration_exceeds_old_calls_rounds_and_text_budget(voice, monkeypatch, many_at_once):
    paragraph = "这里是工作区，可以查看并编辑当前项目中的文件。" * 5
    class LongModel(DemoModel):
        def __init__(self): self.parts = 0
        async def astream(self, messages):
            if self.parts >= 14:
                yield AIMessageChunk(content="演示完成。")
                return
            count = 14 if many_at_once else 1
            calls = [{"name": "speak_text", "args": {"text": paragraph,
                      "segment_id": f"paragraph-{i}"}, "id": f"part-{i}"}
                     for i in range(self.parts, self.parts + count)]
            self.parts += count
            yield AIMessageChunk(content="", tool_calls=calls)
    async def exercise():
        service, req = voice
        timeouts = []
        timeout = asyncio.timeout
        def observe_timeout(delay):
            timeouts.append(delay)
            return timeout(delay)
        monkeypatch.setattr(asyncio, "timeout", observe_timeout)
        opened, events, endings, collector = await start_demo(voice, monkeypatch, model=LongModel())
        try:
            for _ in range(14):
                event = await asyncio.wait_for(endings.get(), 2)
                await routes.playback_ack(ack(req, event["playback_id"]))
            await asyncio.wait_for(collector, 2)
            assert not opened
            assert events[-1]["type"] == "done"
            assert None in timeouts and 90 not in timeouts
            spoken = [e for e in events if e.get("playback_id") and e["type"] == "sentence"]
            # 每段按句拆给合成端，只有最后一句带 playback_id 作为该段的播放确认点；
            # 总字数因此要按全部 sentence 统计，确认点仍是一段一个。
            sentences = [e for e in events if e["type"] == "sentence"]
            assert len(spoken) == 14
            assert len({e["playback_id"] for e in sentences if e.get("playback_id")}) == 14
            assert sum(len(e["text"]) for e in sentences) > 1200
            assert not any("步骤上限" in e.get("text", "") for e in events)
        finally:
            collector.cancel()
            await asyncio.gather(collector, return_exceptions=True)
            await service.shutdown()
    asyncio.run(exercise())


def test_missing_playback_ack_times_out_one_segment_without_replay(voice, monkeypatch):
    import tlb_agent.voice.speech as speech_module
    monkeypatch.setattr(speech_module, "PLAYBACK_TIMEOUT_SECONDS", .02)
    async def exercise():
        service, req = voice
        service.tool_tasks.begin_turn(req.session_id, req.window_id, req.request_id, req.turn_revision)
        emitted = []
        async def emit(*args): emitted.append(args)
        speech = VoiceSpeech(req, service.tool_tasks, emit)
        result = await speech.speak("正在核对页面。", "progress")
        assert result["playback_completed"] is False and "超时" in result["message"]
        speech.synthesized(result["playback_id"], True, "")
        assert speech.acknowledge(ack(req, result["playback_id"])) == result
        assert await speech.speak("正在核对页面。", "progress") == result
        assert len(emitted) == 1
        speech.close()
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("empty_audio,navigation_status", [(True, "completed"), (False, "needs_user")])
def test_missing_audio_or_unconfirmed_navigation_stops_without_false_playback(voice, monkeypatch, empty_audio, navigation_status):
    async def exercise():
        service, _ = voice
        opened, events, _, collector = await start_demo(voice, monkeypatch, empty_audio=empty_audio,
                                                       navigation_status=navigation_status)
        await asyncio.wait_for(collector, 2)
        assert opened == ["workspace"]
        assert not service.speech_replies and not [e for e in events if e["type"] == "error"]
        if empty_audio:
            assert any(e.get("skipped") == "no_audio" for e in events)
        else:
            status_ids = {e["playback_id"] for e in events if e.get("kind") == "status" and e.get("playback_id")}
            assert not any(e.get("playback_id") and e["playback_id"] not in status_ids for e in events)
        await service.shutdown()
    asyncio.run(exercise())


def test_failed_navigation_allows_replanned_failure_explanation(voice, monkeypatch):
    class RecoveryModel(DemoModel):
        round = 0

        async def astream(self, messages):
            self.round += 1
            if self.round == 1:
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "open_view", "args": {"view": "workspace", "reason": "演示"}, "id": "open"},
                    {"name": "speak_text", "args": {"text": "这是第一页。", "segment_id": "slide"}, "id": "slide"},
                    {"name": "open_view", "args": {"view": "gallery", "reason": "预生成"}, "id": "next"},
                ])
            elif self.round == 2:
                results = {m.tool_call_id: json.loads(m.content) for m in messages if isinstance(m, ToolMessage)}
                assert results["slide"]["error"] == "navigation_not_completed"
                assert results["next"]["skipped"]
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "speak_text", "args": {"text": "翻页失败，暂时无法开始演讲。", "segment_id": "failure"}, "id": "failure"},
                ])
            else:
                yield AIMessageChunk(content="")

    async def exercise():
        service, req = voice
        opened, events, endings, collector = await start_demo(
            voice, monkeypatch, navigation_status="rejected", model=RecoveryModel())
        end = await asyncio.wait_for(endings.get(), 2)
        await routes.playback_ack(ack(req, end["playback_id"]))
        await asyncio.wait_for(collector, 2)
        assert opened == ["workspace"]
        assert [e["text"] for e in events if e["type"] == "sentence" and e.get("kind") != "status"] == ["翻页失败，暂时无法开始演讲。"]
        await service.shutdown()
    asyncio.run(exercise())


def test_heartbeats_leave_pending_end_event_waiter_intact_and_never_confirm_speech(voice, monkeypatch):
    monkeypatch.setattr(routes, "DIALOGUE_HEARTBEAT_SECONDS", .01)
    async def exercise():
        service, req = voice
        release = asyncio.Event()
        async def encoded(*args, **kwargs):
            yield json.dumps({"type": "sentence", "request_id": req.request_id, "text": "测试", "kind": "answer"}) + "\n"
            await release.wait()
            yield json.dumps({"type": "sentence_end", "request_id": req.request_id, "segment": 1}) + "\n"
            yield json.dumps({"type": "done", "request_id": req.request_id}) + "\n"
        monkeypatch.setattr(routes, "encoded_reply", encoded)
        response = await routes.dialogue(req)
        stream = response.body_iterator
        try:
            assert json.loads(await anext(stream))["type"] == "sentence"
            for _ in range(3):
                beat = json.loads(await asyncio.wait_for(anext(stream), .2))
                assert beat == {"type": "heartbeat", "request_id": req.request_id,
                                "session_id": req.session_id, "turn_revision": req.turn_revision}
                assert req.request_id in service.dialogue_jobs
            release.set()
            remaining = [json.loads(line)["type"] async for line in stream]
            assert remaining == ["sentence_end", "done"]
            assert not service.dialogue_jobs
            assert response.headers["x-accel-buffering"] == "no"
        finally:
            await stream.aclose()
            await service.shutdown()
    asyncio.run(exercise())


def test_closing_heartbeat_stream_cancels_its_worker_and_queue_waiter(voice, monkeypatch):
    monkeypatch.setattr(routes, "DIALOGUE_HEARTBEAT_SECONDS", .01)
    async def exercise():
        service, req = voice
        closed = asyncio.Event()
        async def encoded(*args, **kwargs):
            try:
                await asyncio.Event().wait()
                yield ""
            finally:
                closed.set()
        monkeypatch.setattr(routes, "encoded_reply", encoded)
        response = await routes.dialogue(req)
        assert json.loads(await anext(response.body_iterator))["type"] == "heartbeat"
        await response.body_iterator.aclose()
        assert closed.is_set() and not service.dialogue_jobs and req.request_id not in service.jobs
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("interrupt_after_review_point", [False, True])
def test_interactive_route_preserves_long_playback_gates_and_late_barge_in(voice, monkeypatch, interrupt_after_review_point):
    from tlb_agent.voice.task_routing import QUICK_WORK_STEPS

    class InteractiveDemo(DemoModel):
        page = -1
        async def astream(self, messages):
            if self.page == -1:
                self.page = 0
                yield AIMessageChunk(content="", tool_calls=[{
                    "name": "select_voice_task_route", "args": {"mode": "interactive", "reason": "用户要连续看界面并听我讲解，可随时纠正"}, "id": "route"}])
            elif self.page < QUICK_WORK_STEPS + 3:
                page = self.page
                self.page += 1
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "open_view", "args": {"view": ["workspace", "gallery", "projects"][page % 3]}, "id": f"open-{page}"},
                    {"name": "speak_text", "args": {"text": f"这是第{page + 1}步的讲解。", "segment_id": f"page-{page}"}, "id": f"speak-{page}"}])
            else:
                yield AIMessageChunk(content="讲解完成。")

    async def exercise():
        service, req = voice
        model = InteractiveDemo()
        opened, events, endings, collector = await start_demo(voice, monkeypatch, model=model)
        try:
            for page in range(QUICK_WORK_STEPS + 3):
                event = await asyncio.wait_for(endings.get(), 2)
                await asyncio.sleep(.01)
                # Reopening the same three views is idempotent. The model must
                # still wait for this segment's real playback before planning
                # the next step, including well beyond the routing checkpoint.
                assert len(opened) == min(page + 1, 3)
                assert model.page == page + 1
                assert not collector.done()
                if interrupt_after_review_point and page == QUICK_WORK_STEPS:
                    await routes.interrupt(TurnRequest(request_id=req.request_id, window_id=req.window_id,
                                                       session_id=req.session_id, turn_revision=2))
                    await asyncio.wait_for(collector, 2)
                    await asyncio.sleep(.02)
                    assert len(opened) == 3 and model.page == QUICK_WORK_STEPS + 1
                    assert not service.speech_replies and not service.dialogue_jobs
                    return
                await routes.playback_ack(ack(req, event["playback_id"]))
            await asyncio.wait_for(collector, 2)
            assert len(opened) == 3 and model.page == QUICK_WORK_STEPS + 3 and events[-1]["type"] == "done"
            assert not any(e.get("tool") == "b_delegate" for e in events)
        finally:
            collector.cancel()
            await asyncio.gather(collector, return_exceptions=True)
            await service.shutdown()
    asyncio.run(exercise())
