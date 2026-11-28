"""展示页面被用户直接改动后，语音侧要能发现并要求重读。

背景：页面是可交互应用，用户点一下状态就变，但语音不会自动收到通知。历史故障里
语音连续四轮没读页面却照旧描述内容，属于凭记忆断言。
"""
import asyncio

import pytest

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import page_state, react, read_tools
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService


def setup(tmp_path):
    root = tmp_path.resolve()
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(root / "data")))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(request_id="turn", window_id="companion-control", session_id="session",
                          turn_revision=1, messages=[{"role": "user", "content": "看看页面"}])
    return service, read_tools.VoiceReadTools(req, service)


def test_changes_only_reports_pages_with_a_baseline():
    page_state.clear()
    views = [{"result_id": "a", "revision": 1, "state_seq": 3}]
    # 语音没读过这个页面，无从判断是不是刚打开，不猜。
    assert page_state.changes(views) == []

    page_state.observe("a", 1, 3)
    assert page_state.changes(views) == []

    # 页面被用户改到 8，而语音停在 5：这才是需要重读的。
    page_state.observe("a", 1, 5)
    changed = page_state.changes([{"result_id": "a", "revision": 1, "state_seq": 8}])
    assert [item["seen_state_seq"] for item in changed] == [5]
    assert [item["state_seq"] for item in changed] == [8]


def test_observe_ignores_values_that_cannot_be_compared():
    page_state.clear()
    page_state.observe("", 1, 2)
    page_state.observe("a", True, 2)
    page_state.observe("a", 1, None)
    assert page_state.changes([{"result_id": "a", "revision": 1, "state_seq": 9}]) == []


def test_load_presentation_reuses_guidance_inside_a_thread(tmp_path, monkeypatch):
    async def exercise():
        service, tools = setup(tmp_path)
        monkeypatch.setattr(read_tools, "_GUIDED_THREADS", set())
        monkeypatch.setattr(read_tools.VoiceReadTools, "_existing_results", lambda self: [])
        calls = []

        async def fake_operate(action, args, **kwargs):
            calls.append(action)
            return {"ok": True, "guidance": "技能全文"}

        from tlb_agent.presentations import tools as presentation_tools
        monkeypatch.setattr(presentation_tools, "operate", fake_operate)

        first = await tools.invoke("load_presentation", {}, "load-1")
        assert first["ok"] and first["guidance"] == "技能全文"
        assert calls == ["describe"]

        # 下一轮是新实例：不能因为实例重建就再发一遍全文。
        following = read_tools.VoiceReadTools(tools.req, service)
        second = await following.invoke("load_presentation", {}, "load-2")
        assert second["ok"] and second["already_loaded"] is True
        assert "guidance" not in second
        assert following.presentation_loaded is True
        assert calls == ["describe"]
        await service.shutdown()

    asyncio.run(exercise())


def test_page_change_note_points_at_pages_needing_a_reread(monkeypatch):
    page_state.clear()
    page_state.observe("r1", 1, 2)

    class Stub:
        def views(self):
            return [{"result_id": "r1", "revision": 1, "state_seq": 5, "idle_seconds": 0.3}]

    import tlb_agent.presentations.service as service_module
    monkeypatch.setattr(service_module, "get_presentations", lambda: Stub())

    note = react._page_change_note()
    assert "result_id=r1" in note and "state_seq=5" in note and "inspect" in note
    # 提醒只是指路：页面内容必须走 inspect，不能在这条提示里顺手给出。
    assert "board" not in note and "moves" not in note

    page_state.observe("r1", 1, 5)
    assert react._page_change_note() == ""
