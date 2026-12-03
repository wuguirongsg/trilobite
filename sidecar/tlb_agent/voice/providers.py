"""Doubao V3 audio protocols. No API keys or response bodies in errors/logs.

Official reference: docs.volcengine.com/docs/DoubaoVoice/
unidirectional-streaming-automatic-speech-recognition-websocket
and HTTPChunkedSSEUnidirectionalStreaming-V3.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import io
import json
import logging
import struct
import time
import uuid
import wave
import zlib

import httpx
from websockets.asyncio.client import connect

from .models import MAX_PCM_BYTES, VoiceError
from .speech_lang import (
    SPEECH_LANGUAGE_NAMES,
    detect_speech_language,
    resolve_speech_speaker,
    speaker_languages,
)
from .commentary import speech_instruction

ASR_URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream"
logger = logging.getLogger(__name__)
TTS_FIRST_AUDIO_SECONDS = 20.0
TTS_IDLE_SECONDS = 10.0
TTS_NETWORK_BUDGET_SECONDS = 60.0

TTS_URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"
# TTS is PCM16 mono at 24 kHz. Keep its bounded playback budget separate
# from the ASR protocol payload cap (1 MiB is only ~22 seconds of TTS).
MAX_TTS_PCM_BYTES = 24000 * 2 * 60


def asr_frame(payload: bytes, sequence: int, *, init: bool = False, last: bool = False) -> bytes:
    body = gzip.compress(payload, mtime=0)
    kind, flags = (1 if init else 2), (3 if last else 1)
    header = bytes((0x11, kind << 4 | flags, (0x10 if init else 0) | 1, 0))
    return header + struct.pack(">iI", -abs(sequence) if last else sequence, len(body)) + body


def parse_asr_frame(data: bytes) -> tuple[dict, bool]:
    try:
        if len(data) < 4 or data[0] >> 4 != 1:
            raise ValueError("header")
        offset = (data[0] & 15) * 4
        if offset < 4 or offset > len(data):
            raise ValueError("header length")
        kind, flags = data[1] >> 4, data[1] & 15
        if kind == 15:
            raise VoiceError("provider_protocol_error", "语音识别服务拒绝了请求，请核对资源与音频格式", 502)
        if kind not in (9, 11):
            raise ValueError("response type")
        if flags & 1:
            struct.unpack_from(">i", data, offset)
            offset += 4
        if flags & 4:
            offset += 4
        if kind == 11 and offset == len(data):
            return {}, bool(flags & 2)
        size = struct.unpack_from(">I", data, offset)[0]
        offset += 4
        if size > MAX_PCM_BYTES or len(data) != offset + size:
            raise ValueError("payload length")
        payload = data[offset:]
        compression = data[2] & 15
        if compression == 1:
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
            payload = decoder.decompress(payload, MAX_PCM_BYTES + 1)
            if len(payload) > MAX_PCM_BYTES or not decoder.eof:
                raise ValueError("gzip limit")
        elif compression != 0:
            raise ValueError("compression")
        value = json.loads(payload) if payload else {}
        if not isinstance(value, dict) or value.get("code", 0) != 0:
            raise ValueError("response")
        return value, bool(flags & 2)
    except VoiceError:
        raise
    except (ValueError, struct.error, zlib.error) as error:
        raise VoiceError("provider_protocol_error", "语音识别响应格式异常", 502) from error


def wav_bytes(pcm: bytes, sample_rate: int = 24000) -> bytes:
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_TTS_PCM_BYTES:
        raise VoiceError("provider_protocol_error", "语音合成返回的音频无效", 502)
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        audio.writeframes(pcm)
    return output.getvalue()


class JsonStream:
    """HTTP chunk boundaries are unrelated to JSON record boundaries."""
    def __init__(self):
        self.buffer = ""
        self.decoder = json.JSONDecoder()

    def feed(self, chunk: str) -> list[dict]:
        self.buffer += chunk
        if len(self.buffer) > 2 * MAX_TTS_PCM_BYTES:
            raise VoiceError("provider_protocol_error", "语音响应超出大小限制", 502)
        out = []
        while self.buffer.strip():
            self.buffer = self.buffer.lstrip()
            try:
                value, end = self.decoder.raw_decode(self.buffer)
            except json.JSONDecodeError:
                break
            if not isinstance(value, dict):
                raise VoiceError("provider_protocol_error", "语音响应格式异常", 502)
            out.append(value)
            self.buffer = self.buffer[end:]
        return out


class DoubaoAsr:
    def __init__(self, key: str, resource_id: str, *, streaming: bool = False):
        self.key, self.resource_id = key, resource_id
        self.streaming = streaming

    def connection(self):
        url = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async" if self.streaming else ASR_URL
        return connect(url, additional_headers={
            "X-Api-Key": self.key,
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Request-Id": str(uuid.uuid4()),
        }, open_timeout=10, close_timeout=2, max_size=MAX_PCM_BYTES, max_queue=4)

    async def initialize(self, socket):
        request = {"audio": {"format": "pcm", "codec": "raw", "rate": 16000, "bits": 16, "channel": 1},
                   "request": {"model_name": "bigmodel", "enable_itn": True, "enable_punc": True,
                               "enable_ddc": False, "result_type": "full"}}
        if self.streaming:
            request["request"].update(show_utterances=True, enable_nonstream=True, end_window_size=600)
        await socket.send(asr_frame(json.dumps(request).encode(), 1, init=True))
        data = await asyncio.wait_for(socket.recv(), 10)
        if not isinstance(data, bytes):
            raise VoiceError("provider_protocol_error", "识别初始化响应异常", 502)
        return parse_asr_frame(data)


async def synthesize_stream(key: str, config, text: str, *, tone: str = "自然",
                            strict_speaker: bool = False, client: httpx.AsyncClient | None = None):
    """Yield validated PCM16 chunks as they arrive; legacy WAV callers collect below."""
    from .speech_text import spoken_text
    text = spoken_text(text)
    if not text:
        raise VoiceError("empty_text", "没有可朗读的正文", 400)
    resolved = resolve_speech_speaker(text, config.speaker, config.fallback_speaker,
                                      strict_primary=strict_speaker)
    if resolved is None:
        text_lang = detect_speech_language(text)
        text_name = SPEECH_LANGUAGE_NAMES.get(text_lang, text_lang)
        if strict_speaker:
            raise VoiceError(
                "speech_language_mismatch",
                f"音色 {config.speaker} 读不了{text_name}文本，试听不会自动换音色",
                415,
            )
        available = speaker_languages(config.speaker) | speaker_languages(config.fallback_speaker)
        names = "、".join(SPEECH_LANGUAGE_NAMES.get(lang, lang) for lang in sorted(available)) or "未知"
        raise VoiceError(
            "speech_language_mismatch",
            f"当前音色可朗读{names}，这段文本是{text_name}，"
            f"尚未送合成以免整条语音失败",
            415,
        )
    speaker, _ = resolved
    headers = {"X-Api-Key": key, "X-Api-Resource-Id": config.tts_resource_id,
               "X-Api-Request-Id": str(uuid.uuid4())}
    body = {"user": {"uid": "trilobite"}, "req_params": {
        "text": text, "speaker": speaker,
        "audio_params": {"format": "pcm", "sample_rate": 24000, "speech_rate": 0},
        "additions": json.dumps({"context_texts": [speech_instruction(tone)]}, ensure_ascii=False),
    }}
    owned = client is None
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(20, connect=10))
    phase, total, chunks = "connect", 0, 0
    io_spent = 0.0
    opening = time.monotonic()
    try:
        async with client.stream("POST", TTS_URL, headers=headers, json=body) as response:
            io_spent += time.monotonic() - opening
            if response.status_code in (401, 403):
                raise VoiceError("provider_auth_failed", "合成服务鉴权失败，请核对 Key 和开通资源", 502)
            if response.status_code == 429:
                raise VoiceError("rate_limited", "语音服务繁忙，请稍后重试", 429)
            if response.status_code != 200:
                raise VoiceError("provider_protocol_error", "合成服务请求失败", 502)
            parser, total, complete = JsonStream(), 0, False
            tail = b""
            incoming = response.aiter_text().__aiter__()
            while True:
                phase = "idle_read" if total else "first_audio"
                budget = (TTS_NETWORK_BUDGET_SECONDS if total else TTS_FIRST_AUDIO_SECONDS) - io_spent
                if budget <= 0:
                    phase = "network_budget" if total else "first_audio"
                    raise TimeoutError()
                reading = time.monotonic()
                try:
                    # Bound provider reads only. A yield suspends this generator
                    # while the downstream queue/player is busy, outside this clock.
                    async with asyncio.timeout(min(TTS_IDLE_SECONDS if total else TTS_FIRST_AUDIO_SECONDS, budget)):
                        chunk = await anext(incoming)
                except StopAsyncIteration:
                    break
                finally:
                    io_spent += time.monotonic() - reading
                for event in parser.feed(chunk):
                    code = event.get("code")
                    if code == 20000000:
                        complete = True
                    elif code != 0:
                        raise VoiceError("provider_protocol_error", "合成服务拒绝了请求，请核对音色与资源", 502)
                    if event.get("data"):
                        if complete:
                            raise VoiceError("provider_protocol_error", "合成结束后仍收到音频", 502)
                        try:
                            chunk_pcm = tail + base64.b64decode(event["data"], validate=True)
                        except (ValueError, TypeError) as error:
                            raise VoiceError("provider_protocol_error", "合成音频编码异常", 502) from error
                        total += len(chunk_pcm) - len(tail)
                        if total > MAX_TTS_PCM_BYTES:
                            raise VoiceError("provider_protocol_error", "合成音频过长", 502)
                        even = len(chunk_pcm) - len(chunk_pcm) % 2
                        tail = chunk_pcm[even:]
                        if even:
                            chunks += 1
                            yield chunk_pcm[:even]
            if not complete or parser.buffer.strip() or tail or not total:
                raise VoiceError("provider_protocol_error", "语音合成未完整结束", 502)
    except (TimeoutError, httpx.TimeoutException) as error:
        if phase == "connect":
            io_spent = time.monotonic() - opening
        logger.warning("Voice TTS timeout phase=%s io_ms=%s pcm_bytes=%s chunks=%s error_type=%s",
                       phase, int(io_spent * 1000), total, chunks, type(error).__name__)
        raise VoiceError("timeout", "语音合成超时，本次讲解已暂停；你可以让我重讲这一步", 504) from error
    except httpx.HTTPError as error:
        raise VoiceError("provider_protocol_error", "无法连接语音合成服务", 502) from error
    finally:
        if owned:
            await client.aclose()


async def synthesize(key: str, config, text: str, *, tone: str = "自然",
                      strict_speaker: bool = False, client: httpx.AsyncClient | None = None) -> bytes:
    pcm = bytearray()
    async for chunk in synthesize_stream(key, config, text, tone=tone, strict_speaker=strict_speaker, client=client):
        pcm.extend(chunk)
    return wav_bytes(bytes(pcm))
