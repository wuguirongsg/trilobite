"""本地连续会话的分段识别。

服务端不再自己跑 VAD，只按前端报的段边界把缓冲整段识别；这里锁定三件
容易回归的事：end_ms 由已收字节换算且单调递增、空段不产生 transcript、
单段超限要明确拒绝而不是悄悄截断。
"""

from __future__ import annotations

import asyncio

import pytest

from tlb_agent.voice.local_provider import LocalStreamSession
from tlb_agent.voice.models import MAX_AUDIO_BYTES, VoiceError


class FakeEngine:
    """只记录被识别的 PCM 长度，并依次吐出预设文本。"""

    def __init__(self, texts: list[str]) -> None:
        self._texts = list(texts)
        self.calls: list[int] = []

    async def transcribe(self, pcm: bytes) -> str:
        self.calls.append(len(pcm))
        return self._texts.pop(0) if self._texts else ""


def frame(ms: int) -> bytes:
    """16kHz 单声道 16bit：1ms = 32 字节。"""
    return b"\x00\x00" * (16 * ms)


def test_flush_returns_text_and_monotonic_end_ms() -> None:
    engine = FakeEngine(["第一句", "第二句"])
    session = LocalStreamSession(engine)

    async def scenario() -> tuple[tuple[str, int], tuple[str, int]]:
        session.feed(frame(800))
        first = await session.flush()
        session.feed(frame(400))
        second = await session.flush()
        return first, second

    (first_text, first_end), (second_text, second_end) = asyncio.run(scenario())
    assert (first_text, first_end) == ("第一句", 800)
    # 第二段的 end_time 是累计音频位置，不是段长；前端拿它和
    # lastTranscriptEndMs 比较，一旦回退就会被判成过期结果丢掉。
    assert (second_text, second_end) == ("第二句", 1200)


def test_flush_does_not_advance_offset_without_audio() -> None:
    engine = FakeEngine(["多余"])
    session = LocalStreamSession(engine)

    async def scenario() -> tuple[str, int]:
        session.feed(frame(300))
        await session.flush()
        return await session.flush()

    text, end_ms = asyncio.run(scenario())
    assert (text, end_ms) == ("", 300)
    # 空段不该调用引擎：没有人声时白跑一次推理会拖慢下一个真实分段。
    assert len(engine.calls) == 1


def test_buffer_is_cleared_between_segments() -> None:
    engine = FakeEngine(["a", "b"])
    session = LocalStreamSession(engine)

    async def scenario() -> None:
        session.feed(frame(200))
        await session.flush()
        session.feed(frame(150))
        await session.flush()

    asyncio.run(scenario())
    assert engine.calls == [200 * 32, 150 * 32]


def test_single_segment_over_limit_is_rejected() -> None:
    session = LocalStreamSession(FakeEngine([]))

    with pytest.raises(VoiceError) as excinfo:
        session.feed(b"\x00" * (MAX_AUDIO_BYTES + 2))

    assert excinfo.value.code == "audio_too_long"
