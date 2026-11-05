"""对话播报的本地 TTS 分派（REQ-191）。

dialogue 曾硬编码豆包流式合成，tts_provider=local 时设置页试听正常、进对话却
仍走豆包。这里锁定分派本身：本地模式下豆包合成一次都不能被调用，且语种或
引擎问题只跳过当前段、不把整条回答打断。
"""

import asyncio
import base64
import io
import wave
from types import SimpleNamespace

import pytest

import tlb_agent.voice.dialogue as module
import tlb_agent.voice.service as service_module
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import DialogueRequest, VoiceError
from tlb_agent.voice.service import VoiceService

PCM = b"\x01\x00" * 2400


def request(text: str = "你好") -> DialogueRequest:
    return DialogueRequest(
        request_id="reply-1",
        window_id="companion-control",
        messages=[{"role": "user", "content": text}],
    )


def wav_bytes(pcm: bytes = PCM, *, rate: int = 24000, channels: int = 1, width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(pcm)
    return buffer.getvalue()


class FakeEngine:
    """只记录被合成的文本，返回预置 WAV。"""

    def __init__(self, wav: bytes = wav_bytes()) -> None:
        self.wav = wav
        self.texts: list[str] = []

    async def synthesize(self, text: str, *, sid: int = 0, speed: float = 1.0) -> tuple[bytes, int]:
        self.texts.append(text)
        return self.wav, 24000


@pytest.fixture
def service(monkeypatch, tmp_path):
    settings = AgentSettings(
        tlb_voice_config='{"enabled":true}',
        tlb_voice_allowed=True,
        tlb_voice_doubao_api_key="private",
        tlb_voice_session_token="voice-token",
        tlb_app_data_dir=str(tmp_path),
    )
    instance = VoiceService(settings)
    instance.config = instance.config.model_copy(
        update={"asr_provider": "local", "tts_provider": "local"}
    )
    monkeypatch.setattr(service_module, "_service", instance)
    return instance


def use_engine(monkeypatch, engine):
    monkeypatch.setattr(VoiceService, "local_engine", property(lambda self: engine))


def use_reply(monkeypatch, text: str):
    async def astream(_messages):
        yield SimpleNamespace(content=text)

    monkeypatch.setattr(module, "get_llm", lambda *_args, **_kwargs: SimpleNamespace(astream=astream))


def use_doubao_bomb(monkeypatch):
    async def boom(*_args, **_kwargs):
        raise AssertionError("本地模式不应调用豆包合成")
        yield b""  # pragma: no cover

    monkeypatch.setattr(module, "synthesize_stream", boom)


def collect(service) -> list[dict]:
    async def exercise():
        return [event async for event in module.reply_events(request(), service)]

    return asyncio.run(exercise())


def test_local_provider_synthesizes_locally_and_never_touches_doubao(service, monkeypatch):
    engine = FakeEngine()
    use_engine(monkeypatch, engine)
    use_reply(monkeypatch, "你好，我是小 T。")
    use_doubao_bomb(monkeypatch)

    events = collect(service)

    audio = [event for event in events if event["type"] == "audio"]
    assert audio
    for event in audio:
        assert event["sample_rate"] == 24000
        # 剥掉的是 WAV 头：内容必须等于原始 PCM，而不是整个文件。
        assert base64.b64decode(event["pcm"]) == PCM
    assert engine.texts and any("你好" in text for text in engine.texts)
    assert service.tested["tts"] == "verified"
    assert events[-1]["type"] == "done"


def test_language_outside_kokoro_capability_skips_only_that_segment(service, monkeypatch):
    use_engine(monkeypatch, FakeEngine())
    use_reply(monkeypatch, "Это проверка русской речи.")
    use_doubao_bomb(monkeypatch)

    events = collect(service)

    sentences = {event["segment"]: event["text"] for event in events if event["type"] == "sentence"}
    skipped = [event["segment"] for event in events if event.get("skipped") == "speech_language_mismatch"]
    assert skipped, "非中英语段必须被标注跳过"
    # 含西里尔字母的段一个都不该送去合成。
    spoken = {event["segment"] for event in events if event["type"] == "audio"}
    assert not any(
        segment in spoken
        for segment, text in sentences.items()
        if any("\u0400" <= char <= "\u04ff" for char in text)
    )
    assert events[-1]["type"] == "done"
    # 跳过不算失败：不能把 tts 标成 failed 去误导设置页。
    assert service.tested.get("tts") != "failed"


def test_missing_local_engine_skips_segment_instead_of_killing_the_reply(service, monkeypatch):
    use_engine(monkeypatch, None)
    use_reply(monkeypatch, "本地引擎没装好也应该只是没声音。")
    use_doubao_bomb(monkeypatch)

    events = collect(service)

    end = [event for event in events if event["type"] == "sentence_end"]
    assert end and end[0]["skipped"] == "local_engine_unavailable"
    assert events[-1]["type"] == "done"


def test_short_foreign_segment_is_still_skipped(service, monkeypatch):
    """少于 4 个字符的外文短句不会被语种检测判出，但本地仍然读不了。"""
    use_engine(monkeypatch, FakeEngine())
    use_reply(monkeypatch, "Да.")
    use_doubao_bomb(monkeypatch)

    events = collect(service)

    assert any(event.get("skipped") == "speech_language_mismatch" for event in events)
    assert not [event for event in events if event["type"] == "audio"]
    assert events[-1]["type"] == "done"


def test_wav_parser_rejects_formats_the_ui_would_refuse():
    with pytest.raises(VoiceError) as stereo:
        module._wav_to_pcm(wav_bytes(channels=2))
    assert stereo.value.code == "local_audio_format"

    with pytest.raises(VoiceError) as rate:
        module._wav_to_pcm(wav_bytes(rate=16000))
    assert rate.value.code == "local_audio_format"

    with pytest.raises(VoiceError) as broken:
        module._wav_to_pcm(b"not a wav at all")
    assert broken.value.code == "local_audio_format"
