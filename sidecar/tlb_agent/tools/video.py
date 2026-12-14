"""视频理解工具：本地解码采样，把视频交给视觉模型理解（REQ-330 / REQ-332）。

为什么先做「帧采样 + 视觉模型」而不是直接传原生视频：宿主运行时不一定带
ffmpeg（用户机器上通常有，发行包环境不一定），更不一定配了支持原生视频输入的
provider。帧采样只需要一个能看图的模型，就能把「视频里发生了什么」变成主模型
可读的时间轴文本，是所有 provider 都能走的通道。原生视频通道作为可选增强，
在 settings 里配置后由 _use_native_video() 放行。

边界：本模块只做只读解码，不写用户目录（临时帧落在系统临时目录并立刻清理）。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool

from tlb_agent.core.settings import AgentSettings
from tlb_agent.tools.video_audio import (
    AudioTranscript,
    render_transcript,
    transcribe_video_audio,
    transcribe_video_audio_long,
)
from tlb_agent.tools.video_index import (
    STRATEGIES,
    VideoPlan,
    VideoSignals,
    plan_video,
    scan_signals,
)

# 与前端 fileAttachments.ts 的 video 扩展名保持一致；两边不一致会导致
# 「界面认成视频、后端当文档」这种难查的偏差。
VIDEO_EXTS = frozenset({
    ".mp4", ".m4v", ".mov", ".webm", ".mkv",
    ".avi", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp",
})

def is_video_file(mime_type: str = "", path: str = "") -> bool:
    """视频判定：mime 优先，扩展名兜底（前端 mime 未知时会退化成 octet-stream）。"""
    if (mime_type or "").lower().startswith("video/"):
        return True
    if not path:
        return False
    return Path(path).suffix.lower() in VIDEO_EXTS


DEFAULT_FRAMES = 12
MAX_FRAMES = 24
MIN_FRAMES = 2
DEFAULT_MAX_EDGE = 1024
MAX_EDGE_LIMIT = 1568
PROBE_TIMEOUT_SECONDS = 30
EXTRACT_TIMEOUT_SECONDS = 120
# 单帧 JPEG 上限：超过说明缩放没生效，宁可报错也不要塞进请求。
MAX_FRAME_BYTES = 4 * 1024 * 1024

# 聊天里发视频时最多等语音转写这么久；超时就先把画面结论给出去，
# 转写在后台继续，完成后写入文字稿文件并在待办里补一条。
CHAT_TRANSCRIPT_WAIT_SECONDS = 6.0
# 工具调用是模型显式要求「看清楚」，可以多等一会，但也不能让一轮对话僵住。
TOOL_TRANSCRIPT_WAIT_SECONDS = 45.0
# 内联进上下文的最大转写字数，超过就只给目录（每段锚点），全文落到文字稿文件。
INLINE_TRANSCRIPT_CHARS = 3000
# 场景检测与语音探测的总预算：再长就降级，不能为了判断策略把首响应拖到分钟级。
SIGNAL_SCENE_TIMEOUT_SECONDS = 20.0
SIGNAL_AUDIO_TIMEOUT_SECONDS = 20.0

TRANSCRIPT_DIR_NAME = "video-transcripts"
# 后台转写任务必须持引用，否则可能被 GC 掉，用户永远等不到那条补充。
_BACKGROUND_TASKS: set[asyncio.Task] = set()


class VideoError(RuntimeError):
    """可预期的视频处理失败（缺工具 / 文件损坏 / 无视频流）。"""


@dataclass(frozen=True)
class VideoInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    format_name: str = ""

    def summary_line(self) -> str:
        fps_text = f"{self.fps:.0f}fps" if self.fps >= 1 else "帧率未知"
        return (
            f"时长 {self.duration:.1f}s｜{self.width}x{self.height}｜{fps_text}｜"
            f"{'有音轨' if self.has_audio else '无音轨'}"
        )


@dataclass(frozen=True)
class Frame:
    index: int
    timestamp: float
    data: bytes


def _tool_path(name: str) -> str | None:
    return shutil.which(name)


def ffmpeg_available() -> bool:
    return _tool_path("ffmpeg") is not None and _tool_path("ffprobe") is not None


def _run(argv: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _parse_fps(stream: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = str(stream.get(key) or "")
        if "/" in raw:
            num, _, den = raw.partition("/")
            try:
                n, d = float(num), float(den)
            except ValueError:
                continue
            if d:
                return n / d
        elif raw:
            try:
                return float(raw)
            except ValueError:
                pass
    return 0.0


def probe_video(path: str | Path) -> VideoInfo:
    """用 ffprobe 读元数据。没有视频流就报错，不返回“空对象”让上层猜。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise VideoError(f"视频文件不存在: {file_path}")
    ffprobe = _tool_path("ffprobe")
    if not ffprobe:
        raise VideoError(
            "未找到 ffprobe，无法解码视频。macOS 可执行 `brew install ffmpeg`，"
            "Ubuntu 可执行 `sudo apt install ffmpeg` 后重试。"
        )

    argv = [
        ffprobe, "-v", "error",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(file_path),
    ]
    try:
        proc = _run(argv, PROBE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        raise VideoError(f"ffprobe 超时（>{PROBE_TIMEOUT_SECONDS}s）: {file_path}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or b"").decode("utf-8", "replace").strip()[:300]
        raise VideoError(f"ffprobe 解析失败: {detail or '未知错误'}")

    try:
        payload = json.loads((proc.stdout or b"").decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise VideoError("ffprobe 输出不是合法 JSON") from exc

    streams = payload.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise VideoError("文件里没有视频流（可能只是音频或损坏的容器）")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    fmt = payload.get("format") or {}
    duration = 0.0
    for raw in (video_stream.get("duration"), fmt.get("duration")):
        try:
            duration = float(raw)
        except (TypeError, ValueError):
            continue
        if duration > 0:
            break

    return VideoInfo(
        path=file_path,
        duration=duration,
        width=int(video_stream.get("width") or 0),
        height=int(video_stream.get("height") or 0),
        fps=_parse_fps(video_stream),
        has_audio=has_audio,
        format_name=str(fmt.get("format_name") or ""),
    )


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def sample_plan(
    duration: float,
    frame_count: int,
    start_seconds: float | None,
    end_seconds: float | None,
) -> tuple[float, float, float, int]:
    """算出采样窗口与间隔。

    返回 (start, end, interval, frames)。越界参数一律钳制而不是报错：
    模型给的 start/end 经常是「大概是这里」，为它崩溃不值得。
    """
    total = max(0.0, duration)
    start = 0.0 if start_seconds is None else max(0.0, float(start_seconds))
    if total > 0:
        start = min(start, max(0.0, total - 0.05))
    end = total if end_seconds is None else float(end_seconds)
    if end <= 0 or (total > 0 and end > total):
        end = total
    if end - start < 0.2 and total > 0:
        # 退化区间（start 已贴末尾、或 end<=start）：往回收 1 秒，凑一个能看出变化的窗口。
        start = max(0.0, min(start, total - 1.0))
        end = min(total, start + 1.0)

    frames = _clamp(int(frame_count or DEFAULT_FRAMES), MIN_FRAMES, MAX_FRAMES)
    span = max(0.05, end - start)
    interval = span / frames
    return start, end, interval, frames


def extract_frames(
    path: str | Path,
    *,
    frame_count: int = DEFAULT_FRAMES,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    max_edge: int = DEFAULT_MAX_EDGE,
    info: VideoInfo | None = None,
    timestamps: Sequence[float] | None = None,
) -> tuple[VideoInfo, list[Frame], tuple[float, float, float]]:
    """按区间均匀抽帧。返回 (元数据, 帧列表, (start, end, interval))。

    ``timestamps`` 给了就按这些时间点逐帧取（场景切换策略用），否则走 fps 滤镜均匀抽。
    逐帧取是每次一个 ffmpeg 进程、用输入侧 -ss 快速定位，20 帧量级总耗时约 1–2 秒，
    比"先挑出时间点再让滤镜对齐帧号"的实现简单得多，也不依赖帧率换算。
    """
    video = info or probe_video(path)
    ffmpeg = _tool_path("ffmpeg")
    if not ffmpeg:
        raise VideoError(
            "未找到 ffmpeg，无法抽帧。macOS 可执行 `brew install ffmpeg`，"
            "Ubuntu 可执行 `sudo apt install ffmpeg` 后重试。"
        )

    edge = _clamp(int(max_edge or DEFAULT_MAX_EDGE), 256, MAX_EDGE_LIMIT)
    start, end, interval, frames = sample_plan(
        video.duration, frame_count, start_seconds, end_seconds
    )
    span = max(0.05, end - start)

    if timestamps:
        return _extract_frames_at(video, list(timestamps)[:frames], edge, (start, end, interval))

    with tempfile.TemporaryDirectory(prefix="tlb-video-") as tmp:
        out_pattern = str(Path(tmp) / "f%03d.jpg")
        argv = [
            ffmpeg, "-nostdin", "-v", "error",
            "-ss", f"{start:.3f}",
            "-i", str(video.path),
            "-t", f"{span:.3f}",
            "-vf", f"fps=1/{interval:.6f},scale='min(iw,{edge})':-2",
            "-frames:v", str(frames),
            "-q:v", "3",
            "-y", out_pattern,
        ]
        try:
            proc = _run(argv, EXTRACT_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            raise VideoError(f"抽帧超时（>{EXTRACT_TIMEOUT_SECONDS}s）") from exc

        produced = sorted(Path(tmp).glob("f*.jpg"))
        if proc.returncode != 0 or not produced:
            detail = (proc.stderr or b"").decode("utf-8", "replace").strip()[:300]
            raise VideoError(f"抽帧失败: {detail or '未产出任何帧'}")

        collected: list[Frame] = []
        for index, frame_path in enumerate(produced[:frames]):
            data = frame_path.read_bytes()
            if len(data) > MAX_FRAME_BYTES:
                raise VideoError(
                    f"第 {index + 1} 帧超过 {MAX_FRAME_BYTES // (1024 * 1024)}MB，"
                    "缩放未生效，已中止以免请求过大"
                )
            collected.append(
                Frame(index=index, timestamp=start + index * interval, data=data)
            )

    return video, collected, (start, end, interval)


def _extract_frames_at(
    video: VideoInfo,
    moments: list[float],
    edge: int,
    window: tuple[float, float, float],
) -> tuple[VideoInfo, list[Frame], tuple[float, float, float]]:
    """在指定时间点各取一帧。单帧失败跳过（不因一帧毁掉整条结果），全失败才报错。"""
    ffmpeg = _tool_path("ffmpeg")
    assert ffmpeg is not None
    collected: list[Frame] = []
    failures = 0
    deadline = time.monotonic() + EXTRACT_TIMEOUT_SECONDS

    with tempfile.TemporaryDirectory(prefix="tlb-video-") as tmp:
        for index, moment in enumerate(moments):
            if time.monotonic() > deadline:
                failures += 1
                break
            out_path = Path(tmp) / f"f{index:03d}.jpg"
            argv = [
                ffmpeg, "-nostdin", "-v", "error",
                "-ss", f"{max(0.0, float(moment)):.3f}",
                "-i", str(video.path),
                "-frames:v", "1",
                "-vf", f"scale='min(iw,{edge})':-2",
                "-q:v", "3",
                "-y", str(out_path),
            ]
            try:
                proc = _run(argv, 30)
            except subprocess.TimeoutExpired:
                failures += 1
                continue
            if proc.returncode != 0 or not out_path.is_file():
                failures += 1
                continue
            data = out_path.read_bytes()
            if len(data) > MAX_FRAME_BYTES:
                raise VideoError(
                    f"第 {index + 1} 帧超过 {MAX_FRAME_BYTES // (1024 * 1024)}MB，"
                    "缩放未生效，已中止以免请求过大"
                )
            collected.append(
                Frame(index=len(collected), timestamp=float(moment), data=data)
            )

    if not collected:
        raise VideoError("按时间点抽帧全部失败，没有可用画面")
    return video, collected, window


def _data_url(frame: Frame) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(frame.data).decode("ascii")


def _format_ts(seconds: float) -> str:
    total = max(0.0, seconds)
    minutes, secs = divmod(total, 60)
    return f"{int(minutes):02d}:{secs:05.2f}"


def _frame_prompt(user_prompt: str, video: VideoInfo, count: int,
                  window: tuple[float, float, float], audio_available: bool = False,
                  sampling_note: str = "") -> str:
    start, end, interval = window
    ask = user_prompt.strip() or "这段视频里发生了什么？请按时间顺序描述。"
    if audio_available:
        audio_rule = (
            "4) 人声内容由另一条语音转写通道单独提供，你不需要猜测谁说了什么；"
            "但两帧之间发生的画面变化仍要明确写「未采样到」，不要用想象补全。"
        )
    else:
        audio_rule = (
            "4) 观察不到的部分（例如两帧之间发生的事、音频内容）明确写「未采样到」，"
            "不要用想象补全。"
        )
    sampling = sampling_note or (
        f"按时间均匀抽取的 {count} 帧，帧间隔约 {interval:.2f} 秒"
    )
    return (
        f"下面是从同一个视频抽取的 {count} 帧（每帧都标注了它在原视频中的时间戳）。"
        f"视频总时长 {video.duration:.1f} 秒，采样窗口 {_format_ts(start)}–{_format_ts(end)}；"
        f"{sampling}。\n\n"
        f"【用户想通过这个视频了解什么】\n{ask}\n\n"
        "请输出：\n"
        "1) 时间轴描述：从第一帧到最后一帧，画面主体、动作、场景变化；每段带上帧时间戳；\n"
        "2) 画面中的文字/UI/字幕：能看清就逐条抄出，看不清就写「不可辨认」；\n"
        "3) 与用户问题的直接相关的观察；\n"
        + audio_rule
    )


def _build_video_message(frames: list[Frame], video: VideoInfo,
                         window: tuple[float, float, float], prompt: str,
                         audio_available: bool = False,
                         sampling_note: str = "") -> HumanMessage:
    parts: list[dict] = [{
        "type": "text",
        "text": _frame_prompt(
            prompt, video, len(frames), window, audio_available, sampling_note
        ),
    }]
    for frame in frames:
        parts.append({
            "type": "text",
            "text": f"第 {frame.index + 1} 帧（时间戳 {_format_ts(frame.timestamp)}）",
        })
        parts.append({"type": "image_url", "image_url": {"url": _data_url(frame)}})
    return HumanMessage(content=parts)


def _vision_llm(settings: AgentSettings):
    """优先用独立 Vision 模型；没配就用主模型（与 read_image 同一口径）。"""
    from tlb_agent.core.llm import get_llm, get_vision_llm

    if settings.tlb_vision_enabled and settings.tlb_vision_model.strip():
        return get_vision_llm(settings), True
    return get_llm(settings, purpose="background"), False


def _vision_label(settings: AgentSettings, dedicated: bool) -> str:
    if dedicated:
        return f"{settings.tlb_vision_provider}/{settings.tlb_vision_model}"
    return f"主模型 {settings.tlb_llm_provider}/{settings.tlb_llm_model}"


async def _transcribe_audio(
    info: VideoInfo,
    *,
    start_seconds: float,
    end_seconds: float,
    settings: AgentSettings,
) -> AudioTranscript:
    """把音轨转写包成可并行的任务；窗口与画面采样共用一套边界。

    走 ``transcribe_video_audio_long``：它按 10 分钟窗口接力跑完，长视频不会因为
    单次 PCM 全读进内存而被截断在开头。
    """
    return await transcribe_video_audio_long(
        info.path,
        duration=info.duration,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        settings=settings,
    )


async def describe_video(
    path: str | Path,
    prompt: str = "",
    *,
    frame_count: int = DEFAULT_FRAMES,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    max_edge: int = DEFAULT_MAX_EDGE,
    transcribe_audio: bool = True,
    frame_strategy: str = "auto",
    transcript_wait: float = CHAT_TRANSCRIPT_WAIT_SECONDS,
    settings: AgentSettings | None = None,
) -> str:
    """把视频理解成 Markdown 文本（元数据 + 采样策略 + 画面时间轴 + 语音转写）。

    两段式：画面通道先出结论（秒级），语音转写最多等 ``transcript_wait`` 秒；
    等不到就把文字稿交给后台继续，完成后落盘并在应用内待办补一条，同时在本次
    结果里写明「语音尚未完成 + 文字稿会写到哪个文件」。

    失败一律以「### 视频识别结果: ... / 失败原因」返回而不是抛出：
    上层是聊天注入，抛出会让整轮对话断掉，而失败原因本身对模型有用。
    """
    settings = settings or AgentSettings()
    started_at = time.monotonic()

    try:
        info = await asyncio.to_thread(probe_video, path)
    except VideoError as exc:
        return f"### 视频识别结果: {Path(path).name}\n\n解码失败：{exc}"
    except Exception as exc:  # noqa: BLE001 - 未知异常也要变成可读文本
        return f"### 视频识别结果: {Path(path).name}\n\n解码失败：{exc}"
    probe_elapsed = time.monotonic() - started_at

    base_start, base_end, _, frames_wanted = sample_plan(
        info.duration, frame_count, start_seconds, end_seconds
    )
    span = max(0.05, base_end - base_start)

    # 先探测再决定策略：模型在"要不要建语音索引"这一刻手里没有可判断的信息，
    # 让它自己猜两个方向都疼（猜无声会丢掉最便宜的一层，猜有声会白跑一次全片解码）。
    signal_budget = float(max(4.0, min(SIGNAL_SCENE_TIMEOUT_SECONDS, span / 30.0)))
    signal_started = time.monotonic()
    signals = (
        await asyncio.to_thread(
            scan_signals,
            str(info.path),
            start=base_start,
            span=span,
            timeout_scene=signal_budget,
            timeout_audio=signal_budget,
        )
        if (frame_strategy != "uniform" or transcribe_audio)
        else VideoSignals()
    )
    signal_elapsed = time.monotonic() - signal_started

    plan = plan_video(
        start=base_start,
        end=base_end,
        frames=frames_wanted,
        scenes=signals.scenes,
        audio=signals.audio,
        has_audio=info.has_audio,
        strategy=frame_strategy,
    )

    extract_started = time.monotonic()
    try:
        frames, window = await asyncio.to_thread(
            _extract_tail,
            info,
            frames_wanted,
            start_seconds,
            end_seconds,
            max_edge,
            plan.timestamps or None,
        )
    except VideoError as exc:
        return (
            f"### 视频识别结果: {Path(path).name}\n\n"
            f"{info.summary_line()}\n\n解码失败：{exc}"
        )
    extract_elapsed = time.monotonic() - extract_started

    start, end, interval = window
    # 语音转写与画面理解互不依赖：并行跑，总耗时取慢的那条而不是两条相加。
    wants_audio = bool(transcribe_audio and info.has_audio and plan.transcribe)
    audio_task = (
        asyncio.create_task(
            _transcribe_audio(
                info,
                start_seconds=start,
                end_seconds=end,
                settings=settings,
            )
        )
        if wants_audio
        else None
    )

    llm, dedicated = _vision_llm(settings)
    vision_started = time.monotonic()
    vision_error = ""
    text = ""
    try:
        response = await llm.ainvoke([
            _build_video_message(
                frames, info, window, prompt,
                audio_available=wants_audio,
                sampling_note=_sampling_note(plan, frames, start, end, interval),
            )
        ])
        text = response.content if isinstance(response.content, str) else str(response.content)
    except Exception as exc:  # noqa: BLE001 - provider 侧错误统一转文本
        vision_error = str(exc)
    vision_elapsed = time.monotonic() - vision_started

    transcript = None
    pending_path: Path | None = None
    if audio_task is not None:
        if transcript_wait > 0:
            try:
                transcript = await asyncio.wait_for(
                    asyncio.shield(audio_task), timeout=transcript_wait
                )
            except asyncio.TimeoutError:
                transcript = None
            except Exception as exc:  # noqa: BLE001 - 转写内部已收口，这里只兜未知异常
                transcript = AudioTranscript(ok=False, reason=f"语音转写异常: {exc}")
        if transcript is None:
            if audio_task.done():
                try:
                    transcript = audio_task.result()
                except Exception as exc:  # noqa: BLE001
                    transcript = AudioTranscript(ok=False, reason=f"语音转写异常: {exc}")
            else:
                pending_path = _schedule_transcript(audio_task, info, (start, end))

    header = [
        f"### 视频识别结果: {info.path.name}",
        f"- {info.summary_line()}",
        f"- 采样：{_format_ts(start)}–{_format_ts(end)} {plan.strategy} "
        f"{len(frames)} 帧"
        + (f"，最大边 {max_edge}px" if not plan.uses_timestamps else f"，按 {len(plan.timestamps)} 个时间点取帧"),
        f"- 通道：帧采样 + {_vision_label(settings, dedicated)}",
    ]
    if plan.reasons:
        header.append("- 策略：" + "；".join(plan.reasons))

    if not info.has_audio:
        header.append("- 音频：无音轨")
    elif audio_task is None:
        header.append("- 音频：本次未转写")
    elif transcript is None:
        header.append(f"- 音频：转写仍在后台进行，完成后写入 {pending_path}")
    elif transcript.ok:
        header.append(f"- 音频：已转写（{transcript.engine_label}，见下方语音转写）")
    else:
        header.append(f"- 音频：转写未完成 —— {transcript.reason}")

    timing = [
        f"解码 {probe_elapsed:.1f}s",
        f"探测 {signal_elapsed:.1f}s",
        f"抽帧 {extract_elapsed:.1f}s",
        f"画面理解 {vision_elapsed:.1f}s",
    ]
    if transcript is not None and transcript.elapsed > 0:
        timing.append(f"语音转写 {transcript.elapsed:.1f}s（与画面理解并行）")
    elif pending_path is not None:
        timing.append(f"语音转写 已转入后台（等满 {transcript_wait:g}s 未完成）")
    timing.append(f"总计 {time.monotonic() - started_at:.1f}s")
    header.append("- 耗时：" + "｜".join(timing))

    blocks = ["\n".join(header)]

    if vision_error:
        hint = (
            "请检查【设置 → LLM 服务 → 图片识别】的模型与 Key。"
            if dedicated
            else "当前主模型可能不支持视觉输入，请在设置里开启独立 Vision 模型（如 gemini-2.5-flash）。"
        )
        blocks.append(
            f"### 画面理解（失败）\n\n"
            f"已抽取 {len(frames)} 帧，但视觉模型调用失败：{vision_error}\n\n{hint}"
        )
    else:
        blocks.append("### 画面理解\n\n" + text.strip())

    if plan.notes:
        blocks.append(
            "### 采样边界（回答时必须遵守）\n"
            + "\n".join(f"- {note}" for note in plan.notes)
        )

    if transcript is not None:
        blocks.append(_transcript_block(transcript, info, (start, end)))
    elif pending_path is not None:
        blocks.append(
            "### 语音转写（后台进行中）\n"
            f"- 该视频音轨转写还没跑完（已等 {transcript_wait:.0f}s），本次结论不含语音内容。\n"
            f"- 转好后会写入 `{pending_path}`，并会在应用内待办提示；"
            "需要语音内容时用 read_file 读该文件（可用 offset/limit 分段）。\n"
            "- 在此之前不要根据画面去推断人物说了什么。"
        )

    return "\n\n".join(blocks)


def _sampling_note(
    plan: VideoPlan,
    frames: list[Frame],
    start: float,
    end: float,
    interval: float,
) -> str:
    """告诉视觉模型这批帧是怎么来的——场景抽帧和均匀抽帧不能同一套措辞。"""
    if plan.uses_timestamps:
        moments = "、".join(_format_ts(f.timestamp) for f in frames[:6])
        more = " 等" if len(frames) > 6 else ""
        return (
            f"按内容变化抽取的 {len(frames)} 帧（优先取镜头切换时刻：{moments}{more}），"
            "不是等间隔采样，帧与帧之间的时间跨度不均匀"
        )
    return f"按时间均匀抽取的 {len(frames)} 帧，帧间隔约 {interval:.2f} 秒"


def _transcript_block(
    transcript: AudioTranscript,
    info: VideoInfo,
    window: tuple[float, float],
) -> str:
    """转写渲染。超长只给目录（每段锚点），全文落盘——不拿一万字正文挤上下文。"""
    rendered = render_transcript(transcript)
    if len(rendered) <= INLINE_TRANSCRIPT_CHARS:
        return rendered
    try:
        path = _write_transcript_file(info, transcript, window)
    except Exception as exc:  # noqa: BLE001 - 落盘失败不该吞掉已有文字
        head = rendered[:INLINE_TRANSCRIPT_CHARS]
        return (
            f"{head}\n- （文字稿过长，已截断；保存全文失败：{exc}）"
        )
    lines = [
        f"### 语音转写（目录，全文 {len(rendered)} 字已写入 `{path}`）",
        f"- 覆盖 {_format_ts(window[0])}–{_format_ts(window[1])}，"
        f"引擎 {transcript.engine_label}，耗时 {transcript.elapsed:.1f}s",
        "- 下面是每段开头 20 字作为时间锚点；需要原文时用 read_file 读该文件（可带 offset/limit）。",
    ]
    for seg in transcript.segments:
        body = seg.text.strip()
        if not body:
            continue
        snippet = body[:20] + ("…" if len(body) > 20 else "")
        lines.append(f"- [{_format_ts(seg.start)}–{_format_ts(seg.end)}] {snippet}")
    return "\n".join(lines)


def _transcript_dir() -> Path:
    from tlb_agent.core.paths import data_root

    return data_root() / TRANSCRIPT_DIR_NAME


def _transcript_path(info: VideoInfo) -> Path:
    digest = hashlib.sha1(str(info.path).encode("utf-8")).hexdigest()[:8]
    return _transcript_dir() / f"{info.path.stem}-{digest}.md"


def _write_transcript_file(
    info: VideoInfo,
    transcript: AudioTranscript,
    window: tuple[float, float],
) -> Path:
    target = _transcript_path(info)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(
        [
            f"# {info.path.name} 语音文字稿",
            "",
            f"- 源文件：{info.path}",
            f"- {info.summary_line()}",
            f"- 覆盖：{_format_ts(window[0])}–{_format_ts(window[1])}",
            f"- 引擎：{transcript.engine_label or '本地 SenseVoice'}",
            f"- 耗时：{transcript.elapsed:.1f}s",
            "",
            render_transcript(transcript),
            "",
        ]
    )
    target.write_text(body, encoding="utf-8")
    return target


def _schedule_transcript(
    task: asyncio.Task,
    info: VideoInfo,
    window: tuple[float, float],
) -> Path:
    """把还没跑完的转写交给后台，完成后落盘 + 在待办里补一条。

    返回文字稿将要写入的路径，调用方要把它写进上下文中，模型才知道去哪取。
    """
    target = _transcript_path(info)

    async def _finish() -> None:
        try:
            transcript = await task
        except Exception as exc:  # noqa: BLE001
            transcript = AudioTranscript(ok=False, reason=f"语音转写异常: {exc}")
        try:
            _write_transcript_file(info, transcript, window)
        except Exception:  # noqa: BLE001 - 落盘失败只影响便捷入口，不打扰用户
            return
        _notify_transcript_ready(info, target, transcript)

    running = asyncio.create_task(_finish())
    # 持引用，否则任务可能被 GC 掉，用户永远等不到那条补充。
    _BACKGROUND_TASKS.add(running)
    running.add_done_callback(_BACKGROUND_TASKS.discard)
    return target


def _notify_transcript_ready(
    info: VideoInfo,
    path: Path,
    transcript: AudioTranscript,
) -> None:
    """后台转写完成后补一条应用内待办（info 类，不计角标）。"""
    if not transcript.ok:
        return
    try:
        from tlb_agent.core.inbox.store import INFO, get_inbox_store

        segments = sum(1 for seg in transcript.segments if seg.text.strip())
        get_inbox_store().add(
            kind=INFO,
            source="video-transcript",
            ref_id=str(path),
            title=f"{info.path.name} 语音文字稿已就绪",
            summary=f"{segments} 段文字已写入 {path}，可在对话里让我读取。",
            detail={"video": str(info.path), "transcript": str(path)},
        )
    except Exception:  # noqa: BLE001 - 通知失败不影响文字稿本身
        return


def _extract_tail(info: VideoInfo, frame_count: int, start_seconds: float | None,
                  end_seconds: float | None, max_edge: int,
                  timestamps: Sequence[float] | None = None):
    _, frames, window = extract_frames(
        info.path,
        frame_count=frame_count,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        max_edge=max_edge,
        info=info,
        timestamps=timestamps,
    )
    return frames, window


def _resolve_video_path(raw_path: str) -> Path:
    """与 read_image 同一路径口径：先当工作区相对路径，再当绝对/当前目录路径。"""
    cleaned = (raw_path or "").strip().strip("'\"")
    if not cleaned:
        raise VideoError("视频路径不能为空")

    candidate = Path(cleaned)
    if candidate.is_absolute():
        if not candidate.exists():
            raise VideoError(f"视频文件不存在: {cleaned}")
        if not candidate.is_file():
            raise VideoError(f"指定路径不是文件: {cleaned}")
        return candidate.resolve()

    boundary_error = ""
    try:
        from tlb_agent.tools.files import _safe

        target = _safe(cleaned)
        if target.exists() and target.is_file():
            return target
    except ValueError as exc:
        # _safe 拒绝越界路径；不要吞掉，下面 cwd 兜底失败时把原因一起报出来
        boundary_error = str(exc)
    except Exception:  # noqa: BLE001
        boundary_error = ""

    cwd_target = Path(cleaned).resolve()
    if cwd_target.exists() and cwd_target.is_file():
        return cwd_target

    raise VideoError(
        f"视频文件不存在: {cleaned}" + (f"（{boundary_error}）" if boundary_error else "")
    )


async def _async_read_video(
    path: str,
    prompt: str = "",
    frame_count: int = DEFAULT_FRAMES,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    frame_strategy: str = "auto",
) -> str:
    try:
        resolved = _resolve_video_path(path)
    except VideoError as exc:
        return f"错误: {exc}"

    ext = resolved.suffix.lower()
    if ext not in VIDEO_EXTS:
        return (
            f"错误: 不支持的视频格式「{ext}」。"
            f"当前支持: {', '.join(sorted(VIDEO_EXTS))}"
        )
    return await describe_video(
        resolved,
        prompt,
        frame_count=frame_count,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        frame_strategy=frame_strategy,
        transcript_wait=TOOL_TRANSCRIPT_WAIT_SECONDS,
    )


def _sync_read_video(
    path: str,
    prompt: str = "",
    frame_count: int = DEFAULT_FRAMES,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    frame_strategy: str = "auto",
) -> str:
    from tlb_agent.tools.vision import _run_coroutine_sync

    return _run_coroutine_sync(
        _async_read_video(
            path=path,
            prompt=prompt,
            frame_count=frame_count,
            start_seconds=start_seconds,
            end_seconds=end_seconds,
            frame_strategy=frame_strategy,
        )
    )


read_video = StructuredTool.from_function(
    func=_sync_read_video,
    coroutine=_async_read_video,
    name="read_video",
    description=(
        "读取本地视频文件并用视觉模型理解画面内容，同时把音轨转写成带时间戳的语音文字。\n\n"
        "path: 视频路径（工作区相对路径或绝对路径），支持 mp4/mov/webm/mkv/avi 等。\n"
        "prompt: 可选。你希望重点观察的内容，例如「找出界面报错出现的时间点」。\n"
        "frame_count: 可选。抽帧数量，默认 12，范围 2–24；短视频用 8，长视频或细节多的场景用 16–24。\n"
        "start_seconds/end_seconds: 可选。只看某个区间，长视频定位细节时用；"
        "该区间同时决定语音转写的范围。\n"
        "frame_strategy: 可选。auto（默认，按镜头切换情况自动选）/ uniform（等间隔）"
        "/ scene（只取镜头切换点）/ mixed（切换点为主 + 均匀兜底）。"
        "想确认「有没有漏掉什么」时用 uniform 复核一遍。\n\n"
        "返回内容含：时长与分辨率、采样策略与原因、各阶段耗时、画面时间轴描述、"
        "采样边界提示、语音转写。\n"
        "边界：帧与帧之间的画面变化看不到；长视频语音转写可能转到后台，"
        "结果里会给出文字稿路径；本地语音模型未安装时会在结果里说明原因。"
    ),
)
