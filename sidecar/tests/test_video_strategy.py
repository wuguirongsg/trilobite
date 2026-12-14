"""长视频采样策略与两段式语音转写测试（REQ-335）。

分三层：
1. 纯规则（plan_video / select_timestamps）——不碰 ffmpeg，能覆盖所有阈值分支；
2. 真实解码（scan_scenes / scan_audio_presence）——用 lavfi 造的硬切视频验证
   「镜头切换确实被数到」，无 ffmpeg 环境自动跳过，不制造假绿；
3. 编排（两段式转写、超长目录化、长音轨窗口接力）——用假转写器驱动，
   验证的是行为而不是模型质量。
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from tlb_agent.tools import video as video_mod
from tlb_agent.tools import video_audio as audio_mod
from tlb_agent.tools import video_index as index_mod
from tlb_agent.tools.video import describe_video, read_video
from tlb_agent.tools.video_audio import AudioSegment, AudioTranscript
from tlb_agent.tools.video_index import (
    AudioPresence,
    SceneScan,
    plan_video,
    select_timestamps,
)

requires_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="本机没有 ffmpeg/ffprobe",
)


# --- 1. 纯规则 ---------------------------------------------------------------


def _scene(times, *, full_scan=True, switch_ratio=0.0) -> SceneScan:
    return SceneScan(
        times=tuple(times),
        ok=True,
        full_scan=full_scan,
        switch_ratio=switch_ratio,
        scanned_seconds=600.0,
    )


def test_short_video_stays_uniform_even_with_many_cuts():
    plan = plan_video(
        start=0.0,
        end=60.0,
        frames=12,
        scenes=_scene([5, 10, 20, 30, 40, 50]),
        audio=AudioPresence(ratio=0.8, ok=True),
    )
    assert plan.strategy == "uniform"
    assert plan.timestamps == ()
    assert plan.transcribe is True
    assert any("均匀采样够用" in r for r in plan.reasons)


def test_high_cut_rate_picks_scene_sampling():
    # 300s 内 40 处切换 = 8 处/分钟，超过 SCENE_RATE_HIGH
    plan = plan_video(
        start=0.0,
        end=300.0,
        frames=12,
        scenes=_scene([index * 7.0 for index in range(40)]),
        audio=AudioPresence(ratio=0.5, ok=True),
    )
    assert plan.strategy == "scene"
    assert len(plan.timestamps) == 12
    assert all(0.0 <= t < 300.0 for t in plan.timestamps)


def test_mid_cut_rate_mixes_scene_and_uniform():
    # 300s 内 10 处切换 = 2 处/分钟，落在中段 → mixed
    plan = plan_video(
        start=0.0,
        end=300.0,
        frames=10,
        scenes=_scene([index * 30.0 for index in range(10)]),
        audio=AudioPresence(ratio=0.5, ok=True),
    )
    assert plan.strategy == "mixed"
    assert len(plan.timestamps) == 10


def test_static_footage_falls_back_to_uniform_with_explicit_note():
    plan = plan_video(
        start=0.0,
        end=600.0,
        frames=12,
        scenes=_scene([100.0]),
        audio=AudioPresence(ratio=0.0, ok=True),
    )
    assert plan.strategy == "uniform"
    # 无语音 → 不白跑一次全片解码
    assert plan.transcribe is False
    assert any("几乎无变化" in n for n in plan.notes)
    assert any("未做语音转写" in n for n in plan.notes)


def test_silent_video_skips_transcription():
    plan = plan_video(
        start=0.0,
        end=300.0,
        frames=12,
        scenes=_scene([index * 7.0 for index in range(40)]),
        audio=AudioPresence(ratio=0.02, ok=True),
    )
    assert plan.transcribe is False


def test_audio_probe_failure_still_tries_transcription():
    plan = plan_video(
        start=0.0,
        end=300.0,
        frames=12,
        scenes=_scene([]),
        audio=AudioPresence(ok=False, reason="语音探测超时"),
        has_audio=True,
    )
    assert plan.transcribe is True
    assert any("仍尝试转写" in r for r in plan.reasons)


def test_no_audio_track_never_transcribes():
    plan = plan_video(
        start=0.0,
        end=300.0,
        frames=12,
        scenes=_scene([]),
        audio=AudioPresence(ratio=1.0, ok=True),
        has_audio=False,
    )
    assert plan.transcribe is False
    assert any("没有音轨" in n for n in plan.notes)


def test_scene_scan_failure_degrades_to_uniform():
    plan = plan_video(
        start=0.0,
        end=1000.0,
        frames=12,
        scenes=SceneScan(ok=False, reason="未找到 ffmpeg"),
        audio=AudioPresence(ratio=0.9, ok=True),
    )
    assert plan.strategy == "uniform"
    assert any("退回均匀采样" in r for r in plan.reasons)


def test_long_video_window_sampling_uses_switch_ratio():
    # 长视频走窗口取样：没有 full_scan，判定依据是 switch_ratio
    busy = plan_video(
        start=0.0,
        end=3600.0,
        frames=12,
        scenes=_scene([60.0, 300.0, 900.0], full_scan=False, switch_ratio=0.8),
        audio=AudioPresence(ratio=0.6, ok=True),
    )
    assert busy.strategy == "mixed"  # 窗口点稀疏 → 一律混合，保证帧数铺满
    assert "长视频" in " ".join(busy.reasons)

    quiet = plan_video(
        start=0.0,
        end=3600.0,
        frames=12,
        scenes=_scene([60.0], full_scan=False, switch_ratio=0.05),
        audio=AudioPresence(ratio=0.6, ok=True),
    )
    assert quiet.strategy == "uniform"


def test_explicit_strategy_overrides_rules():
    plan = plan_video(
        start=0.0,
        end=60.0,  # 短视频本该 uniform
        frames=6,
        scenes=_scene([1.0, 2.0, 3.0]),
        audio=AudioPresence(ratio=0.9, ok=True),
        strategy="scene",
    )
    assert plan.strategy == "scene"
    assert plan.timestamps


def test_explicit_scene_strategy_without_cuts_falls_back():
    plan = plan_video(
        start=0.0,
        end=600.0,
        frames=12,
        scenes=_scene([]),
        audio=AudioPresence(ratio=0.9, ok=True),
        strategy="scene",
    )
    assert plan.strategy == "uniform"


def test_select_timestamps_buckets_keep_spread():
    times = tuple(float(i) for i in range(100))
    picked = select_timestamps(start=0.0, end=100.0, frames=10, scene_times=times, strategy="scene")
    assert len(picked) == 10
    assert picked[0] < 10 and picked[-1] > 89  # 首尾都有代表帧


def test_select_timestamps_ignores_out_of_window_cuts():
    picked = select_timestamps(
        start=100.0, end=200.0, frames=5,
        scene_times=(10.0, 120.0, 150.0, 300.0), strategy="scene",
    )
    assert picked == (120.0, 150.0)


# --- 2. 真实解码 -------------------------------------------------------------


def _make_hardcut_video(tmp_path: Path) -> Path:
    """三段纯色硬切（红 2s / 蓝 2s / 绿 2s），切换点应在 2s 与 4s。"""
    target = tmp_path / "cuts.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "color=red:size=320x240:rate=10:duration=2",
            "-f", "lavfi", "-i", "color=blue:size=320x240:rate=10:duration=2",
            "-f", "lavfi", "-i", "color=green:size=320x240:rate=10:duration=2",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
            "-map", "[v]", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-y", str(target),
        ],
        check=True,
        capture_output=True,
    )
    return target


@requires_ffmpeg
def test_scan_scenes_counts_hard_cuts(tmp_path):
    clip = _make_hardcut_video(tmp_path)
    scan = index_mod.scan_scenes(str(clip), start=0.0, span=6.0, timeout=30)
    assert scan.ok is True
    assert scan.full_scan is True
    # 硬切点 2s、4s；允许编码造成的 ±0.5s 偏差
    assert any(abs(t - 2.0) < 0.5 for t in scan.times), scan.times
    assert any(abs(t - 4.0) < 0.5 for t in scan.times), scan.times


@requires_ffmpeg
def test_scan_audio_presence_separates_silence_from_tone(tmp_path):
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "color=black:size=160x120:rate=5:duration=6",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=16000",
            "-t", "6", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
            "-y", str(silent),
        ],
        check=True,
        capture_output=True,
    )
    tone = tmp_path / "tone.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "color=black:size=160x120:rate=5:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000",
            "-t", "6", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac",
            "-y", str(tone),
        ],
        check=True,
        capture_output=True,
    )

    quiet = index_mod.scan_audio_presence(str(silent), start=0.0, span=6.0, timeout=30)
    loud = index_mod.scan_audio_presence(str(tone), start=0.0, span=6.0, timeout=30)
    assert quiet.ok and loud.ok
    assert quiet.ratio < index_mod.MIN_SPEECH_RATIO, quiet
    assert loud.ratio > 0.8, loud


@requires_ffmpeg
def test_extract_frames_at_given_timestamps(tmp_path):
    clip = _make_hardcut_video(tmp_path)
    _, frames, _ = video_mod.extract_frames(
        clip, frame_count=4, timestamps=[0.5, 2.5, 4.5], max_edge=320
    )
    assert [round(f.timestamp, 1) for f in frames] == [0.5, 2.5, 4.5]
    assert all(f.data[:2] == b"\xff\xd8" for f in frames)


# --- 3. 编排 ----------------------------------------------------------------


def _make_clip(tmp_path: Path, seconds: int = 3) -> Path:
    target = tmp_path / "clip.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", str(seconds), "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-c:a", "aac", "-y", str(target),
        ],
        check=True,
        capture_output=True,
    )
    return target


class _FakeLLM:
    async def ainvoke(self, messages, *args, **kwargs):  # noqa: ANN001
        return AIMessage(content="画面按时间顺序变化。")


def _transcript(count: int = 1, chars: int = 6) -> AudioTranscript:
    return AudioTranscript(
        segments=[
            AudioSegment(start=float(i), end=float(i) + 1, text="字" * chars)
            for i in range(count)
        ],
        ok=True,
        elapsed=0.1,
        covered=(0.0, 3.0),
        engine_label="stub",
    )


@requires_ffmpeg
def test_slow_transcript_defers_to_background(tmp_path, monkeypatch):
    clip = _make_clip(tmp_path)
    monkeypatch.setattr(video_mod, "_vision_llm", lambda settings: (_FakeLLM(), True))
    monkeypatch.setattr(video_mod, "_vision_label", lambda settings, d: "test/vision")
    monkeypatch.setattr(video_mod, "_transcript_dir", lambda: tmp_path / "transcripts")
    notified: list[Path] = []
    monkeypatch.setattr(
        video_mod, "_notify_transcript_ready",
        lambda info, path, transcript: notified.append(path),
    )

    async def _slow(info, *, start_seconds, end_seconds, settings):  # noqa: ANN001
        await asyncio.sleep(0.4)
        return _transcript(count=2)

    monkeypatch.setattr(video_mod, "_transcribe_audio", _slow)

    async def _run() -> str:
        text = await describe_video(clip, "讲了什么", frame_count=3, transcript_wait=0.05)
        # 等后台任务收尾
        for _ in range(200):
            if not video_mod._BACKGROUND_TASKS:
                break
            await asyncio.sleep(0.02)
        return text

    text = asyncio.run(_run())

    assert "语音转写（后台进行中）" in text
    assert "本次结论不含语音内容" in text
    written = list((tmp_path / "transcripts").glob("*.md"))
    assert len(written) == 1
    body = written[0].read_text(encoding="utf-8")
    assert "语音文字稿" in body and "字字字" in body
    assert notified and notified[0] == written[0]


@requires_ffmpeg
def test_long_transcript_is_indexed_not_dumped(tmp_path, monkeypatch):
    clip = _make_clip(tmp_path)
    monkeypatch.setattr(video_mod, "_vision_llm", lambda settings: (_FakeLLM(), True))
    monkeypatch.setattr(video_mod, "_vision_label", lambda settings, d: "test/vision")
    monkeypatch.setattr(video_mod, "_transcript_dir", lambda: tmp_path / "transcripts")

    long_transcript = AudioTranscript(
        segments=[
            AudioSegment(start=float(i), end=float(i) + 1, text=f"第{i}段" + "内容" * 200)
            for i in range(20)
        ],
        ok=True,
        elapsed=1.0,
        covered=(0.0, 3.0),
        engine_label="stub",
    )

    async def _full(info, *, start_seconds, end_seconds, settings):  # noqa: ANN001
        return long_transcript

    monkeypatch.setattr(video_mod, "_transcribe_audio", _full)
    monkeypatch.setattr(video_mod, "INLINE_TRANSCRIPT_CHARS", 400)

    text = asyncio.run(describe_video(clip, "总结", frame_count=2))

    assert "语音转写（目录" in text
    assert "read_file" in text
    # 目录只给锚点，不把两万字正文塞进上下文
    assert len(text) < 4000
    assert list((tmp_path / "transcripts").glob("*.md"))


def test_long_audio_transcribes_in_windows(monkeypatch):
    calls: list[tuple[float, float]] = []

    async def _fake(path, *, duration=0.0, start_seconds=None, end_seconds=None,
                    settings=None, segment_seconds=30.0, language="auto"):
        calls.append((start_seconds, end_seconds))
        return AudioTranscript(
            segments=[AudioSegment(start=start_seconds, end=end_seconds, text="窗口")],
            ok=True,
            elapsed=0.01,
            covered=(start_seconds, end_seconds),
            engine_label="stub",
        )

    monkeypatch.setattr(audio_mod, "transcribe_video_audio", _fake)

    result = asyncio.run(
        audio_mod.transcribe_video_audio_long(
            "/tmp/x.mp4", duration=1500.0, window_seconds=600.0
        )
    )
    assert len(calls) == 3
    assert calls[0] == (0.0, 600.0)
    assert calls[-1] == (1200.0, 1500.0)
    assert len(result.segments) == 3
    assert result.truncated is False


def test_long_audio_respects_max_seconds(monkeypatch):
    async def _fake(path, *, duration=0.0, start_seconds=None, end_seconds=None,
                    settings=None, segment_seconds=30.0, language="auto"):
        return AudioTranscript(
            segments=[AudioSegment(start=0.0, end=1.0, text="x")],
            ok=True,
            elapsed=0.01,
            covered=(start_seconds, end_seconds),
            engine_label="stub",
        )

    monkeypatch.setattr(audio_mod, "transcribe_video_audio", _fake)
    result = asyncio.run(
        audio_mod.transcribe_video_audio_long(
            "/tmp/x.mp4", duration=7200.0, window_seconds=600.0, max_seconds=1800.0
        )
    )
    assert len(result.segments) == 3
    assert result.truncated is True


def test_read_video_tool_exposes_frame_strategy():
    args = read_video.args
    assert "frame_strategy" in args
    assert "auto" in read_video.description
    assert "uniform" in read_video.description
