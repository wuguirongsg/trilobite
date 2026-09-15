import asyncio
import json
from types import SimpleNamespace

from fastapi.routing import APIRoute

import tlb_agent.core.chat_run_supervisor as supervisor_module
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.server import _run_event_stream, app


def _methods(path: str) -> set[str]:
    found: set[str] = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == path:
            found |= set(route.methods)
    return found


def _parse(chunks: list[str]) -> list[dict]:
    events: list[dict] = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def _runner_from(events: list[dict]):
    async def runner(_req):
        for event in events:
            yield event

    return runner


def test_run_routes_registered() -> None:
    assert "POST" in _methods("/chat/runs")
    assert "GET" in _methods("/chat/runs")
    assert "GET" in _methods("/chat/runs/{run_id}")
    assert "GET" in _methods("/chat/runs/{run_id}/events")
    assert "POST" in _methods("/chat/runs/{run_id}/cancel")
    assert "POST" in _methods("/chat")


def test_event_stream_replays_a_finished_run(tmp_path, monkeypatch) -> None:
    async def exercise() -> None:
        chat_admission.reset()
        supervisor = ChatRunSupervisor(
            tmp_path / "runs.db",
            _runner_from([{"type": "token", "content": "a"}, {"type": "done"}]),
        )
        monkeypatch.setattr(supervisor_module, "_supervisor", supervisor)
        await supervisor.start(
            SimpleNamespace(run_id="r1", session_id="c1", turn_id="t1"),
            provider="openai",
        )
        await asyncio.sleep(0.05)

        events = _parse([chunk async for chunk in _run_event_stream("r1", 0)])
        assert [event["type"] for event in events] == ["token", "done"]
        assert [event["seq"] for event in events] == [1, 2]

        resumed = _parse([chunk async for chunk in _run_event_stream("r1", 1)])
        assert [event["type"] for event in resumed] == ["done"]

    asyncio.run(exercise())


def test_event_stream_replays_then_follows_live_without_gaps(tmp_path, monkeypatch) -> None:
    async def exercise() -> None:
        chat_admission.reset()
        gate = asyncio.Event()

        async def runner(_req):
            yield {"type": "token", "content": "first"}
            await gate.wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        monkeypatch.setattr(supervisor_module, "_supervisor", supervisor)
        await supervisor.start(
            SimpleNamespace(run_id="r2", session_id="c2", turn_id="t2"),
            provider="openai",
        )
        await asyncio.sleep(0.02)

        chunks: list[str] = []

        async def collect() -> None:
            async for chunk in _run_event_stream("r2", 0):
                chunks.append(chunk)

        task = asyncio.create_task(collect())
        await asyncio.sleep(0.02)
        assert [event["type"] for event in _parse(chunks)] == ["token"]

        gate.set()
        await asyncio.wait_for(task, timeout=1)
        events = _parse(chunks)
        assert [event["type"] for event in events] == ["token", "done"]
        assert [event["seq"] for event in events] == [1, 2]

    asyncio.run(exercise())
