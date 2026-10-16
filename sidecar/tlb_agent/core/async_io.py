"""Await bounded synchronous writes without blocking other chat tasks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


async def run_sync_write(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Drain an in-flight write before propagating cancellation.

    Cancelling a thread await cannot undo its side effect. The caller retains
    ownership until completion/error, so no detached write outlives the run.
    Only use with operations that already have bounded I/O timeouts.
    """
    task = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            if cancelled:
                raise asyncio.CancelledError from None
            raise
    if cancelled:
        # Retrieve any failure so the worker never leaves an unobserved error.
        task.exception()
        raise asyncio.CancelledError
    return task.result()
