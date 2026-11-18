import asyncio
import json

import pytest

from tlb_agent.core.settings import AgentSettings
from tlb_agent.presentations.service import PresentationService
from tlb_agent.presentations.tools import operate
from tlb_agent.presentations.whiteboard import STATE_SCHEMA
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.voice.results import ResultStore
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.speech import VoiceSpeech


class LocalOrigin:
    def __init__(self):
        self.opened = set()
        self.counter = 0

    def lease(self, path, entry):
        self.counter += 1
        lease = f"{self.counter:064x}"
        self.opened.add(lease)
        return lease, f"http://127.0.0.1:1234/{lease}/{entry}"

    def touch(self, lease):
        return lease in self.opened

    def revoke(self, lease):
        self.opened.discard(lease)

    @staticmethod
    def document(path, entry, lease):
        return (path / entry).read_text()


def scene(count):
    return {"schema_version": 1, "elements": [{"id": f"n{i}", "type": "rectangle"} for i in range(count)],
            "app_state": {}}


def test_voice_whiteboard_ten_steps_commit_before_playback_and_reopen_after_interrupt(tmp_path, monkeypatch):
    from tlb_agent.presentations import service as presentation_module

    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))

    async def exercise():
        presentations = PresentationService(tmp_path)
        monkeypatch.setitem(presentation_module._SERVICES, str(tmp_path), presentations)
        presentations.origin = LocalOrigin()
        stage = tmp_path / "renderer"
        stage.mkdir()
        (stage / "index.html").write_text("<html>fixture</html>")
        (stage / "manifest.json").write_text(json.dumps({"entry": "index.html", "initial_state": scene(0),
                                                        "state_schema": STATE_SCHEMA, "state_schema_version": 1}))
        package = presentations.store.publish(stage)

        async def renderer():
            return package

        monkeypatch.setattr(presentations, "whiteboard_package", renderer)
        opened = await operate("whiteboard", {"title": "白板", "elements": [
            {"id": "n0", "type": "rectangle", "x": 20, "y": 40}]},
            owner="voice:thread", thread_id="thread", turn_id="request:assistant")
        board = opened["result"]["result_id"]
        lease = presentations.open(board, 1, "request")["lease_id"]
        presentations.report(lease, {"type": "ready", "state": scene(1), "state_seq": 0,
                                     "actions": {"apply_scene_patch": {"type": "object", "additionalProperties": True}}})

        voice = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        req = DialogueRequest(request_id="request", session_id="voice", window_id="companion-control", turn_revision=1,
                              thread_id="thread", messages=[{"role": "user", "content": "画图讲解"}])
        voice.tool_tasks.open(req.session_id, req.window_id)
        voice.tool_tasks.begin_turn(req.session_id, req.window_id, req.request_id, req.turn_revision)
        spoken = asyncio.Queue()

        async def emit(text, playback_id, tone):
            spoken.put_nowait((text, playback_id))

        speech = VoiceSpeech(req, voice.tool_tasks, emit)
        voice.speech_replies[req.request_id] = speech
        tools = VoiceReadTools(req, voice)
        tools.presentation_loaded = True
        store = ResultStore(tmp_path)

        def begin(index):
            return asyncio.create_task(tools.invoke("presentation", {"action": "whiteboard_step", "args": {
                "result_id": board, "revision": 1, "expected_state_seq": index - 1, "step_id": f"step-{index}",
                "operation": "apply_scene_patch", "args": {"add": []}, "text": f"第 {index} 步"}}, f"call-{index}"))

        for index in range(1, 11):
            task = begin(index)
            await asyncio.sleep(0)
            assert spoken.empty() and not task.done()
            command = presentations.instances[lease]["commands"].pop(0)
            receipt = {"type": "receipt", "id": command["id"], "ok": True, "state": scene(index + 1), "state_seq": index}
            presentations.report(lease, receipt)
            presentations.report(lease, receipt)  # a retransmitted callback cannot write another revision
            text, playback_id = await asyncio.wait_for(spoken.get(), 1)
            assert text == f"第 {index} 步"
            assert store.history()[0]["revision"] == index + 1
            assert not task.done()
            speech.finish(playback_id, True, "player ended")
            assert (await task)["playback_completed"]

        pending = begin(11)
        await asyncio.sleep(0)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert not presentations.instances[lease]["commands"] and spoken.empty()
        presentations.close(lease)
        assert not (await begin(11))["ok"]
        await voice.shutdown()

        restarted = PresentationService(tmp_path)
        restarted.origin = LocalOrigin()
        saved = restarted.open(board, 11)
        assert saved["initial_state"] == scene(11)
        assert restarted.open(board, 1)["initial_state"]["seed"][0]["id"] == "n0"
        lease = saved["lease_id"]
        restarted.report(lease, {"type": "ready", "state": scene(11), "state_seq": 0, "actions": {}})
        restarted.report(lease, {"type": "state", "state": scene(12), "state_seq": 1})
        manual = restarted.report(lease, {"type": "save_whiteboard", "id": "a" * 36, "state_seq": 1})
        assert manual["result"]["revision"] == 12
        assert [r["revision"] for r in store.history()] == [11, 12]
        assert store.read(board, 11)["payload"]["scene"] == scene(11)

    asyncio.run(exercise())
