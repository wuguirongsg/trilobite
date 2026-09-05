import asyncio
from contextlib import suppress

from inknote_agent.core.run_cancellation import (
    cancelable_stream,
    run_cancellation_registry,
)


def test_cancelling_a_registered_stream_stops_only_that_run_and_cleans_up():
    async def exercise() -> None:
        entered = asyncio.Event()
        unblock = asyncio.Event()

        async def source():
            entered.set()
            await unblock.wait()
            yield "unreachable"

        async def consume() -> None:
            async for _ in cancelable_stream("test-run", source()):
                pass

        task = asyncio.create_task(consume())
        await entered.wait()
        assert run_cancellation_registry.cancel("test-run") is True
        with suppress(asyncio.CancelledError):
            await task
        assert run_cancellation_registry.cancel("test-run") is False

    asyncio.run(exercise())
