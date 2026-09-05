import asyncio
import time

from inknote_agent.core.models import IndexNoteRequest
from inknote_agent.rag.index_scheduler import NoteIndexScheduler


def test_scheduler_coalesces_autosave_revisions() -> None:
    async def scenario() -> None:
        indexed: list[str] = []
        started_at: list[float] = []
        queued_at = time.monotonic()

        async def worker(req: IndexNoteRequest) -> int:
            started_at.append(time.monotonic())
            indexed.append(req.content)
            return 1

        scheduler = NoteIndexScheduler(worker, quiet_seconds=0.02)
        assert await scheduler.enqueue(IndexNoteRequest(note_id="long.md", title="Long", content="old")) == "queued"
        await asyncio.sleep(0.01)
        assert await scheduler.enqueue(IndexNoteRequest(note_id="long.md", title="Long", content="latest")) == "queued"
        await asyncio.sleep(0.05)

        assert indexed == ["latest"]
        # The second autosave resets the quiet timer instead of merely
        # replacing the content in a timer started by the first save.
        assert started_at[0] - queued_at >= 0.025
        assert await scheduler.enqueue(IndexNoteRequest(note_id="long.md", title="Long", content="latest")) == "unchanged"
        await scheduler.close()

    asyncio.run(scenario())


def test_scheduler_serializes_embedding_across_notes() -> None:
    async def scenario() -> None:
        active = 0
        peak_active = 0

        async def worker(_req: IndexNoteRequest) -> int:
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            await asyncio.sleep(0.02)
            active -= 1
            return 1

        scheduler = NoteIndexScheduler(worker, quiet_seconds=0)
        await scheduler.enqueue(IndexNoteRequest(note_id="a.md", title="A", content="a"))
        await scheduler.enqueue(IndexNoteRequest(note_id="b.md", title="B", content="b"))
        await asyncio.sleep(0.07)

        assert peak_active == 1
        await scheduler.close()

    asyncio.run(scenario())
