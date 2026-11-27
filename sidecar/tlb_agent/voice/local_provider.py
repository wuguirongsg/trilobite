"""本地语音 provider 适配层。

在 ``local_engine`` 之上提供与豆包路径等价的两项能力：

- ``LocalAsrSession``：把流式进来的 PCM 累积成整段，结束时一次性识别。
  本地 SenseVoice 是非流式模型，因此不产生 ``partial`` 事件——这是既有
  设计文档接受的取舍，路由层据此只在结束时下发 ``transcript``。
- ``local_synthesize``：把五档 ``tone`` 映射为音色与语速后合成 WAV。

映射表是固定常量而非模型即兴发挥，保证同一 tone 的输出可复现。
Kokoro 没有独立音高/情绪参数，只能用音色与语速近似豆包的语气控制，
具体数值需真人试听校准。
"""

from __future__ import annotations

from .local_engine import LocalEngineError, LocalVoiceEngine
from .models import MAX_AUDIO_BYTES, VoiceError

# 语气档 → (音色 sid, 语速)。初始值，待真人试听校准后固化。
#
# 后三档（不悦/低落/兴奋）由情绪派生（REQ-EMO-2）。Kokoro 没有情绪或音高参数，
# 这一层只能用「语速 + 音色」做近似，所以负面的区分度天然弱于豆包那条
# context_texts 自然语言指令路径。这里刻意让语速差异比前五档更大一点，
# 否则本地听起来会像同一句话重复播放。
TONE_PRESETS: dict[str, tuple[int, float]] = {
    "自然": (0, 1.00),
    "疑问": (0, 1.04),
    "惊喜": (0, 1.14),
    "轻松": (0, 1.08),
    "认真": (0, 0.96),
    "不悦": (0, 0.93),
    "低落": (0, 0.88),
    "兴奋": (0, 1.18),
}

# 与 models.MAX_AUDIO_BYTES 对齐：16000 * 2 * 30。
MAX_LOCAL_PCM_BYTES = MAX_AUDIO_BYTES


def map_engine_error(exc: LocalEngineError) -> VoiceError:
    """把引擎错误码翻译成对外的 VoiceError，避免把内部细节泄给前端。"""
    if exc.code == "local_model_missing":
        return VoiceError(
            "local_model_missing",
            "本地语音模型未就绪，请在设置中下载或指定模型目录",
            409,
        )
    if exc.code == "local_dependency_missing":
        return VoiceError(
            "local_runtime_missing", "语音运行环境不完整，请重新安装本地语音", 409
        )
    if exc.code in {"local_engine_not_configured", "local_engine_unavailable"}:
        return VoiceError("local_engine_unavailable", exc.message, 409)
    if exc.code == "local_engine_timeout":
        return VoiceError("local_inference_timeout", "本地语音推理超时", 504)
    return VoiceError("local_inference_failed", "本地语音推理失败", 500)


class LocalAsrSession:
    """累积单段 PCM；超出上限时标记溢出，在 finish 时明确拒绝。"""

    def __init__(self, engine: LocalVoiceEngine) -> None:
        self._engine = engine
        self._buffer = bytearray()
        self._overflow = False
        self._finished = False

    @property
    def overflow(self) -> bool:
        return self._overflow

    @property
    def bytes_received(self) -> int:
        return len(self._buffer)

    def feed(self, data: bytes) -> bool:
        """追加 PCM；返回 False 表示已溢出、后续数据会被丢弃。"""
        if self._finished or self._overflow:
            return False
        if len(self._buffer) + len(data) > MAX_LOCAL_PCM_BYTES:
            self._overflow = True
            self._buffer.clear()
            return False
        self._buffer.extend(data)
        return True

    async def finish(self) -> str:
        self._finished = True
        if self._overflow:
            raise VoiceError(
                "audio_too_long", "本地语音单段音频上限为 30 秒", 413
            )
        if not self._buffer:
            return ""
        try:
            return await self._engine.transcribe(bytes(self._buffer))
        except LocalEngineError as exc:
            raise map_engine_error(exc) from exc


async def local_synthesize(
    engine: LocalVoiceEngine, text: str, *, tone: str = "自然"
) -> bytes:
    sid, speed = TONE_PRESETS.get(tone, TONE_PRESETS["自然"])
    try:
        wav, _rate = await engine.synthesize(text, sid=sid, speed=speed)
    except LocalEngineError as exc:
        raise map_engine_error(exc) from exc
    return wav


class LocalStreamSession:
    """连续会话下的本地分段识别。

    SenseVoice 是非流式模型，给不出 partial。切段交给前端已有的 VadGate：
    它按自己的自适应基线判「这段说完了」，服务端只把这一段 PCM 整段送进引擎。
    刻意不在服务端再跑一套能量 VAD——两套门限各自自适应，边界必然差几十到几百
    毫秒，而前端会用 ``after_local_end`` 把越界的 transcript 丢掉，反而更难对齐。
    """

    def __init__(self, engine: LocalVoiceEngine) -> None:
        self._engine = engine
        self._buffer = bytearray()
        self._offset = 0

    @property
    def bytes_received(self) -> int:
        return self._offset

    def feed(self, data: bytes) -> None:
        """追加 PCM；超过单段上限时抛错，由路由层结束会话。"""
        if len(self._buffer) + len(data) > MAX_LOCAL_PCM_BYTES:
            raise VoiceError("audio_too_long", "本地语音单段音频上限为 30 秒", 413)
        self._buffer.extend(data)

    async def flush(self) -> tuple[str, int]:
        """识别当前缓冲并清空，返回 (文本, 该段结束时的毫秒偏移)。

        ``end_time`` 用已收到的音频字节数换算，因此天然单调递增，
        与前端 ``lastTranscriptEndMs`` 的比较语义一致。
        """
        if not self._buffer:
            return "", self._offset // 32
        pcm = bytes(self._buffer)
        self._buffer.clear()
        self._offset += len(pcm)
        end_ms = self._offset // 32
        try:
            return await self._engine.transcribe(pcm), end_ms
        except LocalEngineError as exc:
            raise map_engine_error(exc) from exc
