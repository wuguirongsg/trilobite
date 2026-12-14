"""视频理解工具测试（REQ-330 / REQ-332）。

分两类：不依赖 ffmpeg 的纯逻辑（判定、采样区间、失败文案），
以及依赖真实解码的（探测、抽帧、注入提示词）——后者在无 ffmpeg 环境自动跳过，
不能让「机器没装 ffmpeg」变成假绿。
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from tlb_agent.tools import video as video_mod
from tlb_agent.tools.video import (
    MAX_FRAMES,
    MIN_FRAMES,
    VideoError,
    describe_video,
    extract_frames,
    is_video_file,
    probe_video,
    read_video,
    sample_plan,
)
from tlb_agent.tools.video_audio import AudioSegment, AudioTranscript

requires_ffmpeg = pytest.mark.skipif(
    not video_mod.ffmpeg_available(), reason="本机没有 ffmpeg/ffprobe"
)


@pytest.fixture(autouse=True)
def _stub_audio(monkeypatch):
    """视频理解测试只关心画面通道，不启动本地语音引擎。

    否则每个用例都会拉起 voice-engine 子进程识别 3 秒正弦波：既慢又把测试的
    成败绑在「这台机器是否下载过语音模型」上。语音通道由 test_video_audio.py 覆盖。
    """

    async def _fake(info, *, start_seconds, end_seconds, settings):  # noqa: ANN001
        return AudioTranscript(
            segments=[AudioSegment(start=0.0, end=1.5, text="测试语音")],
            ok=True,
            elapsed=0.1,
            covered=(start_seconds, end_seconds),
            engine_label="stub",
        )

    monkeypatch.setattr(video_mod, "_transcribe_audio", _fake)


def _make_video(tmp_path: Path, seconds: int = 3) -> Path:
    """用 lavfi 造一段带音轨的真实视频，避免依赖外部素材。"""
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
    def __init__(self) -> None:
        self.calls: list = []

    async def ainvoke(self, messages, *args, **kwargs):  # noqa: ANN001
        self.calls.append(messages)
        return AIMessage(content="画面按时间顺序变化，第 1 帧是彩条测试图。")


def test_is_video_file_accepts_mime_extension_and_rejects_docs():
    assert is_video_file("video/mp4", "/tmp/a.bin") is True
    # mime 未知（前端 mime 表未命中）时按扩展名兜底
    assert is_video_file("application/octet-stream", "/tmp/a.MOV") is True
    assert is_video_file("", "/tmp/a.mkv") is True
    assert is_video_file("application/pdf", "/tmp/a.pdf") is False
    assert is_video_file("image/png", "/tmp/a.png") is False
    assert is_video_file("", "") is False


def test_sample_plan_uniform_and_clamped():
    start, end, interval, frames = sample_plan(3.0, 6, None, None)
    assert (start, end, frames) == (0.0, 3.0, 6)
    assert interval == pytest.approx(0.5)
    assert [round(start + i * interval, 3) for i in range(6)] == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]

    # 帧数越界被钳制，而不是报错；0 表示“没填”，落回默认值
    assert sample_plan(10.0, 999, None, None)[3] == MAX_FRAMES
    assert sample_plan(10.0, 0, None, None)[3] == video_mod.DEFAULT_FRAMES
    assert sample_plan(10.0, -5, None, None)[3] == MIN_FRAMES

    # end 超过时长按总时长截断
    assert sample_plan(5.0, 4, 1.0, 99.0)[1] == 5.0


def test_sample_plan_degenerate_window_still_yields_usable_span():
    # start 已经贴到末尾：往回收 1 秒，而不是给出 0.002s 的无效区间
    start, end, interval, frames = sample_plan(3.0, 4, 2.99, None)
    assert end > start
    assert end - start >= 0.2
    assert interval > 0
    # end 早于 start 时同样要收敛成有效窗口
    start2, end2, _, _ = sample_plan(10.0, 4, 8.0, 2.0)
    assert end2 > start2


def test_probe_missing_file_raises(tmp_path):
    with pytest.raises(VideoError):
        probe_video(tmp_path / "nope.mp4")


def test_probe_non_video_payload_raises(tmp_path):
    fake = tmp_path / "broken.mp4"
    fake.write_text("这不是视频", encoding="utf-8")
    if not video_mod.ffmpeg_available():
        pytest.skip("无 ffprobe")
    with pytest.raises(VideoError):
        probe_video(fake)


def test_describe_video_reports_decode_failure_without_llm(tmp_path, monkeypatch):
    fake = tmp_path / "broken.webm"
    fake.write_text("garbage", encoding="utf-8")

    def _boom(*args, **kwargs):
        raise AssertionError("解码失败时不应调用视觉模型")

    monkeypatch.setattr(video_mod, "_vision_llm", _boom)
    text = asyncio.run(describe_video(fake, "这是什么"))
    assert "视频识别结果" in text
    assert "解码失败" in text


@requires_ffmpeg
def test_probe_reports_duration_and_audio(tmp_path):
    clip = _make_video(tmp_path)
    info = probe_video(clip)
    assert info.duration == pytest.approx(3.0, abs=0.3)
    assert (info.width, info.height) == (320, 240)
    assert info.has_audio is True
    assert "320x240" in info.summary_line()


@requires_ffmpeg
def test_extract_frames_count_and_timestamps(tmp_path):
    clip = _make_video(tmp_path)
    info, frames, window = extract_frames(clip, frame_count=6)
    assert len(frames) == 6
    assert [round(f.timestamp, 2) for f in frames] == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
    assert all(f.data[:2] == b"\xff\xd8" for f in frames)  # JPEG SOI
    assert window[1] > window[0]


@requires_ffmpeg
def test_extract_frames_respects_max_edge(tmp_path):
    clip = _make_video(tmp_path)
    _, frames, _ = extract_frames(clip, frame_count=2, max_edge=160)
    assert len(frames) == 2
    # 采样后应显著小于原图体积（320x240 原帧约 8KB）
    assert all(len(f.data) < 6 * 1024 for f in frames)


@requires_ffmpeg
def test_describe_video_injects_timestamps_and_channel(tmp_path, monkeypatch):
    clip = _make_video(tmp_path)
    fake = _FakeLLM()
    monkeypatch.setattr(video_mod, "_vision_llm", lambda settings: (fake, True))
    monkeypatch.setattr(video_mod, "_vision_label", lambda settings, dedicated: "test/vision")

    text = asyncio.run(describe_video(clip, "找出画面什么时候变化", frame_count=4))

    assert "### 视频识别结果: clip.mp4" in text
    assert "通道：帧采样 + test/vision" in text
    assert "音频：已转写（stub" in text
    assert "耗时：解码" in text
    assert "语音转写 0.1s" in text
    assert "测试语音" in text
    assert "画面按时间顺序变化" in text
    # 送进模型的必须是「文字提示 + 带时间戳的帧」，而不是只有一个视频路径
    content = fake.calls[0][0].content
    assert isinstance(content, list)
    labels = [p["text"] for p in content if p.get("type") == "text" and "帧（时间戳" in p.get("text", "")]
    assert len(labels) == 4
    assert "时间戳 00:00.00" in labels[0]
    images = [p for p in content if p.get("type") == "image_url"]
    assert len(images) == 4
    assert images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@requires_ffmpeg
def test_describe_video_surfaces_vision_failure(tmp_path, monkeypatch):
    clip = _make_video(tmp_path)

    class _BoomLLM:
        async def ainvoke(self, messages, *args, **kwargs):  # noqa: ANN001
            raise RuntimeError("401 invalid api key")

    monkeypatch.setattr(video_mod, "_vision_llm", lambda settings: (_BoomLLM(), False))
    text = asyncio.run(describe_video(clip, "", frame_count=2))
    assert "视觉模型调用失败" in text
    assert "401 invalid api key" in text
    assert "不支持视觉输入" in text  # 走主模型时的修复指引


def test_read_video_tool_rejects_unsupported_extension(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    (tmp_path / "note.txt").write_text("hi", encoding="utf-8")
    res = asyncio.run(read_video.ainvoke({"path": "note.txt"}))
    assert "不支持的视频格式" in res


def test_read_video_tool_reports_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    res = asyncio.run(read_video.ainvoke({"path": "missing.mp4"}))
    assert "错误" in res
    assert "不存在" in res


def _video_message(tmp_path: Path, text: str = "这个视频里的报错出现在哪一秒？"):
    from tlb_agent.core.models import Attachment, ChatMessage

    return ChatMessage(
        role="user",
        content=text,
        attachments=[
            Attachment(
                path=str(tmp_path / "clip.mp4"),
                name="clip.mp4",
                mime_type="video/mp4",
            )
        ],
    )


def test_chat_message_injects_video_result(monkeypatch, tmp_path):
    """视频附件必须变成【视频识别结果】注入主模型，而不是当成普通文件。"""
    from tlb_agent.agents import research_agent as ra
    from tlb_agent.core.settings import AgentSettings

    calls: list[tuple[str, str]] = []

    async def fake_describe(path, prompt="", **kwargs):  # noqa: ANN001
        calls.append((str(path), prompt))
        return "### 视频识别结果: clip.mp4\n- 时长 3.0s｜320x240\n\n时间轴描述..."

    monkeypatch.setattr("tlb_agent.tools.video.describe_video", fake_describe)

    out = asyncio.run(
        ra._build_user_message_for_chat(_video_message(tmp_path), AgentSettings())
    )
    text = out.content if isinstance(out.content, str) else str(out.content)

    assert "【视频识别结果】" in text
    assert "时间轴描述..." in text
    # 用户提示词要一起交给抽帧理解，否则模型不知道要重点看什么
    assert calls and calls[0][1] == "这个视频里的报错出现在哪一秒？"
    assert text.startswith("这个视频里的报错出现在哪一秒？")


def test_context_message_separates_video_from_documents(tmp_path, monkeypatch):
    """视频不能被写进“非图片附件 → 请用 read_document 读取”的指令里。"""
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    from tlb_agent.agents import research_agent as ra
    from tlb_agent.core.models import ChatRequest

    req = ChatRequest(messages=[_video_message(tmp_path)])
    message = ra._build_context_message(req)
    assert message is not None
    text = str(message.content)

    assert "已写入【视频识别结果】" in text
    assert "语音转写" in text
    assert "read_video(" in text
    # 关键回归：不得把 mp4 归到 read_document 那一类里
    assert "read_pdf / read_word" not in text
