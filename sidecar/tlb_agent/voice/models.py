from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

MAX_AUDIO_BYTES = 16000 * 2 * 30
MAX_PCM_BYTES = 1024 * 1024


class VoiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status
        self.speech_text: str | None = None
        super().__init__(message)


class DoubaoConfig(BaseModel):
    asr_resource_id: Literal["volc.seedasr.sauc.duration", "volc.seedasr.sauc.concurrent"] = "volc.seedasr.sauc.duration"
    tts_resource_id: Literal["seed-tts-2.0"] = "seed-tts-2.0"
    speaker: str = Field(default="zh_female_vv_uranus_bigtts", min_length=1, max_length=128)


class VoiceConfig(BaseModel):
    enabled: bool = False
    narration_enabled: bool = False
    credential_revision: int = 0
    asr_provider: Literal["doubao"] = "doubao"
    tts_provider: Literal["doubao"] = "doubao"
    doubao: DoubaoConfig = Field(default_factory=DoubaoConfig)


class VoiceRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=80)
    window_id: Literal["main", "companion-control"]


class TtsRequest(VoiceRequest):
    text: str = Field(min_length=1, max_length=120)
    tone: Literal["自然", "疑问", "惊喜", "轻松", "认真"] = "自然"


class NarrationRequest(VoiceRequest):
    run_id: str = Field(min_length=1, max_length=80)
    conversation_id: str = Field(min_length=1, max_length=120)
    source_seq: int = Field(ge=0)
    kind: Literal["start", "commentary", "done", "error", "auth_required"]


class ControlRequest(BaseModel):
    enabled: bool
    narration_enabled: bool


class CaptureStart(BaseModel):
    type: Literal["start"]
    token: str = Field(min_length=1, max_length=128)
    capture_id: str = Field(min_length=1, max_length=80)
    window_id: Literal["main", "companion-control"]
    conversation_id: str = Field(min_length=1, max_length=120)
    audio: dict
    continuous: bool = False


class DialogueMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class DialogueRequest(VoiceRequest):
    # This prototype carries only this voice session's history, never B's inbox.
    messages: list[DialogueMessage] = Field(min_length=1, max_length=20)
