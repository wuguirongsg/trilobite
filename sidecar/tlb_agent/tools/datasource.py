"""通用只读数据源查询（REQ-107 / REQ-108）。

设计判据：**不登记任何业务品类**。天气、汇率、车票、商品都走这一个入口，
品类知识留在技能提示词里，不进 `tools/`——否则每加一个需求就得改 sidecar 核心，
REQ-107 的 AC3 会立刻被破坏。

这个工具真正提供的只有三件确定性能力，而这三件恰好是模型靠自觉做不到的：

1. **TTL 缓存**：同一 URL 在 TTL 内返回同一份数据（AC1）。落在数据根，
   sidecar 重启后仍有效，避免"问三次得到三套数字"。
2. **来源与时刻回填**：返回 `source.host` 与 `fetched_at`，让卡片能标注
   "数据来自哪里、什么时候查的"，数字可回溯到接口返回（AC2）。
3. **SSRF 边界**：拒绝内网/回环/非 http(s) 目标——模型拼 URL 时不会有人拦它。

诚实边界：DNS 预检挡不住 rebinding（解析后连接可能落到别的 IP），
完整防护需要自定义 resolver/连接层，本工具不做。
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import socket
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
from langchain_core.tools import tool

from tlb_agent.core.paths import data_root

# 单次响应体上限：超过就拒绝，而不是截断——半截 JSON 会让模型拿着残片编造字段。
MAX_BYTES = 512 * 1024
# 默认缓存 10 分钟：天气/汇率这类"当下事实"的合理新鲜度。
DEFAULT_TTL = 600
# 最长 1 小时：再长就等于把陈旧数据当实时数据用。
MAX_TTL = 3600
TIMEOUT_SECONDS = 15.0
# 缓存文件上限，超出时清掉已过期的。
MAX_CACHE_FILES = 200

_BLOCKED_HOSTS = frozenset({"localhost", "metadata.google.internal"})

# 显式网段黑名单，而不是用 ip.is_private / is_reserved 一把扫。
# 原因（实测踩到）：TUN 模式代理（Clash / Surge / Mihomo）会把**所有公网域名**
# 解析到 198.18.0.0/15 这类 fake-IP 网段，而该段在 Python 里 is_private=True。
# 用 is_private 判断等于把全部正常联网查询一起禁掉——防护变成了功能缺失。
# 这里只拦真正能被打到的内部目标：RFC1918、回环、链路本地（云 metadata）、
# CGNAT、IPv6 ULA/链路本地、未指定地址。
_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


def _is_blocked_target(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(net.version == ip.version and ip in net for net in _BLOCKED_NETWORKS)


def _reject_unsafe_url(url: str) -> str | None:
    """返回拒绝原因；None 表示放行。"""
    try:
        parsed = urlparse(url)
    except ValueError:
        return "URL 无法解析"
    if parsed.scheme not in {"http", "https"}:
        return "只允许 http/https"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return "URL 缺少主机名"
    if host in _BLOCKED_HOSTS:
        return f"不允许访问本机/内网主机 {host}"

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return "不允许访问内网地址" if _is_blocked_target(literal) else None

    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        # 解析失败交给 httpx 报错，这里不吞掉真实网络错误。
        return None
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if _is_blocked_target(ip):
            return f"不允许访问内网地址（{host} 解析到 {ip}）"
    return None


def _cache_dir() -> Path:
    path = data_root() / "cache" / "datasource"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_path(url: str) -> Path:
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    return _cache_dir() / f"{key}.json"


def _prune_cache(now: float) -> None:
    """只在文件数超限时清过期项，避免缓存目录无界增长。"""
    directory = _cache_dir()
    entries = list(directory.glob("*.json"))
    if len(entries) <= MAX_CACHE_FILES:
        return
    for path in entries:
        try:
            payload = json.loads(path.read_text("utf-8"))
            fetched_at = float(payload.get("fetched_at") or 0)
        except (OSError, ValueError):
            fetched_at = 0.0
        if now - fetched_at > MAX_TTL:
            path.unlink(missing_ok=True)


def _read_cache(url: str, ttl: int) -> tuple[dict, float] | None:
    """命中则返回 (缓存载荷, 已缓存秒数)。"""
    path = _cache_path(url)
    try:
        payload = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    # 哈希碰撞/残留防护：命中必须真的是同一 URL。
    if payload.get("url") != url:
        return None
    try:
        fetched_at = float(payload.get("fetched_at") or 0)
    except (TypeError, ValueError):
        return None
    age = time.time() - fetched_at
    if age < 0 or age > ttl:
        return None
    return payload, age


def _write_cache(url: str, data: object) -> float:
    """原子写入缓存，返回本次抓取时刻。"""
    now = time.time()
    payload = {"url": url, "fetched_at": now, "data": data}
    path = _cache_path(url)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
    tmp.replace(path)
    _prune_cache(now)
    return now


def _http_get_json(url: str) -> object:
    """抓取并解析 JSON。抽成独立函数便于测试替换，不打真实网络。"""
    with httpx.Client(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"Accept": "application/json", "User-Agent": "Trilobite/1.0"},
    ) as client:
        response = client.get(url)
    if response.status_code >= 400:
        raise ValueError(f"HTTP {response.status_code}")
    raw = response.content
    if len(raw) > MAX_BYTES:
        raise ValueError(f"响应体超过 {MAX_BYTES} 字节上限，请改用更小的查询范围")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise ValueError(
            "响应不是 JSON；若目标是网页正文，请改用 fetch_webpage"
        ) from exc


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def a2ui_resource_payload(url: str, ttl_seconds: int = DEFAULT_TTL) -> tuple[int, dict]:
    """A2UI 数据绑定的取数实现（REQ-114），返回 (HTTP 状态, 载荷)。

    与 `fetch_json` 工具共用同一套判定与缓存，差别只在**出口形态**：
    工具要把结果塞进模型上下文（所以是字符串），这里直接回给前端渲染（所以是结构）。
    两者之间不复制判定逻辑——SSRF 边界只写一遍，改一处两边同变。

    刻意不复用 `fetch_json` 函数本体：它把错误 encode 进 JSON 字符串返回给模型，
    而端点需要真实状态码让前端区分「拒绝」与「取数为空」。
    """
    cleaned = (url or "").strip()
    if not cleaned:
        return 400, {"error": "url 不能为空"}

    reason = _reject_unsafe_url(cleaned)
    if reason:
        return 400, {"error": reason, "url": cleaned}

    try:
        ttl = int(ttl_seconds)
    except (TypeError, ValueError):
        ttl = DEFAULT_TTL
    ttl = max(0, min(ttl, MAX_TTL))

    source = {"url": cleaned, "host": urlparse(cleaned).hostname or ""}

    if ttl > 0:
        cached = _read_cache(cleaned, ttl)
        if cached is not None:
            payload, age = cached
            return 200, {
                "source": source,
                "fetched_at": _iso(float(payload.get("fetched_at") or 0)),
                "cached": True,
                "age_seconds": int(age),
                "ttl_seconds": ttl,
                "data": payload.get("data"),
            }

    try:
        data = _http_get_json(cleaned)
    except Exception as exc:  # noqa: BLE001 - 上游失败一律回成可读原因
        return 502, {"error": str(exc), "source": source}

    fetched_at = _write_cache(cleaned, data) if ttl > 0 else time.time()
    return 200, {
        "source": source,
        "fetched_at": _iso(fetched_at),
        "cached": False,
        "age_seconds": 0,
        "ttl_seconds": ttl,
        "data": data,
    }


@tool
def fetch_json(url: str, ttl_seconds: int = DEFAULT_TTL) -> str:
    """查询只读 JSON 接口，结果按 TTL 缓存并回填来源与查询时刻。

    适用于任何公开的只读 JSON API（天气、汇率、公共统计、开放数据等）。
    返回 {"source": {"url","host"}, "fetched_at", "cached", "age_seconds", "ttl_seconds", "data"}。

    - ttl_seconds：缓存有效期秒数（0 = 不使用缓存；上限 3600）。
    - 同一 URL 在 TTL 内重复调用返回同一份 data，`fetched_at` 是**原始**抓取时刻，
      不是本次调用时刻；`cached=true` 时请如实说明数据取自缓存。
    - 只允许 http/https 公网地址；内网/回环地址会被拒绝。
    - 只接受 JSON 响应；网页正文请用 fetch_webpage。
    - 返回的 source/fetched_at 必须写进给用户看的界面或结论里，不要只报数字。
    """
    cleaned = (url or "").strip()
    if not cleaned:
        return json.dumps({"error": "url 不能为空"}, ensure_ascii=False)

    reason = _reject_unsafe_url(cleaned)
    if reason:
        return json.dumps({"error": reason, "url": cleaned}, ensure_ascii=False)

    try:
        ttl = int(ttl_seconds)
    except (TypeError, ValueError):
        ttl = DEFAULT_TTL
    ttl = max(0, min(ttl, MAX_TTL))

    host = urlparse(cleaned).hostname or ""
    source = {"url": cleaned, "host": host}

    if ttl > 0:
        cached = _read_cache(cleaned, ttl)
        if cached is not None:
            payload, age = cached
            return json.dumps(
                {
                    "source": source,
                    "fetched_at": _iso(float(payload.get("fetched_at") or 0)),
                    "cached": True,
                    "age_seconds": int(age),
                    "ttl_seconds": ttl,
                    "data": payload.get("data"),
                },
                ensure_ascii=False,
            )

    try:
        data = _http_get_json(cleaned)
    except Exception as exc:  # noqa: BLE001 - 统一回成结构化错误给模型自纠
        return json.dumps({"error": str(exc), "source": source}, ensure_ascii=False)

    fetched_at = _write_cache(cleaned, data) if ttl > 0 else time.time()
    return json.dumps(
        {
            "source": source,
            "fetched_at": _iso(fetched_at),
            "cached": False,
            "age_seconds": 0,
            "ttl_seconds": ttl,
            "data": data,
        },
        ensure_ascii=False,
    )
