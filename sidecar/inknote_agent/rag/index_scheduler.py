"""Coalesce expensive semantic-index updates triggered by note autosave."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable

from inknote_agent.core.models import IndexNoteRequest

logger = logging.getLogger(__name__)


class NoteIndexScheduler:
    """Keep only the newest pending revision for each note.

    The editor may save several times while a user is writing.  Indexing every
    revision needlessly runs the local embedding model repeatedly and allows
    large temporary vector batches to overlap.  This scheduler waits for a
    quiet period, serializes embedding work, and skips an already indexed body.
    """

    def __init__(
        self,
        worker: Callable[[IndexNoteRequest], Awaitable[int]],
        *,
        quiet_seconds: float = 5.0,
    ) -> None:
        self._worker = worker
        self._quiet_seconds = quiet_seconds
        self._lock = asyncio.Lock()
        self._embed_semaphore = asyncio.Semaphore(1)
        self._pending: dict[str, tuple[IndexNoteRequest, str, float]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._indexed_hashes: dict[str, str] = {}
        self._inflight_hashes: dict[str, str] = {}

    @staticmethod
    def _content_hash(req: IndexNoteRequest) -> str:
        # The title is embedded into every chunk, so a title-only change must
        # also schedule a reindex.
        value = f"{req.title}\0{req.content}".encode("utf-8")
        return hashlib.sha256(value).hexdigest()

    async def enqueue(self, req: IndexNoteRequest) -> str:
        """Queue the latest revision and return its scheduling state."""
        content_hash = self._content_hash(req)
        async with self._lock:
            if self._indexed_hashes.get(req.note_id) == content_hash:
                return "unchanged"
            if self._inflight_hashes.get(req.note_id) == content_hash:
                return "indexing"

            self._pending[req.note_id] = (req, content_hash, time.monotonic())
            task = self._tasks.get(req.note_id)
            if task is None or task.done():
                self._tasks[req.note_id] = asyncio.create_task(
                    self._run_note(req.note_id),
                    name=f"semantic-index:{req.note_id}",
                )
            return "queued"

    async def _run_note(self, note_id: str) -> None:
        try:
            while True:
                async with self._lock:
                    pending = self._pending.get(note_id)
                    if pending is None:
                        return
                    _, _, last_update = pending
                    wait_for = self._quiet_seconds - (time.monotonic() - last_update)
                if wait_for > 0:
                    await asyncio.sleep(wait_for)
                    continue

                async with self._lock:
                    pending = self._pending.pop(note_id, None)
                    if pending is None:
                        return
                    req, content_hash, _ = pending
                    self._inflight_hashes[note_id] = content_hash

                try:
                    async with self._embed_semaphore:
                        await self._worker(req)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # A subsequent save can retry; importantly, a failed job
                    # must not be recorded as the current indexed revision.
                    logger.exception("semantic index update failed for %s", note_id)
                else:
                    async with self._lock:
                        self._indexed_hashes[note_id] = content_hash
                finally:
                    async with self._lock:
                        self._inflight_hashes.pop(note_id, None)

                async with self._lock:
                    if not self._pending:
                        return
                    if self._pending.get(note_id, (None, None, None))[1] == self._indexed_hashes.get(note_id):
                        self._pending.pop(note_id, None)
                        return
        finally:
            async with self._lock:
                if self._tasks.get(note_id) is asyncio.current_task():
                    self._tasks.pop(note_id, None)

    async def close(self) -> None:
        """Cancel queued work during sidecar shutdown."""
        async with self._lock:
            tasks = list(self._tasks.values())
            self._tasks.clear()
            self._pending.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
