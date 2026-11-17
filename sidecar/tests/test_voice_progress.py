import asyncio
from types import SimpleNamespace

from tlb_agent.voice import progress as module
from tlb_agent.voice.progress import VoiceProgress


def request(text="讲解这道数学题"):
    return SimpleNamespace(messages=[SimpleNamespace(content=text)])


def test_runtime_progress_is_paced_uses_public_stage_and_stops_after_cancellation(monkeypatch):
    monkeypatch.setattr(module, "PROGRESS_INTERVAL_SECONDS", .01)
    async def exercise():
        events, spoken = [], []
        async def emit(event): events.append(event)
        class Speech:
            busy = False
            async def speak(self, text, identity, **kwargs):
                spoken.append((text, identity, kwargs))
                return {"playback_completed": True}
        tracker = VoiceProgress(request(), emit)
        await tracker.begin("inspect_screen", key="call-1")
        worker = asyncio.create_task(tracker.narrate(Speech()))
        for _ in range(100):
            if len(spoken) >= 2: break
            await asyncio.sleep(.005)
        assert len(spoken) >= 2 and "识别屏幕" in spoken[0][0]
        assert all(item[2] == {"kind": "status"} for item in spoken)
        assert len({item[1] for item in spoken}) == len(spoken)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        count = len(spoken)
        await asyncio.sleep(.02)
        assert len(spoken) == count
        assert all("args" not in item and "percent" not in item for item in events)
    asyncio.run(exercise())


def test_progress_does_not_compete_with_speech_or_repeat_unknown_playback(monkeypatch):
    monkeypatch.setattr(module, "PROGRESS_INTERVAL_SECONDS", .01)
    async def exercise():
        tracker = VoiceProgress(request(), None)
        await tracker.begin("presentation", "draft", status="generating", key="model-1")
        calls = []
        class Speech:
            busy = True
            async def speak(self, text, *_args, **_kwargs):
                calls.append(text)
                return {"playback_completed": False}
        speech = Speech()
        worker = asyncio.create_task(tracker.narrate(speech))
        await asyncio.sleep(.04)
        assert not calls
        speech.busy = False
        await asyncio.wait_for(worker, .3)
        assert calls == ["我在生成交互页面代码，还没开始校验。"]
    asyncio.run(exercise())


def test_fast_chat_and_completed_steps_do_not_generate_waiting_speech(monkeypatch):
    monkeypatch.setattr(module, "PROGRESS_INTERVAL_SECONDS", .01)
    async def exercise():
        calls = []
        class Speech:
            busy = False
            async def speak(self, *args, **kwargs): calls.append(args)
        tracker = VoiceProgress(request("Explain this problem"), None)
        await tracker.begin(status="generating", key="model-0")
        worker = asyncio.create_task(tracker.narrate(Speech()))
        await asyncio.sleep(.03)
        assert not calls
        await tracker.begin("presentation", "validate", key="v")
        await tracker.finish()
        await asyncio.sleep(.03)
        assert not calls and tracker.state["label"] == "Checking page"
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
    asyncio.run(exercise())


def test_explicit_wait_never_interrupts_user_with_progress_narration(monkeypatch):
    monkeypatch.setattr(module, "PROGRESS_INTERVAL_SECONDS", .01)
    async def exercise():
        calls = []
        class Speech:
            busy = False
            async def speak(self, *args, **kwargs): calls.append(args)
        tracker = VoiceProgress(request(), None)
        await tracker.begin("wait_for_user_response", key="ask")
        worker = asyncio.create_task(tracker.narrate(Speech()))
        await asyncio.sleep(.04)
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        assert not calls
    asyncio.run(exercise())
