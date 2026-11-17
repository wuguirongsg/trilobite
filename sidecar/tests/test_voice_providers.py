import asyncio
import base64
import gzip
import io
import json
import struct
import wave

import httpx
import pytest

from tlb_agent.voice.models import DoubaoConfig, VoiceError, MAX_PCM_BYTES
from tlb_agent.voice.providers import asr_frame, parse_asr_frame, synthesize, synthesize_stream
from tlb_agent.voice.providers import MAX_TTS_PCM_BYTES
from tlb_agent.voice import providers


def test_tts_backpressure_does_not_consume_network_budget(monkeypatch):
    monkeypatch.setattr(providers, "TTS_FIRST_AUDIO_SECONDS", .03)
    monkeypatch.setattr(providers, "TTS_NETWORK_BUDGET_SECONDS", .03)
    async def exercise():
        class Live(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield json.dumps({"code": 0, "data": "AQA="}).encode()
                yield json.dumps({"code": 20000000}).encode()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Live()))) as client:
            stream = synthesize_stream("key", DoubaoConfig(), "你好", client=client)
            assert await anext(stream) == b"\x01\x00"
            await asyncio.sleep(.05)
            assert [chunk async for chunk in stream] == []
    asyncio.run(exercise())


@pytest.mark.parametrize("partial", [False, True])
def test_tts_stalled_provider_times_out_at_first_audio_or_idle_and_closes(monkeypatch, caplog, partial):
    monkeypatch.setattr(providers, "TTS_FIRST_AUDIO_SECONDS", .03)
    monkeypatch.setattr(providers, "TTS_IDLE_SECONDS", .02)
    async def exercise():
        closed = asyncio.Event()
        class Stalled(httpx.AsyncByteStream):
            async def __aiter__(self):
                if partial: yield json.dumps({"code": 0, "data": "AQA="}).encode()
                await asyncio.Event().wait()
                yield b""
            async def aclose(self): closed.set()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Stalled()))) as client:
            with pytest.raises(VoiceError) as error:
                async with asyncio.timeout(1):
                    _ = [chunk async for chunk in synthesize_stream("secret-key", DoubaoConfig(), "你好", client=client)]
            assert error.value.code == "timeout" and closed.is_set()
        assert ("phase=idle_read" if partial else "phase=first_audio") in caplog.text
        assert "secret-key" not in caplog.text and "你好" not in caplog.text
    asyncio.run(exercise())


def response_frame(value, *, flags=1, sequence=1):
    payload = gzip.compress(json.dumps(value).encode())
    return bytes((0x11, 0x90 | flags, 0x11, 0)) + (struct.pack(">i", sequence) if flags & 1 else b"") + struct.pack(">I", len(payload)) + payload


def test_asr_request_sequence_and_negative_tail():
    first = asr_frame(b'{"audio":{}}', 1, init=True)
    assert first[:4] == b"\x11\x11\x11\x00"
    assert struct.unpack(">iI", first[4:12]) == (1, len(first) - 12)
    assert gzip.decompress(first[12:]) == b'{"audio":{}}'
    pcm = asr_frame(b"\x01\x00" * 3200, 2)
    assert pcm[:4] == b"\x11\x21\x01\x00"
    assert gzip.decompress(pcm[12:]) == b"\x01\x00" * 3200
    tail = asr_frame(b"", 3, last=True)
    assert tail[:4] == b"\x11\x23\x01\x00"
    assert struct.unpack(">i", tail[4:8])[0] == -3
    assert gzip.decompress(tail[12:]) == b""


def test_asr_full_result_and_last_flag():
    assert parse_asr_frame(response_frame({"result": {"text": "你"}})) == ({"result": {"text": "你"}}, False)
    value = {"result": {"text": "你好"}}
    assert parse_asr_frame(response_frame(value, flags=3, sequence=-2)) == (value, True)


@pytest.mark.parametrize("frame", [b"", b"\x11\x91\x11\x00", b"\x11\xf0\x00\x00" + b"private error detail"])
def test_asr_malformed_or_provider_error_is_safe(frame):
    with pytest.raises(VoiceError) as error:
        parse_asr_frame(frame)
    assert error.value.code == "provider_protocol_error"
    assert "private" not in str(error.value)


def test_asr_gzip_bomb_bounded():
    with pytest.raises(VoiceError):
        parse_asr_frame(response_frame({"text": "a" * (MAX_PCM_BYTES + 1)}))


class Pieces(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data, self.closed = data, False

    async def __aiter__(self):
        # Split even within JSON and base64, not just on line boundaries.
        for offset in range(0, len(self.data), 7):
            yield self.data[offset:offset + 7]

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("size,success", [(24000 * 2 * 30, True), (MAX_TTS_PCM_BYTES, True), (MAX_TTS_PCM_BYTES + 2, False)])
def test_tts_accepts_longer_audio_with_its_own_bounded_budget(size, success):
    async def exercise():
        pcm = b"\x01\x00" * (size // 2)
        class Audio(httpx.AsyncByteStream):
            async def __aiter__(self):
                for offset in range(0, len(pcm), 48000):
                    yield json.dumps({"code": 0, "data": base64.b64encode(pcm[offset:offset + 48000]).decode()}).encode()
                yield b'{"code":20000000}'
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Audio()))) as client:
            if success:
                output = await synthesize("test-key", DoubaoConfig(), "这是一段较长的讲解。", client=client)
                with wave.open(io.BytesIO(output), "rb") as audio:
                    assert audio.getnframes() * 2 == size
            else:
                with pytest.raises(VoiceError, match="合成音频过长"):
                    await synthesize("test-key", DoubaoConfig(), "讲解。", client=client)
    asyncio.run(exercise())


def test_decoration_only_tts_rejected_before_upstream_request():
    async def exercise():
        def transport(_request):
            raise AssertionError('Decoration-only text must not be sent to TTS')
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            with pytest.raises(VoiceError) as info:
                await synthesize('test-secret', DoubaoConfig(), '⭐⭐***🎉', client=client)
            assert info.value.code == 'empty_text'
    asyncio.run(exercise())


@pytest.mark.parametrize("tone,expected", [
    ("自然", "亲切自然"), ("疑问", "好奇和疑问"), ("惊喜", "惊喜"),
    ("轻松", "轻松舒展"), ("认真", "认真温和"), ("任意供应商指令", "亲切自然"),
])
def test_tts_v3_chunked_json_contract(tone, expected):
    async def exercise():
        pcm = b"\x01\x00\x02\x00"
        data = (json.dumps({"code": 0, "data": base64.b64encode(pcm).decode()}) + "\n" + json.dumps({"code": 20000000, "data": None})).encode()
        stream = Pieces(data)

        def transport(req):
            assert req.url.path == "/api/v3/tts/unidirectional"
            assert req.headers["X-Api-Key"] == "test-secret"
            assert req.headers["X-Api-Resource-Id"] == "seed-tts-2.0"
            body = json.loads(req.content)
            assert body["req_params"]["audio_params"] == {"format": "pcm", "sample_rate": 24000, "speech_rate": 0}
            assert isinstance(body["req_params"]["additions"], str)
            instructions = json.loads(body["req_params"]["additions"])["context_texts"]
            assert len(instructions) == 1 and expected in instructions[0]
            assert "平静" not in instructions[0] and "任意供应商指令" not in instructions[0]
            assert body["req_params"]["text"] == "你好"
            return httpx.Response(200, stream=stream)

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            output = await synthesize("test-secret", DoubaoConfig(), "**你好** ⭐🎉", tone=tone, client=client)
        with wave.open(io.BytesIO(output), "rb") as audio:
            assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 24000)
            assert audio.readframes(10) == pcm
        assert stream.closed
    asyncio.run(exercise())


@pytest.mark.parametrize("data", [
    {"code": 0, "data": "AQACAA=="},  # Missing terminal record.
    {"code": 3000, "data": "AQACAA=="},  # V1 success is not V3 success.
    {"code": 0, "data": "not base64"},
    {"code": 45000000, "message": "test-secret"},
])
def test_tts_incomplete_and_error_are_not_playable(data):
    async def exercise():
        stream = Pieces(json.dumps(data).encode())
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))) as client:
            with pytest.raises(VoiceError) as error:
                await synthesize("test-secret", DoubaoConfig(), "你好", client=client)
            assert "test-secret" not in str(error.value)
        assert stream.closed
    asyncio.run(exercise())


def test_tts_cancel_closes_upstream():
    async def exercise():
        opened, closed = asyncio.Event(), asyncio.Event()
        class Hanging(httpx.AsyncByteStream):
            async def __aiter__(self):
                opened.set()
                await asyncio.Event().wait()
                yield b""
            async def aclose(self):
                closed.set()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Hanging()))) as client:
            task = asyncio.create_task(synthesize("test-key", DoubaoConfig(), "你好", client=client))
            await asyncio.wait_for(opened.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert closed.is_set()
    asyncio.run(exercise())


def test_tts_pcm_is_delivered_before_terminal_event_and_odd_chunk_boundary_is_joined():
    async def exercise():
        finish = asyncio.Event()
        closed = asyncio.Event()
        class Live(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield json.dumps({"code": 0, "data": base64.b64encode(b"\x01\x00\x02").decode()}).encode()
                await finish.wait()
                yield json.dumps({"code": 0, "data": base64.b64encode(b"\x00").decode()}).encode()
                yield json.dumps({"code": 20000000}).encode()
            async def aclose(self):
                closed.set()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Live()))) as client:
            stream = synthesize_stream("key", DoubaoConfig(), "你好", client=client)
            assert await anext(stream) == b"\x01\x00"
            assert not finish.is_set()
            finish.set()
            assert [chunk async for chunk in stream] == [b"\x02\x00"]
        assert closed.is_set()
    asyncio.run(exercise())
