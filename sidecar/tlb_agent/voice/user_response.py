"""Turn-local, playback-gated user input. No polling or additional model calls."""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import TurnRequest, VoiceError

RESPONSE_GRACE_SECONDS = 15


class WaitForUserArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=120, description="讲完当前一步后问用户的一句短问题；工具会朗读，勿提前重复朗读。")
    timeout_seconds: Literal[10, 20] = 20


class UserResponseInput(TurnRequest):
    model_config = ConfigDict(extra="forbid")
    wait_id: str = Field(min_length=1, max_length=80)
    input_id: str = Field(min_length=1, max_length=80)
    action: Literal["speech_start", "reply", "ignore"]
    text: str = Field(default="", max_length=2000)


class UserResponseWait:
    def __init__(self, req, speech, emit, progress):
        self.req, self.speech, self.emit, self.progress = req, speech, emit, progress
        self.wait_id = ""
        self.result = None
        self.phase = "finished"
        self.deadline = 0.0
        self.started = 0.0
        self.hold_started = 0.0
        self.hold_until = 0.0
        self.input_id = ""
        self.receipt = None
        self.completed: dict[str, dict] = {}
        self.arguments: dict[str, tuple] = {}
        self.grace_used = 0.0

    async def publish(self, remaining_ms=0):
        await self.emit({"type": "user_wait", "wait_id": self.wait_id, "phase": self.phase,
                         "step": self.progress.step if self.progress else 1,
                         "label": "Waiting for your reply" if self.progress and self.progress.english else "等待你的回应",
                         "remaining_ms": max(0, remaining_ms), "playback_id": self.playback_id,
                         **({"response_text": self.result.result().get("response_text", ""),
                             "wait_status": self.result.result().get("status"),
                             "reason": self.result.result().get("error", "")}
                            if self.phase == "finished" and self.result.done() and not self.result.cancelled() else {})})

    async def wait(self, question: str, timeout_seconds: int, call_id: str):
        self.speech.current()
        if call_id in self.completed:
            if self.arguments[call_id] != (question, timeout_seconds):
                raise VoiceError("wait_arguments_changed", "同一次等待不能更换问题或时长", 409)
            return self.completed[call_id]
        if self.phase != "finished":
            raise VoiceError("wait_busy", "已经在等待用户回应", 409)
        self.wait_id = uuid.uuid4().hex
        self.result = asyncio.get_running_loop().create_future()
        self.receipt = None
        self.input_id = ""
        self.hold_started = self.hold_until = 0.0
        self.deadline = 0.0
        self.started = self.grace_used = 0.0
        self.phase = "prompting"
        segment_id = f"wait-{call_id}"
        self.playback_id = self.speech.prepare(question, segment_id).playback_id
        # Register before the question so a reply at the playback/ack boundary
        # has a destination even before the countdown event crosses the wire.
        await self.publish()
        try:
            spoken = await self.speech.speak(question, segment_id)
            if not spoken.get("playback_completed"):
                return {"ok": False, "status": "cancelled", "error": "question_not_played"}
            started = self.started = time.monotonic()
            self.deadline = started + timeout_seconds
            self.phase = "waiting"
            while not self.result.done():
                self.speech.current()
                now = time.monotonic()
                if self.hold_until and now >= self.hold_until:
                    self.result.set_result({"ok": False, "status": "cancelled", "error": "response_incomplete",
                                            "message": "检测到用户讲话但没有完整回应，暂停讲解，不能当作静默继续。"})
                    break
                remaining = (self.deadline - self.hold_started if self.hold_until else self.deadline - now)
                await self.publish(int(max(0, remaining) * 1000))
                if not self.hold_until and remaining <= 0:
                    self.result.set_result({"ok": True, "status": "timed_out", "confirmed": False,
                                            "message": "没有收到用户回应；按用户设定继续教学，不代表已理解或确认。"})
                    break
                try:
                    await asyncio.wait_for(asyncio.shield(self.result), min(1, max(0.01, remaining)))
                except TimeoutError:
                    pass
            self.speech.current()
            value = self.result.result() | {"wait_id": self.wait_id, "waited_ms": int((time.monotonic() - started) * 1000)}
            self.completed[call_id] = value
            self.arguments[call_id] = (question, timeout_seconds)
            return value
        finally:
            self.phase = "finished"
            if not self.result.done():
                self.result.cancel()
            if not asyncio.current_task().cancelling():
                await self.publish()

    def release_hold(self):
        if self.hold_until and self.deadline:
            extension = max(0, min(time.monotonic(), self.hold_until) - max(self.hold_started, self.started))
            self.deadline += extension
            self.grace_used += extension
        self.hold_started = self.hold_until = 0.0

    def submit(self, req: UserResponseInput):
        self.speech.current()
        if (req.session_id, req.window_id, req.request_id, req.turn_revision, req.wait_id) != (
                self.req.session_id, self.req.window_id, self.req.request_id, self.req.turn_revision, self.wait_id):
            raise VoiceError("stale_wait", "这次等待已经失效", 409)
        if self.receipt and req.input_id == self.input_id:
            return self.receipt, False
        if self.phase == "finished" or self.result is None or self.result.done():
            raise VoiceError("stale_wait", "这次等待已经结束", 409)
        if self.deadline and not self.hold_until and time.monotonic() >= self.deadline:
            raise VoiceError("stale_wait", "回应已超过等待时间", 409)
        if req.action == "speech_start":
            if not self.hold_until and self.grace_used < RESPONSE_GRACE_SECONDS:
                self.hold_started = time.monotonic()
                self.hold_until = self.hold_started + RESPONSE_GRACE_SECONDS - self.grace_used
            return {"accepted": True}, False
        if req.action == "ignore":
            self.release_hold()
            return {"accepted": True}, False
        if not req.text.strip():
            raise VoiceError("empty_response", "用户回应不能为空")
        if self.hold_until and time.monotonic() >= self.hold_until:
            raise VoiceError("stale_wait", "用户回应窗口已经结束", 409)
        self.input_id = req.input_id
        self.receipt = {"accepted": True, "wait_id": self.wait_id, "input_id": req.input_id}
        self.result.set_result({"ok": True, "status": "responded", "response_text": req.text.strip(),
                               "input_id": req.input_id, "confirmed": False,
                               "message": "按用户回答重新决定：确认则继续，没懂则解释当前步，停止则终止；回答不是额外授权。"})
        return self.receipt, True

    def close(self):
        self.phase = "finished"
        if self.result and not self.result.done():
            self.result.cancel()
