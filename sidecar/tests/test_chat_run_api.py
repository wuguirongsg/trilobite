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



def test_replace_route_registered() -> None:
    assert "POST" in _methods("/chat/runs/{run_id}/replace")


def test_wait_for_lane_returns_only_after_the_run_releases(tmp_path) -> None:
    async def exercise() -> None:
        chat_admission.reset()
        gate = asyncio.Event()

        async def runner(_req):
            await gate.wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        await supervisor.start(
            SimpleNamespace(run_id="r1", session_id="c1", turn_id="t1"),
            provider="openai",
        )
        await asyncio.sleep(0.02)

        waiter = asyncio.create_task(supervisor.wait_for_lane("r1", timeout=5))
        await asyncio.sleep(0.02)
        assert waiter.done() is False

        gate.set()
        assert await asyncio.wait_for(waiter, timeout=1) is True

    asyncio.run(exercise())


def test_wait_for_lane_does_not_raise_when_the_run_is_cancelled(tmp_path) -> None:
    """「立即发送」正是在取消之后等这一下：取消的 CancelledError 不能抛给等待方。"""

    async def exercise() -> None:
        chat_admission.reset()
        gate = asyncio.Event()

        async def runner(_req):
            await gate.wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        await supervisor.start(
            SimpleNamespace(run_id="r1", session_id="c1", turn_id="t1"),
            provider="openai",
        )
        await asyncio.sleep(0.02)

        assert await supervisor.cancel("r1") is True
        assert await asyncio.wait_for(
            supervisor.wait_for_lane("r1", timeout=5), timeout=1
        ) is True

    asyncio.run(exercise())



def test_replace_cancels_the_running_turn_before_starting(tmp_path, monkeypatch) -> None:
    """「立即发送」：先取消旧 run 并等它放手，再启动新 turn，全程不返回 busy。"""

    async def exercise() -> None:
        from fastapi.responses import StreamingResponse

        from tlb_agent.core.models import ChatRequest
        import tlb_agent.server as server_module

        chat_admission.reset()
        gate = asyncio.Event()

        async def runner(_req):
            await gate.wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        monkeypatch.setattr(supervisor_module, "_supervisor", supervisor)
        await supervisor.start(
            SimpleNamespace(run_id="old", session_id="c1", turn_id="t0"),
            provider="openai",
        )
        await asyncio.sleep(0.02)

        async def fake_start_run(req):
            return await supervisor.start(req, provider="openai")

        monkeypatch.setattr(server_module, "_start_run", fake_start_run)

        req = ChatRequest(
            messages=[{"role": "user", "content": "new direction"}],
            session_id="c1",
            run_id="new",
            turn_id="t1",
        )
        response = await server_module.replace_chat_run("old", req)

        # 返回的是新一轮的事件流，而不是 conversation_busy
        assert isinstance(response, StreamingResponse)
        assert supervisor.get_run("old").cancel_requested is True
        new_run = supervisor.get_run("new")
        assert new_run is not None
        assert new_run.status in {"running", "queued"}

        gate.set()
        await asyncio.sleep(0.05)

    asyncio.run(exercise())


def test_replace_refuses_a_run_from_another_conversation(tmp_path, monkeypatch) -> None:
    async def exercise() -> None:
        from fastapi import HTTPException

        from tlb_agent.core.models import ChatRequest
        import tlb_agent.server as server_module

        chat_admission.reset()

        async def runner(_req):
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        monkeypatch.setattr(supervisor_module, "_supervisor", supervisor)
        await supervisor.start(
            SimpleNamespace(run_id="old", session_id="c1", turn_id="t0"),
            provider="openai",
        )

        req = ChatRequest(
            messages=[{"role": "user", "content": "other"}],
            session_id="c2",
            run_id="new",
            turn_id="t1",
        )
        try:
            await server_module.replace_chat_run("old", req)
        except HTTPException as exc:
            assert exc.status_code == 409
            assert exc.detail == "run_conversation_mismatch"
        else:  # pragma: no cover - 跨会话替换必须被拒
            raise AssertionError("replace accepted a cross-conversation run")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())
