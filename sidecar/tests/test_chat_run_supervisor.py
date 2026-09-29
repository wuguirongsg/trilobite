import asyncio
import json
import logging
from types import SimpleNamespace

from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.observability import configure_logging


def make_req(run_id: str, conversation_id: str, turn_id: str) -> SimpleNamespace:
    return SimpleNamespace(run_id=run_id, session_id=conversation_id, turn_id=turn_id)


def runner_from(events):
    async def runner(_req):
        for event in events:
            yield event

    return runner


def test_events_persist_and_replay_by_seq(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()
        supervisor = ChatRunSupervisor(
            tmp_path / "runs.db",
            runner_from([{"type": "token", "content": "hi"}, {"type": "done"}]),
        )
        result = await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        assert result.kind == "started"
        await asyncio.sleep(0.05)

        record = supervisor.get_run("r1")
        assert record is not None
        assert record.status == "completed"
        assert record.last_event_seq == 2

        events = supervisor.events_after("r1", 0)
        assert [event["type"] for event in events] == ["token", "done"]
        assert [event["seq"] for event in events] == [1, 2]
        assert supervisor.events_after("r1", 1) == [events[1]]
        assert supervisor.get_run_event("r1", 2) == events[1]
        assert supervisor.get_run_event("r1", 9) is None
        assert supervisor.get_run_event("other", 2) is None

    asyncio.run(exercise())


def test_unsubscribe_does_not_cancel_the_run(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()

        async def pending_runner(_req):
            await asyncio.Event().wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", pending_runner)
        await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.02)

        queue = supervisor.subscribe("r1")
        supervisor.unsubscribe("r1", queue)
        assert supervisor.get_run("r1").status == "running"

        assert await supervisor.cancel("r1") is True
        assert await supervisor.cancel("r1") is False
        await asyncio.sleep(0.02)
        assert supervisor.get_run("r1").status == "cancelled"

    asyncio.run(exercise())


def test_same_conversation_second_turn_is_busy(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()

        async def pending_runner(_req):
            await asyncio.Event().wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", pending_runner)
        await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        busy = await supervisor.start(make_req("r2", "c1", "t2"), provider="openai")
        assert busy.kind == "busy"
        assert busy.run is None
        await supervisor.cancel("r1")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())


def test_duplicate_turn_returns_existing_run(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()
        supervisor = ChatRunSupervisor(
            tmp_path / "runs.db", runner_from([{"type": "done"}])
        )
        first = await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        assert first.kind == "started"
        await asyncio.sleep(0.05)

        again = await supervisor.start(make_req("r2", "c1", "t1"), provider="openai")
        assert again.kind == "duplicate"
        assert again.run is not None
        assert again.run.run_id == "r1"

    asyncio.run(exercise())


def test_restart_marks_active_runs_interrupted(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()

        async def pending_runner(_req):
            await asyncio.Event().wait()
            yield {"type": "done"}

        db_path = tmp_path / "runs.db"
        first = ChatRunSupervisor(db_path, pending_runner)
        await first.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.02)
        assert first.get_run("r1").status == "running"

        second = ChatRunSupervisor(db_path, pending_runner)
        assert second.interrupted_count == 1
        assert second.get_run("r1").status == "interrupted"
        assert second.active_runs() == []

        await first.cancel("r1")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())


def test_run_lifecycle_logs_carry_correlation_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    handler = configure_logging("sidecar")
    try:
        async def exercise() -> None:
            chat_admission.reset()
            supervisor = ChatRunSupervisor(
                tmp_path / "runs.db", runner_from([{"type": "done"}])
            )
            await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
            await asyncio.sleep(0.05)

        asyncio.run(exercise())
        handler.flush()

        path = tmp_path / "logs" / "sidecar" / "trilobite.jsonl"
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        started = [event for event in events if event.get("event") == "chat.run.started"]
        completed = [event for event in events if event.get("event") == "chat.run.completed"]
        assert started and started[0]["run_id"] == "r1"
        assert started[0]["conversation_id"] == "c1"
        assert completed and completed[0]["run_id"] == "r1"
    finally:
        logging.getLogger().handlers = []
        logging.getLogger("tlb_agent.chat_runs").handlers = []


def test_restart_retains_events_without_replaying_side_effects(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()
        gate = asyncio.Event()
        calls = {"count": 0}

        async def runner(_req):
            calls["count"] += 1
            yield {"type": "token", "content": "side-effect"}
            await gate.wait()
            yield {"type": "done"}

        db_path = tmp_path / "runs.db"
        first = ChatRunSupervisor(db_path, runner)
        await first.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.02)
        assert [event["type"] for event in first.events_after("r1", 0)] == ["token"]

        second = ChatRunSupervisor(db_path, runner)
        assert second.get_run("r1").status == "interrupted"
        assert [event["type"] for event in second.events_after("r1", 0)] == ["token"]
        assert second.active_runs() == []
        assert calls["count"] == 1

        await first.cancel("r1")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())
