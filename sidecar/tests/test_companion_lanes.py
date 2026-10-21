from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

import pytest

from tlb_agent.core import host_client
from tlb_agent.core import companion_messages
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatRequest
from tlb_agent.tools.project_tools import bind_companion_task_scope, resolve_scope_for_session
from tlb_agent.core.companion_desires import HOME_CONVERSATION_ID


def request(run_id: str, turn_id: str, project_id: str | None = "project-1"):
    return SimpleNamespace(
        run_id=run_id, turn_id=turn_id,
        session_id="companion:one", project_id=project_id,
    )


def setup_scope(monkeypatch, store: CompanionMessageStore):
    calls: list[str] = []

    def trusted_scope(conversation_id: str):
        calls.append(conversation_id)
        return {"binding": {"projectId": "project-1", "bindingVersion": 2}}

    monkeypatch.setattr(host_client, "get_companion_project_scope", trusted_scope)
    monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
    return calls


def test_global_a_lane_uses_host_issued_task_project_independent_of_b(monkeypatch, tmp_path):
    async def exercise():
        chat_admission.reset()
        store = CompanionMessageStore(tmp_path / "runs.db")
        task_id = "companion-task:scope-test"
        store.create_task(task_id=task_id, conversation_id=HOME_CONVERSATION_ID,
                          objective="调查", success_signal="有证据",
                          project_id="project-2", binding_version=1)
        monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
        monkeypatch.setattr(host_client, "get_companion_project_scope",
                            lambda _: {"binding": None})
        monkeypatch.setattr(host_client, "get_companion_task_scope",
                            lambda task, conversation: {
                                "taskId": task, "conversationId": conversation,
                                "projectId": "project-2", "version": 1,
                                "scopeSessionId": f"companion-scope:{task}",
                            })
        calls = []

        def scope(session_id):
            calls.append(session_id)
            return {"binding": {"projectId": "project-2", "vaultId": "project-2",
                                "bindingVersion": 1}}

        monkeypatch.setattr(host_client, "get_conversation_project_scope", scope)

        async def runner(req):
            assert req.session_id == HOME_CONVERSATION_ID
            assert req.project_id == "project-2"
            assert req._project_scope_session_id == f"companion-scope:{task_id}"
            with bind_companion_task_scope(req.session_id, req._project_scope_session_id):
                resolved = resolve_scope_for_session(req.session_id)
                assert resolved.session_id == req._project_scope_session_id
                assert resolved.binding.project_id == "project-2"
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(store.db_path, runner)
        req = SimpleNamespace(run_id="a-global", turn_id="t-global",
                              session_id=HOME_CONVERSATION_ID, project_id="project-2")
        result = await supervisor.start_companion_lane(
            req, role="a", task_id=task_id, expected_scope=("project-2", 1), provider="openai")
        assert result.kind == "started"
        assert (await supervisor.wait_for_run("a-global")).status == "completed"
        assert calls == [f"companion-scope:{task_id}"]

    asyncio.run(exercise())


def test_global_a_lane_rejects_revoked_project_grant(monkeypatch, tmp_path):
    async def exercise():
        store = CompanionMessageStore(tmp_path / "runs.db")
        task_id = "companion-task:revoked"
        store.create_task(task_id=task_id, conversation_id=HOME_CONVERSATION_ID,
                          objective="调查", success_signal="有证据",
                          project_id="project-2", binding_version=1)
        monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
        monkeypatch.setattr(host_client, "get_companion_project_scope",
                            lambda _: {"binding": None})
        monkeypatch.setattr(host_client, "get_companion_task_scope",
                            lambda *_: (_ for _ in ()).throw(RuntimeError("task_project_moved")))
        supervisor = ChatRunSupervisor(store.db_path)
        req = SimpleNamespace(run_id="a-revoked", turn_id="t-revoked",
                              session_id=HOME_CONVERSATION_ID, project_id="project-2")
        with pytest.raises(ValueError, match="task_scope_mismatch"):
            await supervisor.start_companion_lane(
                req, role="a", task_id=task_id, expected_scope=("project-2", 1), provider="openai")

    asyncio.run(exercise())


def test_a_and_b_lanes_overlap_without_changing_parent_scope(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store = CompanionMessageStore(tmp_path / "runs.db")
        store.create_task(
            task_id="task-1", conversation_id="companion:one",
            objective="检查项目", success_signal="有证据",
            project_id="project-1", binding_version=2,
        )
        scope_calls = setup_scope(monkeypatch, store)
        tool_scope_calls: list[str] = []

        def tool_scope(conversation_id: str):
            tool_scope_calls.append(conversation_id)
            return {"binding": {
                "vaultId": "vault-1", "projectId": "project-1", "bindingVersion": 2,
            }}

        monkeypatch.setattr(host_client, "get_conversation_project_scope", tool_scope)
        seen: list[tuple[str, str, str | None, list[str] | None]] = []

        async def waiting_runner(req):
            seen.append((getattr(req, "origin", "user"), req.session_id, req.project_id, getattr(req, "tool_allowlist", None)))
            if getattr(req, "origin", "") == "inner_a":
                resolved = resolve_scope_for_session(req.session_id)
                assert resolved.binding.project_id == "project-1"
            await asyncio.Event().wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(store.db_path, waiting_runner)
        a_req = request("a-1", "same-turn")
        b_req = request("b-1", "same-turn")
        a_req.origin = "user"
        b_req.origin = "inner_a"
        a = await supervisor.start_companion_lane(
            a_req, role="a", task_id="task-1", provider="openai",
        )
        b = await supervisor.start_companion_lane(b_req, role="b", provider="openai")
        assert a.kind == b.kind == "started"
        assert (a.run.lane_kind, a.run.lane_id, a.run.task_id) == (
            "companion_a", "task-1", "task-1"
        )
        assert (b.run.lane_kind, b.run.lane_id, b.run.task_id) == (
            "companion_b", "companion:one", None
        )
        retry = await supervisor.start_companion_lane(
            request("a-retry", "same-turn"), role="a", task_id="task-1", provider="openai"
        )
        assert retry.kind == "duplicate" and retry.run.run_id == "a-1"
        assert (await supervisor.start_companion_lane(
            request("a-2", "next-a"), role="a", task_id="task-1", provider="openai"
        )).kind == "busy"
        assert (await supervisor.start_companion_lane(
            request("b-2", "next-b"), role="b", provider="openai"
        )).kind == "busy"
        user_message = store.append_user(
            conversation_id="companion:one", content="进展如何？", idempotency_key="user-1",
            project_id="project-1", binding_version=2,
        )
        assert user_message["recipient"] == "agent_b"

        normal = await supervisor.start(request("chat-1", "same-turn"), provider="openai")
        assert normal.kind == "started"
        assert (await supervisor.start(request("chat-2", "next-chat"), provider="openai")).kind == "busy"
        await asyncio.sleep(0.02)
        assert ("inner_a", "companion:one", "project-1", None) in seen
        assert ("inner_b", "companion:one", "project-1", None) in seen
        assert tool_scope_calls == ["companion:one"]
        assert scope_calls == ["companion:one"] * 5
        for run_id in ("a-1", "b-1", "chat-1"):
            assert await supervisor.cancel(run_id)
        await asyncio.sleep(0.02)
        assert chat_admission.snapshot() == []

    asyncio.run(exercise())


def test_lane_rejects_changed_task_binding_and_spoofed_project(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store = CompanionMessageStore(tmp_path / "runs.db")
        store.create_task(
            task_id="task-1", conversation_id="companion:one",
            objective="检查项目", success_signal="有证据",
            project_id="project-1", binding_version=2,
        )
        setup_scope(monkeypatch, store)
        supervisor = ChatRunSupervisor(store.db_path)
        with pytest.raises(ValueError, match="task_scope_mismatch"):
            await supervisor.start_companion_lane(
                request("wrong-project", "t1", "other"), role="b", provider="openai"
            )
        with pytest.raises(ValueError, match="task_scope_mismatch"):
            await supervisor.start_companion_lane(
                request("stale-b", "t1b"), role="b", expected_scope=("project-1", 1),
                provider="openai",
            )
        with pytest.raises(ValueError, match="task_scope_mismatch"):
            await supervisor.start_companion_lane(
                request("wrong-task", "t2"), role="a", task_id="task-other", provider="openai"
            )
        monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {
            "binding": {"projectId": "project-1", "bindingVersion": 3}
        })
        with pytest.raises(ValueError, match="task_scope_mismatch"):
            await supervisor.start_companion_lane(
                request("stale-task", "t3"), role="a", task_id="task-1", provider="openai"
            )
        with pytest.raises(ValueError, match="companion_conversation_required"):
            await supervisor.start_companion_lane(
                SimpleNamespace(run_id="main", turn_id="t4", session_id="main:one"),
                role="b", provider="openai",
            )
        monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {})
        with pytest.raises(ValueError, match="invalid_companion_scope"):
            await supervisor.start_companion_lane(
                request("bad-scope", "t5"), role="b", provider="openai"
            )

    asyncio.run(exercise())


def test_companion_lanes_still_share_provider_capacity(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store = CompanionMessageStore(tmp_path / "runs.db")
        store.create_task(
            task_id="task-1", conversation_id="companion:one",
            objective="检查项目", success_signal="有证据",
            project_id="project-1", binding_version=2,
        )
        setup_scope(monkeypatch, store)
        started = asyncio.Event()

        async def waiting_runner(req):
            if req.origin == "inner_b":
                started.set()
            await asyncio.Event().wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(store.db_path, waiting_runner)
        a = await supervisor.start_companion_lane(
            request("a-1", "t-a"), role="a", task_id="task-1",
            provider="ollama", base_url="http://127.0.0.1:11434",
        )
        b = await supervisor.start_companion_lane(
            request("b-1", "t-b"), role="b",
            provider="ollama", base_url="http://127.0.0.1:11434",
        )
        assert (a.run.status, b.run.status) == ("running", "queued")
        assert store.append_user(
            conversation_id="companion:one", content="进度？", idempotency_key="user-1",
            project_id="project-1", binding_version=2,
        )["seq"] == 1
        await asyncio.sleep(0.02)
        assert await supervisor.cancel("a-1")
        await asyncio.wait_for(started.wait(), timeout=1)
        assert supervisor.get_run("b-1").status == "running"
        assert await supervisor.cancel("b-1")
        await asyncio.sleep(0.02)
        assert chat_admission.snapshot() == []

    asyncio.run(exercise())


def test_legacy_chat_run_rows_gain_default_chat_lane(tmp_path):
    db_path = tmp_path / "runs.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE chat_runs (run_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, "
            "turn_id TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, created_at REAL NOT NULL, "
            "started_at REAL, finished_at REAL, last_event_seq INTEGER NOT NULL DEFAULT 0, "
            "cancel_requested INTEGER NOT NULL DEFAULT 0, error TEXT)"
        )
        conn.execute(
            "INSERT INTO chat_runs(run_id, conversation_id, turn_id, status, created_at) "
            "VALUES ('old', 'main:one', 'turn-1', 'completed', 1)"
        )
    supervisor = ChatRunSupervisor(db_path)
    record = supervisor.get_run("old")
    assert (record.lane_kind, record.lane_id, record.task_id) == (
        "chat", "main:one", None
    )


def test_failed_run_write_releases_lane_for_retry(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store = CompanionMessageStore(tmp_path / "runs.db")
        setup_scope(monkeypatch, store)

        async def completed_runner(_req):
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(store.db_path, completed_runner)
        original_create = supervisor._store.create_run

        def fail_write(_record):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(supervisor._store, "create_run", fail_write)
        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            await supervisor.start_companion_lane(
                request("b-failed", "t1"), role="b", provider="openai"
            )
        assert chat_admission.snapshot() == []
        monkeypatch.setattr(supervisor._store, "create_run", original_create)
        retry = await supervisor.start_companion_lane(
            request("b-retry", "t1"), role="b", provider="openai"
        )
        assert retry.kind == "started"
        await asyncio.sleep(0.02)
        assert supervisor.get_run("b-retry").status == "completed"

    asyncio.run(exercise())


def test_a_and_b_apply_host_conversation_inference_settings(tmp_path, monkeypatch):
    async def exercise():
        chat_admission.reset()
        store = CompanionMessageStore(tmp_path / "runs.db")
        store.create_task(
            task_id="task-1", conversation_id="companion:one",
            objective="检查项目", success_signal="有证据",
            project_id="project-1", binding_version=2,
        )
        setup_scope(monkeypatch, store)
        seen = []

        async def configured_llm(req):
            config = {
                "provider": "openai", "model": "chosen-model", "baseUrl": "",
                "reasoningEffort": "high", "maxOutputTokens": 2048,
                "temperature": 0.4,
            }
            req._run_llm_config = config
            return config

        async def capture_runner(req):
            seen.append((req.origin, req._run_llm_config["model"], req.inference.model_dump()))
            yield {"type": "done"}

        monkeypatch.setattr(
            "tlb_agent.core.chat_run_supervisor.prepare_run_llm", configured_llm,
        )
        supervisor = ChatRunSupervisor(store.db_path, capture_runner)
        for role, task_id in (("b", None), ("a", "task-1")):
            req = ChatRequest(
                messages=[{"role": "user", "content": "检查项目"}],
                session_id="companion:one", turn_id=f"turn-{role}",
            )
            result = await supervisor.start_companion_lane(
                req, role=role, task_id=task_id, provider="openai",
            )
            assert result.kind == "started"
            await asyncio.sleep(0.02)

        assert [item[0] for item in seen] == ["inner_b", "inner_a"]
        assert all(item[1] == "chosen-model" for item in seen)
        assert all(item[2]["reasoning_effort"] == "high" for item in seen)
        assert all(item[2]["max_output_tokens"] == 2048 for item in seen)
        assert all(item[2]["temperature"] == 0.4 for item in seen)

    asyncio.run(exercise())
