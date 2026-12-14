"""本地语音引擎的子进程宿主。

职责边界：
- 只用语音专用解释器启动 ``local_worker.py``，不导入 sidecar 的依赖；
- 负责帧编解码、请求与响应配对、超时、崩溃检测与重启；
- 串行化推理（本地模型单实例，并发进入只会互相拖慢）；
- 子进程崩溃时让所有在途请求得到明确错误，绝不冒泡成未捕获异常。

调用方（``local_provider``）据此实现与豆包 provider 等价的契约。
"""

from __future__ import annotations

import asyncio
import json
import struct
import time
from pathlib import Path

MAX_FRAME_BYTES = 64 * 1024 * 1024

# 与 worker 侧错误码保持一致
ERR_MODEL_MISSING = "local_model_missing"
ERR_DEPENDENCY = "local_dependency_missing"
ERR_INFERENCE = "local_inference_failed"

# 宿主自身产生的错误码
ERR_TIMEOUT = "local_engine_timeout"
ERR_UNAVAILABLE = "local_engine_unavailable"
ERR_CRASHED = "local_engine_crashed"
ERR_NOT_CONFIGURED = "local_engine_not_configured"


class LocalEngineError(Exception):
    """带结构化 code 的本地引擎错误，便于路由层映射为 VoiceError。"""

    def __init__(self, code: str, message: str, *, detail: str = "") -> None:
        self.code = code
        self.message = message
        self.detail = detail
        super().__init__(message)


class LocalVoiceEngine:
    def __init__(
        self,
        *,
        python: str,
        worker: Path,
        models_root: Path,
        num_threads: int = 2,
        request_timeout: float = 90.0,
        start_timeout: float = 20.0,
        max_restarts: int = 3,
        restart_window: float = 60.0,
    ) -> None:
        self.python = python
        self.worker = Path(worker)
        self.models_root = Path(models_root)
        self.num_threads = num_threads
        self.request_timeout = request_timeout
        self.start_timeout = start_timeout
        self.max_restarts = max_restarts
        self.restart_window = restart_window

        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None
        self._stderr: asyncio.Task | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._next_id = 0
        self._write_lock = asyncio.Lock()
        self._serial = asyncio.Semaphore(1)
        self._restart_times: list[float] = []
        self._last_error = ""
        self._loaded = {"asr": False, "tts": False}

    # --- 生命周期 ---------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    @property
    def status(self) -> dict:
        return {
            "running": self.running,
            "loaded": dict(self._loaded),
            "last_error": self._last_error,
            "restarts": len(self._restart_times),
        }

    async def _spawn(self) -> asyncio.subprocess.Process:
        if not self.worker.is_file():
            raise LocalEngineError(ERR_NOT_CONFIGURED, f"找不到 worker 脚本: {self.worker}")
        if not self.models_root.is_dir():
            raise LocalEngineError(
                ERR_MODEL_MISSING, f"语音模型目录不存在: {self.models_root}"
            )
        try:
            proc = await asyncio.create_subprocess_exec(
                self.python,
                str(self.worker),
                str(self.models_root),
                str(self.num_threads),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise LocalEngineError(
                ERR_NOT_CONFIGURED, f"语音解释器不可用: {self.python}"
            ) from exc

        self._proc = proc
        self._pending.clear()
        self._reader = asyncio.create_task(self._read_loop(proc))
        self._stderr = asyncio.create_task(self._drain_stderr(proc))
        return proc

    async def _ensure(self) -> asyncio.subprocess.Process:
        if self.running:
            return self._proc  # type: ignore[return-value]

        now = time.monotonic()
        self._restart_times = [
            t for t in self._restart_times if now - t < self.restart_window
        ]
        if len(self._restart_times) >= self.max_restarts:
            raise LocalEngineError(
                ERR_UNAVAILABLE,
                "语音子进程反复异常退出，已暂停重启；请查看日志或重装本地语音",
                detail=self._last_error,
            )
        self._restart_times.append(now)
        return await self._spawn()

    async def stop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.returncode is None:
            try:
                await asyncio.wait_for(self._send_raw({"op": "exit"}), 3.0)
            except (asyncio.TimeoutError, LocalEngineError, OSError):
                pass
            try:
                await asyncio.wait_for(proc.wait(), 5.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        for task in (self._reader, self._stderr):
            if task and not task.done():
                task.cancel()
        self._proc = None
        self._pending.clear()

    async def _drain_stderr(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stderr is not None
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    return
                print(f"[local-engine] {line.decode('utf-8', 'replace').rstrip()}")
        except asyncio.CancelledError:
            raise
        except Exception:
            return

    async def _read_loop(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        reason = "语音子进程已退出"
        try:
            while True:
                head = await proc.stdout.readexactly(4)
                (header_len,) = struct.unpack(">I", head)
                raw = await proc.stdout.readexactly(header_len)
                header = json.loads(raw.decode("utf-8"))
                size_raw = await proc.stdout.readexactly(4)
                (payload_len,) = struct.unpack(">I", size_raw)
                payload = b""
                if payload_len:
                    payload = await proc.stdout.readexactly(payload_len)
                future = self._pending.pop(header.get("id", ""), None)
                if future is not None and not future.done():
                    future.set_result((header, payload))
        except asyncio.IncompleteReadError:
            reason = "语音子进程输出中断"
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # 协议错乱也必须收口
            reason = f"语音子进程协议异常: {type(exc).__name__}: {exc}"
        finally:
            self._last_error = reason
            self._loaded = {"asr": False, "tts": False}
            self._fail_pending(ERR_CRASHED, reason)

    def _fail_pending(self, code: str, message: str) -> None:
        pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(LocalEngineError(code, message))

    # --- 请求 -------------------------------------------------------------

    async def _send_raw(self, header: dict, payload: bytes = b"") -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise LocalEngineError(ERR_CRASHED, "语音子进程未运行")
        raw = json.dumps(header, ensure_ascii=False).encode("utf-8")
        async with self._write_lock:
            proc.stdin.write(struct.pack(">I", len(raw)))
            proc.stdin.write(raw)
            proc.stdin.write(struct.pack(">I", len(payload)))
            if payload:
                proc.stdin.write(payload)
            await proc.stdin.drain()

    async def request(
        self, header: dict, payload: bytes = b"", *, timeout: float | None = None
    ) -> tuple[dict, bytes]:
        async with self._serial:
            await self._ensure()
            self._next_id += 1
            req_id = str(self._next_id)
            body = {**header, "id": req_id}
            future: asyncio.Future = asyncio.get_running_loop().create_future()
            self._pending[req_id] = future
            try:
                await self._send_raw(body, payload)
                response, data = await asyncio.wait_for(
                    future, timeout or self.request_timeout
                )
            except asyncio.TimeoutError as exc:
                self._pending.pop(req_id, None)
                raise LocalEngineError(
                    ERR_TIMEOUT, f"本地语音推理超时（{timeout or self.request_timeout:.0f}s）"
                ) from exc
            except (BrokenPipeError, ConnectionResetError) as exc:
                self._pending.pop(req_id, None)
                raise LocalEngineError(ERR_CRASHED, "语音子进程管道已断开") from exc
            finally:
                self._pending.pop(req_id, None)

            if not response.get("ok"):
                raise LocalEngineError(
                    response.get("code", ERR_INFERENCE),
                    response.get("error", "本地语音推理失败"),
                    detail=response.get("trace", ""),
                )
            if "loaded" in response:
                self._loaded = dict(response["loaded"])
            return response, data

    async def ping(self) -> dict:
        response, _ = await self.request({"op": "ping"}, timeout=5.0)
        return response

    # --- 业务接口 ---------------------------------------------------------

    async def transcribe(
        self, pcm: bytes, sample_rate: int = 16000, *, language: str | None = None
    ) -> str:
        """识别一段 PCM。

        ``language`` 不传时不下发，worker 用默认 ``zh``（语音机器人既有行为）；
        视频转写传 ``auto`` 让模型自己判语言。
        """
        header: dict = {"op": "asr", "sample_rate": sample_rate}
        if language:
            header["language"] = language
        response, _ = await self.request(header, pcm)
        self._loaded["asr"] = True
        return str(response.get("text", ""))

    async def synthesize(
        self, text: str, *, sid: int = 0, speed: float = 1.0
    ) -> tuple[bytes, int]:
        response, payload = await self.request(
            {"op": "tts", "text": text, "sid": sid, "speed": speed},
            timeout=self.request_timeout * 2,
        )
        self._loaded["tts"] = True
        return payload, int(response.get("sample_rate", 24000))
