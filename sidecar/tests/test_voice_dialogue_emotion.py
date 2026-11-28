"""REQ-EMO-2 端到端接线：一次真实语音对话里，情绪必须真的改到温度与语气。

前面两个测试文件证明的是「引擎算对了」和「四处枚举一致」，但都不足以说明
接线成立：把情绪算出来却没人用，是这类需求最常见的失败方式。这里用假模型
跑通 reply_events 整条流水线，直接断言送进模型的 temperature 与发出去的
sentence tone——不依赖任何真实 provider。
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from tlb_agent.voice import affect, dialogue
from tlb_agent.voice.affect_store import AffectStore
from tlb_agent.voice.models import DialogueMessage, DialogueRequest


class FakeLLM:
    """只吐一句话，够走完 sentence → emotion → done。"""

    def __init__(self):
        self.messages: list = []

    def astream(self, messages):
        self.messages = messages

        async def gen():
            from langchain_core.messages import AIMessageChunk

            yield AIMessageChunk(content="好，我在。")

        return gen()


def _service(root) -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(tlb_app_data_dir=str(root)),
        config=SimpleNamespace(
            tts_provider="local",
            asr_provider="local",
            doubao=SimpleNamespace(speaker="zh_female_vv_uranus_bigtts",
                                   fallback_speaker="zh_female_yingyujiaoxue_uranus_bigtts"),
        ),
        speech_replies={},
        user_response_waits={},
        tested={},
    )


def _request(thread_id: str) -> DialogueRequest:
    return DialogueRequest(
        request_id="req-emotion",
        window_id="main",
        thread_id=thread_id,
        messages=[DialogueMessage(role="user", content="这个怎么弄？")],
    )


def _run(monkeypatch, tmp_path, thread_id: str, *, sentiment=None):
    """跑一轮对话，返回 (事件列表, 送进模型的 temperature, 模型看到的 system)。"""
    seen: dict = {"local_tones": []}
    llm = FakeLLM()

    def fake_get_llm(settings, inference=None, session_id=None):
        seen["temperature"] = getattr(inference, "temperature", None)
        return llm

    async def fake_pcm(service, text, *, tone="自然"):
        seen["local_tones"].append(tone)
        return b""

    async def fake_sentiment(**_kwargs):
        return sentiment

    monkeypatch.setattr(dialogue, "get_llm", fake_get_llm)
    monkeypatch.setattr(dialogue, "_local_pcm", fake_pcm)
    monkeypatch.setattr(dialogue, "_history_block", lambda: "")
    monkeypatch.setattr(dialogue, "judge_sentiment", fake_sentiment)

    service = _service(tmp_path)

    async def collect():
        events = [event async for event in dialogue.reply_events(_request(thread_id), service)]
        # 态度判定在流结束后以后台任务继续跑，这里给它一点时间落地。
        await asyncio.sleep(0.2)
        return events

    events = asyncio.run(collect())
    return events, seen.get("temperature"), llm.messages, seen["local_tones"]


def _emotion_events(events):
    return [event for event in events if event.get("type") == "emotion"]


def _tones(events):
    return [event.get("tone") for event in events
            if event.get("type") == "sentence" and event.get("kind") == "answer"]


def test_neutral_turn_emits_emotion_snapshot(monkeypatch, tmp_path) -> None:
    events, temperature, messages, tones = _run(monkeypatch, tmp_path, "thread-neutral")

    snapshots = _emotion_events(events)
    assert snapshots, "对话里没有下发情绪快照"
    first = snapshots[0]
    assert set(first["state"]) >= {"energy", "tension", "warmth", "focus"}
    assert first["tone"] in affect.AFFECT_TONES
    # 未挂工具（无 session）时用完整情绪温度，基线附近
    assert temperature is not None
    assert affect.TEMP_FLOOR <= temperature <= affect.TEMP_CEIL
    # 基线情绪下语气仍是自然档，且真的传到了合成端
    assert set(tones) == {"自然"}


def test_negative_mood_lowers_temperature_and_changes_tone(monkeypatch, tmp_path) -> None:
    """用户最在意的效果：负面情绪 → 更低温度 + 明确的不悦语气。"""
    store = AffectStore(tmp_path)
    now = time.time()
    angry = affect.neutral(now)
    for index in range(5):
        angry = affect.stimulate(angry, "user_hostile", now + index * 0.5)
    store.save("thread-angry", angry)

    events, temperature, _, local_tones = _run(monkeypatch, tmp_path, "thread-angry")

    assert temperature is not None and temperature < affect.TEMP_BASE, (
        f"负面情绪没有压低温度：{temperature}"
    )
    tones = _tones(events)
    assert tones, "没有可朗读的句子"
    assert set(tones) == {"不悦"}, f"负面情绪下的语气应为不悦，实际 {tones}"
    # 语气必须真的到达合成端：只放进事件里不算数
    assert set(local_tones) == {"不悦"}, f"合成端收到的语气是 {local_tones}"


def test_positive_mood_raises_temperature(monkeypatch, tmp_path) -> None:
    store = AffectStore(tmp_path)
    now = time.time()
    happy = affect.neutral(now)
    for index in range(3):
        happy = affect.stimulate(happy, "user_praise", now + index * 0.5)
    store.save("thread-happy", happy)

    _events, temperature, _, _tones_sent = _run(monkeypatch, tmp_path, "thread-happy")
    assert temperature is not None and temperature > affect.TEMP_BASE, (
        f"正面情绪没有抬高温度：{temperature}"
    )


def test_mood_hint_reaches_system_prompt(monkeypatch, tmp_path) -> None:
    """负面情绪必须进入提示词，否则模型只会用默认口吻念同一段话。"""
    store = AffectStore(tmp_path)
    now = time.time()
    angry = affect.neutral(now)
    for index in range(5):
        angry = affect.stimulate(angry, "user_hostile", now + index * 0.5)
    store.save("thread-hint", angry)

    _events, _temperature, messages, _tones_sent = _run(monkeypatch, tmp_path, "thread-hint")
    system = str(messages[0].content)
    assert "情绪" in system or "烦躁" in system
    assert "事实、判断、审批与安全结论必须和平时" in system
    # 授权也要真的进到 system：只写「不要热情铺垫」会让模型顺着认领，
    # 只写「可以表达不认同」仍不够，必须带上可执行的争辩动作。
    assert "争一句" in system


def test_sentiment_updates_persisted_mood(monkeypatch, tmp_path) -> None:
    """态度判定要真的落到情绪上，并且从下一轮开始生效。"""
    from tlb_agent.voice.expression import SentimentStimulus

    stimulus = SentimentStimulus(hostility=0.9)
    events, _temperature, _messages, _tones_sent = _run(
        monkeypatch, tmp_path, "thread-judged", sentiment=stimulus
    )

    # 本轮开头先发一次快照（此时还没判定），判定结果在后台落盘
    assert len(_emotion_events(events)) >= 1
    saved = AffectStore(tmp_path).load("thread-judged", now=time.time())
    assert saved.tension > affect.BASE["tension"] + 0.05, "辱骂判定没有落到情绪上"

    # 下一轮：同一句话应当已经带着上一轮积累的负面——这就是「连续」
    monkeypatch.setattr(dialogue, "judge_sentiment", lambda **_k: _none())
    second_events, second_temperature, _m, _t = _run(monkeypatch, tmp_path, "thread-judged")
    first_snapshot = _emotion_events(second_events)[0]["state"]
    assert first_snapshot["tension"] > affect.BASE["tension"]
    assert second_temperature is not None and second_temperature < affect.TEMP_BASE


async def _none():
    return None


def test_tool_session_caps_temperature_at_baseline(monkeypatch, tmp_path) -> None:
    """挂了工具的会话里，正面情绪也不许把温度抬到基线以上。"""
    store = AffectStore(tmp_path)
    now = time.time()
    happy = affect.neutral(now)
    for index in range(4):
        happy = affect.stimulate(happy, "user_praise", now + index * 0.5)
    store.save("thread-tools", happy)

    req = _request("thread-tools").model_copy(update={"session_id": "session-1"})
    seen: dict = {}
    llm = FakeLLM()

    def fake_get_llm(settings, inference=None, session_id=None):
        seen["temperature"] = getattr(inference, "temperature", None)
        return llm

    async def fake_pcm(service, text, *, tone="自然"):
        return b""

    async def fake_sentiment(**_kwargs):
        return None

    monkeypatch.setattr(dialogue, "get_llm", fake_get_llm)
    monkeypatch.setattr(dialogue, "_local_pcm", fake_pcm)
    monkeypatch.setattr(dialogue, "_history_block", lambda: "")
    monkeypatch.setattr(dialogue, "judge_sentiment", fake_sentiment)

    service = _service(tmp_path)
    # 有 session 的路径需要 tool_tasks / speech 依赖；这里只关心温度计算，
    # 因此让流一开头就中断，只断言 get_llm 收到的参数。
    service.tool_tasks = SimpleNamespace(
        begin_turn=lambda *a, **k: None, current=lambda *a, **k: None
    )

    async def collect():
        try:
            return [event async for event in dialogue.reply_events(req, service)]
        except Exception:
            return []

    asyncio.run(collect())
    assert seen.get("temperature") is not None
    assert seen["temperature"] <= affect.TEMP_BASE


def test_proactive_turn_never_sends_placeholder_to_model(monkeypatch, tmp_path):
    """主动开口的占位「……」不能出现在送给模型的消息里。

    线上真实出现过：占位被当成用户发言落进历史，模型读到一串「用户：……」，
    于是在回答里问「我每条消息前都会出现省略号，你是不是在测试什么」。
    """
    llm = FakeLLM()
    monkeypatch.setattr(dialogue, "get_llm", lambda *args, **kwargs: llm)

    async def fake_pcm(service, text, *, tone="自然"):
        return b""

    async def fake_sentiment(**_kwargs):
        return None

    monkeypatch.setattr(dialogue, "_local_pcm", fake_pcm)
    monkeypatch.setattr(dialogue, "judge_sentiment", fake_sentiment)
    monkeypatch.setattr(dialogue, "_history_block", lambda: "")
    # 主动开口的素材在别处读账本，这里只关心消息装配，隔离掉它。
    import tlb_agent.voice.react as react_module

    monkeypatch.setattr(react_module, "_proactive_system_note", lambda *a, **k: "")

    req = DialogueRequest(
        request_id="req-proactive",
        window_id="main",
        thread_id="thread-proactive",
        messages=[DialogueMessage(role="user", content="……")],
        proactive=True,
    )

    async def run():
        return [event async for event in dialogue.reply_events(req, _service(tmp_path))]

    asyncio.run(run())

    human = [message for message in llm.messages if getattr(message, "type", "") == "human"]
    assert human, "模型至少应收到一条用户轮"
    assert human[-1].content == "（主动开口）"
    assert all("……" not in str(message.content) for message in llm.messages)



def test_formed_preference_reaches_system(monkeypatch, tmp_path) -> None:
    """成形的偏好要真的进 system，而且与这轮心情分开表述。"""
    from tlb_agent.voice import persona
    from tlb_agent.voice.persona_store import PersonaStore

    now = time.time()
    items: tuple = ()
    for index in range(3):
        items = persona.apply_structural(items, "hostility", now + index * 0.1)
    PersonaStore(tmp_path).save(items)

    _events, _temperature, messages, _tones_sent = _run(monkeypatch, tmp_path, "thread-pref")
    system = str(messages[0].content)
    assert "你的偏好" in system
    assert "不改变事实判断、审批与任务执行" in system


def test_unformed_preference_does_not_pollute_prompt(monkeypatch, tmp_path) -> None:
    """只被贬低两次还不算性格，不许白占提示词。"""
    from tlb_agent.voice import persona
    from tlb_agent.voice.persona_store import PersonaStore

    now = time.time()
    items: tuple = ()
    for index in range(2):
        items = persona.apply_structural(items, "hostility", now + index * 0.1)
    PersonaStore(tmp_path).save(items)

    _events, _temperature, messages, _tones_sent = _run(monkeypatch, tmp_path, "thread-pref2")
    assert "你的偏好" not in str(messages[0].content)
