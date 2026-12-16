import asyncio
import base64
from types import SimpleNamespace

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice import dialogue as module


def test_visual_notice_uses_current_conversation_and_generates_natural_reply(tmp_path, monkeypatch):
    service = VoiceService(AgentSettings(tlb_voice_config='{"enabled":true}', tlb_voice_allowed=True,
                                       tlb_app_data_dir=str(tmp_path)))
    received = []
    async def astream(messages):
        received.extend(messages)
        yield SimpleNamespace(content="你拿起钥匙了，我提醒你一下。")
    monkeypatch.setattr(module, "get_llm", lambda *a, **kw: SimpleNamespace(astream=astream))
    async def audio(*args, **kwargs):
        yield b"\x01\x00"
    monkeypatch.setattr(module, "synthesize_stream", audio)
    req = DialogueRequest(request_id="notice-1", window_id="companion-control",
                          notification_id="vision-test", messages=[
        {"role": "user", "content": "我拿起钥匙的时候提醒我，然后继续聊旅行。"},
        {"role": "assistant", "content": "好的，我帮你看着。我们刚聊到桂林。"},
        {"role": "user", "content": "（后台事件到达）"}])
    async def exercise():
        return [event async for event in module.reply_events(req, service,
            notification_text="画面满足提醒条件（判断概率93%）。关注条件：拿起钥匙")]
    events = asyncio.run(exercise())
    assert any("继续聊旅行" in str(m.content) for m in received)
    assert any("桂林" in str(m.content) for m in received)
    assert "93%" in received[-1].content
    assert "不要朗读概率" in received[0].content
    spoken = "".join(e.get("text", "") for e in events if e["type"] == "sentence")
    assert "你拿起钥匙了" in spoken
    assert "93%" not in spoken
    assert "关注条件" not in spoken
