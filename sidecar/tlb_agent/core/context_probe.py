"""网关声明的上下文窗口探测（聚合平台补齐窗口的最后一层）。

第三方聚合网关（opencode / openrouter / one-api / new-api 等）通常在
``GET {base}/models`` 里返回每个模型的 ``context_length``。探测到就缓存；
探不到记负缓存，让上层回落到模型目录或默认值——绝不能因为一次网络失败
就把整块用量统计变成"未知"。

只做只读 GET，且只在 OpenAI 兼容 transport 上尝试：其他 transport 的
``/models`` 语义不同（google 的路径里就带 ``models/``），硬猜只会得到错数字。
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import urllib.request
from typing import Any

# 成功结果缓存 6 小时：网关的模型列表一天内几乎不变，但换模型是常事。
_POSITIVE_TTL_SECONDS = 6 * 3600
# 失败（网络不通 / 401 / 没这个字段）缓存 10 分钟：别让每轮对话都去打网关。
_NEGATIVE_TTL_SECONDS = 10 * 60
_TIMEOUT_SECONDS = 3.0

# 各网关对"上下文窗口"的字段命名不统一，按常见程度排列。
_WINDOW_KEYS = (
    "context_length",
    "context_window",
    "max_context_length",
    "max_input_tokens",
    "max_model_len",
    "context_size",
    "n_ctx",
)
# 有的网关把窗口塞在子对象里（OpenRouter 的 top_provider 就是典型）。
_NESTED_KEYS = ("top_provider", "limits", "metadata", "capabilities")

_cache: dict[tuple[str, str, str], tuple[float, int | None]] = {}
_lock = threading.Lock()


def models_url(base_url: str | None) -> str | None:
    """把传输根地址规范成 ``{root}/models``；无法判断时返回 None。"""
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return None
    for suffix in ("/chat/completions", "/completions"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)]
            break
    if not raw.startswith(("http://", "https://")):
        return None
    return raw + "/models"


def pick_window(entry: Any) -> int | None:
    """从一个模型条目里取出窗口；取不到返回 None（不猜）。"""
    if not isinstance(entry, dict):
        return None
    for key in _WINDOW_KEYS:
        value = entry.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value > 0:
            return int(value)
    for key in _NESTED_KEYS:
        nested = pick_window(entry.get(key))
        if nested:
            return nested
    return None


def match_entry(payload: Any, model: str) -> int | None:
    """在 ``/models`` 响应里按模型 id 精确匹配。

    只做精确匹配和"去掉 provider 前缀后精确匹配"：模糊包含会
    把 ``gpt-4`` 匹配到 ``gpt-4o``，得到一个看着合理但错的窗口。
    """
    if not isinstance(payload, dict):
        return None
    entries = payload.get("data")
    if not isinstance(entries, list):
        entries = payload.get("models")
    if not isinstance(entries, list):
        return None
    wanted = (model or "").strip().lower()
    if not wanted:
        return None
    wanted_tail = wanted.rsplit("/", 1)[-1]
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_id = str(entry.get("id") or entry.get("name") or "").strip().lower()
        if not entry_id:
            continue
        if entry_id == wanted or entry_id.rsplit("/", 1)[-1] == wanted_tail:
            return pick_window(entry)
    return None


def _cache_key(provider: str, model: str, url: str) -> tuple[str, str, str]:
    return ((provider or "").strip().lower(), (model or "").strip(), url)


def _cache_lookup(key: tuple[str, str, str]) -> tuple[bool, int | None]:
    with _lock:
        hit = _cache.get(key)
    if not hit:
        return False, None
    expires_at, value = hit
    if time.monotonic() >= expires_at:
        return False, None
    return True, value


def _cache_store(key: tuple[str, str, str], value: int | None) -> None:
    ttl = _POSITIVE_TTL_SECONDS if value else _NEGATIVE_TTL_SECONDS
    with _lock:
        _cache[key] = (time.monotonic() + ttl, value)


def cached(provider: str, model: str, base_url: str | None) -> int | None:
    """纯读缓存（同步、不联网），供每轮用量解析直接调用。"""
    url = models_url(base_url)
    if not url:
        return None
    hit, value = _cache_lookup(_cache_key(provider, model, url))
    return value if hit else None


def _is_chat_transport(provider: str, model: str) -> bool:
    try:
        from tlb_agent.core.model_catalog import resolve_model_spec

        return resolve_model_spec(provider or "", model or "").transport == "chat"
    except Exception:  # 目录异常不该阻断探测流程
        return True


def fetch(
    provider: str,
    model: str,
    base_url: str | None,
    api_key: str | None = None,
) -> int | None:
    """阻塞探测（最多 ``_TIMEOUT_SECONDS`` 秒）。失败返回 None，不抛异常。"""
    url = models_url(base_url)
    if not url or not _is_chat_transport(provider, model):
        return None
    key = _cache_key(provider, model, url)
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        _cache_store(key, None)
        return None
    window = match_entry(payload, model)
    _cache_store(key, window)
    return window


async def probe_async(
    provider: str,
    model: str,
    base_url: str | None,
    api_key: str | None = None,
) -> int | None:
    """异步探测：已有缓存（含负缓存）就不再发请求。"""
    url = models_url(base_url)
    if not url:
        return None
    hit, value = _cache_lookup(_cache_key(provider, model, url))
    if hit:
        return value
    return await asyncio.to_thread(fetch, provider, model, base_url, api_key)


def remember(
    provider: str,
    model: str,
    base_url: str | None,
    window: int | None,
) -> None:
    """把已知窗口写入缓存（探测结果、手动刷新或测试共用）。"""
    url = models_url(base_url)
    if not url:
        return
    _cache_store(_cache_key(provider, model, url), window)


def reset_cache() -> None:
    """清空缓存（测试与切换网关后手动刷新用）。"""
    with _lock:
        _cache.clear()
        _local_cache.clear()


# ── 本地运行时（llama.cpp）的实际窗口 ──────────────────────────────────────
#
# llama-server 的 ``/v1/models`` 不带窗口字段，真实窗口在 ``GET /props`` 的
# ``default_generation_settings.n_ctx``。不读它就只能回落到 128K 兜底值，
# 而服务可能只开了 8K——实测一轮带工具结果的对话被算成 87,978 token，
# 直接 400。与 ``tlb_agent.core.llm`` 的本地 provider 口径保持一致。
_LOCAL_PROVIDERS = frozenset(
    {"ollama", "llamacpp", "llama_cpp", "lmstudio", "vllm", "sglang", "local"}
)
_PROPS_TTL_SECONDS = 5 * 60
_local_cache: dict[str, tuple[float, int | None]] = {}


def is_local_provider(provider: str) -> bool:
    return (provider or "").strip().lower() in _LOCAL_PROVIDERS


def root_url(base_url: str | None) -> str | None:
    """把 OpenAI 兼容根地址收敛到服务根（去掉 ``/v1``、``/chat/completions``）。"""
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return None
    for suffix in ("/chat/completions", "/completions", "/v1", "/api"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)]
            break
    raw = raw.rstrip("/")
    if not raw.startswith(("http://", "https://")):
        return None
    return raw


def props_url(base_url: str | None) -> str | None:
    root = root_url(base_url)
    return f"{root}/props" if root else None


def window_from_props(payload: Any) -> int | None:
    """从 llama-server ``/props`` 响应里取实际 context 大小。"""
    if not isinstance(payload, dict):
        return None
    candidates = (
        (payload.get("default_generation_settings") or {}).get("n_ctx")
        if isinstance(payload.get("default_generation_settings"), dict)
        else None,
        payload.get("n_ctx"),
    )
    for value in candidates:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value > 0:
            return int(value)
    return None


def cached_local_window(base_url: str | None) -> int | None:
    """纯读缓存（同步、不联网）：每轮用量解析都可以安全调用。"""
    url = props_url(base_url)
    if not url:
        return None
    with _lock:
        hit = _local_cache.get(url)
    if not hit:
        return None
    expires_at, value = hit
    if time.monotonic() >= expires_at:
        return None
    return value


def fetch_local_window(base_url: str | None) -> int | None:
    """阻塞读取本地服务 ``/props`` 的 n_ctx（最多 2 秒）。失败返回 None。"""
    url = props_url(base_url)
    if not url:
        return None
    try:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=2.0) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        return None
    window = window_from_props(payload)
    if window:
        with _lock:
            _local_cache[url] = (time.monotonic() + _PROPS_TTL_SECONDS, window)
    return window


async def probe_local_async(base_url: str | None) -> int | None:
    """异步版：命中缓存就不再发请求。"""
    cached_value = cached_local_window(base_url)
    if cached_value:
        return cached_value
    return await asyncio.to_thread(fetch_local_window, base_url)
