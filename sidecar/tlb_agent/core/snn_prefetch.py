"""SNN substrate: load a checkpoint and run 状态 → 特征 → 发放 → 读出.

2026-10-21 拆除自主工具执行后的形态：
- 不再生成工具候选、不再做词法特征编码、不再驱动自主取证、不再执行工具、
  不再做动作回填或奖惩学习。
- 只保留可独立 import 的基座：解析「框架是否可见 / 可加载」、校验 checkpoint、
  把一次 observation 交给 worker 得到一次读出。

模块路径与 `runtime_config` / `runtime_status` / `VERSION` 的签名保持不变，
只是语义降级：`runtime.json` 的 `enabled` 现在仅表示「基座是否可见、可加载」，
它不再能打开任何自主执行路径。

后续若把 SNN 用作主动感知神经元，需要在此之上补两块当前不存在的东西：
把持续信号编码成 Observation 的适配层，以及不带动作的「注意 / 唤醒」读出。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

VERSION = "snn-prefetch-v3"
MANIFEST_SUFFIX = ".prefetch.json"
MAX_CONFIG_BYTES = 4096
QUERY_TIMEOUT = 3.0


@dataclass(frozen=True)
class RuntimeConfig:
    """Absolute worker + checkpoint paths. Carries no execution permission."""

    worker: str
    checkpoint: str


def runtime_config(settings) -> RuntimeConfig | None:
    """Resolve the substrate paths; a resolved config never implies tool execution."""
    worker = str(getattr(settings, "tlb_snn_worker", "") or "")
    checkpoint = str(getattr(settings, "tlb_snn_checkpoint", "") or "")
    if worker and checkpoint:
        return _absolute(worker, checkpoint)
    if getattr(settings, "tlb_runtime_mode", "") != "source":
        return None
    root = Path(str(getattr(settings, "tlb_source_root", "") or ""))
    if not root.is_absolute():
        return None
    path = root / ".build" / "snn-prefetch" / "runtime.json"
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("enabled") is not True:
            return None
        worker, checkpoint = data.get("worker"), data.get("checkpoint")
        if not isinstance(worker, str) or not isinstance(checkpoint, str):
            return None
        return _absolute(worker, checkpoint)
    except (OSError, ValueError, TypeError):
        return None


def _absolute(worker: str, checkpoint: str) -> RuntimeConfig | None:
    if not Path(worker).is_absolute() or not Path(checkpoint).is_absolute():
        return None
    return RuntimeConfig(worker, checkpoint)


def manifest_path(checkpoint: str | Path) -> Path:
    return Path(checkpoint).with_suffix(MANIFEST_SUFFIX)


def checkpoint_ready(config: RuntimeConfig) -> bool:
    """A loadable checkpoint needs a matching worker, manifest and payload digest."""
    model = Path(config.checkpoint)
    try:
        manifest = json.loads(manifest_path(model).read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("adapter") != VERSION:
            return False
        if not Path(config.worker).is_file():
            return False
        return manifest.get("sha256") == hashlib.sha256(model.read_bytes()).hexdigest()
    except (OSError, ValueError, TypeError):
        return False


def runtime_status(settings) -> dict:
    """Expose readiness booleans only, never credentials or physical paths."""
    config = runtime_config(settings)
    if config is None:
        return {"enabled": False, "ready": False}
    return {"enabled": True, "ready": checkpoint_ready(config), "adapter": VERSION}


@dataclass
class SnnPolicy:
    """Loaded substrate handle.

    `query` is the whole runtime surface: one observation in, one readout out.
    It spawns the worker for the duration of a single call and never touches
    tools, files or authorization.
    """

    config: RuntimeConfig
    generation: int = 0

    @classmethod
    def load(cls, config: RuntimeConfig) -> "SnnPolicy":
        if not checkpoint_ready(config):
            raise ValueError("SNN checkpoint is not loadable (worker/manifest/digest mismatch)")
        model = Path(config.checkpoint)
        payload = json.loads(model.read_text(encoding="utf-8"))
        generation = payload.get("generation") if isinstance(payload, dict) else None
        return cls(config=config, generation=generation if isinstance(generation, int) else 0)

    async def query(self, observation: dict, *, new_task: bool = True,
                    timeout: float = QUERY_TIMEOUT) -> str:
        """Return the worker's candidate_id for one observation. No side effects."""
        if not isinstance(observation, dict):
            raise TypeError("observation must be a mapping")
        request = {"new_task": bool(new_task), "observation": observation}
        process = await asyncio.create_subprocess_exec(
            self.config.worker, self.config.checkpoint,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
            await process.stdin.drain()
            line = await asyncio.wait_for(process.stdout.readline(), timeout=timeout)
            selected = json.loads(line)["candidate_id"]
            if not isinstance(selected, str):
                raise ValueError("SNN worker returned a non-string candidate_id")
            return selected
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.wait()
