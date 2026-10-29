import asyncio
import sqlite3
import sys

import pytest

from tlb_agent.voice.models import VoiceError
from tlb_agent.voice.tool_tasks import QueryScope, VoiceToolTasks


def registry(tmp_path, **options):
    manager = VoiceToolTasks(tmp_path / "voice.sqlite3", **options)
    manager.open("session", "companion-control")
    manager.begin_turn("session", "companion-control", "turn1", 1)
    return manager


def post(manager, operation, call_id="call", **options):
    return manager.submit("session", "companion-control", "turn1", 1, call_id, QueryScope(), operation, **options)


def test_query_survives_cancelled_waiter_and_new_turn_reuses_result_without_reexecution(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        started, finish = asyncio.Event(), asyncio.Event()
        calls = []
        async def operation():
            calls.append(1)
            started.set()
            await finish.wait()
            return "private result"
        task_id = post(manager, operation)
        assert post(manager, operation) == task_id
        waiter = asyncio.create_task(manager.wait("session", "companion-control", task_id))
        await started.wait()
        waiter.cancel()
        await asyncio.gather(waiter, return_exceptions=True)
        manager.interrupt("session", "companion-control", 2)
        manager.begin_turn("session", "companion-control", "turn2", 3)
        assert manager.snapshot("session", "companion-control", task_id)["status"] == "running"
        finish.set()
        result = await manager.wait("session", "companion-control", task_id)
        assert result["result"] == "private result"
        events = manager.results("session", "companion-control", "turn2", 3)
        assert events["seq"] == 1 and len(events["events"]) == 1
        assert manager.results("session", "companion-control", "turn2", 3, after=1)["events"] == []
        assert calls == [1]
        await manager.shutdown()
    asyncio.run(exercise())


def test_cancellation_remains_pending_until_actual_cleanup_and_late_cancel_preserves_success(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        started, cleaning, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def operation():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await cleaned.wait()
        task_id = post(manager, operation)
        await started.wait()
        cancel = asyncio.create_task(manager.cancel("session", "companion-control", task_id))
        await cleaning.wait()
        snapshot = manager.snapshot("session", "companion-control", task_id)
        assert snapshot["status"] == "running" and snapshot["cancel_requested"]
        assert manager.results("session", "companion-control", "turn1", 1)["seq"] == 0
        cleaned.set()
        assert (await cancel)["status"] == "cancelled"
        async def fast():
            return "done"
        second = post(manager, fast, "fast")
        assert (await manager.wait("session", "companion-control", second))["status"] == "succeeded"
        assert (await manager.cancel("session", "companion-control", second))["status"] == "succeeded"
        await manager.shutdown()
    asyncio.run(exercise())


def test_two_worker_limit_deadline_includes_queued_time_and_early_cancel(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        entered = []
        async def operation():
            entered.append(1)
            await asyncio.Event().wait()
        tasks = [post(manager, operation, str(i)) for i in range(2)]
        await asyncio.sleep(0)
        queued = post(manager, operation, "queued", deadline=.01)
        early = post(manager, operation, "early")
        assert (await manager.cancel("session", "companion-control", early))["status"] == "cancelled"
        result = await manager.wait("session", "companion-control", queued)
        assert result["status"] == "expired" and len(entered) == 2
        for task in tasks:
            await manager.cancel("session", "companion-control", task)
        await manager.shutdown()
    asyncio.run(exercise())


def test_scope_window_turn_checks_and_delayed_interrupt_cannot_cancel_new_turn(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        async def operation():
            return "project-one"
        task_id = post(manager, operation)
        await manager.wait("session", "companion-control", task_id)
        manager.begin_turn("session", "companion-control", "turn2", 4)
        assert manager.interrupt("session", "companion-control", 2) is None
        manager.current("session", "companion-control", "turn2", 4)
        with pytest.raises(VoiceError, match="轮次"):
            post(manager, operation, "late")
        with pytest.raises(VoiceError):
            manager.snapshot("session", "main", task_id)
        with pytest.raises(VoiceError):
            manager.snapshot("session", "companion-control", "other-session-job")
        await manager.change_scope("session", "companion-control", QueryScope(2, "project-two", ("/allowed",)))
        assert manager.snapshot("session", "companion-control", task_id)["result"] is None
        manager.begin_turn("session", "companion-control", "turn3", 6)
        assert manager.results("session", "companion-control", "turn3", 6)["events"] == []
        with pytest.raises(VoiceError, match="范围"):
            manager.submit("session", "companion-control", "turn3", 6, "wrongscope", QueryScope(), operation)
        await manager.shutdown()
    asyncio.run(exercise())


def test_bounded_utf8_results_expiry_and_metadata_only_crash_recovery(tmp_path):
    async def exercise():
        manager = registry(tmp_path, output_bytes=5, result_ttl=0)
        async def operation():
            return "秘密正文" * 20
        task_id = post(manager, operation)
        result = await manager.wait("session", "companion-control", task_id)
        assert result["truncated"] and not result["result_available"]
        with manager._connect() as db:
            db.execute("INSERT INTO voice_query_jobs VALUES ('crashed','old','running',0)")
        await manager.shutdown()
        recovered = VoiceToolTasks(manager.journal)
        with recovered._connect() as db:
            assert db.execute("SELECT status FROM voice_query_jobs WHERE task_id='crashed'").fetchone()[0] == "interrupted"
        assert not recovered.sessions
        assert "秘密".encode() not in manager.journal.read_bytes()
    asyncio.run(exercise())


def test_failure_is_safe_and_output_is_truncated_on_utf8_boundary(tmp_path):
    async def exercise():
        manager = registry(tmp_path, output_bytes=5)
        async def operation():
            return "秘密正文"
        task_id = post(manager, operation)
        result = await manager.wait("session", "companion-control", task_id)
        assert result["result"] == "秘" and result["truncated"]
        async def failed():
            raise RuntimeError("private-provider-body")
        other = post(manager, failed, "failed")
        result = await manager.wait("session", "companion-control", other)
        assert result["status"] == "failed" and result["error_code"] == "query_failed"
        assert "private" not in str(result)
        await manager.shutdown()
    asyncio.run(exercise())


def test_close_reaps_real_subprocess_and_blocks_old_session(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        started = asyncio.Event()
        processes = []
        async def operation():
            proc = await asyncio.create_subprocess_exec(sys.executable, "-c", "import time; time.sleep(60)")
            processes.append(proc)
            started.set()
            try:
                await proc.wait()
                return "completed"
            finally:
                if proc.returncode is None:
                    proc.terminate()
                await proc.wait()
        post(manager, operation)
        await started.wait()
        await manager.close("session", "companion-control")
        assert processes[0].returncode is not None
        assert not manager.sessions
        with pytest.raises(VoiceError):
            manager.open("session", "companion-control")
        with pytest.raises(VoiceError):
            manager.begin_turn("session", "companion-control", "late", 10)
        with sqlite3.connect(manager.journal) as db:
            assert db.execute("SELECT status FROM voice_query_jobs").fetchone()[0] == "cancelled"
    asyncio.run(exercise())


def test_disconnected_close_waiter_cannot_abort_cleanup_or_double_cancel_worker(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        started, cleaning, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def operation():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await finish.wait()
        task_id = post(manager, operation)
        await started.wait()
        closing = asyncio.create_task(manager.close("session", "companion-control"))
        await cleaning.wait()
        closing.cancel()
        await asyncio.gather(closing, return_exceptions=True)
        session = manager.sessions["session"]
        assert session.closed and not session.closer.done()
        # Duplicate disconnect joins the same cleanup, rather than cancelling
        # an adapter while it is already reaping its worker.
        again = asyncio.create_task(manager.close("session", "companion-control"))
        finish.set()
        await again
        assert not manager.sessions
        with manager._connect() as db:
            assert db.execute("SELECT status FROM voice_query_jobs WHERE task_id=?", (task_id,)).fetchone()[0] == "cancelled"
    asyncio.run(exercise())


def test_running_deadline_waits_for_cleanup_before_publishing_expired(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        cleaning, finish = asyncio.Event(), asyncio.Event()
        async def operation():
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await finish.wait()
        task_id = post(manager, operation, deadline=.01)
        await cleaning.wait()
        value = manager.snapshot("session", "companion-control", task_id)
        assert value["status"] == "running" and value["cancel_requested"]
        finish.set()
        assert (await manager.wait("session", "companion-control", task_id))["status"] == "expired"
        await manager.shutdown()
    asyncio.run(exercise())


def test_session_and_job_capacity_refuse_without_starting_extra_operations(tmp_path):
    async def exercise():
        manager = registry(tmp_path)
        for i in range(7):
            manager.open(str(i), "main")
        with pytest.raises(VoiceError, match="会话过多"):
            manager.open("ninth", "main")
        calls = []
        async def operation():
            calls.append(1)
            return "done"
        for i in range(128):
            post(manager, operation, str(i))
        with pytest.raises(VoiceError, match="数量"):
            post(manager, operation, "129th")
        assert not calls
        await manager.shutdown()
        assert not calls and not manager.sessions
    asyncio.run(exercise())
