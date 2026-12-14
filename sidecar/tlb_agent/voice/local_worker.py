"""本地语音推理子进程。

由 sidecar 以语音专用解释器启动（不经 sidecar 的 .venv），
只依赖标准库 + sherpa_onnx + numpy，**不导入 tlb_agent**，
因此可以完全独立于 sidecar 的依赖树运行。

帧协议（双向，大端）::

    [4B header_len][header JSON utf-8][4B payload_len][payload bytes]

请求 op：
  - ``ping``    : 心跳，返回已加载模型状态
  - ``asr``     : payload 为 PCM16 小端单声道，需 ``sample_rate``
  - ``tts``     : ``text`` / ``sid`` / ``speed``，返回 payload 为 WAV
  - ``exit``    : 正常退出

响应统一带 ``id`` 与 ``ok``；失败时 ``code`` 为结构化错误码，
不抛出未捕获异常，保证宿主能区分"模型没装"与"推理失败"。
"""

from __future__ import annotations

import io
import json
import struct
import sys
import time
import traceback
import wave
from pathlib import Path

MAX_FRAME_BYTES = 64 * 1024 * 1024

# 与 sidecar 侧 VoiceError 的 code 对齐，宿主据此映射 HTTP/错误提示。
ERR_MODEL_MISSING = "local_model_missing"
ERR_BAD_REQUEST = "local_bad_request"
ERR_INFERENCE = "local_inference_failed"
ERR_DEPENDENCY = "local_dependency_missing"


def _read_exact(stream, size: int) -> bytes | None:
    buf = b""
    while len(buf) < size:
        chunk = stream.read(size - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def read_frame(stream) -> tuple[dict, bytes] | None:
    head = _read_exact(stream, 4)
    if head is None:
        return None
    (header_len,) = struct.unpack(">I", head)
    if header_len == 0 or header_len > MAX_FRAME_BYTES:
        raise ValueError(f"非法 header 长度 {header_len}")
    raw = _read_exact(stream, header_len)
    if raw is None:
        return None
    header = json.loads(raw.decode("utf-8"))

    size_raw = _read_exact(stream, 4)
    if size_raw is None:
        return None
    (payload_len,) = struct.unpack(">I", size_raw)
    if payload_len > MAX_FRAME_BYTES:
        raise ValueError(f"非法 payload 长度 {payload_len}")
    payload = b""
    if payload_len:
        data = _read_exact(stream, payload_len)
        if data is None:
            return None
        payload = data
    return header, payload


def write_frame(stream, header: dict, payload: bytes = b"") -> None:
    raw = json.dumps(header, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack(">I", len(raw)))
    stream.write(raw)
    stream.write(struct.pack(">I", len(payload)))
    if payload:
        stream.write(payload)
    stream.flush()


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sample_rate)
        f.writeframes(pcm)
    return buf.getvalue()


class LocalEngine:
    """懒加载 sherpa-onnx 模型；单进程内串行推理。"""

    def __init__(self, models_root: Path, num_threads: int = 2) -> None:
        self.models_root = models_root
        self.num_threads = num_threads
        self._asr: dict[str, object] = {}
        self._tts = None
        self.asr_dir = models_root / "sensevoice"
        self.tts_dir = models_root / "kokoro"

    # --- 加载 -------------------------------------------------------------

    def _require(self, directory: Path, files: list[str]) -> None:
        missing = [f for f in files if not (directory / f).is_file()]
        if missing:
            raise LookupError(f"{directory} 缺少文件: {', '.join(missing)}")

    def asr(self, language: str = "zh"):
        """按语言取识别器。

        语音机器人固定 ``zh``（对话都是中文/英混说，固定语言更稳）；视频转写传
        ``auto`` 让 SenseVoice 自己判语言，否则外语视频会被硬认成中文乱码。
        按 language 缓存：一次视频转写只用一种语言，不该反复重建 240MB 模型。
        """
        key = (language or "zh").strip() or "zh"
        cached = self._asr.get(key)
        if cached is not None:
            return cached
        import sherpa_onnx

        self._require(self.asr_dir, ["model.int8.onnx", "tokens.txt"])
        started = time.time()
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(self.asr_dir / "model.int8.onnx"),
            tokens=str(self.asr_dir / "tokens.txt"),
            num_threads=self.num_threads,
            use_itn=True,
            language=key,
            debug=False,
        )
        self._asr[key] = recognizer
        print(
            f"[worker] asr({key}) loaded in {time.time() - started:.2f}s",
            file=sys.stderr,
            flush=True,
        )
        return recognizer

    def tts(self):
        if self._tts is not None:
            return self._tts
        import sherpa_onnx

        self._require(
            self.tts_dir,
            ["model.onnx", "voices.bin", "tokens.txt", "lexicon-zh.txt"],
        )
        # 英文词表按需启用：v1.1-zh 只训练过中文与英文，缺英文词表时英文词会被
        # 逐个 OOV 跳过（不报错、只输出静音），所以存在就拼进去，缺失则退回纯中文。
        lexicons = [str(self.tts_dir / "lexicon-zh.txt")]
        en_lexicon = self.tts_dir / "lexicon-us-en.txt"
        if en_lexicon.is_file():
            lexicons.insert(0, str(en_lexicon))
        started = time.time()
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(self.tts_dir / "model.onnx"),
                    voices=str(self.tts_dir / "voices.bin"),
                    tokens=str(self.tts_dir / "tokens.txt"),
                    data_dir="",
                    dict_dir=str(self.tts_dir),
                    lexicon=",".join(lexicons),
                ),
                num_threads=self.num_threads,
                provider="cpu",
            ),
            rule_fsts=",".join(
                str(self.tts_dir / name)
                for name in ("date-zh.fst", "number-zh.fst", "phone-zh.fst")
                if (self.tts_dir / name).is_file()
            ),
            max_num_sentences=1,
        )
        self._tts = sherpa_onnx.OfflineTts(config)
        print(
            f"[worker] tts loaded in {time.time() - started:.2f}s "
            f"speakers={self._tts.num_speakers}",
            file=sys.stderr,
            flush=True,
        )
        return self._tts

    # --- 推理 -------------------------------------------------------------

    def transcribe(self, pcm: bytes, sample_rate: int, language: str = "zh") -> str:
        import numpy as np

        if not pcm:
            return ""
        if sample_rate != 16000:
            raise ValueError(f"仅支持 16000 Hz，收到 {sample_rate}")
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        recognizer = self.asr(language)
        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        recognizer.decode_stream(stream)
        return stream.result.text

    def synthesize(self, text: str, sid: int, speed: float) -> tuple[bytes, int]:
        engine = self.tts()
        audio = engine.generate(text, sid=sid, speed=speed)
        samples = list(audio.samples)
        rate = int(audio.sample_rate)
        pcm = struct.pack(f"<{len(samples)}f", *samples)
        import numpy as np

        arr = np.frombuffer(pcm, dtype="<f4")
        pcm16 = (np.clip(arr, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        return pcm_to_wav(pcm16, rate), rate


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("用法: local_worker.py <models_root>", file=sys.stderr)
        return 2

    models_root = Path(argv[1]).expanduser()
    num_threads = int(argv[2]) if len(argv) > 2 else 2
    engine = LocalEngine(models_root, num_threads)

    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    loaded = {"asr": False, "tts": False}

    while True:
        try:
            frame = read_frame(stdin)
        except ValueError as exc:
            write_frame(stdout, {"id": "", "ok": False, "code": ERR_BAD_REQUEST, "error": str(exc)})
            continue
        if frame is None:
            return 0
        header, payload = frame
        req_id = header.get("id", "")
        op = header.get("op", "")

        if op == "exit":
            write_frame(stdout, {"id": req_id, "ok": True})
            return 0

        if op == "ping":
            write_frame(
                stdout,
                {"id": req_id, "ok": True, "pong": True, "loaded": loaded},
            )
            continue

        try:
            if op == "asr":
                text = engine.transcribe(
                    payload,
                    int(header.get("sample_rate", 16000)),
                    str(header.get("language") or "zh"),
                )
                loaded["asr"] = True
                write_frame(stdout, {"id": req_id, "ok": True, "text": text})
            elif op == "tts":
                wav, rate = engine.synthesize(
                    str(header.get("text", "")),
                    int(header.get("sid", 0)),
                    float(header.get("speed", 1.0)),
                )
                loaded["tts"] = True
                write_frame(
                    stdout,
                    {"id": req_id, "ok": True, "sample_rate": rate, "bytes": len(wav)},
                    wav,
                )
            else:
                write_frame(
                    stdout,
                    {"id": req_id, "ok": False, "code": ERR_BAD_REQUEST, "error": f"未知 op {op!r}"},
                )
        except LookupError as exc:
            write_frame(
                stdout,
                {"id": req_id, "ok": False, "code": ERR_MODEL_MISSING, "error": str(exc)},
            )
        except ImportError as exc:
            write_frame(
                stdout,
                {"id": req_id, "ok": False, "code": ERR_DEPENDENCY, "error": str(exc)},
            )
        except Exception as exc:  # 推理异常不能带走子进程
            write_frame(
                stdout,
                {
                    "id": req_id,
                    "ok": False,
                    "code": ERR_INFERENCE,
                    "error": f"{type(exc).__name__}: {exc}",
                    "trace": traceback.format_exc(limit=3),
                },
            )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
