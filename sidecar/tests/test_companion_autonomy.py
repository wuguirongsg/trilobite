import asyncio
import time

import pytest

from tlb_agent.core import companion_autonomy
from tlb_agent.core.companion_autonomy import AutonomyDecision, CompanionAutonomyController, DesireProposal
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.models import ChatMessage, ChatRequest


def test_satisfied_decision_requires_evidence_reference():
    with pytest.raises(ValueError, match="completion_evidence_required"):
        AutonomyDecision(action="satisfied", reason="完成", public_update="已完成", tension=0)


def test_desire_is_durable_and_user_pause_wins_over_inflight_cycle(tmp_path):
    path = tmp_path / "runs.db"
    store = CompanionDesireStore(path)
    assert store.state()["status"] == "no_goal"
    formed = store.form(
        statement="弄清未完成任务的阻碍", why_now="项目任务仍未完成",
        success_signal="有文件和运行结果支持的结论", tension=0.7,
        evidence=[{"evidence_id": "task:one", "kind": "bound_task"}],
        observation_hash="evidence-v1",
    )
    assert formed["status"] == "active"
    running = store.begin_cycle()
    assert running["cycle_no"] == 1
    assert store.control("pause")["status"] == "paused"
    assert store.state()["enabled"] is False
    finished = store.finish_cycle(
        desire_id=formed["desire_id"], status="active", tension=0.4,
        reason="再看一次", next_wake_at=time.time() + 60,
    )
    assert finished["status"] == "paused"
    assert finished["pause_reason"] == "用户停止"
    assert CompanionDesireStore(path).state()["desire_id"] == formed["desire_id"]
    resumed = store.control("resume")
    assert resumed["status"] == "active"
    assert resumed["enabled"] is True
    assert store.begin_cycle()["cycle_no"] == 2


def test_restart_pauses_uncertain_cycle_without_replay(tmp_path):
    store = CompanionDesireStore(tmp_path / "runs.db")
    formed = store.form(
        statement="核对状态", why_now="有未完成状态", success_signal="状态已核对",
        tension=0.5, evidence=[{"evidence_id": "project:one"}], observation_hash="v1",
    )
    store.begin_cycle()
    reopened = CompanionDesireStore(store.db_path)
    reopened.recover_running()
    assert reopened.state()["status"] == "paused"
    assert reopened.state()["desire_id"] == formed["desire_id"]
    assert reopened.begin_cycle() is None
    reopened.recover_running()
    assert len([event for event in reopened.events() if event["kind"] == "interrupted"]) == 1


def test_a_result_wakes_only_matching_waiting_desire(tmp_path):
    store = CompanionDesireStore(tmp_path / "runs.db")
    formed = store.form(
        statement="核对状态", why_now="有未完成状态", success_signal="状态已核对",
        tension=0.5, evidence=[{"evidence_id": "project:one"}], observation_hash="v1",
    )
    store.begin_cycle()
    store.finish_cycle(
        desire_id=formed["desire_id"], status="paused", tension=0.4,
        reason="等待 A 回报", next_wake_at=None, waiting_task_id="task-1",
    )
    assert store.wake_after_a("task-2", "completed")["status"] == "paused"
    assert store.wake_after_a("task-1", "running")["status"] == "paused"
    assert store.wake_after_a("task-1", "completed")["status"] == "active"


def test_switch_off_while_waiting_a_does_not_duplicate_task(tmp_path):
    store = CompanionDesireStore(tmp_path / "runs.db")
    formed = store.form(statement="调查", why_now="有未完成任务", success_signal="报告",
                        tension=0.6, evidence=[{"evidence_id": "project:one"}],
                        observation_hash="v1")
    store.begin_cycle()
    store.finish_cycle(desire_id=formed["desire_id"], status="paused", tension=0.6,
                       reason="等待 A 回报", next_wake_at=None, waiting_task_id="task-1")
    stopped = store.control("pause")
    assert stopped["enabled"] is False
    assert store.wake_after_a("task-1", "completed")["status"] == "paused"
    assert store.control("resume")["status"] == "paused"
    assert store.state()["enabled"] is True
    assert store.state()["waiting_task_id"] == "task-1"
    store.wake_after_a("task-1", "completed")
    assert store.state()["status"] == "active"
    assert store.state()["waiting_task_id"] is None


def test_switch_can_stop_before_a_desire_exists_and_survive_restart(tmp_path):
    path = tmp_path / "runs.db"
    store = CompanionDesireStore(path)
    stopped = store.control("pause")
    assert stopped["enabled"] is False
    assert stopped["status"] == "no_goal"
    assert CompanionDesireStore(path).state()["enabled"] is False
    assert store.control("resume")["enabled"] is True


def test_legacy_user_pause_migrates_to_stopped_switch(tmp_path):
    import sqlite3

    path = tmp_path / "runs.db"
    store = CompanionDesireStore(path)
    store.form(statement="调查", why_now="有依据", success_signal="报告",
               tension=0.5, evidence=[{"evidence_id": "project:one"}], observation_hash="v1")
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE companion_desire_state SET status='paused', pause_reason='用户暂停'")
        conn.execute("ALTER TABLE companion_desire_state DROP COLUMN enabled")
    reopened = CompanionDesireStore(path)
    assert reopened.state()["enabled"] is False
    assert reopened.state()["pause_reason"] == "用户停止"


def test_blocked_a_task_releases_wait_for_new_evidence(tmp_path):
    store = CompanionDesireStore(tmp_path / "runs.db")
    formed = store.form(statement="调查", why_now="有未完成任务", success_signal="报告",
                        tension=0.6, evidence=[{"evidence_id": "project:one"}],
                        observation_hash="v1")
    store.begin_cycle()
    store.finish_cycle(desire_id=formed["desire_id"], status="paused", tension=0.6,
                       reason="等待 A 回报", next_wake_at=None, waiting_task_id="task-1")
    blocked = store.note_a_blocked("task-1")
    assert blocked["status"] == "paused"
    assert blocked["waiting_task_id"] is None
    assert store.wake_for_new_evidence("v2", [{"evidence_id": "binding:one"}])["status"] == "active"


def test_new_evidence_wakes_non_user_pause_but_not_manual_pause(tmp_path):
    store = CompanionDesireStore(tmp_path / "runs.db")
    formed = store.form(
        statement="核对状态", why_now="有未完成状态", success_signal="状态已核对",
        tension=0.5, evidence=[{"evidence_id": "project:one"}], observation_hash="v1",
    )
    store.begin_cycle()
    store.finish_cycle(desire_id=formed["desire_id"], status="paused", tension=0.5,
                       reason="等待新证据", next_wake_at=None)
    assert store.wake_for_new_evidence("v1", [])["status"] == "paused"
    assert store.wake_for_new_evidence("v2", [{"evidence_id": "project:two"}])["status"] == "active"
    assert store.state()["observation_hash"] == "v2"
    store.control("pause")
    assert store.wake_for_new_evidence("v3", [])["status"] == "paused"


def test_formation_needs_real_environment_evidence(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(desires, messages)

    async def observe():
        return ([{"evidence_id": "project:one", "kind": "project_summary", "title": "One",
                  "goal": "核对未完成任务"}],
                "hash-one", (None, None))

    async def bogus(*_args):
        return DesireProposal(
            action="form", statement="调查", why_now="有项目", success_signal="有结论",
            evidence_ids=["project:nonexistent"],
        )

    monkeypatch.setattr(controller, "_observe", observe)
    monkeypatch.setattr(companion_autonomy, "_structured", bogus)
    asyncio.run(controller.tick())
    assert desires.state()["status"] == "no_goal"
    assert desires.state()["desire_id"] is None
    assert messages.messages_after(HOME_CONVERSATION_ID,
                                   thread_id=f"{HOME_CONVERSATION_ID}:user-b") == []


def test_global_home_observes_project_pages_without_binding(monkeypatch, tmp_path):
    controller = CompanionAutonomyController(
        CompanionDesireStore(tmp_path / "runs.db"),
        CompanionMessageStore(tmp_path / "runs.db"),
    )
    monkeypatch.setattr(companion_autonomy.host_client, "ensure_companion_home", lambda: {})
    monkeypatch.setattr(companion_autonomy.host_client, "get_companion_project_scope",
                        lambda _id: {"binding": None})
    offsets = []

    def discoveries(*, limit, offset):
        offsets.append((limit, offset))
        return {"projects": [{"id": "one" if offset == 0 else "two",
                               "title": "One" if offset == 0 else "Two",
                               "goal": "待核对目标"}],
                "total": 2, "nextOffset": 1 if offset == 0 else None}

    monkeypatch.setattr(companion_autonomy.host_client, "list_project_discoveries", discoveries)
    evidence, _, scope = asyncio.run(controller._observe())
    assert offsets == [(50, 0), (50, 1)]
    assert [item["evidence_id"] for item in evidence] == ["project:one", "project:two"]
    assert scope == (None, None)


def test_workspace_change_does_not_revive_legacy_automatically_generated_root(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    controller = CompanionAutonomyController(desires, CompanionMessageStore(path))
    available = False
    monkeypatch.setattr(companion_autonomy.host_client, "ensure_companion_home", lambda: {})
    monkeypatch.setattr(companion_autonomy.host_client, "get_companion_project_scope",
                        lambda _id: {"binding": None})

    def discoveries(*, limit, offset):
        return {"projects": [{"id": "one", "title": "One", "workspaceAvailable": available}],
                "total": 1, "nextOffset": None}

    monkeypatch.setattr(companion_autonomy.host_client, "list_project_discoveries", discoveries)
    first_evidence, first_hash, _ = asyncio.run(controller._observe())
    formed = desires.form(statement="核对项目", why_now="项目状态待核", success_signal="有验证结果",
                          tension=0.5, evidence=first_evidence, observation_hash=first_hash)
    desires.begin_cycle()
    desires.finish_cycle(desire_id=formed["desire_id"], status="paused", tension=0.5,
                         reason="A 任务项目作用域签发失败", next_wake_at=None)
    available = True
    cycles = []

    async def cycle(scope):
        cycles.append(scope)

    monkeypatch.setattr(controller, "_cycle", cycle)
    asyncio.run(controller.tick())
    assert cycles == []
    assert desires.state()["status"] == "paused"
    assert controller.goal_runtime.store.snapshot()["goals"][0]["source"] == "default"


def test_fixed_default_exists_before_user_chat_but_does_not_invent_project_work(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(desires, messages)
    cycles = []

    async def observe():
        return ([{"evidence_id": "project:one", "kind": "project_summary", "title": "One",
                  "goal": "核对未完成任务"}],
                "hash-one", (None, None))

    async def form(*_args):
        return DesireProposal(
            action="form", statement="调查项目现状", why_now="项目目标尚不清晰",
            success_signal="有可核对的进展记录", evidence_ids=["project:one"],
        )

    async def cycle(scope):
        cycles.append(scope)

    monkeypatch.setattr(controller, "_observe", observe)
    monkeypatch.setattr(controller, "_cycle", cycle)
    monkeypatch.setattr(companion_autonomy, "_structured", form)
    asyncio.run(controller.tick())
    state = desires.state()
    assert state["status"] == "no_goal"  # Historical desire table is no longer the goal source.
    assert controller.goal_runtime.store.snapshot()["goals"][0]["source"] == "default"
    assert cycles == []
    visible = messages.messages_after(HOME_CONVERSATION_ID,
                                      thread_id=f"{HOME_CONVERSATION_ID}:user-b")
    assert visible == []
    assert messages.pending_b_conversations() == []


def test_unknown_project_status_alone_does_not_generate_an_improvement_goal(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))

    async def observe():
        return ([{"evidence_id": "project:one", "kind": "project_summary",
                  "title": "One", "goal": "", "task_count": 0, "task_done_count": 0}],
                "hash-one", (None, None))

    async def form(*_args):
        return DesireProposal(action="form", statement="核实项目现状", why_now="项目状态尚未核实",
                              success_signal="取得项目结构的真实证据", evidence_ids=["project:one"])

    async def cycle(_scope):
        pass

    monkeypatch.setattr(controller, "_observe", observe)
    monkeypatch.setattr(controller, "_cycle", cycle)
    monkeypatch.setattr(companion_autonomy, "_structured", form)
    asyncio.run(controller.tick())
    assert controller.desires.state()["statement"] == ""
    goals = controller.goal_runtime.store.snapshot()["goals"]
    assert len(goals) == 1 and goals[0]["nodes"] == []


def test_autonomous_a_task_origin_is_visible_without_changing_message_sender(tmp_path):
    store = CompanionMessageStore(tmp_path / "runs.db")
    task = store.create_task(
        task_id="companion-task:one", conversation_id=HOME_CONVERSATION_ID,
        objective="核查证据", success_signal="提供可复核结果",
        project_id=None, binding_version=None, origin="desire", desire_id="desire-1",
    )
    assert task["origin"] == "desire"
    assert store.recent_tasks(HOME_CONVERSATION_ID)[0]["desire_id"] == "desire-1"
    message = store.append_agent(
        conversation_id=HOME_CONVERSATION_ID, task_id=task["task_id"],
        channel="a_b", sender="agent_b", kind="task", content="请核查证据",
        idempotency_key="desire-task-one",
    )
    assert message["sender"] == "agent_b" and message["recipient"] == "agent_a"
    assert store.pending_b_conversations() == []


def test_autonomous_react_cycle_delegates_by_message_and_waits_for_a(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(desires, messages)
    formed = desires.form(
        statement="核对项目进度", why_now="有未完成目标", success_signal="有可复核报告",
        tension=0.8, evidence=[{"evidence_id": "project:one", "kind": "project_summary"}],
        observation_hash="v1",
    )
    running = desires.begin_cycle()

    async def react(_req):
        yield {"type": "tool_end", "name": "list_projects", "ok": True}
        yield {"type": "token", "content": "项目目标未完成，应让 A 调查公开状态。"}
        yield {"type": "done"}

    async def decide(*_args):
        return AutonomyDecision(
            action="delegate_a", reason="需独立取证", public_update="我已请 A 核对公开状态。",
            tension=0.7, project_id="p1", objective="核对公开状态", success_signal="返回来源和证据",
            message_a="请核对公开状态并给出来源。",
        )

    class FakeA:
        def __init__(self):
            self.kicked = []

        def kick(self, task_id):
            self.kicked.append(task_id)

    fake_a = FakeA()
    monkeypatch.setattr(companion_autonomy, "observe_chat", react)
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    monkeypatch.setattr(companion_autonomy.host_client, "issue_companion_task_scope",
                        lambda conversation_id, task_id, project_id: {
                            "projectId": project_id, "version": 1,
                        })
    monkeypatch.setattr("tlb_agent.core.companion_a.get_companion_a_processor", lambda: fake_a)
    req = ChatRequest(messages=[ChatMessage(role="user", content="internal")],
                      session_id=HOME_CONVERSATION_ID, project_id="p1")

    async def collect():
        return [event async for event in controller._run_cycle(req, running, ("p1", 1))]

    events = asyncio.run(collect())
    assert events[-1]["type"] == "done"
    assert desires.state()["status"] == "paused"
    assert desires.state()["pause_reason"] == "等待 A 回报"
    task = messages.recent_tasks(HOME_CONVERSATION_ID)[0]
    assert task["origin"] == "desire" and task["desire_id"] == formed["desire_id"]
    assert fake_a.kicked == [task["task_id"]]
    exchange = messages.messages_after(HOME_CONVERSATION_ID,
                                       thread_id=f"companion-task:{task['task_id']}")
    assert exchange[0]["sender"] == "agent_b" and exchange[0]["recipient"] == "agent_a"


def test_global_home_does_not_dispatch_unscoped_a_project_task(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(desires, messages)
    desires.form(statement="核对项目", why_now="项目目标未完成", success_signal="有证据",
                 tension=0.8, evidence=[{"evidence_id": "project:one"}], observation_hash="v1")
    running = desires.begin_cycle()

    async def react(_req):
        yield {"type": "tool_end", "name": "inspect_project", "ok": True}
        yield {"type": "token", "content": "已核对项目结构，需要 A 执行。"}
        yield {"type": "done"}

    async def decide(*_args):
        return AutonomyDecision(action="delegate_a", reason="需执行", public_update="已安排 A。",
                                tension=0.7, objective="检查代码", success_signal="测试通过",
                                message_a="检查项目代码并运行测试。")

    monkeypatch.setattr(companion_autonomy, "observe_chat", react)
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    req = ChatRequest(messages=[ChatMessage(role="user", content="internal")],
                      session_id=HOME_CONVERSATION_ID, project_id=None)

    async def collect():
        return [event async for event in controller._run_cycle(req, running, (None, None))]

    asyncio.run(collect())
    assert messages.recent_tasks(HOME_CONVERSATION_ID) == []
    assert desires.state()["pause_reason"] == "尚未确认 A 任务所属项目"


def test_global_home_delegates_to_selected_project_without_binding(monkeypatch, tmp_path):
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(desires, messages)
    desires.form(statement="核对项目", why_now="项目目标未完成", success_signal="有证据",
                 tension=0.8, evidence=[{"evidence_id": "project:p1"}], observation_hash="v1")
    running = desires.begin_cycle()

    async def react(_req):
        yield {"type": "tool_end", "name": "inspect_project", "ok": True}
        yield {"type": "token", "content": "已核对 p1 项目结构，需要 A 执行。"}
        yield {"type": "done"}

    async def decide(*_args):
        return AutonomyDecision(action="delegate_a", reason="需执行", public_update="已安排 A。",
                                tension=0.7, project_id="p1", objective="检查代码",
                                success_signal="测试通过", message_a="检查项目代码并运行测试。")

    selected = []
    monkeypatch.setattr(companion_autonomy, "observe_chat", react)
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    monkeypatch.setattr(companion_autonomy.host_client, "issue_companion_task_scope",
                        lambda conversation_id, task_id, project_id: (
                            selected.append(project_id) or {"projectId": project_id, "version": 1}
                        ))
    monkeypatch.setattr("tlb_agent.core.companion_a.get_companion_a_processor",
                        lambda: type("A", (), {"kick": lambda _, task_id: None})())
    req = ChatRequest(messages=[ChatMessage(role="user", content="internal")],
                      session_id=HOME_CONVERSATION_ID, project_id=None)
    asyncio.run(_collect_cycle(controller, req, running, (None, None)))
    task = messages.recent_tasks(HOME_CONVERSATION_ID)[0]
    assert selected == ["p1"]
    assert (task["project_id"], task["binding_version"]) == ("p1", 1)
    assert desires.state()["pause_reason"] == "等待 A 回报"


async def _collect_cycle(controller, req, running, scope):
    return [event async for event in controller._run_cycle(req, running, scope)]

def test_project_evidence_prefix_is_normalized_before_scope_issue(monkeypatch, tmp_path):
    """回归：模型把证据 id `project:<id>` 当 project_id 抄回来时，不能直接发给 Host。

    真实故障：全局 home 派任务时 project_id 带着 `project:` 前缀，
    Host 只认 projects.id 裸值，于是返回 404 project_unavailable，任务无法派发。
    """
    path = tmp_path / "runs.db"
    desires = CompanionDesireStore(path)
    messages = CompanionMessageStore(path)
    controller = CompanionAutonomyController(desires, messages)
    desires.form(statement="核对项目", why_now="目标未完成", success_signal="有证据",
                 tension=0.8, evidence=[{"evidence_id": "project:700987a899ce7cd4"}],
                 observation_hash="v1")
    running = desires.begin_cycle()

    async def react(_req):
        yield {"type": "tool_end", "name": "inspect_project", "ok": True}
        yield {"type": "token", "content": "已核对项目，需要 A 执行。"}
        yield {"type": "done"}

    async def decide(*_args):
        return AutonomyDecision(
            action="delegate_a", reason="需执行", public_update="已安排 A。", tension=0.7,
            project_id="project:700987a899ce7cd4", objective="核查现状",
            success_signal="有可核对证据", message_a="请核查现状并给出证据。",
        )

    issued: list[str] = []
    monkeypatch.setattr(companion_autonomy, "observe_chat", react)
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    monkeypatch.setattr(companion_autonomy.host_client, "issue_companion_task_scope",
                        lambda conversation_id, task_id, project_id: (
                            issued.append(project_id) or {"projectId": project_id, "version": 1}
                        ))
    monkeypatch.setattr("tlb_agent.core.companion_a.get_companion_a_processor",
                        lambda: type("A", (), {"kick": lambda _, task_id: None})())
    req = ChatRequest(messages=[ChatMessage(role="user", content="internal")],
                      session_id=HOME_CONVERSATION_ID, project_id=None)
    asyncio.run(_collect_cycle(controller, req, running, (None, None)))
    assert issued == ["700987a899ce7cd4"]
    assert messages.recent_tasks(HOME_CONVERSATION_ID)[0]["project_id"] == "700987a899ce7cd4"


def test_normalize_project_id_only_strips_evidence_prefix():
    from tlb_agent.core import host_client

    assert host_client.normalize_project_id("project:abc123") == "abc123"
    assert host_client.normalize_project_id("  project:abc123  ") == "abc123"
    assert host_client.normalize_project_id("abc123") == "abc123"
    assert host_client.normalize_project_id("项目:abc") == "项目:abc"
    assert host_client.normalize_project_id(None) == ""

def test_issue_companion_task_scope_sends_bare_project_id(monkeypatch):
    """签发出口自身也要归一化：任何调用方把 evidence id 传进来都不能污染请求体。"""
    from tlb_agent.core import host_client

    sent: list[dict] = []

    def fake_post(path, payload, **_kwargs):
        sent.append({"path": path, "payload": payload})
        return {"projectId": payload["projectId"], "version": 1}

    monkeypatch.setattr(host_client, "_post", fake_post)
    grant = host_client.issue_companion_task_scope(
        HOME_CONVERSATION_ID, "companion-task:t1", "project:700987a899ce7cd4",
    )
    assert sent[0]["payload"]["projectId"] == "700987a899ce7cd4"
    assert grant["projectId"] == "700987a899ce7cd4"
