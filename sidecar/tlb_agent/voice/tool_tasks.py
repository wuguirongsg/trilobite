"""Session-owned query jobs. No model-selected tools or executable HTTP endpoint.

Only a trusted adapter may submit an async operation. It MUST await its actual
I/O/worker and clean resources in finally; cancelling a thread future is not
worker termination. V03 supplies those concrete adapters and scope resolution.
"""
from __future__ import annotations

import asyncio
import json
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3
import logging
import time
import uuid

from .models import VoiceError
from .tool_context import VoiceToolContext

TERMINAL = frozenset({"succeeded", "failed", "cancelled", "expired", "interrupted"})
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QueryScope:
    # Server-resolved capability snapshot, never copied from model arguments.
    revision: int = 1
    project_id: str | None = None
    roots: tuple[str, ...] = ()


@dataclass
class QueryJob:
    task_id: str
    session_id: str
    turn_id: str
    call_id: str
    scope: QueryScope
    status: str = "queued"
    result: str | None = None
    truncated: bool = False
    error_code: str | None = None
    finished_at: float | None = None
    cancel_reason: str | None = None
    worker: asyncio.Task | None = None
    timer: asyncio.TimerHandle | None = None
    tool_name: str = "query"
    scope_sensitive: bool = True
    fingerprint: str = ""
    arguments: dict = field(default_factory=dict)
    content_metadata: dict = field(default_factory=dict)


@dataclass
class QuerySession:
    session_id: str
    window_id: str
    scope: QueryScope
    revision: int = 0
    turn_id: str | None = None
    closed: bool = False
    jobs: dict[tuple[str, str], QueryJob] = field(default_factory=dict)
    events: deque = field(default_factory=lambda: deque(maxlen=128))
    seq: int = 0
    slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(2))
    closer: asyncio.Task | None = None
    project_selected: bool = False
    project_context: str = ""
    loaded_tools: list[str] = field(default_factory=list)
    tool_thread_id: str = ""
    # A disconnected reply cannot prove an external action never ran.
    mcp_unsettled: set[str] = field(default_factory=set)
    tool_context: VoiceToolContext | None = None
    mcp_selected: dict = field(default_factory=dict)


class VoiceToolTasks:
    """One sidecar owns this registry; reply/HTTP tasks only borrow receipts.

    A metadata-only journal marks crashes honestly. Results/arguments are never
    persisted, and no query is resumed automatically on startup.
    """
    def __init__(self, journal: Path, *, result_ttl: float = 120, output_bytes: int = 16384):
        if not journal.is_absolute():
            raise ValueError("voice journal path must be absolute")
        self.journal = journal
        self.result_ttl, self.output_bytes = result_ttl, output_bytes
        self.sessions: dict[str, QuerySession] = {}
        self.closed: OrderedDict[str, None] = OrderedDict()
        journal.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS voice_query_jobs (task_id TEXT PRIMARY KEY, "
                       "session_id TEXT NOT NULL, status TEXT NOT NULL, updated_at REAL NOT NULL)")
            db.execute("UPDATE voice_query_jobs SET status='interrupted',updated_at=? "
                       "WHERE status IN ('queued','running')", (time.time(),))

    def _connect(self):
        return sqlite3.connect(self.journal)

    def open(self, session_id: str, window_id: str, scope: QueryScope = QueryScope()) -> QuerySession:
        if session_id in self.sessions or session_id in self.closed:
            raise VoiceError("session_reused", "语音会话标识已使用", 409)
        if len(self.sessions) >= 8:
            raise VoiceError("session_limit", "语音会话过多", 409)
        session = QuerySession(session_id, window_id, scope)
        self.sessions[session_id] = session
        return session

    def session(self, session_id: str, window_id: str) -> QuerySession:
        session = self.sessions.get(session_id)
        if session is None or session.closed or session.window_id != window_id:
            raise VoiceError("session_inactive", "语音会话已结束或不属于此窗口", 409)
        return session

    def begin_turn(self, session_id: str, window_id: str, turn_id: str, revision: int):
        session = self.session(session_id, window_id)
        if revision <= session.revision:
            raise VoiceError("stale_turn", "语音轮次已失效", 409)
        session.revision, session.turn_id = revision, turn_id

    def current(self, session_id: str, window_id: str, turn_id: str, revision: int) -> QuerySession:
        session = self.session(session_id, window_id)
        if session.revision != revision or session.turn_id != turn_id:
            raise VoiceError("stale_turn", "语音轮次已失效", 409)
        return session

    def interrupt(self, session_id: str, window_id: str, revision: int) -> str | None:
        session = self.session(session_id, window_id)
        if revision <= session.revision:
            return None  # A delayed interrupt must not invalidate a newer answer.
        old = session.turn_id
        session.revision, session.turn_id = revision, None
        return old

    def submit(self, session_id: str, window_id: str, turn_id: str, revision: int,
               call_id: str, scope: QueryScope, operation: Callable[[], Awaitable[str]], *, deadline: float = 30,
               tool_name: str = "query", scope_sensitive: bool = True, fingerprint: str = "",
               arguments: dict | None = None) -> str:
        session = self.current(session_id, window_id, turn_id, revision)
        if scope != session.scope:
            raise VoiceError("scope_changed", "查询范围已变更", 409)
        if not call_id or len(call_id) > 128 or not 0 < deadline <= 30:
            raise VoiceError("invalid_query", "查询标识或期限无效")
        key = (turn_id, call_id)
        if key in session.jobs:
            if session.jobs[key].fingerprint != fingerprint:
                raise VoiceError("query_identity_conflict", "同一查询标识的参数不一致", 409)
            return session.jobs[key].task_id
        job = QueryJob(uuid.uuid4().hex, session_id, turn_id, call_id, scope)
        job.tool_name = tool_name
        job.scope_sensitive, job.fingerprint = scope_sensitive, fingerprint
        job.arguments = dict(arguments or {})
        self._save(job)  # Reserve durably before any operation starts.
        session.jobs[key] = job

        async def execute():
            try:
                async with session.slots:
                    if job.cancel_reason or session.closed or job.scope_sensitive and job.scope != session.scope:
                        return
                    job.status = "running"
                    self._save(job)
                    result = await operation()
                    if not isinstance(result, str):
                        raise TypeError("query result must be text")
                    raw = result.encode("utf-8")
                    job.truncated = len(raw) > self.output_bytes
                    job.result = raw[:self.output_bytes].decode("utf-8", errors="ignore")
                    # Preserve bounded file evidence, not private text, after body expiry.
                    try:
                        payload = json.loads(result)
                        data = payload.get("data", {}) if isinstance(payload, dict) else {}
                        if isinstance(data, dict) and isinstance(data.get("content"), str):
                            job.content_metadata = {k: data[k] for k in (
                                "path", "offset", "content_hash", "total_lines", "total_chars", "next_line",
                                "next_offset", "next_char_offset", "truncated") if k in data}
                            job.content_metadata["content_chars"] = len(data["content"])
                    except ValueError:
                        pass
                    job.status = "succeeded"
            except asyncio.CancelledError:
                job.status = job.cancel_reason or "cancelled"
            except VoiceError as error:
                job.status, job.error_code = "failed", error.code
            except Exception:
                # No provider body, arguments, shell output or user text in logs.
                job.status, job.error_code = "failed", "query_failed"
            finally:
                if job.cancel_reason:
                    job.status, job.result = job.cancel_reason, None
                if job.status not in TERMINAL:
                    job.status = "cancelled"
                job.finished_at = time.time()
                if job.timer:
                    job.timer.cancel()
                self._save(job)
                session.seq += 1
                session.events.append((session.seq, job))

        job.worker = asyncio.create_task(execute(), name=f"voice-query:{job.task_id}")
        job.timer = asyncio.get_running_loop().call_later(deadline, self._request_cancel, job, "expired")
        # Cancellation before the coroutine's first instruction skips finally.
        job.worker.add_done_callback(lambda _: self._finish_unstarted(session, job))
        return job.task_id

    def _finish_unstarted(self, session: QuerySession, job: QueryJob):
        if job.finished_at is None:
            job.status = job.cancel_reason or "cancelled"
            job.finished_at = time.time()
            if job.timer:
                job.timer.cancel()
            self._save(job)
            session.seq += 1
            session.events.append((session.seq, job))

    def _save(self, job: QueryJob):
        with self._connect() as db:
            db.execute("INSERT INTO voice_query_jobs VALUES (?,?,?,?) ON CONFLICT(task_id) "
                       "DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",
                       (job.task_id, job.session_id, job.status, time.time()))
            # Bound the journal as well as the in-memory sessions; never prune work.
            db.execute("DELETE FROM voice_query_jobs WHERE task_id IN (SELECT task_id FROM voice_query_jobs "
                       "WHERE status NOT IN ('queued','running') ORDER BY updated_at DESC LIMIT -1 OFFSET 1024)")
        logger.info("Voice query name=%s status=%s scope_revision=%s origin_turn=%s",
                    job.tool_name, job.status, job.scope.revision, job.turn_id,
                    extra={"session_id": job.session_id, "run_id": job.task_id, "event": "voice.query"})

    def _job(self, session: QuerySession, task_id: str) -> QueryJob:
        for job in session.jobs.values():
            if job.task_id == task_id:
                return job
        raise VoiceError("query_not_found", "查询不属于本会话", 404)

    def snapshot(self, session_id: str, window_id: str, task_id: str) -> dict:
        session = self.session(session_id, window_id)
        job = self._job(session, task_id)
        if job.finished_at is not None and time.time() - job.finished_at > self.result_ttl:
            job.result = None
        in_scope = not job.scope_sensitive or job.scope == session.scope
        return {"tool_task_id": job.task_id, "origin_turn_id": job.turn_id, "status": job.status,
                "tool_name": job.tool_name,
                "project_id": job.scope.project_id if job.scope_sensitive else None,
                "cancel_requested": job.cancel_reason is not None and job.finished_at is None,
                "scope_revision": job.scope.revision, "result": job.result if in_scope else None,
                "arguments": job.arguments if in_scope else {},
                "content_metadata": job.content_metadata if in_scope else {},
                "result_available": in_scope and job.result is not None,
                "truncated": job.truncated, "error_code": job.error_code, "finished_at": job.finished_at}

    async def wait(self, session_id: str, window_id: str, task_id: str, *, timeout: float = .4) -> dict:
        session = self.session(session_id, window_id)
        job = self._job(session, task_id)
        # asyncio.wait never cancels jobs on timeout or cancellation of the waiter.
        # 默认仍是 0.4 秒（语音不能等太久），但允许调用方按工具类型放宽：
        # 文档解析要真读文件，硬卡 0.4 秒必然返回 running 占位。
        await asyncio.wait([job.worker], timeout=max(0, timeout))
        return self.snapshot(session_id, window_id, task_id)

    def results(self, session_id: str, window_id: str, turn_id: str, revision: int, after: int = 0) -> dict:
        session = self.current(session_id, window_id, turn_id, revision)
        return {"seq": session.seq, "events": [
            {"seq": seq, **self.snapshot(session_id, window_id, job.task_id)}
            for seq, job in session.events if seq > after and (not job.scope_sensitive or job.scope == session.scope)]}

    @staticmethod
    def _request_cancel(job: QueryJob, reason: str = "cancelled"):
        if job.finished_at is not None or job.cancel_reason:
            return
        job.cancel_reason = reason
        job.worker.cancel()  # Status changes only after the operation's cleanup.

    async def cancel(self, session_id: str, window_id: str, task_id: str) -> dict:
        job = self._job(self.session(session_id, window_id), task_id)
        self._request_cancel(job)
        await asyncio.gather(asyncio.shield(job.worker), return_exceptions=True)
        return self.snapshot(session_id, window_id, task_id)

    async def change_scope(self, session_id: str, window_id: str, scope: QueryScope):
        session = self.session(session_id, window_id)
        if scope.revision <= session.scope.revision:
            raise VoiceError("stale_scope", "查询范围版本已失效", 409)
        session.scope, session.turn_id = scope, None
        session.revision += 1
        for job in session.jobs.values():
            self._request_cancel(job)
            job.result = None
        if session.jobs:
            await asyncio.wait([j.worker for j in session.jobs.values()])

    def bind_scope(self, session_id: str, window_id: str, turn_id: str, revision: int, scope: QueryScope):
        """A new turn's Host-verified binding; never wait on old query cleanup."""
        session = self.current(session_id, window_id, turn_id, revision)
        if scope.revision <= session.scope.revision:
            raise VoiceError("stale_scope", "查询范围版本已失效", 409)
        session.scope = scope
        for job in session.jobs.values():
            if job.scope_sensitive and job.scope != scope:
                self._request_cancel(job)
                job.result = None

    async def close(self, session_id: str, window_id: str):
        session = self.sessions.get(session_id)
        if session is None or session.window_id != window_id:
            return
        if session.closer is None:
            session.closed, session.turn_id = True, None

            async def cleanup():
                for job in session.jobs.values():
                    self._request_cancel(job)
                    job.result = None
                await asyncio.gather(*(j.worker for j in session.jobs.values()), return_exceptions=True)
                self.sessions.pop(session_id, None)
                self.closed[session_id] = None
                while len(self.closed) > 128:
                    self.closed.popitem(last=False)

            session.closer = asyncio.create_task(cleanup(), name=f"voice-session-close:{session_id}")
        # HTTP/ASR disconnect cannot abort actual cleanup halfway through.
        await asyncio.shield(session.closer)

    async def shutdown(self):
        sessions = list(self.sessions.values())
        # Invalidate synchronously: scheduled workers may otherwise run before
        # gather() gets around to starting the per-session close coroutines.
        for session in sessions:
            session.closed, session.turn_id = True, None
        await asyncio.gather(*(self.close(s.session_id, s.window_id) for s in sessions))
