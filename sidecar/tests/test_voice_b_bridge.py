from __future__ import annotations

import asyncio
import json
import uuid
import threading
from types import SimpleNamespace

import pytest

from tlb_agent.core import host_client, companion_routes
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.voice.b_bridge import VoiceBBridge
from tlb_agent.voice.models import DialogueRequest, VoiceError
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.core.settings import AgentSettings


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    store = CompanionMessageStore(tmp_path / "companion.db")
    bridge = VoiceBBridge(tmp_path / "voice.db", store)
    posts = []
    def post(path, payload, **kwargs):
        assert path == "/companion/voice/messages"
        assert set(payload) == {"conversation_id", "request_id", "content", "project_id"}
        posts.append(payload)
        return {"message": store.append_user(conversation_id=payload["conversation_id"],
            content=payload["content"], idempotency_key=payload["request_id"],
            project_id=payload["project_id"], binding_version=1 if payload["project_id"] else None)}
    monkeypatch.setattr(host_client, "_post", post)
    bridge.posts = posts
    return bridge


def request(turn="turn", session="session"):
    return SimpleNamespace(session_id=session, request_id=turn)


async def delegate(bridge, turn="turn", objective="检查失败日志", project="p1"):
    return await bridge.invoke("b_delegate", {"objective": objective, "project_id": project}, request(turn), lambda: None)


def test_unmatched_spoken_project_name_returns_separate_real_candidates(bridge, monkeypatch):
    queries = []
    def discover(**kwargs):
        queries.append(kwargs)
        if kwargs['query']:
            return {'projects': [], 'total': 0, 'nextOffset': None, 'untrustedProjectData': True}
        return {'projects': [{'id': 'p1', 'title': 'Trilobite'}, {'id': 'p2', 'title': 'Travel Planner'}],
                'total': 7, 'nextOffset': 5, 'untrustedProjectData': True}
    monkeypatch.setattr(host_client, 'list_project_discoveries', discover)
    data = asyncio.run(bridge.invoke('list_projects', {'query': 'travel bite', 'offset': 0}, request(), lambda: None))
    assert data['projects'] == [] and data['total'] == 0
    assert [p['id'] for p in data['candidate_projects']] == ['p1', 'p2']
    assert data['candidate_next_offset'] == 5 and data['candidate_total'] == 7
    assert data['requires_clarification'] and data['heard_query'] == 'travel bite'
    assert len(queries) == 2 and not bridge.posts


@pytest.mark.parametrize('query,offset,projects', [('Trilobite', 0, [{'id': 'p1', 'title': 'Trilobite'}]),
                                               ('', 0, []), ('Trilobite', 5, [])])
def test_project_candidate_fallback_does_not_rewrite_matches_or_pagination(bridge, monkeypatch, query, offset, projects):
    queries = []
    def discover(**kwargs):
        queries.append(kwargs)
        return {'projects': projects, 'total': len(projects), 'nextOffset': None}
    monkeypatch.setattr(host_client, 'list_project_discoveries', discover)
    data = asyncio.run(bridge.invoke('list_projects', {'query': query, 'offset': offset}, request(), lambda: None))
    assert data['projects'] == projects and 'candidate_projects' not in data and len(queries) == 1


def task(bridge, handle, suffix="one"):
    row = bridge.delegation(handle)
    return bridge.store.create_task(task_id=f"companion-task:{suffix}", conversation_id=row["conversation_id"],
        objective="读取失败日志", success_signal="找出原因", project_id=row["project_id"], binding_version=1)


def public_reply(bridge, handle, text="检查完成，日志显示配置缺失。", task_id=None):
    row = bridge.delegation(handle)
    return bridge.store.append_agent(conversation_id=row["conversation_id"], task_id=task_id,
        sender="agent_b", channel="user_b", kind="reply", content=text,
        idempotency_key=f"reply:{uuid.uuid5(uuid.NAMESPACE_URL, text)}", expected_revision=1 if task_id else None)


def test_delegate_durable_idempotent_pending_mapping_and_no_chat_pollution(bridge):
    async def run():
        first = await delegate(bridge)
        again = await delegate(bridge)
        assert first["handle"] == again["handle"]
        assert len(bridge.posts) == 1
        assert bridge.posts[0]["content"] == "检查失败日志"
        conversation = bridge.delegation(first["handle"])["conversation_id"]
        assert conversation.startswith("companion:b:voice:") and "goal" not in conversation
        before = bridge.status(first["handle"])["delegations"][0]
        assert before["tasks"] == [] and before["operations"][0]["status"] == "accepted"
        created = task(bridge, first["handle"])
        after = bridge.status(first["handle"])["delegations"][0]
        assert after["tasks"][0]["task_id"] == created["task_id"]
        assert after["tasks"][0]["revision"] == 1
        # A fresh foreground turn still does not duplicate the live task.
        repeated = await delegate(bridge, "new-turn")
        assert repeated["status"] == "already_submitted" and len(bridge.posts) == 1
        bridge.close("session")
        reopened = VoiceBBridge(bridge.path, bridge.store)
        assert reopened.status()["delegations"][0]["tasks"][0]["status"] == "queued"
        assert reopened.events("session2") == []
    asyncio.run(run())


def test_submission_survives_reply_cancellation_and_lost_receipt_reconciles(bridge, monkeypatch):
    original = host_client._post
    entered, release = threading.Event(), threading.Event()
    def slow(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(3)
        raise TimeoutError("lost Host receipt")
    monkeypatch.setattr(host_client, "_post", slow)
    async def run():
        pending = asyncio.create_task(delegate(bridge))
        await asyncio.to_thread(entered.wait, 3)
        pending.cancel()
        await asyncio.sleep(.01)
        assert not pending.done()  # ingress still owns the real bounded I/O
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        row = bridge.status()["delegations"][0]
        assert row["operations"][0]["status"] == "accepted"
        assert len(bridge.posts) == 1
        result = await delegate(bridge, "after-interrupt")
        assert result["handle"] == row["handle"] and len(bridge.posts) == 1
    asyncio.run(run())


def test_old_turn_cannot_start_dispatch(bridge):
    def stale():
        raise VoiceError("turn_stale", "旧轮次")
    async def run():
        with pytest.raises(VoiceError):
            await bridge.invoke("b_delegate", {"objective": "不能提交", "project_id": "p1"}, request(), stale)
        assert bridge.status()["delegations"] == [] and not bridge.posts
    asyncio.run(run())


def test_notifications_only_public_current_unheard_and_no_restart_replay(bridge):
    async def run():
        receipt = await delegate(bridge)
        handle = receipt["handle"]
        t = task(bridge, handle)
        # Raw A tools/progress never enter voice notices.
        bridge.store.append_agent(conversation_id=t["conversation_id"], task_id=t["task_id"],
            channel="a_b", sender="agent_a", kind="progress", content="PRIVATE TOOL OUTPUT",
            idempotency_key="a", expected_revision=1)
        assert bridge.events("session") == []
        reply = public_reply(bridge, handle, task_id=t["task_id"])
        notices = bridge.events("session")
        assert len(notices) == 1 and notices[0]["notification_id"] == reply["message_id"]
        assert bridge.events("other-session") == []
        assert "PRIVATE" not in json.dumps(bridge.status())
        # Fetching/starting a notification is not playback acknowledgement.
        assert bridge.notification("session", reply["message_id"]).startswith("B有更新")
        assert bridge.events("session") == notices
        bridge.ack("session", reply["message_id"])
        assert bridge.events("session") == []
        bridge.close("session")
        bridge.subscribe("new-session", handle)
        assert bridge.events("new-session") == []
    asyncio.run(run())


def test_pause_or_new_revision_invalidates_unheard_results(bridge):
    async def run():
        handle = (await delegate(bridge))["handle"]
        t = task(bridge, handle)
        public_reply(bridge, handle, task_id=t["task_id"])
        assert bridge.events("session")
        bridge.store.pause_task(t["conversation_id"], t["task_id"], expected_revision=1)
        assert bridge.events("session") == []
    asyncio.run(run())


def test_user_controls_reuse_native_scope_revision_and_pause_semantics(bridge, monkeypatch):
    monkeypatch.setenv("TLB_HOST_TOKEN", "test-host")
    monkeypatch.setattr(companion_routes, "get_companion_message_store", lambda: bridge.store)
    monkeypatch.setattr(companion_routes, "get_chat_supervisor", lambda: SimpleNamespace(companion_runs=lambda *a: []))
    wakes = []
    monkeypatch.setattr(companion_routes, "get_companion_a_processor", lambda: SimpleNamespace(kick=wakes.append))
    monkeypatch.setattr(companion_routes, "get_companion_b_processor", lambda: SimpleNamespace(kick=wakes.append))
    monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {"binding": {"projectId": "p1", "bindingVersion": 1}})
    async def run():
        handle = (await delegate(bridge))["handle"]
        t = task(bridge, handle)
        args = {"handle": handle, "task_id": t["task_id"], "expected_revision": 1, "action": "pause"}
        paused = await bridge.invoke("b_task_control", args, request("pause"), lambda: None)
        assert paused["receipt"]["task"]["status"] == "paused"
        current = bridge.store.task_for_conversation(t["conversation_id"], t["task_id"])
        assert current["revision"] == 2
        stale = await bridge.invoke("b_task_control", {**args, "action": "resume"}, request("stale"), lambda: None)
        assert stale["status"] == "rejected" and stale["refresh_required"]
        assert not wakes
        resumed = await bridge.invoke("b_task_control", {**args, "action": "resume", "expected_revision": 2}, request("resume"), lambda: None)
        assert resumed["ok"] and len(wakes) == 1
        # Another conversation/task cannot be controlled through this handle.
        bridge.store.create_task(task_id="companion-task:other", conversation_id="companion:b:other", objective="隔离", success_signal="隔离", project_id="p1", binding_version=1)
        denied = await bridge.invoke("b_task_control", {**args, "task_id": "companion-task:other"}, request("wrong"), lambda: None)
        assert denied["status"] == "rejected"
    asyncio.run(run())


def test_followup_is_user_summary_in_same_conversation_not_forged_b_message(bridge):
    async def run():
        handle = (await delegate(bridge))["handle"]
        result = await bridge.invoke("b_followup", {"handle": handle, "instruction": "只检查，不修改文件"}, request("followup"), lambda: None)
        message = result["receipt"]["message"]
        assert message["sender"] == "user" and message["recipient"] == "agent_b"
        assert "只检查，不修改文件" in message["content"]
        assert message["conversation_id"] == bridge.delegation(handle)["conversation_id"]
        assert bridge.status(handle)["delegations"][0]["tasks"] == []
    asyncio.run(run())


def test_b_jobs_integrate_query_lifecycle_but_close_does_not_cancel_b(tmp_path, bridge):
    async def run():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        service._b_bridge = bridge
        service.tool_tasks.open("session", "companion-control")
        service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
        req = DialogueRequest(request_id="turn", window_id="companion-control", session_id="session", turn_revision=1,
                              messages=[{"role": "user", "content": "让B检查日志"}])
        tools = VoiceReadTools(req, service)
        result = await tools.invoke("b_delegate", {"objective": "检查日志", "project_id": "p1"}, "call")
        assert result["status"] == "succeeded"
        handle = json.loads(result["result"])["handle"]
        t = task(bridge, handle)
        cancelled = await tools.invoke("cancel_query", {"tool_task_id": result["tool_task_id"]}, "cancel")
        assert not cancelled["cancel_supported"]
        await service.close_session("session", "companion-control")
        assert bridge.store.task_for_conversation(t["conversation_id"], t["task_id"])["status"] == "queued"
        assert bridge.events("session") == []
        await service.shutdown()
    asyncio.run(run())


def test_public_reply_pagination_keeps_message_identity_when_new_reports_arrive(bridge):
    async def run():
        handle = (await delegate(bridge))["handle"]
        first = public_reply(bridge, handle, "旧报告" * 300)
        page = bridge.status(handle)["delegations"][0]["public_replies"][0]
        assert page["next_reply_offset"] == 350
        public_reply(bridge, handle, "另一份新报告")
        next_page = bridge.status(handle, reply_offset=350, reply_message_id=first["message_id"])["delegations"][0]["public_replies"][0]
        assert next_page["message_id"] == first["message_id"]
        assert page["content"] + next_page["content"] == first["content"][:700]
        assert len(json.dumps(bridge.status(), ensure_ascii=False).encode()) < 16384
    asyncio.run(run())



def test_delegate_requires_project_for_repository_work(bridge):
    """REQ-162：需要项目作用域的任务不能无项目派出去，改由 A 先选定项目。"""

    async def run():
        with pytest.raises(VoiceError) as error:
            await bridge.invoke(
                "b_delegate",
                {"objective": "读取仓库源码，定位 snn 自主执行的残留调用点并删除", "project_id": ""},
                request("turn-repo"), lambda: None,
            )
        assert error.value.code == "b_project_required"

    asyncio.run(run())
    # 被拒的委托不落账：A 需要先 list_projects 再重新委托。
    with bridge.connect() as db:
        assert db.execute("SELECT * FROM delegations").fetchall() == []


def test_delegate_allows_absolute_path_artifact_without_project(bridge):
    """新建绝对路径产物的任务不需要绑定项目，直接派给 B。"""

    async def run():
        result = await delegate(
            bridge, turn="turn-file", project="",
            objective="在 /Users/wuguirong/whack-a-mole.html 创建一个单文件 HTML 打地鼠小游戏。"
                      "验收标准：写完后确认文件确实存在并可读，回报绝对路径。",
        )
        assert result["ok"] is True

    asyncio.run(run())
    assert [payload["project_id"] for payload in bridge.posts] == [None]
