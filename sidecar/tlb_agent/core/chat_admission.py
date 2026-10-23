"""Admission control for concurrent foreground chat runs.

Different conversations may run in parallel, but a single conversation keeps at
most one active turn. Provider concurrency is bounded per provider profile
(cloud default 3, local default 1) and can be overridden with
TLB_CHAT_MAX_CONCURRENCY. Repeated turn ids are idempotent: a retry never
starts a second execution for the same (conversation, turn).
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from urllib.parse import urlparse, urlsplit, urlunsplit

from tlb_agent.core.llm import LOCAL_PROVIDERS

LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
DEFAULT_CLOUD_LIMIT = 3
DEFAULT_LOCAL_LIMIT = 1
COMPLETED_TURN_CAP = 512
AdmissionLane = tuple[str, str]


def provider_pool_key(provider: str, base_url: str) -> str:
    provider = provider.strip().lower()
    endpoint = base_url or {
        "deepseek": "https://api.deepseek.com",
        "openai": "https://api.openai.com/v1",
        "anthropic": "https://api.anthropic.com",
    }.get(provider, "")
    parsed = urlsplit(endpoint)
    # Preserve path prefixes, query routes and userinfo. Only normalize host
    # casing, a default port and the API root's trailing slash.
    if parsed.hostname:
        host = parsed.hostname.lower()
        if ":" in host:
            host = f"[{host}]"
        port = parsed.port
        default_port = (parsed.scheme.lower(), port) in {("http", 80), ("https", 443)}
        if port is not None and not default_port:
            host = f"{host}:{port}"
        userinfo = parsed.netloc.rsplit("@", 1)[0] + "@" if "@" in parsed.netloc else ""
        endpoint = urlunsplit((
            parsed.scheme.lower(), userinfo + host, parsed.path.rstrip("/"),
            parsed.query, parsed.fragment,
        ))
    return f"{provider}|{endpoint}"


def is_local_provider(provider: str, base_url: str) -> bool:
    if provider.strip().lower() in LOCAL_PROVIDERS:
        return True
    if not base_url:
        return False
    try:
        host = (urlparse(base_url).hostname or "").lower()
    except ValueError:
        return False
    return host in LOCAL_HOSTS


def provider_limit(provider: str, base_url: str) -> int:
    override = os.environ.get("TLB_CHAT_MAX_CONCURRENCY", "").strip()
    if override.isdigit() and int(override) > 0:
        return int(override)
    return DEFAULT_LOCAL_LIMIT if is_local_provider(provider, base_url) else DEFAULT_CLOUD_LIMIT


@dataclass
class ChatRunRecord:
    run_id: str
    conversation_id: str
    turn_id: str
    provider_key: str
    status: str
    lane: AdmissionLane
    position: int = 0


@dataclass
class AdmissionResult:
    status: str
    run_id: str
    position: int = 0
    duplicate_of: str | None = None
    duplicate_status: str | None = None


@dataclass
class _Pool:
    limit: int
    active: int = 0
    waiting: int = 0


class ChatAdmissionController:
    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._pools: dict[str, _Pool] = {}
        self._runs: dict[str, ChatRunRecord] = {}
        self._turn_index: dict[tuple[AdmissionLane, str], str] = {}
        self._completed_turns: dict[tuple[AdmissionLane, str], str] = {}
        self._active_by_lane: dict[AdmissionLane, str] = {}

    def _pool(self, provider_key: str, limit: int) -> _Pool:
        pool = self._pools.get(provider_key)
        if pool is None:
            pool = _Pool(limit=limit)
            self._pools[provider_key] = pool
        return pool

    async def reserve(
        self,
        *,
        run_id: str,
        conversation_id: str,
        turn_id: str,
        provider: str,
        base_url: str,
        lane: AdmissionLane | None = None,
    ) -> AdmissionResult:
        lane = lane or ("chat", conversation_id)
        key = (lane, turn_id)
        async with self._condition:
            if turn_id and key in self._turn_index:
                original = self._turn_index[key]
                record = self._runs.get(original)
                return AdmissionResult(
                    status="duplicate",
                    run_id=run_id,
                    duplicate_of=original,
                    duplicate_status=record.status if record else "completed",
                )
            if turn_id and key in self._completed_turns:
                return AdmissionResult(
                    status="duplicate",
                    run_id=run_id,
                    duplicate_of=self._completed_turns[key],
                    duplicate_status="completed",
                )
            if lane in self._active_by_lane:
                return AdmissionResult(status="busy", run_id=run_id)
            if lane[0] == 'companion_b' and any(key[0] == 'companion_b' for key in self._active_by_lane):
                return AdmissionResult(status="busy", run_id=run_id)

            provider_key = provider_pool_key(provider, base_url)
            pool = self._pool(provider_key, provider_limit(provider, base_url))
            self._active_by_lane[lane] = run_id
            if turn_id:
                self._turn_index[key] = run_id

            if pool.active < pool.limit:
                pool.active += 1
                self._runs[run_id] = ChatRunRecord(
                    run_id=run_id,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    provider_key=provider_key,
                    status="running",
                    lane=lane,
                )
                return AdmissionResult(status="admitted", run_id=run_id)

            pool.waiting += 1
            self._runs[run_id] = ChatRunRecord(
                run_id=run_id,
                conversation_id=conversation_id,
                turn_id=turn_id,
                provider_key=provider_key,
                status="queued",
                lane=lane,
                position=pool.waiting,
            )
            return AdmissionResult(status="queued", run_id=run_id, position=pool.waiting)

    async def acquire(self, run_id: str) -> None:
        async with self._condition:
            record = self._runs.get(run_id)
            if record is None:
                return
            pool = self._pools[record.provider_key]
            while pool.active >= pool.limit:
                await self._condition.wait()
                if run_id not in self._runs:
                    return
            if run_id not in self._runs:
                return
            pool.active += 1
            if pool.waiting > 0:
                pool.waiting -= 1
            record.status = "running"
            record.position = 0
            self._condition.notify_all()

    async def release(self, run_id: str, *, completed: bool = True) -> None:
        async with self._condition:
            record = self._runs.pop(run_id, None)
            if record is None:
                return
            pool = self._pools.get(record.provider_key)
            if pool is not None:
                if record.status == "running":
                    pool.active = max(0, pool.active - 1)
                else:
                    pool.waiting = max(0, pool.waiting - 1)
            if record.turn_id:
                key = (record.lane, record.turn_id)
                self._turn_index.pop(key, None)
                if completed:
                    self._completed_turns[key] = record.run_id
                    if len(self._completed_turns) > COMPLETED_TURN_CAP:
                        self._completed_turns.pop(next(iter(self._completed_turns)))
            if self._active_by_lane.get(record.lane) == run_id:
                self._active_by_lane.pop(record.lane, None)
            self._condition.notify_all()

    def reset(self) -> None:
        self._condition = asyncio.Condition()
        self._pools.clear()
        self._runs.clear()
        self._turn_index.clear()
        self._completed_turns.clear()
        self._active_by_lane.clear()

    def snapshot(self) -> list[dict]:
        return [
            {
                "run_id": record.run_id,
                "conversation_id": record.conversation_id,
                "lane_kind": record.lane[0],
                "lane_id": record.lane[1],
                "status": record.status,
                "position": record.position,
                "provider": record.provider_key,
            }
            for record in self._runs.values()
        ]


chat_admission = ChatAdmissionController()
