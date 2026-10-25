from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core import companion_routes
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunSupervisor


@pytest.fixture
def store(tmp_path):
    return CompanionMessageStore(tmp_path / "runs.db")


def test_host_ingress_stamps_user_and_rejects_forged_source(monkeypatch, store):
    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host-token")
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: store)
    wakeups: list[str] = []
    monkeypatch.setattr(
        companion_routes, "get_companion_b_processor",
        lambda: SimpleNamespace(kick=wakeups.append),
    )
    app = FastAPI()
    app.include_router(companion_routes.router)
    client = TestClient(app)
    body = {
        "conversation_id": "companion:one",
        "content": "先检查日志",
        "idempotency_key": "turn-1",
        "project_id": "project-1",
        "binding_version": 2,
    }
    url = "/internal/companion/messages/user"
    assert client.post(url, json=body).status_code == 403
    headers = {"x-tlb-host-token": "private-host-token"}
    assert client.post(url, json={**body, "sender": "agent_a"}, headers=headers).status_code == 422
    assert client.post(url, json={**body, "origin": "inner_a"}, headers=headers).status_code == 422
    assert client.post(url, json={**body, "channel": "a_b"}, headers=headers).status_code == 422
    assert client.post(url, json={**body, "task_id": "task-1"}, headers=headers).status_code == 422
    assert client.post(url, json={**body, "lane_id": "agent-a"}, headers=headers).status_code == 422
    first = client.post(url, json=body, headers=headers)
    assert first.status_code == 200
    message = first.json()["message"]
    assert (message["sender"], message["recipient"], message["channel"]) == (
        "user", "agent_b", "user_b"
    )
    assert message["project_id"] == "project-1"
    assert message["binding_version"] == 2
    again = client.post(url, json=body, headers=headers)
    assert again.status_code == 200
    assert again.json()["message"]["message_id"] == message["message_id"]
    assert wakeups == ["companion:one", "companion:one"]
    assert client.post(url, json={**body, "content": "另一条"}, headers=headers).status_code == 409
    assert client.get("/internal/companion/messages", params={
        "conversation_id": "companion:one", "thread_id": "companion:one:user-b"
    }).status_code == 403
    page = client.get("/internal/companion/messages", params={
        "conversation_id": "companion:one", "thread_id": "companion:one:user-b"
    }, headers=headers)
    assert [item["message_id"] for item in page.json()["messages"]] == [message["message_id"]]


def test_task_messages_and_cursors_survive_reopen(store):
    task = store.create_task(
        task_id="task-1", conversation_id="companion:one",
        objective="定位失败", success_signal="有可复现证据",
        project_id="project-1", binding_version=1,
    )
    assert task["revision"] == 1
    assert store.create_task(
        task_id="task-1", conversation_id="companion:one",
        objective="定位失败", success_signal="有可复现证据",
        project_id="project-1", binding_version=1,
    )["task_id"] == "task-1"
    sent = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_b", kind="task", content="先读失败日志",
        idempotency_key="b-task-1", expected_revision=1,
    )
    progress = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_a", kind="progress", content="找到失败日志",
        idempotency_key="a-progress-1", expected_revision=1,
    )
    assert (sent["seq"], progress["seq"]) == (1, 2)
    assert sent["thread_id"] == progress["thread_id"] == "companion-task:task-1"
    assert sent["message_id"] != progress["message_id"]
    assert store.consume(thread_id=sent["thread_id"], recipient="agent_a", through_seq=1) == 1
    reopened = CompanionMessageStore(store.db_path)
    assert reopened.unconsumed(thread_id=sent["thread_id"], recipient="agent_a") == []
    assert [m["message_id"] for m in reopened.unconsumed(
        thread_id=sent["thread_id"], recipient="agent_b"
    )] == [progress["message_id"]]
    assert reopened.messages_after("companion:one", thread_id=sent["thread_id"], after_seq=1) == [progress]
    assert reopened.messages_after("companion:other", thread_id=sent["thread_id"]) == []


def test_a_replies_are_read_across_tasks_with_a_conversation_cursor(store):
    for task_id in ("task-1", "task-2"):
        store.create_task(
            task_id=task_id, conversation_id="companion:one", objective=task_id,
            success_signal="有证据", project_id="project-1", binding_version=1,
        )
    store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_b", kind="task", content="请执行", idempotency_key="b-1",
    )
    first = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_a", kind="result", content="第一项结果", idempotency_key="a-1",
    )
    second = store.append_agent(
        conversation_id="companion:one", task_id="task-2", channel="a_b",
        sender="agent_a", kind="result", content="第二项结果", idempotency_key="a-2",
    )
    page = store.a_replies_after("companion:one", limit=1)
    assert [item["message_id"] for item in page] == [first["message_id"]]
    assert [item["message_id"] for item in store.a_replies_after(
        "companion:one", after_cursor=page[0]["conversation_seq"],
    )] == [second["message_id"]]
    assert store.a_replies_after("companion:other") == []


def test_a_reply_route_requires_host_token(monkeypatch, store):
    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host-token")
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: store)
    store.create_task(
        task_id="task-1", conversation_id="companion:one", objective="检查",
        success_signal="有证据", project_id=None, binding_version=None,
    )
    store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_a", kind="result", content="已检查", idempotency_key="a-reply",
    )
    app = FastAPI()
    app.include_router(companion_routes.router)
    client = TestClient(app)
    url = "/internal/companion/messages/a-replies"
    assert client.get(url, params={"conversation_id": "companion:one"}).status_code == 403
    headers = {"x-tlb-host-token": "private-host-token"}
    response = client.get(url, params={"conversation_id": "companion:one"}, headers=headers)
    assert response.status_code == 200
    assert [item["content"] for item in response.json()["messages"]] == ["已检查"]
    assert client.get(url, params={"conversation_id": "companion:other"}, headers=headers).json() == {
        "messages": [],
    }


def test_task_listing_requires_host_and_stays_in_conversation(monkeypatch, store):
    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host-token")
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: store)
    store.create_task(
        task_id="task-1", conversation_id="companion:one",
        objective="检查日志", success_signal="附上日志路径",
        project_id=None, binding_version=None,
    )
    app = FastAPI()
    app.include_router(companion_routes.router)
    client = TestClient(app)
    url = "/internal/companion/tasks"
    assert client.get(url, params={"conversation_id": "companion:one"}).status_code == 403
    headers = {"x-tlb-host-token": "private-host-token"}
    assert [task["task_id"] for task in client.get(
        url, params={"conversation_id": "companion:one"}, headers=headers,
    ).json()["tasks"]] == ["task-1"]
    assert client.get(url, params={
        "conversation_id": "companion:other"
    }, headers=headers).json()["tasks"] == []


def test_host_only_companion_run_trace_is_scoped_to_conversation_and_task(monkeypatch, store):
    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host-token")
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: store)
    supervisor = ChatRunSupervisor(store.db_path)
    monkeypatch.setattr(companion_routes, "get_chat_supervisor", lambda: supervisor)
    store.create_task(task_id="task-1", conversation_id="companion:one", objective="检查",
                      success_signal="有证据", project_id=None, binding_version=None)
    for run_id, conversation_id, lane_kind, lane_id, task_id in (
        ("b-1", "companion:one", "companion_b", "companion:one", None),
        ("a-1", "companion:one", "companion_a", "task-1", "task-1"),
        ("other", "companion:other", "companion_b", "companion:other", None),
    ):
        supervisor._store.create_run(ChatRunRecord(
            run_id=run_id, conversation_id=conversation_id, turn_id="turn", status="completed",
            created_at=1, lane_kind=lane_kind, lane_id=lane_id, task_id=task_id,
        ))
        supervisor._store.append_event(run_id, {"type": "tool_start", "name": "read_file"})
    app = FastAPI()
    app.include_router(companion_routes.router)
    client = TestClient(app)
    headers = {"x-tlb-host-token": "private-host-token"}
    assert client.get("/internal/companion/runs", params={
        "conversation_id": "companion:one", "lane": "b"
    }).status_code == 403
    b_runs = client.get("/internal/companion/runs", params={
        "conversation_id": "companion:one", "lane": "b"
    }, headers=headers).json()["runs"]
    assert [run["run_id"] for run in b_runs] == ["b-1"]
    a_runs = client.get("/internal/companion/runs", params={
        "conversation_id": "companion:one", "lane": "a", "task_id": "task-1"
    }, headers=headers).json()["runs"]
    assert [run["run_id"] for run in a_runs] == ["a-1"]
    assert client.get("/internal/companion/runs", params={
        "conversation_id": "companion:other", "lane": "a", "task_id": "task-1"
    }, headers=headers).status_code == 404
    events = client.get("/internal/companion/runs/a-1/events", params={
        "conversation_id": "companion:one", "after_seq": 0
    }, headers=headers).json()["events"]
    assert [(event["seq"], event["name"]) for event in events] == [(1, "read_file")]
    assert client.get("/internal/companion/runs/a-1/events", params={
        "conversation_id": "companion:other"
    }, headers=headers).status_code == 404


def test_task_control_requires_host_scope_and_persists_pause_resume(monkeypatch, store):
    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host-token")
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: store)
    wakeups = []
    monkeypatch.setattr(companion_routes, "get_companion_a_processor", lambda: SimpleNamespace(kick=wakeups.append))
    store.create_task(task_id="task-1", conversation_id="companion:one", objective="检查",
                      success_signal="有结果", project_id="project-1", binding_version=2)
    app = FastAPI()
    app.include_router(companion_routes.router)
    client = TestClient(app)
    body = {"conversation_id": "companion:one", "task_id": "task-1",
            "project_id": "project-1", "binding_version": 2}
    headers = {"x-tlb-host-token": "private-host-token"}
    assert client.post("/internal/companion/tasks/pause", json=body).status_code == 403
    assert client.post("/internal/companion/tasks/pause", json={**body, "sender": "agent_b"}, headers=headers).status_code == 422
    assert client.post("/internal/companion/tasks/pause", json={**body, "conversation_id": "companion:other"}, headers=headers).status_code == 409
    assert client.post("/internal/companion/tasks/pause", json={**body, "binding_version": 3}, headers=headers).status_code == 409
    paused = client.post("/internal/companion/tasks/pause", json=body, headers=headers)
    assert paused.json()["task"]["status"] == "paused"
    assert CompanionMessageStore(store.db_path).task_for_conversation("companion:one", "task-1")["status"] == "paused"
    resumed = client.post("/internal/companion/tasks/resume", json=body, headers=headers)
    assert resumed.json()["task"]["status"] == "queued"
    assert resumed.json()["task"]["revision"] == 3
    assert wakeups == ["task-1"]


def test_cross_conversation_task_and_bad_routes_rejected(store):
    store.create_task(
        task_id="task-1", conversation_id="companion:one",
        objective="检查", success_signal="有结果", project_id=None, binding_version=None,
    )
    with pytest.raises(ValueError, match="task_scope_mismatch"):
        store.append_agent(
            conversation_id="companion:two", task_id="task-1", channel="a_b",
            sender="agent_a", kind="result", content="伪造", idempotency_key="x",
        )
    with pytest.raises(ValueError, match="invalid_message_route"):
        store.append_agent(
            conversation_id="companion:one", task_id="task-1", channel="user_b",
            sender="agent_a", kind="result", content="伪造", idempotency_key="x",
        )
    with pytest.raises(ValueError, match="companion_conversation_required"):
        store.append_user(
            conversation_id="main:one", content="越界", idempotency_key="x",
            project_id=None, binding_version=None,
        )
    with pytest.raises(ValueError, match="task_scope_mismatch"):
        store.append_user(
            conversation_id="companion:one", content="越界", idempotency_key="x",
            project_id="different", binding_version=1, task_id="task-1",
        )


def test_concurrent_appends_have_unique_order_and_survive_restart(store):
    def append(index: int):
        return store.append_user(
            conversation_id="companion:one", content=f"消息 {index}",
            idempotency_key=f"request-{index}",
            project_id=None, binding_version=None,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        messages = list(pool.map(append, range(24)))
    assert sorted(message["seq"] for message in messages) == list(range(1, 25))
    reopened = CompanionMessageStore(store.db_path)
    thread_id = "companion:one:user-b"
    assert len(reopened.unconsumed(thread_id=thread_id, recipient="agent_b")) == 24
    reopened.consume(thread_id=thread_id, recipient="agent_b", through_seq=24)
    assert CompanionMessageStore(store.db_path).unconsumed(
        thread_id=thread_id, recipient="agent_b"
    ) == []


def test_agent_messages_snapshot_task_scope_and_reject_stale_revision(store):
    store.create_task(
        task_id="task-1", conversation_id="companion:one",
        objective="检查", success_signal="有结果", project_id="project-1", binding_version=3,
    )
    with pytest.raises(ValueError, match="stale_task_revision"):
        store.append_agent(
            conversation_id="companion:one", task_id="task-1", channel="a_b",
            sender="agent_b", kind="task", content="先查日志", idempotency_key="b-1",
            expected_revision=2,
        )
    with pytest.raises(ValueError, match="task_scope_mismatch"):
        store.append_agent(
            conversation_id="companion:one", task_id="task-1", channel="a_b",
            sender="agent_b", kind="task", content="先查日志", idempotency_key="b-1",
            project_id="other-project", binding_version=3,
        )
    message = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_b", kind="task", content="先查日志", idempotency_key="b-1",
        expected_revision=1,
    )
    assert (message["project_id"], message["binding_version"], message["task_revision"]) == (
        "project-1", 3, 1
    )
    reply = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="user_b",
        sender="agent_b", kind="message", content="我正在查日志", idempotency_key="b-1",
        expected_revision=1,
    )
    assert reply["channel"] == "user_b" and reply["message_id"] != message["message_id"]


def test_agent_code_child_processes_do_not_inherit_host_token(monkeypatch, tmp_path):
    from tlb_agent.solver_worker_client import worker_environment
    from tlb_agent.tools.shell_runtime import _shell_environment

    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host-token")
    monkeypatch.delenv("TLB_SOURCE_ROOT", raising=False)
    shell_env, _ = _shell_environment(str(tmp_path))
    assert "TLB_HOST_TOKEN" not in shell_env
    assert "TLB_HOST_TOKEN" not in worker_environment()
