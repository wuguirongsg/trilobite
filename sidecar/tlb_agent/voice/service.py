from __future__ import annotations

import asyncio
import copy
import sys
import time
from collections import OrderedDict
from pathlib import Path

from tlb_agent.core.settings import AgentSettings
from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
from .models import VoiceConfig, VoiceError, NarrationRequest
from .providers import synthesize
from .commentary import COMMENTARY_MAX_AGE_MS, normalize_tone, short_commentary, split_commentary
from .expression import generate_expression
from .tool_tasks import VoiceToolTasks
from .speech import VoiceSpeech


def _venv_python(venv_dir: Path) -> Path:
    """venv 内解释器路径：Windows 在 ``Scripts/python.exe``，其余在 ``bin/python``。

    Windows 的 venv 布局没有 ``bin/``。硬编码 ``bin/python`` 会让「一键安装」
    创建完环境后仍被判为未安装——状态检测（``model_status``）与安装后检查
    读的是同一个属性，所以这一处必须按平台给出。
    """
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


class VoiceService:
    def __init__(self, settings: AgentSettings | None = None):
        self.settings = settings or AgentSettings()
        self._monitoring = None
        try:
            self.config = VoiceConfig.model_validate_json(self.settings.tlb_voice_config)
        except ValueError:
            self.config = VoiceConfig()
        self.enabled = self.config.enabled
        self.narration_enabled = self.config.narration_enabled
        self.jobs: dict[str, asyncio.Task] = {}
        self.dialogue_jobs: set[str] = set()
        self.speech_replies: dict[str, VoiceSpeech] = {}  # Active receipts; never persisted/replayed.
        self.user_response_waits: dict[str, object] = {}
        self.result_displays: dict[str, tuple] = {}  # Current-turn presentation receipts only.
        self.captures: set[asyncio.Task] = set()
        self.asr_lock = asyncio.Lock()
        self.snapshots: OrderedDict[str, tuple] = OrderedDict()
        self.spoken: OrderedDict[tuple, None] = OrderedDict()
        self.previous_scripts: OrderedDict[str, str] = OrderedDict()
        self.last_expression_at: OrderedDict[str, float] = OrderedDict()
        self.tested = {"asr": "unverified", "tts": "unverified"}
        self._tool_tasks: VoiceToolTasks | None = None
        self._b_bridge = None
        # 语音侧授权桥（REQ-204）：需要人工批准的工具调用在这里等待点按。
        self._auth_bridge = None
        self._local_engine = None
        self._download: dict = {"running": False, "phase": "", "model": "", "file": "",
                                "downloaded": 0, "total": 0, "error": ""}
        self._download_task: asyncio.Task | None = None
        self._engine_install: dict = {"running": False, "phase": "", "message": "", "error": ""}
        self._engine_install_task: asyncio.Task | None = None
        # 本轮工具轨迹暂存（REQ-197）：react 写、落盘取走，取走即删。
        # 放内存是刻意的——它描述的是「这一次请求正在干什么」，不跨请求保留。
        self._dialogue_traces: dict[str, list[dict]] = {}

    def trace_dialogue(self, request_id: str) -> list[dict]:
        """取本轮的工具轨迹列表（REQ-197）；react 往里追加。"""
        return self._dialogue_traces.setdefault(request_id, [])

    def take_dialogue_trace(self, request_id: str) -> list[dict]:
        """把本轮轨迹取走并清空：同一 request_id 只会落盘一次。"""
        return self._dialogue_traces.pop(request_id, None) or []

    @property
    def tool_tasks(self) -> VoiceToolTasks:
        if self._tool_tasks is None:
            from tlb_agent.core.paths import data_root
            root = Path(self.settings.tlb_app_data_dir).expanduser() if self.settings.tlb_app_data_dir else data_root()
            self._tool_tasks = VoiceToolTasks(root / "voice" / "query-jobs.sqlite3")
        return self._tool_tasks

    @property
    def b_bridge(self):
        if self._b_bridge is None:
            from .b_bridge import VoiceBBridge
            self._b_bridge = VoiceBBridge(self.tool_tasks.journal.parent / "b-delegations.sqlite3")
        return self._b_bridge

    @property
    def auth_bridge(self):
        """语音侧授权桥（REQ-204）。

        惰性构造而不是在 __init__ 里建：不需要授权的会话（纯聊天、只读查询）
        完全不该碰这条通路。
        """
        if self._auth_bridge is None:
            from .auth_bridge import VoiceAuthBridge

            self._auth_bridge = VoiceAuthBridge()
        return self._auth_bridge

    @property
    def local_root(self) -> Path:
        """本地语音安装根目录；默认与手动安装路径一致，配置可覆盖。"""
        from tlb_agent.core.paths import data_root

        base = Path(self.settings.tlb_app_data_dir).expanduser() if self.settings.tlb_app_data_dir else data_root()
        return base / "voice-engine"

    @property
    def local_models_root(self) -> Path:
        configured = self.config.local.models_root.strip()
        return Path(configured).expanduser() if configured else self.local_root / "models"

    @property
    def local_engine_python(self) -> str:
        configured = self.config.local.engine_python.strip()
        return configured or str(_venv_python(self.local_root / "venv"))

    @property
    def local_engine(self):
        """本地语音引擎；未选本地或解释器不存在时返回 None。

        返回 None 而不是抛错，让调用方按"未安装"给出明确提示，
        避免把"没装好"误报成"推理失败"。
        """
        if self.config.asr_provider != "local" and self.config.tts_provider != "local":
            return None
        python = self.local_engine_python
        if not Path(python).is_file():
            return None
        if self._local_engine is None:
            from .local_engine import LocalVoiceEngine

            self._local_engine = LocalVoiceEngine(
                python=python,
                worker=Path(__file__).with_name("local_worker.py"),
                models_root=self.local_models_root,
                num_threads=self.config.local.num_threads,
                request_timeout=self.config.local.request_timeout_seconds,
            )
        return self._local_engine

    def model_status(self) -> dict:
        """本地引擎与模型就绪状态，供设置页展示。"""
        from .downloader import status as model_file_status

        root = self.local_models_root
        return {
            "models_root": str(root),
            "engine_python": self.local_engine_python,
            "engine_ready": Path(self.local_engine_python).is_file(),
            "models": model_file_status(root),
            "download": dict(self._download),
            "engine_install": dict(self._engine_install),
        }

    def start_engine_install(self) -> dict:
        """在数据根创建独立 venv 并安装 sherpa-onnx；已就绪则直接返回。"""
        if self._engine_install.get("running"):
            return dict(self._engine_install)
        self._engine_install = {"running": True, "phase": "checking", "message": "", "error": ""}
        self._engine_install_task = asyncio.create_task(self._run_engine_install())
        return dict(self._engine_install)

    async def _run_engine_install(self) -> None:
        import sys

        python = self.local_engine_python
        venv_dir = self.local_root / "venv"

        async def run(*args: str) -> tuple[int, str]:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await proc.communicate()
            return proc.returncode, out.decode("utf-8", "replace")

        try:
            if Path(python).is_file():
                code, _ = await run(python, "-c", "import sherpa_onnx, numpy")
                if code == 0:
                    _, out = await run(python, "-c", "import sherpa_onnx; print(sherpa_onnx.__version__)")
                    self._engine_install.update(running=False, phase="done",
                                                message=f"sherpa-onnx {out.strip()}")
                    return
            else:
                self._engine_install.update(phase="creating", message="正在创建独立 Python 环境")
                code, out = await run(sys.executable, "-m", "venv", str(venv_dir))
                if code != 0 or not Path(python).is_file():
                    raise RuntimeError(out[-800:] or "创建独立环境失败")

            self._engine_install.update(phase="installing", message="正在安装 sherpa-onnx 与 numpy")
            code, out = await run(
                python, "-m", "pip", "install", "--upgrade", "--quiet",
                "sherpa-onnx", "numpy",
            )
            if code != 0:
                raise RuntimeError(out[-800:] or "安装失败")

            code, out = await run(python, "-c", "import sherpa_onnx, numpy; print(sherpa_onnx.__version__)")
            if code != 0:
                raise RuntimeError(out[-800:] or "安装后无法导入")
        except asyncio.CancelledError:
            self._engine_install.update(running=False, phase="cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - 失败原因必须回给界面
            self._engine_install.update(running=False, phase="failed", error=str(exc))
            return

        self._engine_install.update(running=False, phase="done",
                                    message=f"sherpa-onnx {out.strip()}")

    def start_model_download(self) -> dict:
        """启动后台下载；重复调用返回当前进度而不是再开一条。"""
        if self._download.get("running"):
            return dict(self._download)
        self._download = {"running": True, "phase": "downloading", "model": "", "file": "",
                          "downloaded": 0, "total": 0, "error": ""}
        self._download_task = asyncio.create_task(self._run_model_download())
        return dict(self._download)

    async def _run_model_download(self) -> None:
        from .downloader import MODELS, ensure_all

        def hook(payload: dict) -> None:
            if payload.get("type") == "progress":
                self._download.update(running=True, phase="downloading",
                                      model=payload.get("model", ""), file=payload.get("file", ""),
                                      downloaded=payload.get("overall_downloaded", 0),
                                      total=payload.get("overall_total", 0), error="")
            elif payload.get("type") == "ready":
                self._download.update(model=payload.get("model", ""))

        try:
            await ensure_all(self.local_models_root, on_progress=hook)
        except asyncio.CancelledError:
            self._download.update(running=False, phase="cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - 失败原因必须回给界面
            self._download.update(running=False, phase="failed",
                                  error=getattr(exc, "message", None) or str(exc))
            return
        total_bytes = sum(spec.total_bytes for spec in MODELS.values())
        self._download.update(running=False, phase="done", downloaded=total_bytes, total=total_bytes)
    async def shutdown(self):
        # Query cleanup never calls companion B/A cancellation.
        if self._tool_tasks is not None:
            await self._tool_tasks.shutdown()
        tasks = tuple(self.captures) + tuple(self.jobs.values())
        for task in tasks:
            if not task.done() and not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._download_task is not None and not self._download_task.done():
            self._download_task.cancel()
        if self._engine_install_task is not None and not self._engine_install_task.done():
            self._engine_install_task.cancel()
        if self._local_engine is not None:
            await self._local_engine.stop()

    @property
    def monitoring(self):
        if self._monitoring is None:
            from .monitoring import Monitoring
            from tlb_agent.core.paths import data_root
            self._monitoring = Monitoring(data_root())
        return self._monitoring

    async def close_session(self, session_id: str, window_id: str):
        manager = self.tool_tasks
        session = manager.sessions.get(session_id)
        if session is None:
            return  # Repeated close/disconnect is harmless.
        if session.window_id != window_id:
            raise VoiceError("session_inactive", "语音会话不属于此窗口", 409)
        turn_id = session.turn_id
        session.closed, session.turn_id = True, None
        task = self.jobs.get(turn_id)
        if task:
            self.cancel(turn_id)
        if self._b_bridge is not None:
            self._b_bridge.close(session_id)
        if self._auth_bridge is not None:
            # 会话已经没了，卡在授权上的调用立刻按「未批准」收尾，不等超时。
            self._auth_bridge.cancel_session(session_id)
        await manager.close(session_id, window_id)
        if task:
            await asyncio.gather(asyncio.shield(task), return_exceptions=True)
            if self.jobs.get(turn_id) is task:
                self.jobs.pop(turn_id, None)
            self.dialogue_jobs.discard(turn_id)

    def require_ready(self):
        if not self.settings.tlb_voice_allowed or not self.enabled:
            raise VoiceError("voice_disabled", "语音未启用", 409)
        # 只有实际走豆包的组合才需要云端凭据；纯本地组合不应被 Key 挡住。
        needs_doubao = (
            self.config.asr_provider == "doubao" or self.config.tts_provider == "doubao"
        )
        if needs_doubao and not self.settings.tlb_voice_doubao_api_key:
            raise VoiceError("credential_missing", "请保存豆包语音 Key 并应用配置", 409)

    def status(self):
        return {"config": self.config.model_dump(), "enabled": self.enabled,
                "narration_enabled": self.narration_enabled,
                "allowed": self.settings.tlb_voice_allowed,
                "key_loaded": bool(self.settings.tlb_voice_doubao_api_key),
                "asr": self.tested["asr"], "tts": self.tested["tts"],
                # busy 只表示有合成任务在跑；采音单独用 capturing 表达。
                # 合成与采音要能并存（全双工），所以不能再合成为一个 busy。
                "busy": bool(self.jobs), "capturing": bool(self.captures)}

    def assert_can_synthesize(self):
        """采音期间允许合成（全双工），但同一时刻只允许一个合成任务。"""
        if self.jobs:
            raise VoiceError("busy", "正在生成语音，请先停止", 409)

    def assert_can_capture(self):
        """合成期间允许继续采音（全双工），但同一时刻只允许一路识别。"""
        if self.asr_lock.locked():
            raise VoiceError("busy", "另一窗口正在使用语音", 409)

    def cancel(self, request_id: str):
        task = self.jobs.get(request_id)
        if task and not task.done() and not task.cancelling():
            task.cancel()

    def control(self, enabled: bool, narration_enabled: bool):
        if enabled:
            # 与 require_ready 同一口径：只有真的会用到豆包时才要求 Key，
            # 否则纯本地组合永远打不开语音开关。
            needs_doubao = (
                self.config.asr_provider == "doubao" or self.config.tts_provider == "doubao"
            )
            if not self.settings.tlb_voice_allowed or (
                needs_doubao and not self.settings.tlb_voice_doubao_api_key
            ):
                raise VoiceError("credential_missing", "请先应用语音凭据配置", 409)
        self.enabled, self.narration_enabled = enabled, narration_enabled
        if not enabled:
            for task in tuple(self.captures):
                task.cancel()
        if not enabled or not narration_enabled:
            for request_id, task in tuple(self.jobs.items()):
                if not enabled or request_id not in self.dialogue_jobs:
                    task.cancel()

    def remember_run(self, req, settings: AgentSettings):
        # Only live user runs from this sidecar session are eligible. No replay effects.
        if req.origin != "user" or not self.enabled or not self.narration_enabled:
            return
        task = next((m.content for m in reversed(req.messages) if m.role == "user"), "")[:1000]
        self.snapshots[req.run_id] = (copy.deepcopy(req.llm_override), settings.model_copy(deep=True), task)
        while len(self.snapshots) > 128:
            self.snapshots.popitem(last=False)

    async def tts(self, text: str, *, tone: str = "自然", preview: bool = False) -> bytes:
        self.require_ready()
        from .speech_text import spoken_text
        text = spoken_text(text)
        try:
            if self.config.tts_provider == "local":
                engine = self.local_engine
                if engine is None:
                    raise VoiceError(
                        "local_engine_unavailable",
                        "本地语音未配置解释器或模型目录",
                        409,
                    )
                from .local_provider import local_synthesize

                audio = await local_synthesize(engine, text, tone=normalize_tone(tone))
            else:
                # 只在试听时带 strict_speaker：默认朗读路径保持原有调用形状，
                # 免得备用音色/专用音色的替换逻辑被一处参数改动波及。
                extra = {"strict_speaker": True} if preview else {}
                audio = await synthesize(self.settings.tlb_voice_doubao_api_key, self.config.doubao, text,
                                         tone=normalize_tone(tone), **extra)
        except VoiceError:
            self.tested["tts"] = "failed"
            raise
        self.tested["tts"] = "verified"
        return audio

    def commentary_current(self, req: NarrationRequest, source: dict) -> bool:
        run = get_chat_supervisor().get_run(req.run_id)
        created_at = source.get("created_at_ms")
        return bool(self.enabled and self.narration_enabled and req.run_id in self.snapshots
                    and run and run.conversation_id == req.conversation_id and not run.cancel_requested
                    and run.status == "running" and isinstance(created_at, (int, float))
                    and 0 <= time.time() * 1000 - created_at <= COMMENTARY_MAX_AGE_MS)

    def remember_lane_run(self, run) -> bool:
        """B 的运行不经过 /chat，没有那份快照；播报前按运行本身补一份。

        快照原本只用于两件事：口语表达要用的模型覆盖，以及「这次在办什么事」
        的上下文。B 的运行同样需要，但它由 companion 的 inbox 发起，
        没有 /chat 上那份 remember_run。这里按运行补，而不是让 supervisor
        反过来依赖语音层——层次方向和 /chat 那条路保持一致。
        """
        if not self.enabled or not self.narration_enabled or run.cancel_requested:
            return False
        if run.run_id in self.snapshots:
            return True
        if run.lane_kind != "companion_b":
            return False
        task = ""
        if run.task_id:
            try:
                from tlb_agent.core.companion_messages import get_companion_message_store
                found = get_companion_message_store().task_for_conversation(run.conversation_id, run.task_id)
                task = str((found or {}).get("objective") or "")
            except Exception:
                task = ""
        self.snapshots[run.run_id] = (None, self.settings, task[:1000])
        while len(self.snapshots) > 128:
            self.snapshots.popitem(last=False)
        return True

    async def narration(self, req: NarrationRequest) -> tuple[str, bytes, str] | None:
        self.require_ready()
        if not self.narration_enabled:
            return None
        supervisor = get_chat_supervisor()
        run = supervisor.get_run(req.run_id)
        if run is None or run.conversation_id != req.conversation_id or run.cancel_requested:
            return None
        if not self.remember_lane_run(run) or req.run_id not in self.snapshots:
            return None
        snapshot = self.snapshots.get(req.run_id)
        task_hint = str(snapshot[2]) if snapshot else ""
        key = (req.run_id, req.source_seq, req.kind)
        if key in self.spoken:
            return None
        events = []
        tone = "自然"
        if req.kind == "commentary":
            source = supervisor.get_run_event(req.run_id, req.source_seq)
            if run.status != "running" or not source or source.get("type") != "commentary":
                return None
            if not self.commentary_current(req, source):
                return None
            body, _ = split_commentary(str(source.get("content") or ""))
            text = short_commentary(body)
            if not text:
                return None
            if time.monotonic() - self.last_expression_at.get(req.run_id, float("-inf")) < 8:
                return None
        else:
            events = supervisor.inner_run_events(req.run_id, limit=4000)
            source = next((e for e in events if e.get("seq") == req.source_seq), None)
        if req.kind == "commentary":
            pass  # Only verified public progress goes to the isolated expression invocation.
        elif req.kind == "start":
            if req.source_seq != 0 or run.status not in ("running", "queued"):
                return None
            text = fixed_narration_text("start", task_hint)
        elif source is None or source.get("type") != req.kind:
            return None
        elif req.kind == "error":
            text = fixed_narration_text("error", task_hint)
            tone = "认真"
        elif req.kind == "auth_required":
            text = fixed_narration_text("auth_required", task_hint)
            tone = "认真"
        else:
            text = fixed_narration_text("done", task_hint)
        self.spoken[key] = None
        while len(self.spoken) > 512:
            self.spoken.popitem(last=False)
        if req.kind == "commentary":
            self.last_expression_at[req.run_id] = time.monotonic()
            while len(self.last_expression_at) > 128:
                self.last_expression_at.popitem(last=False)
            override, settings, task = self.snapshots[req.run_id]
            remaining = (source["created_at_ms"] + COMMENTARY_MAX_AGE_MS - time.time() * 1000) / 1000
            script = await generate_expression(settings=settings, override=override, conversation_id=req.conversation_id,
                task=task, progress=text, previous=self.previous_scripts.get(req.run_id, ""), timeout=min(4, remaining))
            if script is None or not self.commentary_current(req, source):
                return None
            text, tone = script.text, script.tone
        if req.kind == "done":
            # Public token block following the last tool boundary only; no thoughts/tool logs.
            parts = []
            for event in events:
                if event.get("type") in ("tool_start", "tool_end"):
                    parts = []
                elif event.get("type") == "token":
                    parts.append(str(event.get("content") or ""))
            public = "".join(parts).strip()
            if public:
                override, settings, task = self.snapshots[req.run_id]
                script = await generate_expression(settings=settings, override=override, conversation_id=req.conversation_id,
                    task=task, progress=public[-6000:], previous=self.previous_scripts.get(req.run_id, ""), kind="done")
                if script:
                    text, tone = script.text, script.tone
                else:
                    # 生成失败或解析失败时这里会静默用固定句，记一笔便于排查。
                    import logging
                    logging.getLogger(__name__).warning(
                        "narration_expression_fallback run=%s kind=%s", req.run_id, req.kind)
        try:
            if req.kind == "commentary" and not self.commentary_current(req, source):
                return None
            from .speech_text import spoken_text
            text = spoken_text(text)
            if not text:
                return None
            audio = await self.tts(text, tone=tone)
            if req.kind == "commentary" and not self.commentary_current(req, source):
                return None
            self.previous_scripts[req.run_id] = text
            while len(self.previous_scripts) > 128:
                self.previous_scripts.popitem(last=False)
            return text, audio, tone
        except VoiceError as error:
            error.speech_text = text
            raise


# 事件型播报没有模型参与（start / error / auth_required / done 的默认句），
# 必须自己跟随提问语言，否则英文对话里会念出中文。
_NARRATION_FIXED_TEXT = {
    "start": (
        "收到，我先看看，结果会放在文字里。",
        "Got it — I'll take a look and put the result in the text.",
    ),
    "error": (
        "这一步没能完成。我把原因和接下来能怎么做写在文字里了。",
        "That step didn't finish. I've put the reason and what we can do next in the text.",
    ),
    "auth_required": (
        "这一步需要你确认一下，选项已经放在界面里了。",
        "This step needs your confirmation — the options are in the interface.",
    ),
    "done": (
        "结果整理好了，你可以看看文字里的详细内容。",
        "All set — the details are in the text.",
    ),
}


def fixed_narration_text(kind: str, task: str) -> str:
    """按提问语言取固定播报句；非中文提问优先英文。"""
    from .speech_lang import detect_speech_language

    chinese, english = _NARRATION_FIXED_TEXT.get(kind, _NARRATION_FIXED_TEXT["done"])
    return english if detect_speech_language(task) == "en" else chinese


_service: VoiceService | None = None


def get_voice_service() -> VoiceService:
    global _service
    if _service is None:
        _service = VoiceService()
    return _service


async def shutdown_voice_service():
    if _service is not None:
        await _service.shutdown()
