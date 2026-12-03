from __future__ import annotations

from typing import Literal
from dataclasses import dataclass
from pydantic import BaseModel, Field, model_validator

MAX_AUDIO_BYTES = 16000 * 2 * 30
MAX_PCM_BYTES = 1024 * 1024


@dataclass(frozen=True)
class SpeechFragment:
    text: str
    kind: Literal["answer", "status"] = "answer"


class VoiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status
        self.speech_text: str | None = None
        self.recoverable = False
        super().__init__(message)


class DoubaoConfig(BaseModel):
    asr_resource_id: Literal["volc.seedasr.sauc.duration", "volc.seedasr.sauc.concurrent"] = "volc.seedasr.sauc.duration"
    tts_resource_id: Literal["seed-tts-2.0"] = "seed-tts-2.0"
    speaker: str = Field(default="zh_female_vv_uranus_bigtts", min_length=1, max_length=128)
    # 主音色读不了的语言（如俄语）改走英语回答时用它朗读；默认中英双语的 Tina老师 2.0。
    fallback_speaker: str = Field(default="zh_female_yingyujiaoxue_uranus_bigtts", min_length=1, max_length=128)


class LocalVoiceConfig(BaseModel):
    """本地语音引擎配置。

    路径留空表示"未安装"，此时选择 local provider 会得到明确的
    ``local_engine_unavailable`` 而不是崩溃。
    """

    engine_python: str = Field(default="", max_length=1024)
    models_root: str = Field(default="", max_length=1024)
    num_threads: int = Field(default=2, ge=1, le=8)
    request_timeout_seconds: float = Field(default=90.0, gt=0, le=600)


class VoiceConfig(BaseModel):
    enabled: bool = False
    narration_enabled: bool = False
    credential_revision: int = 0
    asr_provider: Literal["doubao", "local"] = "doubao"
    tts_provider: Literal["doubao", "local"] = "doubao"
    doubao: DoubaoConfig = Field(default_factory=DoubaoConfig)
    local: LocalVoiceConfig = Field(default_factory=LocalVoiceConfig)


class VoiceRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=80)
    window_id: Literal["main", "companion-control"]


#: 语气协议值的唯一清单（REQ-EMO-2）。前五档由内容与旁白自选，后三档
#: 由后端情绪状态派生（不悦/低落/兴奋）。新增档位必须同时出现在：
#: 本文件 Literal、commentary.TONE_INSTRUCTIONS、local_provider.TONE_PRESETS、
#: ui 的 VoiceTone 与设置页下拉——test_voice_tone_parity 会跨端核对这本表。
TTS_TONES = ("自然", "疑问", "惊喜", "轻松", "认真", "不悦", "低落", "兴奋")


class TtsRequest(VoiceRequest):
    text: str = Field(min_length=1, max_length=120)
    # 设置页试听：只允许用配置里的主语色合成，不换备用/专用音色。
    preview: bool = False
    tone: Literal["自然", "疑问", "惊喜", "轻松", "认真", "不悦", "低落", "兴奋"] = "自然"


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


class DialogueAttachment(BaseModel):
    """本轮用户显式附加的一个文件（REQ-COMP-ATTACH）。

    只带路径和身份：内容由主进程按用户点名的这一份去读，前端不搬运字节，
    也就没有「界面上传了一份、后端读的是另一份」的空间。
    """

    path: str = Field(min_length=1, max_length=1024)
    name: str = Field(default="", max_length=256)
    mime_type: str = Field(default="", max_length=128)


class DialogueMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)
    # 只有用户消息会带附件；历史回放时它不再有效（后端只读最后一条用户消息）。
    attachments: list[DialogueAttachment] = Field(default_factory=list, max_length=5)


class DialogueRequest(VoiceRequest):
    # Foreground history stays separate from the B inbox.
    notification_id: str | None = Field(default=None, min_length=1, max_length=128)
    messages: list[DialogueMessage] = Field(min_length=1, max_length=20)
    session_id: str | None = Field(default=None, min_length=1, max_length=80)
    turn_revision: int | None = Field(default=None, ge=1)
    # 会话段（REQ-196）：由 /thread/resume 给出。缺省时后端自己解析一段，
    # 保证老客户端也能把轮次落到某个段里，而不是散成无主记录。
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    # 主动开口（REQ-292）：用户这轮没有新发言，是机器人自己接话。它不能落成
    # 用户轮，否则下次回到这段历史时会显示一条用户没说过的话；模型也据此
    # 走「自然接一句」而不是「回答一条消息」。
    proactive: bool = False
    # 第几次主动开口（0 起）：第二次起只许收尾，不许继续追问同一件事。
    proactive_attempt: int = 0
    # 界面语言（REQ-299）：用户还没说过话时，语音回答靠它兜底。
    # 只用来决定「说什么语言」，不改变界面本身的渲染语言。
    locale: str = Field(default="", max_length=16)
    # 本轮该用的语言（REQ-299）：由后端按「本轮话语 > 本段语种 > 界面语言」算好
    # 写回，不接受客户端指定——否则等于让前端决定模型用什么语言回答。
    language: str = Field(default="", max_length=8)

    @model_validator(mode="after")
    def session_and_revision(self):
        if (self.session_id is None) != (self.turn_revision is None):
            raise ValueError("session_id and turn_revision are required together")
        return self


class ThreadDetailRequest(VoiceRequest):
    """要展开哪一段的历史（REQ-197）。"""

    thread_id: str = Field(min_length=1, max_length=80)


class SessionRequest(VoiceRequest):
    session_id: str = Field(min_length=1, max_length=80)


class TurnRequest(SessionRequest):
    turn_revision: int = Field(ge=1)


class PlaybackAck(TurnRequest):
    playback_id: str = Field(min_length=1, max_length=80)
    playback_completed: bool


class QueryCancelRequest(SessionRequest):
    tool_task_id: str = Field(min_length=1, max_length=80)


class QueryResultsRequest(TurnRequest):
    after_seq: int = Field(default=0, ge=0)


class BNotificationAck(SessionRequest):
    notification_id: str = Field(min_length=1, max_length=128)



class AuthDecision(VoiceRequest):
    """用户对一条语音授权请求的决定（REQ-204）。

    只带 auth_id 与结论：工具名和参数摘要已经在下发的 ``auth_required`` 事件里，
    再传一遍就等于给了前端改掉「批准的是哪一件事」的机会。
    """

    auth_id: str = Field(min_length=1, max_length=80)
    approved: bool
