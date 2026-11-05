"""本地语音权重下载：固定清单、多源顺序回退、字节级进度。

一期取舍：
- 不走 Rust 受管下载清单，不签名、不做 SHA-256，只用清单里的字节数校验完整性。
- 每个文件配多个源（官方 HF 优先，国内镜像兜底），前一个失败自动切下一个。
- 先写 ``.part`` 再改名，避免半截文件被误判为已就绪。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from .models import VoiceError

ProgressHook = Callable[[dict], None]

_HF = "https://huggingface.co"
_MIRROR = "https://hf-mirror.com"

_SENSEVOICE_REPO = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
_KOKORO_REPO = "csukuangfj/kokoro-multi-lang-v1_1"

_CHUNK = 1 << 20


def _sources(repo: str, name: str) -> tuple[str, ...]:
    """官方源优先，国内镜像兜底。顺序即回退顺序。"""
    return (
        f"{_HF}/{repo}/resolve/main/{name}",
        f"{_MIRROR}/{repo}/resolve/main/{name}",
    )


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sources: tuple[str, ...]


@dataclass(frozen=True)
class ModelSpec:
    key: str
    display_name: str
    files: tuple[ModelFile, ...]

    @property
    def total_bytes(self) -> int:
        return sum(item.size for item in self.files)


def _file(repo: str, name: str, size: int) -> ModelFile:
    return ModelFile(name=name, size=size, sources=_sources(repo, name))


SENSEVOICE = ModelSpec(
    key="sensevoice",
    display_name="SenseVoice 语音识别",
    files=(
        _file(_SENSEVOICE_REPO, "model.int8.onnx", 239_233_841),
        _file(_SENSEVOICE_REPO, "tokens.txt", 315_894),
    ),
)

KOKORO = ModelSpec(
    key="kokoro",
    display_name="Kokoro 语音合成",
    files=(
        _file(_KOKORO_REPO, "model.onnx", 325_561_476),
        _file(_KOKORO_REPO, "voices.bin", 53_790_720),
        _file(_KOKORO_REPO, "lexicon-zh.txt", 2_120_131),
        _file(_KOKORO_REPO, "lexicon-us-en.txt", 5_956_885),
        _file(_KOKORO_REPO, "date-zh.fst", 59_154),
        _file(_KOKORO_REPO, "number-zh.fst", 64_482),
        _file(_KOKORO_REPO, "phone-zh.fst", 88_630),
        _file(_KOKORO_REPO, "tokens.txt", 1_111),
    ),
)

MODELS: dict[str, ModelSpec] = {spec.key: spec for spec in (SENSEVOICE, KOKORO)}


def model_dir(models_root: Path, spec: ModelSpec) -> Path:
    return Path(models_root).expanduser() / spec.key


def missing_files(models_root: Path, spec: ModelSpec) -> list[ModelFile]:
    """返回缺失或大小不符的文件；空列表表示已就绪。"""
    base = model_dir(models_root, spec)
    out: list[ModelFile] = []
    for item in spec.files:
        try:
            if (base / item.name).stat().st_size == item.size:
                continue
        except OSError:
            pass
        out.append(item)
    return out


def status(models_root: Path) -> dict:
    """各模型的就绪状态，供设置页展示。"""
    payload: dict[str, dict] = {}
    for spec in MODELS.values():
        missing = missing_files(models_root, spec)
        payload[spec.key] = {
            "key": spec.key,
            "display_name": spec.display_name,
            "ready": not missing,
            "total_bytes": spec.total_bytes,
            "missing": [item.name for item in missing],
        }
    return payload


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=15.0, read=timeout, write=timeout, pool=15.0),
        follow_redirects=True,
    )


async def _download_file(
    client: httpx.AsyncClient,
    item: ModelFile,
    dest: Path,
    *,
    on_progress: ProgressHook | None,
    base_downloaded: int,
    overall_total: int,
    file_index: int,
    file_count: int,
    model_key: str,
) -> None:
    errors: list[str] = []
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    for url in item.sources:
        written = 0
        try:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    errors.append(f"{url} -> HTTP {response.status_code}")
                    continue
                with part.open("wb") as handle:
                    async for chunk in response.aiter_bytes(_CHUNK):
                        handle.write(chunk)
                        written += len(chunk)
                        if on_progress is not None:
                            on_progress(
                                {
                                    "type": "progress",
                                    "model": model_key,
                                    "file": item.name,
                                    "file_index": file_index,
                                    "file_count": file_count,
                                    "downloaded": written,
                                    "file_total": item.size,
                                    "overall_downloaded": base_downloaded + written,
                                    "overall_total": overall_total,
                                }
                            )
            if written != item.size:
                errors.append(f"{url} -> 字节数不符 {written}/{item.size}")
                part.unlink(missing_ok=True)
                continue
            part.replace(dest)
            return
        except (httpx.HTTPError, OSError) as exc:
            errors.append(f"{url} -> {type(exc).__name__}: {exc}")
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass

    raise VoiceError(
        "model_download_failed",
        f"{item.name} 所有下载源均失败：" + "；".join(errors),
        502,
    )


async def ensure_model(
    spec: ModelSpec,
    models_root: Path,
    *,
    on_progress: ProgressHook | None = None,
    client: httpx.AsyncClient | None = None,
    timeout: float = 600.0,
) -> Path:
    """确保某个模型文件齐全；缺什么补什么，已就绪则不做任何网络请求。"""
    base = model_dir(models_root, spec)
    base.mkdir(parents=True, exist_ok=True)

    pending = missing_files(models_root, spec)
    if not pending:
        if on_progress is not None:
            on_progress({"type": "ready", "model": spec.key, "total_bytes": spec.total_bytes})
        return base

    own_client = client is None
    if client is None:
        client = _client(timeout)

    overall_total = sum(item.size for item in pending)
    done_bytes = 0
    try:
        for index, item in enumerate(pending, start=1):
            await _download_file(
                client,
                item,
                base / item.name,
                on_progress=on_progress,
                base_downloaded=done_bytes,
                overall_total=overall_total,
                file_index=index,
                file_count=len(pending),
                model_key=spec.key,
            )
            done_bytes += item.size
    finally:
        if own_client:
            await client.aclose()

    if on_progress is not None:
        on_progress({"type": "ready", "model": spec.key, "total_bytes": spec.total_bytes})
    return base


async def ensure_all(
    models_root: Path,
    *,
    on_progress: ProgressHook | None = None,
    timeout: float = 600.0,
) -> dict:
    """按清单顺序确保全部模型就绪，共用一条连接。"""
    async with _client(timeout) as client:
        for spec in MODELS.values():
            await ensure_model(spec, models_root, on_progress=on_progress, client=client)
    return status(models_root)
