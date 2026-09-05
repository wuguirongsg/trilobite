"""Cooperative cancellation for foreground SSE agent runs.

Each browser request has a stable run id.  The streaming task is registered while
it is alive so a second HTTP request can cancel it without stopping the sidecar
or affecting another conversation.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator


class RunCancellationRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[object]] = {}

    def register(self, run_id: str) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks[run_id] = task

    def unregister(self, run_id: str) -> None:
        self._tasks.pop(run_id, None)

    def cancel(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True


run_cancellation_registry = RunCancellationRegistry()


async def cancelable_stream(run_id: str, stream: AsyncIterator[str]) -> AsyncIterator[str]:
    """Register an SSE generator for its lifetime and always clean it up."""
    run_cancellation_registry.register(run_id)
    try:
        async for event in stream:
            yield event
    finally:
        run_cancellation_registry.unregister(run_id)
