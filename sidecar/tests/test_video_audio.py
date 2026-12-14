"""视频音轨转写测试。

纯逻辑（切分、清洗、渲染、引擎定位）不依赖任何外部程序；
真实解码与真实推理的用例在缺 ffmpeg / 缺本地语音模型时跳过——
机器没装东西不该变成假绿，也不该变成假红。
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from tlb_agent.core.settings import AgentSettings
from tlb_agent.tools import video_audio as va

requires_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="本机没有 ffmpeg"
)


def _settings(tmp_path: Path, **overrides) -> AgentSettings:
    """数据根指向临时目录：默认拿不到 voice-engine，走「未安装」分支。"""
    return AgentSettings(
        tlb_app_data_dir=str(tmp_path),
        **{"tlb_voice_config": "", **overrides},
    )


def _make_voice_engine_stub(tmp_path: Path, *, with_models: bool = False) -> None:
    engine = tmp_path / "voice-engine"
    python = engine / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text("", encoding="utf-8")
    if with_models:
        asr = engine / "models" / "sensevoice"
        asr.mkdir(parents=True, exist_ok=True)
        (asr / "model.int8.onnx").write_bytes(b"stub")
        (asr / "tokens.txt").write_text("stub", encoding="utf-8")


def _make_audio_video(tmp_path: Path, seconds: float = 2.0) -> Path:
    target = tmp_path / "clip.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", str(seconds), "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-c:a", "aac", "-y", str(target),
        ],
        check=True,
        capture_output=True,
    )
    return target


# --- 纯逻辑 ------------------------------------------------------------------


def test_plan_segments_covers_whole_duration():
    plans, truncated = va.plan_segments(95.0, segment_seconds=30.0)
    assert plans == [(0.0, 30.0), (30.0, 60.0), (60.0, 90.0), (90.0, 95.0)]
    assert truncated is False


def test_plan_segments_truncates_at_limit():
    plans, truncated = va.plan_segments(1500.0, segment_seconds=30.0, max_seconds=600.0)
    assert truncated is True
    assert plans[-1][1] == pytest.approx(600.0)
    assert len(plans) == 20


def test_plan_segments_empty_for_zero_duration():
    assert va.plan_segments(0.0) == ([], False)


def test_clean_asr_text_strips_sensevoice_tags():
    raw = "<|zh|><|NEUTRAL|><|Speech|>  大家好    今天讲  <|woitn|>"
    assert va.clean_asr_text(raw) == "大家好 今天讲"


def test_render_transcript_lists_segments_with_timestamps():
    result = va.AudioTranscript(
        segments=[
            va.AudioSegment(0.0, 30.0, "第一段内容"),
            va.AudioSegment(30.0, 45.0, ""),  # 空段不渲染
            va.AudioSegment(45.0, 60.0, "第二段内容"),
        ],
        ok=True,
        elapsed=12.3,
        covered=(0.0, 60.0),
        engine_label="本地 SenseVoice",
    )
    text = va.render_transcript(result)
    assert "本地 SenseVoice" in text
    assert "耗时 12.3s" in text
    assert "[00:00.00–00:30.00] 第一段内容" in text
    assert "[00:45.00–01:00.00] 第二段内容" in text
    assert text.count("- [") == 2


def test_render_transcript_reports_no_speech():
    result = va.AudioTranscript(segments=[], ok=True, covered=(0.0, 3.0), engine_label="x")
    assert "未识别到人声" in va.render_transcript(result)


def test_render_transcript_reports_failure_reason():
    result = va.AudioTranscript(ok=False, reason="缺少 voice-engine 解释器")
    assert "未转写" in va.render_transcript(result)
    assert "缺少 voice-engine 解释器" in va.render_transcript(result)


# --- 引擎定位 ----------------------------------------------------------------


def test_resolve_local_asr_reports_missing_interpreter(tmp_path):
    target, reason = va.resolve_local_asr(_settings(tmp_path))
    assert target is None
    assert "未安装" in reason


def test_resolve_local_asr_reports_missing_models(tmp_path):
    _make_voice_engine_stub(tmp_path, with_models=False)
    target, reason = va.resolve_local_asr(_settings(tmp_path))
    assert target is None
    assert "SenseVoice 模型未下载" in reason
    assert "model.int8.onnx" in reason


def test_resolve_local_asr_accepts_custom_models_root(tmp_path):
    _make_voice_engine_stub(tmp_path, with_models=False)
    custom = tmp_path / "custom-models" / "sensevoice"
    custom.mkdir(parents=True)
    (custom / "model.int8.onnx").write_bytes(b"stub")
    (custom / "tokens.txt").write_text("stub", encoding="utf-8")
    settings = _settings(
        tmp_path,
        tlb_voice_config='{"local": {"models_root": "%s"}}' % (custom.parent,),
    )
    target, reason = va.resolve_local_asr(settings)
    assert reason == ""
    assert target is not None
    assert target.models_root == custom.parent


# --- 解码与转写 --------------------------------------------------------------


@requires_ffmpeg
def test_extract_pcm_yields_16k_mono_s16(tmp_path):
    clip = _make_audio_video(tmp_path, seconds=2.0)
    pcm = va.extract_pcm(clip)
    # 2 秒 × 16000 Hz × 2 字节，允许编码/解码首尾的少量误差
    assert abs(len(pcm) - 2 * va.SAMPLE_RATE * 2) < va.SAMPLE_RATE * 2 * 0.3


@requires_ffmpeg
def test_extract_pcm_respects_window(tmp_path):
    clip = _make_audio_video(tmp_path, seconds=4.0)
    pcm = va.extract_pcm(clip, start_seconds=1.0, duration=1.0)
    assert abs(len(pcm) - va.SAMPLE_RATE * 2) < va.SAMPLE_RATE * 2 * 0.3


@requires_ffmpeg
def test_extract_pcm_rejects_non_audio_input(tmp_path):
    text_file = tmp_path / "note.txt"
    text_file.write_text("not a video", encoding="utf-8")
    with pytest.raises(va.AudioExtractError) as exc:
        va.extract_pcm(text_file)
    assert "抽取音轨失败" in str(exc.value)


@requires_ffmpeg
def test_transcribe_returns_reason_when_engine_missing(tmp_path):
    clip = _make_audio_video(tmp_path, seconds=1.0)
    result = asyncio.run(
        va.transcribe_video_audio(clip, duration=1.0, settings=_settings(tmp_path))
    )
    assert result.ok is False
    assert "未安装" in result.reason
    # 失败也要能被渲染成可注入文本，而不是空串
    assert "未转写" in va.render_transcript(result)


def test_transcribe_without_duration_reports_reason(tmp_path):
    result = asyncio.run(
        va.transcribe_video_audio("whatever.mp4", duration=0.0, settings=_settings(tmp_path))
    )
    # 先撞引擎缺失，再撞时长；两种都必须是可读原因而不是异常
    assert result.ok is False and result.reason


def _real_engine_available() -> bool:
    target, _ = va.resolve_local_asr(AgentSettings())
    return target is not None


@pytest.mark.skipif(
    not _real_engine_available(), reason="本机没有可用的本地 SenseVoice 引擎"
)
@requires_ffmpeg
def test_transcribe_real_engine_pipeline(tmp_path):
    """真实引擎跑通：sine 是纯音没有人声，只验证管线与降级文案，不断言文字内容。"""
    clip = _make_audio_video(tmp_path, seconds=2.0)
    result = asyncio.run(
        va.transcribe_video_audio(clip, duration=2.0, settings=AgentSettings())
    )
    assert result.ok is True
    assert result.segments, "应至少产出一段（哪怕是空文本）"
    assert result.covered[0] == 0.0
    assert "本地 SenseVoice" in va.render_transcript(result)
