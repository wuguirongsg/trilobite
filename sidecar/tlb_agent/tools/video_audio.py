"""视频音轨转写：ffmpeg 抽 16k 单声道 PCM → 本地 SenseVoice 分段识别。

为什么单独一个模块：
- 画面理解和语音转写是两条独立通道，失败互不影响——视觉模型挂了仍然该有
  语音文字，本地引擎没装也不该让画面分析失败。
- 转写走本地模型而不是豆包/云 ASR：视频动辄几分钟，云端按时长计费且要上传
  完整音轨；SenseVoice int8 在 CPU 上够快，也避免把用户视频内容发出去。

与语音机器人的关系：复用同一个 worker 与同一份模型权重，但**不依赖**
`asr_provider` 配置——把语音机器人切到豆包时，视频转写不该跟着失效。
反过来说：语音模型没下载（voice-engine 缺文件）时这里返回一句明确原因，
而不是静默给出没有语音的空结果。

边界：只读解码，PCM 只存在于内存，不落盘。
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from tlb_agent.core.settings import AgentSettings

SAMPLE_RATE = 16000
#: 单段时长。SenseVoice 是离线非流式模型，长音频一次 decode 内存与耗时都线性涨；
#: 30s 一段既能给出可用的时间戳颗粒度，又不会让单次推理变慢到超时。
SEGMENT_SECONDS = 30.0
#: 单个视频最多转写这么长的音频。再长就截断并明确告知，避免一次对话卡几分钟。
MAX_AUDIO_SECONDS = 600.0
EXTRACT_TIMEOUT_SECONDS = 120
MAX_PCM_BYTES = SAMPLE_RATE * 2 * int(MAX_AUDIO_SECONDS)

_ASR_TAG = re.compile(r"<\|[^|]*\|>")
_SPACES = re.compile(r"[ \t\u3000]{2,}")


# --- 文本与切分（纯函数，可单测） ---------------------------------------------


def clean_asr_text(text: str) -> str:
    """去掉 SenseVoice 的语言/情绪标签与多余空白。

    sherpa-onnx 通常已清洗，但不同版本对 `<|zh|><|NEUTRAL|>` 一类前缀的处理不一致；
    这里再兜一次，避免把控制标签当正文喂给主模型。
    """
    cleaned = _ASR_TAG.sub("", text or "")
    lines = [line.strip() for line in cleaned.splitlines()]
    joined = " ".join(line for line in lines if line)
    return _SPACES.sub(" ", joined).strip()


def plan_segments(
    total_seconds: float,
    *,
    segment_seconds: float = SEGMENT_SECONDS,
    max_seconds: float = MAX_AUDIO_SECONDS,
) -> tuple[list[tuple[float, float]], bool]:
    """把时长按段切开。返回 ([(start, end)...], 是否被截断)。"""
    total = max(0.0, float(total_seconds or 0.0))
    if total <= 0:
        return [], False
    limit = min(total, max_seconds)
    seg = max(1.0, float(segment_seconds))
    out: list[tuple[float, float]] = []
    cursor = 0.0
    while cursor < limit - 0.05:
        end = min(cursor + seg, limit)
        out.append((cursor, end))
        cursor = end
    return out, total > limit + 0.05


def _format_ts(seconds: float) -> str:
    total = max(0.0, float(seconds))
    minutes, secs = divmod(total, 60)
    return f"{int(minutes):02d}:{secs:05.2f}"


@dataclass(frozen=True)
class AudioSegment:
    start: float
    end: float
    text: str


@dataclass
class AudioTranscript:
    segments: list[AudioSegment] = field(default_factory=list)
    ok: bool = True
    reason: str = ""
    elapsed: float = 0.0
    covered: tuple[float, float] = (0.0, 0.0)
    truncated: bool = False
    engine_label: str = ""

    @property
    def has_speech(self) -> bool:
        return any(seg.text.strip() for seg in self.segments)


def render_transcript(result: AudioTranscript) -> str:
    """把转写结果渲染成可注入主模型的 Markdown。失败也给出原因，不留空。"""
    if not result.ok:
        return f"### 语音转写\n- 未转写：{result.reason}"

    start, end = result.covered
    head = (
        f"### 语音转写（{result.engine_label}，覆盖 {_format_ts(start)}–{_format_ts(end)}，"
        f"耗时 {result.elapsed:.1f}s）"
    )
    if result.truncated:
        head += f"\n- 音频超过 {int(MAX_AUDIO_SECONDS)}s，只转写了开头部分"
    if not result.has_speech:
        return head + "\n- 未识别到人声（可能是纯音乐、环境音或静音）"
    lines = [head]
    for seg in result.segments:
        if not seg.text.strip():
            continue
        lines.append(f"- [{_format_ts(seg.start)}–{_format_ts(seg.end)}] {seg.text.strip()}")
    return "\n".join(lines)


# --- 本地引擎定位 -------------------------------------------------------------


@dataclass(frozen=True)
class LocalAsr:
    python: Path
    worker: Path
    models_root: Path
    num_threads: int = 2


def _voice_local_config(settings: AgentSettings) -> dict:
    """从注入的语音配置里取 local 段；配置缺失时返回空 dict（走默认路径）。"""
    raw = (settings.tlb_voice_config or "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    local = payload.get("local") if isinstance(payload, dict) else None
    return local if isinstance(local, dict) else {}


def _venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def resolve_local_asr(settings: AgentSettings) -> tuple[LocalAsr | None, str]:
    """定位本地语音引擎。返回 (可用目标, 不可用原因)。"""
    from tlb_agent.core.paths import data_root

    local = _voice_local_config(settings)
    base = Path(settings.tlb_app_data_dir).expanduser() if settings.tlb_app_data_dir else data_root()
    engine_root = base / "voice-engine"

    models_raw = str(local.get("models_root") or "").strip()
    models_root = Path(models_raw).expanduser() if models_raw else engine_root / "models"
    python_raw = str(local.get("engine_python") or "").strip()
    python = Path(python_raw).expanduser() if python_raw else _venv_python(engine_root / "venv")
    worker = Path(__file__).resolve().parent.parent / "voice" / "local_worker.py"

    try:
        num_threads = int(local.get("num_threads") or 2)
    except (TypeError, ValueError):
        num_threads = 2

    if not python.is_file():
        return None, (
            "本地语音引擎未安装（缺少 voice-engine 解释器）。"
            "可在 设置 → 语音 里安装本地语音后重试。"
        )
    if not worker.is_file():
        return None, f"找不到语音 worker 脚本: {worker}"
    asr_dir = models_root / "sensevoice"
    missing = [name for name in ("model.int8.onnx", "tokens.txt") if not (asr_dir / name).is_file()]
    if missing:
        return None, (
            "SenseVoice 模型未下载（缺少 " + ", ".join(missing) + "）。"
            "可在 设置 → 语音 里下载语音模型后重试。"
        )
    return LocalAsr(python=python, worker=worker, models_root=models_root,
                    num_threads=max(1, min(8, num_threads))), ""


# --- PCM 抽取 ----------------------------------------------------------------


class AudioExtractError(RuntimeError):
    """可预期的音轨抽取失败。"""


def extract_pcm(
    path: str | Path,
    *,
    start_seconds: float = 0.0,
    duration: float | None = None,
    timeout: int = EXTRACT_TIMEOUT_SECONDS,
) -> bytes:
    """抽 16kHz/单声道/16bit PCM 到内存。只取音频，不带视频流（-vn）。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioExtractError(
            "未找到 ffmpeg，无法抽取音轨。macOS 可执行 `brew install ffmpeg`，"
            "Ubuntu 可执行 `sudo apt install ffmpeg` 后重试。"
        )

    argv = [ffmpeg, "-nostdin", "-v", "error"]
    start = max(0.0, float(start_seconds or 0.0))
    if start > 0:
        argv += ["-ss", f"{start:.3f}"]
    argv += ["-i", str(path)]
    if duration is not None and duration > 0:
        argv += ["-t", f"{min(float(duration), MAX_AUDIO_SECONDS):.3f}"]
    argv += [
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
        "-f", "s16le", "-acodec", "pcm_s16le", "-",
    ]

    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise AudioExtractError(f"抽取音轨超时（>{timeout}s）") from exc

    if proc.returncode != 0 or not proc.stdout:
        detail = (proc.stderr or b"").decode("utf-8", "replace").strip()[:300]
        raise AudioExtractError(f"抽取音轨失败: {detail or '没有产出音频数据'}")

    pcm = proc.stdout
    if len(pcm) > MAX_PCM_BYTES:
        pcm = pcm[:MAX_PCM_BYTES]
    return pcm


# --- 转写编排 ----------------------------------------------------------------


async def transcribe_video_audio(
    path: str | Path,
    *,
    duration: float = 0.0,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    settings: AgentSettings | None = None,
    segment_seconds: float = SEGMENT_SECONDS,
    language: str = "auto",
) -> AudioTranscript:
    """转写视频音轨。任何失败都收口成 ok=False + reason，不向上抛。"""
    settings = settings or AgentSettings()
    target, reason = resolve_local_asr(settings)
    if target is None:
        return AudioTranscript(ok=False, reason=reason)

    # 采样窗口与画面共用一套口径：只看某一段时，语音也只转写那一段。
    total = max(0.0, float(duration or 0.0))
    start = 0.0 if start_seconds is None else max(0.0, float(start_seconds))
    end = total if end_seconds is None else float(end_seconds)
    if end <= 0 or (total > 0 and end > total):
        end = total
    if end <= start:
        start, end = 0.0, total
    span = max(0.0, end - start)
    plans, truncated = plan_segments(
        span, segment_seconds=segment_seconds, max_seconds=MAX_AUDIO_SECONDS
    )
    if not plans:
        return AudioTranscript(ok=False, reason="视频没有可用的时长信息，无法定位音轨")

    started_at = time.monotonic()
    try:
        pcm = await asyncio.to_thread(
            extract_pcm, path, start_seconds=start, duration=span
        )
    except AudioExtractError as exc:
        return AudioTranscript(ok=False, reason=str(exc), truncated=truncated)
    except Exception as exc:  # noqa: BLE001 - 未知异常也要变成可读原因
        return AudioTranscript(ok=False, reason=f"抽取音轨异常: {exc}", truncated=truncated)

    engine_label = "本地 SenseVoice"
    segments: list[AudioSegment] = []
    from tlb_agent.voice.local_engine import LocalEngineError, LocalVoiceEngine

    engine = LocalVoiceEngine(
        python=str(target.python),
        worker=target.worker,
        models_root=target.models_root,
        num_threads=target.num_threads,
        # 一段 30s 音频在 CPU 上远不到 90s；给足余量但不无限等。
        request_timeout=120.0,
    )
    try:
        for seg_start, seg_end in plans:
            begin = int(seg_start * SAMPLE_RATE) * 2
            finish = int(seg_end * SAMPLE_RATE) * 2
            chunk = pcm[begin:finish]
            if len(chunk) < SAMPLE_RATE:  # 不足 0.5s 的碎片没有识别价值
                continue
            text = await engine.transcribe(chunk, SAMPLE_RATE, language=language)
            segments.append(
                AudioSegment(
                    start=start + seg_start,
                    end=start + seg_end,
                    text=clean_asr_text(text),
                )
            )
    except LocalEngineError as exc:
        return AudioTranscript(
            ok=False,
            reason=f"{exc.message}（{exc.code}）",
            segments=segments,
            elapsed=time.monotonic() - started_at,
            truncated=truncated,
        )
    except Exception as exc:  # noqa: BLE001
        return AudioTranscript(
            ok=False,
            reason=f"本地语音转写异常: {type(exc).__name__}: {exc}",
            segments=segments,
            elapsed=time.monotonic() - started_at,
            truncated=truncated,
        )
    finally:
        await engine.stop()

    return AudioTranscript(
        segments=segments,
        ok=True,
        elapsed=time.monotonic() - started_at,
        covered=(start, min(start + span, start + len(plans) * segment_seconds)),
        truncated=truncated,
        engine_label=engine_label,
    )



#: 长视频后台转写时单个窗口的时长。extract_pcm 会把 PCM 全读进内存，
#: 1 小时音频是 115MB，所以按窗口切开跑，内存与单次耗时都可控。
LONG_AUDIO_WINDOW_SECONDS = MAX_AUDIO_SECONDS
#: 后台转写最多覆盖这么长。超出部分不转写，并在结果里写明。
LONG_AUDIO_MAX_SECONDS = 3 * 3600.0


async def transcribe_video_audio_long(
    path: str | Path,
    *,
    duration: float = 0.0,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    settings: AgentSettings | None = None,
    segment_seconds: float = SEGMENT_SECONDS,
    language: str = "auto",
    window_seconds: float = LONG_AUDIO_WINDOW_SECONDS,
    max_seconds: float = LONG_AUDIO_MAX_SECONDS,
) -> AudioTranscript:
    """按窗口分段转写整条音轨，供长视频后台建立索引。

    与 ``transcribe_video_audio`` 的区别只在编排：那个函数单次最多 10 分钟
    （PCM 全读进内存），这个函数把窗口首尾相接跑完再合并段，时间戳保持连续。
    任何一段失败不会丢掉已转好的部分——半份文字稿比一份空的更有用。
    """
    settings = settings or AgentSettings()
    total = max(0.0, float(duration or 0.0))
    start = 0.0 if start_seconds is None else max(0.0, float(start_seconds))
    end = total if end_seconds is None else float(end_seconds)
    if end <= 0 or (total > 0 and end > total):
        end = total
    if end <= start:
        start, end = 0.0, total
    span = max(0.0, end - start)
    if span <= 0:
        return AudioTranscript(ok=False, reason="视频没有可用的时长信息，无法定位音轨")

    window = max(30.0, float(window_seconds))
    limit = min(span, max(window, float(max_seconds)))
    started_at = time.monotonic()

    merged: list[AudioSegment] = []
    engine_label = ""
    failure = ""
    cursor = 0.0
    covered_to = start
    while cursor < limit - 0.05:
        piece = min(window, limit - cursor)
        result = await transcribe_video_audio(
            path,
            duration=total,
            start_seconds=start + cursor,
            end_seconds=start + cursor + piece,
            settings=settings,
            segment_seconds=segment_seconds,
            language=language,
        )
        engine_label = result.engine_label or engine_label
        merged.extend(result.segments)
        if not result.ok:
            failure = result.reason
            break
        cursor += piece
        covered_to = start + cursor

    truncated = span > limit + 0.05
    if failure and not merged:
        return AudioTranscript(
            ok=False,
            reason=failure,
            elapsed=time.monotonic() - started_at,
            covered=(start, covered_to),
            truncated=truncated,
            engine_label=engine_label,
        )

    return AudioTranscript(
        segments=merged,
        ok=True,
        reason=failure,
        elapsed=time.monotonic() - started_at,
        covered=(start, covered_to),
        truncated=truncated,
        engine_label=engine_label,
    )
