import asyncio

import pytest
from langchain_core.messages import AIMessageChunk, ToolMessage

from test_voice_react import Model, call, messages, setup
from tlb_agent.voice import react
from tlb_agent.voice.first_response import FirstResponse, first_response
from tlb_agent.voice.models import VoiceError
from tlb_agent.voice.progress import VoiceProgress


def test_simple_answer_streams_without_loading_executor_or_extra_speech(tmp_path, monkeypatch):
    async def exercise():
        service, req = setup(tmp_path)
        finish = asyncio.Event()
        async def answer(history):
            assert "begin_voice_task" in str(first.schemas)
            assert "VoiceTaskRouting" not in history[0].content
            yield AIMessageChunk(content="Physical 是物理的意思。")
            await finish.wait()
            yield AIMessageChunk(content="也可以表示身体的。")
        def forbidden():
            raise AssertionError("a direct answer must not load executor context")
        monkeypatch.setattr(react, "_history_block", forbidden)
        first = Model(answer)
        stream = react.react_text(req, service, None, messages("Physical 是物理的意思吗？"), first_response_llm=first)
        assert (await anext(stream)).text == "Physical 是物理的意思。"
        assert not finish.is_set()
        finish.set()
        assert "身体" in "".join([f.text async for f in stream])
        assert not service.trace_dialogue(req.request_id)
        await service.shutdown()
    asyncio.run(exercise())


def test_task_intention_plays_before_executor_context_or_tool_planning(tmp_path, monkeypatch):
    async def exercise():
        service, req = setup(tmp_path)
        played = False
        async def opening(history):
            assert history[-1].content == "那南宁呢？"
            assert "深圳天气" in history[-2].content
            yield call("begin_voice_task", {"acknowledgement": "我现在去查一下南宁的天气。"}, "opening")
        class Speech:
            async def speak(self, text, identity, **kwargs):
                nonlocal played
                assert text == "我现在去查一下南宁的天气。"
                assert identity == "runtime-acknowledgement" and kwargs == {"kind": "status"}
                assert not executor.inputs and not service.trace_dialogue(req.request_id)
                played = True
                return {"playback_completed": True}
        service.speech_replies[req.request_id] = Speech()
        def history():
            assert played
            return ""
        monkeypatch.setattr(react, "_history_block", history)
        async def execute(history):
            assert played and "勿重复开场" in history[0].content
            if not any(isinstance(m, ToolMessage) for m in history):
                yield call("current_time", {}, "clock")
            else:
                yield AIMessageChunk(content="查好了。")
        executor = Model(execute)
        from langchain_core.messages import AIMessage, HumanMessage
        context = [*messages("深圳天气怎么样？"), AIMessage(content="深圳天气需要查询。"), HumanMessage(content="那南宁呢？")]
        text = "".join([f.text async for f in react.react_text(req, service, executor, context, first_response_llm=Model(opening))])
        assert played and text == "查好了。"
        assert len(service.trace_dialogue(req.request_id)) == 1
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("completed", [False, True])
def test_interrupted_or_failed_opening_never_enters_executor(tmp_path, completed):
    async def exercise():
        service, req = setup(tmp_path)
        async def opening(_):
            yield call("begin_voice_task", {"acknowledgement": "好的，我先去找一下。"}, "opening")
        class Speech:
            async def speak(self, *_args, **_kwargs):
                if completed:
                    service.tool_tasks.interrupt(req.session_id, req.window_id, 2)
                return {"playback_completed": completed}
        service.speech_replies[req.request_id] = Speech()
        async def forbidden(_):
            raise AssertionError("interrupted opening must not enter executor")
            yield
        stream = react.react_text(req, service, Model(forbidden), messages(), first_response_llm=Model(opening))
        if completed:
            with pytest.raises(VoiceError):
                await anext(stream)
        else:
            assert [f async for f in stream] == []
        assert not service.trace_dialogue(req.request_id)
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("args", [{"acknowledgement": " "}, {"acknowledgement": "x" * 121}, {"other": "bad"}])
def test_invalid_intention_falls_back_without_speaking_protocol(tmp_path, args):
    async def exercise():
        service, req = setup(tmp_path)
        async def opening(_):
            yield call("begin_voice_task", args, "opening")
        outcome = FirstResponse()
        assert [f async for f in first_response(req, Model(opening), messages(), outcome,
            current=lambda: None, progress=VoiceProgress(req, None))] == []
        assert not outcome.answered and not outcome.acknowledgement
        await service.shutdown()
    asyncio.run(exercise())


def test_cancelling_first_reply_closes_model_stream(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        closed = asyncio.Event()
        async def answer(_):
            try:
                yield AIMessageChunk(content="你好呀。")
                await asyncio.Event().wait()
            finally:
                closed.set()
        stream = first_response(req, Model(answer), messages(), FirstResponse(),
                                current=lambda: None, progress=VoiceProgress(req, None))
        await anext(stream)
        await stream.aclose()
        # Async generator close must reach the provider before the next turn.
        await asyncio.sleep(0)
        assert closed.is_set()
        await service.shutdown()
    asyncio.run(exercise())


def test_dialogue_sends_task_specific_status_audio_before_full_planner(tmp_path, monkeypatch):
    from tlb_agent.voice import dialogue
    async def exercise():
        service, req = setup(tmp_path)
        acknowledgements = []
        async def opening(_):
            yield call("begin_voice_task", {"acknowledgement": "我现在去查一下深圳的天气。"}, "opening")
        async def execute(_):
            assert acknowledgements == ["我现在去查一下深圳的天气。"]
            yield AIMessageChunk(content="查询已结束。")
        phases = []
        def model(_settings, options, **_kwargs):
            phases.append(options.max_output_tokens)
            return Model(opening if options.max_output_tokens == 512 else execute)
        monkeypatch.setattr(dialogue, "get_llm", model)
        async def audio(*_args, **_kwargs):
            yield b"\x00\x00"
        monkeypatch.setattr(dialogue, "synthesize_stream", audio)
        events = []
        async with asyncio.timeout(3):
            async for event in dialogue.reply_events(req, service):
                events.append(event)
                if event["type"] == "sentence_end" and event.get("playback_id"):
                    speech = service.speech_replies[req.request_id]
                    acknowledgements.append(speech.segment(event["playback_id"]).text)
                    from tlb_agent.voice.models import PlaybackAck
                    speech.acknowledge(PlaybackAck(
                        request_id=req.request_id, window_id=req.window_id, session_id=req.session_id,
                        turn_revision=req.turn_revision, playback_id=event["playback_id"], playback_completed=True))
        assert phases == [4096, 512]
        assert events[-1]["type"] == "done"
        sentences = [e for e in events if e["type"] == "sentence"]
        assert [e["kind"] for e in sentences] == ["status", "answer"]
        assert sentences[0]["model_first_token_ms"] is not None
        await service.shutdown()
    asyncio.run(exercise())
