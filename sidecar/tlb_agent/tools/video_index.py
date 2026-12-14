"""视频内容信号扫描与采样策略决策（REQ-335）。

长视频不能整片均匀抽 12 帧：1 小时视频 5 分钟一帧，瞬时事件必然漏。但"要不要
用场景抽帧 / 要不要建语音索引"这个判断不该交给模型自由发挥——它做决策时手上
只有文件路径，不知道有没有音轨、镜头切了几次、多长。

分工：**判断权在代码，决策权在模型**。这里做一次确定性扫描，产出两个信号
（镜头切换情况、语音覆盖率），再由规则表决定策略。用规则不用模型的实际理由：
阈值定错了能一眼看出来改数字；模型判断错了只能重跑一次几分钟的全片解码，还
查不出它为什么那么想。

耗时约束决定了扫描方式（这是本模块最关键的取舍）：

- 视频 ≤ 10 分钟：全片场景扫描，代价可控，拿到的是真实切换时间点。
- 视频 > 10 分钟：全片解码要按分钟计，必然拖垮首次响应。改成**均匀取样若干
  小窗口**，每个窗口里找第一个切换点。此时时间点是真实的，但"切换率"退化成
  "多少比例的窗口发生了切换"——这是个更糙但更便宜的信号，代码里用
  ``scenes.full_scan`` 明确区分，两种口径不混用。
- 语音探测同理：只采几个 60s 窗口判断"有没有人说话"，不扫全片。判断"几乎
  无声"很可靠；判断"有声"可能被 BGM 骗，但那个方向的误判只是多转写一次。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass

SCENE_THRESHOLD = 0.2
SCENE_SCAN_TIMEOUT = 20.0
AUDIO_SCAN_TIMEOUT = 20.0
# 场景检测只比亮度直方图差异，160 宽足够，换来数倍解码速度。
SCENE_SCAN_EDGE = 160

#: 超过这个时长就不再全片扫，改为窗口取样。
SCENE_FULL_SCAN_LIMIT = 600.0
#: 长视频取样窗口的长度。
SCENE_WINDOW_SECONDS = 8.0
#: 语音探测取样的窗口数与长度。
AUDIO_SAMPLE_WINDOWS = 3
AUDIO_SAMPLE_SECONDS = 60.0

# 规则表阈值（初值，需要用真实素材校准；改这里就是改行为）。
SHORT_VIDEO_SECONDS = 120.0
# 数字静音经过有损编码后仍会有零碎噪声（实测 anullsrc+aac 约 11%），
# 所以门槛放到 15%：真人说话的覆盖率通常远高于此，误判方向只是多转写一次。
MIN_SPEECH_RATIO = 0.15
SCENE_RATE_HIGH = 6.0
SCENE_RATE_LOW = 0.5
SCENE_WINDOW_HIGH = 0.5
SCENE_WINDOW_LOW = 0.2

STRATEGIES = ("auto", "uniform", "scene", "mixed")

_PTS_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


@dataclass(frozen=True)
class SceneScan:
    """镜头切换扫描结果。

    ``full_scan=True`` 时 ``times`` 覆盖整个窗口、可用于算切换率；
    ``False`` 时是窗口取样，``switch_ratio`` 才是可信信号。
    """

    times: tuple[float, ...] = ()
    ok: bool = False
    reason: str = ""
    truncated: bool = False
    full_scan: bool = False
    scanned_seconds: float = 0.0
    switch_ratio: float = 0.0
    elapsed: float = 0.0


@dataclass(frozen=True)
class AudioPresence:
    """语音覆盖率。``ratio`` 是取样窗口里"非静音时长占比"的平均值。"""

    ratio: float = 0.0
    ok: bool = False
    reason: str = ""
    sampled_seconds: float = 0.0
    elapsed: float = 0.0


@dataclass(frozen=True)
class VideoSignals:
    scenes: SceneScan = SceneScan()
    audio: AudioPresence = AudioPresence()
    elapsed: float = 0.0


@dataclass(frozen=True)
class VideoPlan:
    """采样计划：策略、帧数、时间戳、是否建语音索引，以及要告诉模型的话。"""

    strategy: str = "uniform"
    frames: int = 0
    timestamps: tuple[float, ...] = ()
    transcribe: bool = True
    scene_count: int = 0
    scene_rate: float = 0.0
    speech_ratio: float = 0.0
    reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def uses_timestamps(self) -> bool:
        return self.strategy in ("scene", "mixed") and bool(self.timestamps)


def ffmpeg_path() -> str:
    return shutil.which("ffmpeg") or ""


# --- ffmpeg 扫描 -------------------------------------------------------------


def _count_scene_switches(
    path: str,
    *,
    start: float,
    span: float,
    timeout: float,
    threshold: float,
) -> tuple[list[float], bool, str]:
    """在 [start, start+span) 里数切换点。返回 (相对时间点, 是否超时, 失败原因)。"""
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        return [], False, "未找到 ffmpeg，跳过场景检测"

    argv = [ffmpeg, "-nostdin", "-v", "info"]
    if start > 0:
        argv += ["-ss", f"{start:.3f}"]
    argv += ["-i", str(path), "-an", "-sn"]
    if span > 0:
        argv += ["-t", f"{span:.3f}"]
    argv += [
        "-vf",
        f"scale={SCENE_SCAN_EDGE}:-2,select='gt(scene,{threshold})',showinfo",
        "-f", "null", "-",
    ]

    truncated = False
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=max(1.0, timeout))
        stderr = proc.stderr or b""
    except subprocess.TimeoutExpired as exc:
        truncated = True
        stderr = exc.stderr or b""
    except OSError as exc:
        return [], False, f"场景检测无法启动: {exc}"

    raw = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    times: list[float] = []
    for token in _PTS_RE.findall(raw):
        try:
            value = float(token)
        except ValueError:
            continue
        if not times or value - times[-1] > 0.15:
            times.append(value)
    return times, truncated, ""


def scan_scenes(
    path: str,
    *,
    start: float,
    span: float,
    timeout: float = SCENE_SCAN_TIMEOUT,
    threshold: float = SCENE_THRESHOLD,
) -> SceneScan:
    """数镜头切换点（秒，绝对时间）。长视频自动降级为窗口取样。"""
    span = max(0.05, float(span))
    started_at = time.monotonic()

    if span <= SCENE_FULL_SCAN_LIMIT:
        times, truncated, reason = _count_scene_switches(
            path, start=start, span=span, timeout=timeout, threshold=threshold
        )
        if reason:
            return SceneScan(ok=False, reason=reason, elapsed=time.monotonic() - started_at)
        scanned = min(span, 0.05 + max(times[-1], 0.0)) if truncated else span
        return SceneScan(
            times=tuple(start + t for t in times),
            ok=True,
            reason="扫描超时，只覆盖了开头部分" if truncated else "",
            truncated=truncated,
            full_scan=True,
            scanned_seconds=scanned,
            elapsed=time.monotonic() - started_at,
        )

    # 长视频：均匀取样 N 个窗口，每个窗口取第一个切换点。
    per_window = min(SCENE_WINDOW_SECONDS, span / 4.0)
    count = max(4, min(24, int(round(span / 20.0))))
    budget_each = max(1.0, timeout / max(1, count))
    moments: list[float] = []
    hits = 0
    scanned = 0.0
    failures = 0
    for index in range(count):
        center = start + span * (index + 0.5) / count
        w_start = max(start, center - per_window / 2.0)
        found, _, reason = _count_scene_switches(
            path, start=w_start, span=per_window, timeout=budget_each, threshold=threshold
        )
        if reason:
            failures += 1
            continue
        scanned += per_window
        if found:
            hits += 1
            moments.append(w_start + found[0])

    if not scanned:
        return SceneScan(
            ok=False,
            reason="所有取样窗口都扫描失败（可能是解码问题或全部超时）",
            elapsed=time.monotonic() - started_at,
        )
    return SceneScan(
        times=tuple(moments),
        ok=True,
        reason=f"{failures} 个取样窗口扫描失败" if failures else "",
        full_scan=False,
        scanned_seconds=scanned,
        switch_ratio=hits / max(1, scanned / per_window),
        elapsed=time.monotonic() - started_at,
    )


def _silence_ratio(path: str, *, start: float, span: float, timeout: float) -> tuple[float, str]:
    """返回 (非静音占比, 失败原因)。"""
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        return 0.0, "未找到 ffmpeg，跳过语音探测"

    argv = [ffmpeg, "-nostdin", "-v", "info"]
    if start > 0:
        argv += ["-ss", f"{start:.3f}"]
    argv += ["-i", str(path), "-vn", "-sn"]
    if span > 0:
        argv += ["-t", f"{span:.3f}"]
    argv += ["-af", "silencedetect=noise=-30dB:d=0.35", "-f", "null", "-"]

    try:
        proc = subprocess.run(argv, capture_output=True, timeout=max(1.0, timeout))
        stderr = proc.stderr or b""
    except subprocess.TimeoutExpired:
        return 0.0, "语音探测超时"
    except OSError as exc:
        return 0.0, f"语音探测无法启动: {exc}"

    raw = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    silence = 0.0
    open_start: float | None = None
    for line in raw.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            try:
                open_start = max(0.0, float(m_start.group(1)))
            except ValueError:
                open_start = None
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end and open_start is not None:
            try:
                end = float(m_end.group(1))
            except ValueError:
                continue
            silence += max(0.0, end - open_start)
            open_start = None
    if open_start is not None:
        # 尾部静音没有 silence_end，按到窗口末算。
        silence += max(0.0, span - open_start)

    if span <= 0:
        return 0.0, "缺少时长信息"
    return max(0.0, min(1.0, 1.0 - silence / span)), ""


def scan_audio_presence(
    path: str,
    *,
    start: float,
    span: float,
    timeout: float = AUDIO_SCAN_TIMEOUT,
    samples: int = AUDIO_SAMPLE_WINDOWS,
    window: float = AUDIO_SAMPLE_SECONDS,
) -> AudioPresence:
    """取样判断"有没有人说话"。只解码音频，比视频解码快两个数量级。"""
    span = max(0.05, float(span))
    started_at = time.monotonic()
    count = max(1, int(samples))
    win = min(window, span)
    budget = max(1.0, timeout / count)
    ratios: list[float] = []
    reasons: list[str] = []
    for index in range(count):
        center = start + span * (index + 0.5) / count
        w_start = max(start, center - win / 2.0)
        ratio, reason = _silence_ratio(path, start=w_start, span=win, timeout=budget)
        if reason:
            reasons.append(reason)
            continue
        ratios.append(ratio)
    elapsed = time.monotonic() - started_at
    if not ratios:
        return AudioPresence(
            ok=False,
            reason=reasons[0] if reasons else "语音探测没有拿到结果",
            elapsed=elapsed,
        )
    return AudioPresence(
        ratio=sum(ratios) / len(ratios),
        ok=True,
        reason="；".join(sorted(set(reasons))) if reasons else "",
        sampled_seconds=win * len(ratios),
        elapsed=elapsed,
    )


def scan_signals(
    path: str,
    *,
    start: float,
    span: float,
    timeout_scene: float = SCENE_SCAN_TIMEOUT,
    timeout_audio: float = AUDIO_SCAN_TIMEOUT,
) -> VideoSignals:
    """一次拿到两个信号。各自超时降级，互不影响。"""
    started_at = time.monotonic()
    scenes = scan_scenes(path, start=start, span=span, timeout=timeout_scene)
    audio = scan_audio_presence(path, start=start, span=span, timeout=timeout_audio)
    return VideoSignals(scenes=scenes, audio=audio, elapsed=time.monotonic() - started_at)


# --- 策略决策（纯函数） -------------------------------------------------------


def _pick_buckets(items: list[float], count: int) -> list[float]:
    """把有序时间点按桶均分，每桶取一个代表——保证整片都有代表帧。"""
    if count <= 0 or not items:
        return []
    if len(items) <= count:
        return list(items)
    picked: list[float] = []
    step = len(items) / count
    for index in range(count):
        low = int(index * step)
        high = max(int((index + 1) * step), low + 1)
        bucket = items[low:high]
        if bucket:
            picked.append(bucket[len(bucket) // 2])
    return picked


def _uniform_positions(start: float, end: float, count: int) -> list[float]:
    if count <= 0:
        return []
    span = max(0.05, end - start)
    step = span / count
    return [start + step * (index + 0.5) for index in range(count)]


def _merge_close(values: list[float], minimum_gap: float = 0.3) -> list[float]:
    merged: list[float] = []
    for value in sorted(values):
        if not merged or value - merged[-1] >= minimum_gap:
            merged.append(value)
    return merged


def select_timestamps(
    *,
    start: float,
    end: float,
    frames: int,
    scene_times: tuple[float, ...],
    strategy: str,
) -> tuple[float, ...]:
    """按策略选出要抽帧的时间戳。``uniform`` 返回空元组（交给 fps 滤镜）。"""
    if strategy not in ("scene", "mixed") or frames <= 0:
        return ()
    lo, hi = min(start, end), max(start, end)
    inside = [t for t in scene_times if lo <= t < hi]
    if not inside:
        return ()

    if strategy == "scene":
        return tuple(_pick_buckets(inside, frames))

    # mixed：大部分预算给切换点，剩下的把时间轴填匀，避免长静镜区域变成盲区。
    scene_budget = max(1, min(len(inside), int(round(frames * 0.6))))
    chosen = _pick_buckets(inside, scene_budget)
    remaining = max(0, frames - len(chosen))
    return tuple(_merge_close(chosen + _uniform_positions(lo, hi, remaining))[:frames])


def plan_video(
    *,
    start: float,
    end: float,
    frames: int,
    scenes: SceneScan,
    audio: AudioPresence,
    has_audio: bool = True,
    strategy: str = "auto",
) -> VideoPlan:
    """按规则表决定采样策略与是否建语音索引。纯函数，不碰 ffmpeg。"""
    strategy = (strategy or "auto").strip().lower()
    if strategy not in STRATEGIES:
        strategy = "auto"
    span = max(0.05, float(end) - float(start))
    minutes = max(span / 60.0, 1e-6)
    scene_count = len(scenes.times)
    scene_rate = scene_count / minutes if (scenes.ok and scenes.full_scan) else 0.0

    reasons: list[str] = []
    notes: list[str] = []

    chosen = strategy
    if strategy == "auto":
        if span <= SHORT_VIDEO_SECONDS:
            chosen = "uniform"
            reasons.append(f"时长 {span:.0f}s 在 {SHORT_VIDEO_SECONDS:.0f}s 以内，均匀采样够用")
        elif not scenes.ok:
            chosen = "uniform"
            reasons.append(f"场景检测不可用（{scenes.reason or '未知原因'}），退回均匀采样")
        elif scenes.full_scan:
            if scene_rate >= SCENE_RATE_HIGH:
                chosen = "scene"
                reasons.append(
                    f"检出 {scene_count} 处镜头切换（{scene_rate:.1f} 处/分钟），按切换点抽帧"
                )
            elif scene_rate >= SCENE_RATE_LOW:
                chosen = "mixed"
                reasons.append(
                    f"检出 {scene_count} 处镜头切换（{scene_rate:.1f} 处/分钟），"
                    "切换点为主、均匀兜底"
                )
            else:
                chosen = "uniform"
                reasons.append(
                    f"镜头切换很少（{scene_rate:.2f} 处/分钟），没有可对齐的变化点，退回均匀采样"
                )
        else:
            ratio = scenes.switch_ratio
            if ratio >= SCENE_WINDOW_HIGH:
                chosen = "mixed"
                reasons.append(
                    f"长视频按窗口取样：{ratio:.0%} 的取样窗口发生了画面切换，"
                    "切换点作锚点、均匀兜底"
                )
            elif ratio >= SCENE_WINDOW_LOW:
                chosen = "mixed"
                reasons.append(
                    f"长视频按窗口取样：{ratio:.0%} 的取样窗口有切换，混合采样"
                )
            else:
                chosen = "uniform"
                reasons.append(
                    f"长视频按窗口取样：仅 {ratio:.0%} 的窗口有画面切换，退回均匀采样"
                )
    else:
        reasons.append(f"调用方指定策略 {chosen}")
        if chosen in ("scene", "mixed") and not scenes.times:
            reasons.append("但没检出任何镜头切换，退回均匀采样")
            chosen = "uniform"

    # 窗口取样的时间点稀疏（每个窗口一个），纯 scene 会让帧数明显少于预算，
    # 所以长视频一律按 mixed 处理，保证时间轴仍被铺满。
    if chosen == "scene" and not scenes.full_scan:
        chosen = "mixed"
        reasons.append("长视频取样点稀疏，用均匀帧补齐到预算帧数")

    timestamps = select_timestamps(
        start=start, end=end, frames=frames, scene_times=scenes.times, strategy=chosen
    )
    if chosen in ("scene", "mixed") and not timestamps:
        chosen = "uniform"
        reasons.append("选不出可用时间戳，退回均匀采样")

    transcribe = bool(has_audio)
    if has_audio:
        if audio.ok:
            if audio.ratio < MIN_SPEECH_RATIO:
                transcribe = False
                reasons.append(
                    f"语音覆盖率 {audio.ratio:.0%} 低于 {MIN_SPEECH_RATIO:.0%}，跳过整片转写"
                )
            else:
                reasons.append(f"语音覆盖率 {audio.ratio:.0%}，建语音时间轴索引")
        else:
            reasons.append(f"语音探测未完成（{audio.reason or '未知原因'}），仍尝试转写")

    # "你看不全"必须写成显式文字，不能指望模型自己意识到。
    if chosen == "uniform":
        gap = span / max(1, frames)
        notes.append(f"均匀采样，每 {gap:.1f}s 一帧，两帧之间的瞬时事件可能没采到")
    elif chosen == "scene":
        notes.append("按镜头切换点采样，静镜头内部的缓慢变化可能没采到")
    else:
        notes.append("切换点为主、均匀兜底采样，长静镜头内部细节可能没采到")
    if not has_audio:
        notes.append("该视频没有音轨，语音通道为空")
    elif not transcribe:
        notes.append("音轨几乎全程静音，未做语音转写")
    if scenes.truncated:
        notes.append("场景检测只扫到开头部分（超时），后半段按均匀兜底")
    if scenes.ok and scenes.full_scan and scene_rate < SCENE_RATE_LOW:
        notes.append("镜头几乎无变化（固定机位/静态画面），需要细节请指定时间窗口")
    if scenes.ok and not scenes.full_scan and scenes.switch_ratio < SCENE_WINDOW_LOW:
        notes.append("长视频只做了窗口取样，未全片扫描；需要具体片段请指定时间窗口")

    return VideoPlan(
        strategy=chosen,
        frames=frames,
        timestamps=timestamps,
        transcribe=transcribe,
        scene_count=scene_count,
        scene_rate=scene_rate,
        speech_ratio=audio.ratio if audio.ok else 0.0,
        reasons=tuple(reasons),
        notes=tuple(notes),
    )
