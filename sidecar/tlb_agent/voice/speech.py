"""A foreground voice tool waits for its own player's acknowledgement."""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import VoiceError


# Per paragraph, never a deadline for the whole demonstration.
PLAYBACK_TIMEOUT_SECONDS = 120


class SpeakTextArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000, description="整段口语内容，最多2000字；播放器按句预取，直接整段传入，不必自己拆段。不含代码或Markdown。")
    segment_id: str = Field(min_length=1, max_length=80, description="本轮内段落的稳定ID；重试复用，相同ID不能换内容。")
    tone: Literal["自然", "疑问", "惊喜", "轻松", "认真"] = "自然"


@dataclass
class Segment:
    text: str
    tone: str
    playback_id: str
    result: asyncio.Future
    ready: bool = False
    kind: str = "answer"
    enqueued: bool = False


class VoiceSpeech:
    def __init__(self, req, manager, emit):
        self.req, self.manager, self.emit = req, manager, emit
        self.segments: dict[str, Segment] = {}

    def current(self):
        return self.manager.current(self.req.session_id, self.req.window_id,
                                    self.req.request_id, self.req.turn_revision)

    @property
    def busy(self):
        return any(not segment.result.done() for segment in self.segments.values())

    def prepare(self, text: str, segment_id: str, tone: str = "自然", *, kind="answer") -> Segment:
        self.current()
        segment = self.segments.get(segment_id)
        if segment:
            if (segment.text, segment.tone, segment.kind) != (text, tone, kind):
                raise VoiceError("speech_segment_changed", "同一讲解段落不能更换内容")
        else:
            if not text.strip():
                raise VoiceError("empty_speech", "讲解内容不能为空")
            segment = Segment(text, tone, uuid.uuid4().hex, asyncio.get_running_loop().create_future(), kind=kind)
            self.segments[segment_id] = segment
        return segment

    async def speak(self, text: str, segment_id: str, tone: str = "自然", *, kind="answer") -> dict:
        segment = self.prepare(text, segment_id, tone, kind=kind)
        # 整篇朗读要按实际长度放宽等待：120 字约 40 秒，700 字就超过固定 120 秒了。
        budget = min(900, max(PLAYBACK_TIMEOUT_SECONDS, len(text) / 3 + 60))
        try:
            async with asyncio.timeout(budget):
                # Only the creator enqueues speech; duplicates await the same receipt.
                if not segment.enqueued:
                    segment.enqueued = True
                    await self.emit(text, segment.playback_id, tone)
                result = await asyncio.shield(segment.result)
        except TimeoutError:
            self.finish(segment.playback_id, False, "等待本段讲解播放确认超时")
            result = segment.result.result()
        self.current()
        return result

    def segment(self, playback_id: str) -> Segment:
        for segment in self.segments.values():
            if segment.playback_id == playback_id:
                return segment
        raise VoiceError("speech_not_found", "讲解请求已失效", 409)

    def finish(self, playback_id: str, completed: bool, message: str):
        segment = self.segment(playback_id)
        if not segment.result.done():
            segment.result.set_result({"ok": completed, "playback_completed": completed,
                                       "playback_id": playback_id, "message": message})

    def synthesized(self, playback_id: str, has_audio: bool, error: str):
        segment = self.segment(playback_id)
        segment.ready = has_audio and not error
        if not segment.ready:
            self.finish(playback_id, False, error or "no_audio")

    def acknowledge(self, req) -> dict:
        if (req.session_id, req.window_id, req.request_id, req.turn_revision) != (
                self.req.session_id, self.req.window_id, self.req.request_id, self.req.turn_revision):
            raise VoiceError("stale_turn", "讲解不属于当前语音轮次", 409)
        self.current()
        segment = self.segment(req.playback_id)
        if req.playback_completed and not segment.ready:
            raise VoiceError("speech_not_ready", "讲解音频尚未生成完成", 409)
        self.finish(req.playback_id, req.playback_completed,
                    "播放器确认本段播完" if req.playback_completed else "播放器未确认完整播放")
        return segment.result.result()

    def close(self):
        for segment in self.segments.values():
            if not segment.result.done():
                segment.result.cancel()
