import asyncio
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_autonomy, companion_goal_runtime, companion_b, host_client
from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_goal_conversations import conversation_id as goal_conversation
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID, DEFAULT_STATEMENT
from tlb_agent.core.companion_goal_runtime import GoalCycleDecision
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.core.companion_observation import MainRunObservation
from tlb_agent.core.models import ChatMessage, ChatRequest


def step(key="one", **extra):
    return {"key": key, "title": f"调查 {key}", "success_signal": f"验证 {key}", **extra}


def user_goal(store, statement="修复工具错误", **extra):
    return store.save_user(start_enabled=True, statement=statement, success_signal="可复现测试通过", **extra)


def prepare_execution_procedure(store, goal):
    # Existing tests below exercise execution after method preparation. The new
    # first-turn authoring path has its own integration test.
    from tlb_agent.core.companion_procedures import ProcedureStore, DEFAULT_PROCEDURE
    procedures = ProcedureStore(store)
    if procedures.current(goal['goal_id'], goal['phase_id']) is None:
        procedures.publish(goal['goal_id'], goal['phase_id'],
            {**DEFAULT_PROCEDURE.model_dump(), 'mode': 'once'}, expected_revision=0,
            reason='测试中已完成方法准备', request_key='fixture')


def test_multiple_user_roots_default_is_fixed_and_drafts_require_confirmation(tmp_path):
    path = tmp_path / "goals.db"
    store = CompanionGoalStore(path)
    default = store.control(DEFAULT_GOAL_ID, 1, "resume")
    with pytest.raises(ValueError, match="user_goal_required"):
        user_goal(store, "改写默认", goal_id=DEFAULT_GOAL_ID, version=1)
    draft = user_goal(store, proposal_message_id="chat-1")
    assert draft["status"] == "proposed"
    assert user_goal(store, proposal_message_id="chat-1")["goal_id"] == draft["goal_id"]
    with pytest.raises(ValueError, match="confirmation_required"):
        store.control(draft["goal_id"], 1, "resume")
    first = store.control(draft["goal_id"], 1, "confirm")
    second = user_goal(store, "提升检索效果", priority=5)
    assert [g["goal_id"] for g in store.due_goals()] == [second["goal_id"], first["goal_id"], default["goal_id"]]
    assert CompanionGoalStore(path).goal(DEFAULT_GOAL_ID)["statement"] == DEFAULT_STATEMENT
    with pytest.raises(ValueError, match="version_conflict"):
        store.control(first["goal_id"], 1, "pause")


def test_revision_cancels_old_plan_and_chat_revision_is_only_a_proposal(tmp_path):
    store = CompanionGoalStore(tmp_path / "goals.db")
    root = user_goal(store)
    node = store.add_plan(root["goal_id"], 1, [step()], [], "先调查", set())[0]
    proposal = user_goal(store, "新的方向", goal_id=root["goal_id"], version=1, proposal_message_id="change")
    assert store.goal(root["goal_id"])["statement"] == root["statement"]
    revised = store.control(proposal["goal_id"], 1, "confirm")
    assert revised["version"] == 2 and revised["statement"] == "新的方向"
    assert store.nodes(root["goal_id"]) == []
    assert store.nodes(root["goal_id"], include_history=True)[0]["status"] == "cancelled"
    store.finish_node(node["node_id"], "completed", "旧轮次声称完成", [])
    assert store.nodes(root["goal_id"]) == []
    assert store.nodes(root["goal_id"], include_history=True)[0]["status"] == "cancelled"


def test_plan_dependency_validation_is_atomic_deduplicated_and_bounded(tmp_path):
    store = CompanionGoalStore(tmp_path / "goals.db")
    root = user_goal(store)
    gid = root["goal_id"]
    with pytest.raises(ValueError, match="dependency_invalid"):
        store.add_plan(gid, 1, [step("one", depends_on=["two"]), step("two", depends_on=["one"])], [], "cycle", set())
    assert store.nodes(gid) == []
    nodes = store.add_plan(gid, 1, [step("one"), step("two", depends_on=["one"], parent_id="one")], [], "拆解", set())
    assert nodes[1]["dependencies"] == [nodes[0]["node_id"]]
    assert nodes[1]["depth"] == 2
    assert len(store.add_plan(gid, 1, [step("one")], [], "去重", set())) == 2
    assert store.ready_node(gid)["node_id"] == nodes[0]["node_id"]
    store.finish_node(nodes[0]["node_id"], "completed", "通过", ["tool:1"])
    assert store.ready_node(gid)["node_id"] == nodes[1]["node_id"]
    with pytest.raises(ValueError, match="depth_limit"):
        store.add_plan(gid, 1, [step("three", parent_id=nodes[1]["node_id"]), step("four", parent_id="three")], [], "过深", set())
    assert len(store.nodes(gid)) == 2
    other = user_goal(store, "另一个目标")
    with pytest.raises(ValueError, match="dependency_invalid"):
        store.add_plan(other["goal_id"], 1, [step(depends_on=[nodes[0]["node_id"]])], [], "跨目标", set())
    scoped = user_goal(store, "限定项目", project_id="p1")
    with pytest.raises(ValueError, match="goal_project_scope_mismatch"):
        store.add_plan(scoped["goal_id"], 1, [step(project_id="p2")], [], "越过用户范围", set())


def test_default_plans_require_real_system_issue_evidence(tmp_path):
    store = CompanionGoalStore(tmp_path / "goals.db")
    default = store.control(DEFAULT_GOAL_ID, 1, "resume")
    with pytest.raises(ValueError, match="observed_issue"):
        store.add_plan(DEFAULT_GOAL_ID, default["version"], [step()], [], "项目没有任务", {"project:1"})
    issue = {"title": "工具结果丢失", "category": "system", "rationale": "两轮失败",
             "verification": "重放后不丢结果", "evidence_ids": ["project:1"]}
    with pytest.raises(ValueError, match="main_run"):
        store.add_plan(DEFAULT_GOAL_ID, default["version"], [step()], [issue], "分析", {"project:1"})
    issue["evidence_ids"] = ["main-run:r1"]
    store.add_plan(DEFAULT_GOAL_ID, default["version"], [step(evidence_ids=["main-run:r1"])], [issue], "已观察到问题", {"main-run:r1"})
    assert store.snapshot()["issues"][0]["title"] == "工具结果丢失"


def test_branch_budget_counts_only_new_nodes_and_issues_merge_occurrences(tmp_path):
    store = CompanionGoalStore(tmp_path / "goals.db")
    goal = user_goal(store)
    for offset in (0, 8):
        store.add_plan(goal["goal_id"], 1, [step(str(i)) for i in range(offset, offset + 8)], [], "计划", set())
    assert len(store.add_plan(goal["goal_id"], 1, [step("0")], [], "重复计划", set())) == 16
    with pytest.raises(ValueError, match="branch_limit"):
        store.add_plan(goal["goal_id"], 1, [step("17")], [], "超预算", set())
    issue = {"title": "相同问题", "category": "environment", "rationale": "先记录", "verification": "复现", "evidence_ids": ["main-run:one"]}
    store.record_issues(DEFAULT_GOAL_ID, [issue], {"main-run:one"})
    issue.update(category="system", evidence_ids=["main-run:two"])
    store.record_issues(DEFAULT_GOAL_ID, [issue], {"main-run:two"})
    saved = store.snapshot()["issues"]
    assert len(saved) == 1 and saved[0]["category"] == "system"
    assert set(saved[0]["evidence_refs"]) == {"main-run:one", "main-run:two"}


def test_replanning_rewires_dependents_and_rejects_cycles_atomically(tmp_path):
    store = CompanionGoalStore(tmp_path / "goals.db")
    root = user_goal(store)
    nodes = store.add_plan(root["goal_id"], 1, [step("one"), step("two", depends_on=["one"])], [], "初始计划", set())
    with pytest.raises(ValueError, match="dependency_cycle"):
        store.add_plan(root["goal_id"], 1, [step("replacement", depends_on=[nodes[1]["node_id"]])], [], "错误重排", set(), replace_node_id=nodes[0]["node_id"])
    assert len(store.nodes(root["goal_id"])) == 2
    changed = store.add_plan(root["goal_id"], 1, [step("replacement")], [], "修复前置步骤", set(), replace_node_id=nodes[0]["node_id"])
    replacement = next(n for n in changed if n["title"] == "调查 replacement")
    dependent = next(n for n in changed if n["title"] == "调查 two")
    assert dependent["dependencies"] == [replacement["node_id"]]


def test_restart_preserves_uncertain_run_and_reconciles_before_execution(tmp_path):
    path = tmp_path / "goals.db"
    store = CompanionGoalStore(path)
    root = user_goal(store)
    node = store.add_plan(root["goal_id"], 1, [step()], [], "计划", set())[0]
    store.begin(root["goal_id"], 1, node["node_id"], "uncertain-run")
    reopened = CompanionGoalStore(path)
    reopened.recover()
    assert reopened.goal(root["goal_id"])["stage"] == "reconcile"
    assert reopened.goal(root["goal_id"])["last_run_id"] == "uncertain-run"
    assert reopened.nodes(root["goal_id"])[0]["status"] == "evaluating"


def test_main_observation_is_bounded_redacted_idempotent_and_excludes_companions(tmp_path):
    store = CompanionGoalStore(tmp_path / "goals.db")
    req = ChatRequest(session_id="main", run_id="r1", messages=[ChatMessage(role="user", content="api_key=hidden-token 请修复失败")])
    recorder = MainRunObservation(req)
    for _ in range(3):
        recorder.event({"type": "tool_end", "name": "read_file", "ok": False, "output": "password=hidden-password failure"})
    recorder.event({"type": "tool_end", "name": "keychain_read", "ok": False, "output": "SHOULD NEVER STORE"})
    recorder.event({"type": "token", "content": "已经分析"})
    recorder.save(store, "failed", "Bearer hidden-bearer")
    recorder.save(store, "failed", None)
    observations = store.observations()
    assert len(observations) == 1
    payload = str(observations[0]["payload"])
    assert "hidden-" not in payload and "SHOULD NEVER STORE" not in payload
    assert observations[0]["conversation_id"] == "main"
    assert observations[0]["payload"]["repeated_tools"] == {"read_file": 3}
    for origin, session in [("inner_b", HOME_CONVERSATION_ID), ("inner_a", "companion:b:one"), ("user", "companion:b:two")]:
        other = MainRunObservation(ChatRequest(origin=origin, session_id=session, messages=[], run_id=origin + session))
        other.save(store, "completed", None)
    assert len(store.observations()) == 1


def test_default_waits_without_main_evidence_and_user_goals_are_fair(tmp_path, monkeypatch):
    path = tmp_path / "goals.db"
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    runtime = controller.goal_runtime
    seen = []
    async def cycle(goal, node, observations):
        seen.append(goal["goal_id"])
        runtime.store.begin(goal["goal_id"], goal["version"], None, f"test-cycle:{len(seen)}")
    # tick submits through submit_cycle; cycle keeps wait-for-completion semantics.
    monkeypatch.setattr(runtime, "submit_cycle", cycle)
    asyncio.run(controller.tick())
    assert seen == []
    one, two = user_goal(runtime.store), user_goal(runtime.store, "第二个目标")
    asyncio.run(controller.tick()); asyncio.run(controller.tick())
    assert seen == [one["goal_id"], two["goal_id"]]
    controller.desires.control("pause")
    asyncio.run(controller.tick())
    assert len(seen) == 2


@pytest.fixture
def runtime_env(tmp_path, monkeypatch):
    path = tmp_path / "goals.db"
    controller = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    runtime = controller.goal_runtime
    runtime.store.control(DEFAULT_GOAL_ID, 1, "resume")
    monkeypatch.setattr(host_client, "mark_companion_home_started", lambda: None)
    monkeypatch.setattr(host_client, "issue_companion_task_scope", lambda *_: {"projectId": "p1", "version": 1})
    monkeypatch.setattr(companion_goal_runtime, "get_chat_supervisor", lambda: SimpleNamespace(companion_runs=lambda *_: [], events_after=lambda _: []))
    monkeypatch.setattr("tlb_agent.core.companion_a.get_companion_a_processor", lambda: SimpleNamespace(kick=lambda _: None))
    async def observe(req):
        yield {"type": "tool_end", "name": "shell_exec", "ok": True, "output": "验证通过"}
        yield {"type": "token", "content": "已对照验收标准核对"}
        yield {"type": "done"}
    monkeypatch.setattr(companion_goal_runtime, "observe_chat", observe)
    return controller, runtime


def run_cycle(runtime, goal, node=None, observations=None):
    prepare_execution_procedure(runtime.store, goal)
    observations = observations or []
    req = ChatRequest(session_id=HOME_CONVERSATION_ID, messages=[], origin="inner_b")
    req.turn_id = req.run_id
    payload = {"goal": goal, "current_node": node, "evidence": runtime.evidence(goal, node, observations)}
    async def run():
        # This helper exercises execution/acceptance; dispatch preflight itself
        # has dedicated tests with the real schema and bounded state brief.
        from tlb_agent.core.companion_review import DispatchReview
        original = companion_autonomy._structured
        async def structured(sid, cfg, schema, guide, data):
            if schema is DispatchReview:
                return DispatchReview(action='dispatch', reason='计划仍有效', public_update='复审后交A')
            return await original(sid, cfg, schema, guide, data)
        from unittest.mock import patch
        with patch.object(companion_autonomy, '_structured', structured):
            return [e async for e in runtime.run_cycle(req, goal, node, observations, payload)]
    return asyncio.run(run())


def test_goal_plan_delegate_a_result_and_independent_b_acceptance(runtime_env, monkeypatch):
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    async def decision(_sid, _cfg, _schema, _guide, payload):
        if not runtime.store.nodes(goal["goal_id"]):
            return GoalCycleDecision(action="plan", reason="先拆解", public_update="拆为一个可验收阶段", steps=[step(project_id="p1")])
        node = runtime.store.nodes(goal["goal_id"])[0]
        if node["status"] == "running" and not node["task_id"]:
            return GoalCycleDecision(action="delegate_a", reason="让 A 执行", public_update="A 已排队", project_id="p1", message_a="修复并报告真实验证")
        return GoalCycleDecision(action="complete", reason="已核验标准通过", public_update="已核验",
                                 evidence_refs=[payload["current_tools"][0]["evidence_id"]])
    monkeypatch.setattr(companion_autonomy, "_structured", decision)
    run_cycle(runtime, goal)
    node = runtime.store.nodes(goal["goal_id"])[0]
    run_cycle(runtime, runtime.store.goal(goal["goal_id"]), node)
    node = runtime.store.nodes(goal["goal_id"])[0]
    assert node["status"] == "running" and node["task_id"]
    task = controller.messages.task_for_conversation(HOME_CONVERSATION_ID, node["task_id"])
    assert task["desire_id"] == goal["goal_id"] and task["project_id"] == "p1"
    controller.messages.set_task_status(HOME_CONVERSATION_ID, task["task_id"], "completed", allowed=("queued",))
    runtime.reconcile()
    node = runtime.store.nodes(goal["goal_id"])[0]
    assert node["status"] == "evaluating"  # A success is not goal success.
    run_cycle(runtime, runtime.store.goal(goal["goal_id"]), node)
    assert runtime.store.nodes(goal["goal_id"])[0]["status"] == "completed"
    assert runtime.store.goal(goal["goal_id"])["status"] == "active"
    run_cycle(runtime, runtime.store.goal(goal["goal_id"]))
    assert runtime.store.goal(goal["goal_id"])["status"] == "completed"


def test_default_forms_only_subgoals_from_real_observations_and_preserves_root(runtime_env, monkeypatch):
    controller, runtime = runtime_env
    runtime.store.observe(evidence_id="main-run:failed", run_id="failed", conversation_id="main", project_id=None,
                          payload={"failed_tools": [{"tool": "read_file", "error": "错误路径"}]})
    async def plan(*_):
        return GoalCycleDecision(action="plan", reason="有真实运行中的系统缺陷", public_update="拆解复现与修复",
            issues=[{"title": "路径解析错误", "category": "system", "rationale": "来自真实工具失败",
                     "verification": "隔离复现测试", "evidence_ids": ["main-run:failed"]}],
            steps=[step("reproduce", evidence_ids=["main-run:failed"])])
    monkeypatch.setattr(companion_autonomy, "_structured", plan)
    goal = runtime.store.goal(DEFAULT_GOAL_ID)
    run_cycle(runtime, goal, observations=runtime.store.observations())
    assert runtime.store.goal(DEFAULT_GOAL_ID)["statement"] == DEFAULT_STATEMENT
    assert len(runtime.store.snapshot()["goals"]) == 1
    assert runtime.store.nodes(DEFAULT_GOAL_ID)[0]["title"] == "调查 reproduce"
    assert runtime.store.goal(DEFAULT_GOAL_ID)["observation_seq"] == 1


def test_failed_scope_grant_becomes_b_diagnostic_with_bounded_retry(runtime_env, monkeypatch):
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    runtime.store.add_plan(goal["goal_id"], 1, [step(project_id="p1")], [], "拆分", set())
    monkeypatch.setattr(host_client, "issue_companion_task_scope", lambda *_: (_ for _ in ()).throw(RuntimeError("project not found")))
    async def decision(*_):
        return GoalCycleDecision(action="delegate_a", reason="派发", public_update="准备派发", message_a="执行", project_id="p1")
    monkeypatch.setattr(companion_autonomy, "_structured", decision)
    for _ in range(3):
        node = runtime.store.nodes(goal["goal_id"])[0]
        run_cycle(runtime, runtime.store.goal(goal["goal_id"]), node)
    node = runtime.store.nodes(goal["goal_id"])[0]
    assert node["status"] == "waiting" and node["attempts"] == 3 and node["next_wake_at"] is None
    assert "project not found" in node["reason"]
    assert controller.messages.recent_tasks(HOME_CONVERSATION_ID) == []
    called = []
    async def no_cycle(*_): called.append(True)
    monkeypatch.setattr(runtime, "submit_cycle", no_cycle)
    asyncio.run(runtime.tick())
    assert not called


def test_stopping_during_b_evaluation_prevents_a_dispatch(runtime_env, monkeypatch):
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    node = runtime.store.add_plan(goal["goal_id"], 1, [step(project_id="p1", executor='b', executor_reason='先核对已有结果')], [], "拆分", set())[0]
    async def decide(*_):
        controller.desires.control("pause")
        return GoalCycleDecision(action="delegate_a", reason="派发", public_update="准备派发", message_a="执行", project_id="p1")
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    run_cycle(runtime, goal, node)
    assert controller.messages.recent_tasks(HOME_CONVERSATION_ID) == []
    assert runtime.store.nodes(goal["goal_id"])[0]["status"] == "evaluating"


def test_a_prose_without_successful_tools_cannot_pass_goal_acceptance(runtime_env, monkeypatch):
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    node = runtime.store.add_plan(goal["goal_id"], 1, [step(executor='b', executor_reason='B核验已有陈述')], [], "拆分", set())[0]
    async def no_tools(_req):
        yield {"type": "token", "content": "我觉得已经完成"}
        yield {"type": "done"}
    async def decide(_sid, _cfg, _schema, _guide, payload):
        return GoalCycleDecision(action="complete", reason="声称完成", public_update="声称完成",
                                 evidence_refs=[payload["evidence"][0]["evidence_id"]])
    monkeypatch.setattr(companion_goal_runtime, "observe_chat", no_tools)
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    run_cycle(runtime, goal, node)
    node = runtime.store.nodes(goal["goal_id"])[0]
    # 完成证据线保留但不终止整轮：不标完成，按本轮收尾继续，并在 reason 留下标识。
    assert node["status"] != "completed"
    assert "successful_tool_evidence" in node["reason"]


@pytest.mark.parametrize('previous_turns',[1,6,9])
def test_a_question_is_evaluated_by_b_then_continues_same_task(runtime_env, monkeypatch, previous_turns):
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    node = runtime.store.add_plan(goal["goal_id"], 1, [step(project_id="p1")], [], "拆分", set())[0]
    async def delegate(*_):
        return GoalCycleDecision(action="delegate_a", reason="执行", public_update="交 A", message_a="检查并验证", project_id="p1")
    monkeypatch.setattr(companion_autonomy, "_structured", delegate)
    run_cycle(runtime, goal, node)
    node = runtime.store.nodes(goal["goal_id"])[0]
    task_id = node["task_id"]
    for index in range(1,previous_turns):
        controller.messages.append_agent(conversation_id=HOME_CONVERSATION_ID,task_id=task_id,channel='a_b',
            sender='agent_b',kind='task',content='补充核对事实',idempotency_key=f'earlier-turn:{index}')
    controller.messages.set_task_status(HOME_CONVERSATION_ID, task_id, "waiting_for_b", allowed=("queued",))
    question = controller.messages.append_agent(conversation_id=HOME_CONVERSATION_ID, task_id=task_id, channel="a_b",
        sender="agent_a", kind="question", content="应验证哪个版本？", idempotency_key="a-question")
    processor = companion_b.CompanionBProcessor(controller.messages)
    async def acknowledge():
        req = ChatRequest(session_id=HOME_CONVERSATION_ID, messages=[])
        return [e async for e in processor._run_turn(req, question)]
    assert asyncio.run(acknowledge())[0]["type"] == "goal_evaluation_queued"
    runtime.reconcile()
    node = runtime.store.nodes(goal["goal_id"])[0]
    assert node["status"] == "evaluating"
    run_cycle(runtime, runtime.store.goal(goal["goal_id"]), node)
    assert len(controller.messages.recent_tasks(HOME_CONVERSATION_ID)) == 1
    assert controller.messages.task_for_conversation(HOME_CONVERSATION_ID, task_id)["status"] == "queued"
    assert controller.messages.count_a_turns(task_id) == previous_turns+1


def test_goal_api_requires_host_and_validates_source_versions(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from tlb_agent.core import companion_routes
    desires = CompanionDesireStore(tmp_path / "runs.db")
    monkeypatch.setenv("TLB_HOST_TOKEN", "host-test")
    monkeypatch.setattr(companion_routes, "get_companion_desire_store", lambda: desires)
    app = FastAPI(); app.include_router(companion_routes.router)
    client = TestClient(app)
    body = {"operation": "create", "statement": "改进恢复", "success_signal": "复现通过"}
    assert client.post("/internal/companion/goals", json=body).status_code == 403
    headers = {"x-tlb-host-token": "host-test"}
    assert client.post("/internal/companion/goals", json={**body, "source": "default"}, headers=headers).status_code == 422
    response = client.post("/internal/companion/goals", json=body, headers=headers)
    assert response.status_code == 200
    goal = next(g for g in response.json()["state"]["goal_agenda"]["goals"] if g["source"] == "user")
    bad = client.post("/internal/companion/goals", json={"operation": "pause", "goal_id": goal["goal_id"], "version": 999}, headers=headers)
    assert bad.status_code == 409


def test_real_supervisor_records_goal_cycle_and_releases_b_lane(runtime_env, monkeypatch):
    from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
    from tlb_agent.core.chat_admission import chat_admission
    controller, runtime = runtime_env
    supervisor = ChatRunSupervisor(controller.messages.db_path)
    monkeypatch.setattr(companion_goal_runtime, "get_chat_supervisor", lambda: supervisor)
    monkeypatch.setattr(host_client, "ensure_companion_goal_conversation", lambda gid, _: {"id": goal_conversation(gid)})
    monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {"binding": None})
    async def config(req):
        req._run_llm_config = {"provider": "test", "model": "test", "baseUrl": ""}
        return req._run_llm_config
    monkeypatch.setattr("tlb_agent.core.chat_run_supervisor.prepare_run_llm", config)
    async def decide(_sid, _cfg, schema, *_):
        from tlb_agent.core.companion_review_context import NextTaskReview
        if schema is NextTaskReview:
            return NextTaskReview(action='execute', task='拆解当前目标', success_signal='持久化验收明确的计划', reason='当前尚无计划')
        return GoalCycleDecision(action="plan", reason="已拆解", public_update="计划已持久化", steps=[step()])
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    goal = user_goal(runtime.store)
    prepare_execution_procedure(runtime.store, goal)
    async def exercise():
        chat_admission.reset()
        await controller.tick()
        runs = supervisor.companion_runs(goal_conversation(goal["goal_id"]), "b")
        assert len(runs) == 1
        # tick no longer blocks on the cycle; wait for the run it submitted.
        await supervisor.wait_for_run(runs[0].run_id)
        assert supervisor.active_runs() == []
        assert supervisor.get_run(runs[0].run_id).status == "completed"
        events = supervisor.events_after(runs[0].run_id)
        assert any(e["type"] == "tool_end" for e in events)
        assert any(e["type"] == "companion_goal_cycle" for e in events)
        assert len(runtime.store.nodes(goal["goal_id"])) == 1
        schedule = runtime.store.snapshot()['scheduling']['lanes']['b']
        assert schedule['totals']['user']['admissions'] == 1
        assert schedule['totals']['user']['tool_calls'] == 1
        assert schedule['last_dispatch']['status'] == 'completed'
        assert chat_admission.snapshot() == []
    asyncio.run(exercise())


def test_enabling_default_replays_recent_main_metadata_into_a_visible_real_b_run(runtime_env, monkeypatch):
    import time
    from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor, ChatRunRecord
    from tlb_agent.core.chat_admission import chat_admission
    controller, runtime = runtime_env
    supervisor = ChatRunSupervisor(controller.messages.db_path)
    supervisor._store.create_run(ChatRunRecord("prior-main", "main", "prior-turn", "completed",
                                               time.time() - 20, finished_at=time.time() - 10))
    supervisor._store.append_event("prior-main", {"type": "tool_end", "name": "read_file", "ok": False,
                                                  "output": "private output must not enter backfill"})
    monkeypatch.setattr(companion_goal_runtime, "get_chat_supervisor", lambda: supervisor)
    monkeypatch.setattr(host_client, "ensure_companion_goal_conversation", lambda gid, _: {"id": goal_conversation(gid)})
    monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {"binding": None})
    async def config(req):
        req._run_llm_config = {"provider": "test", "model": "test", "baseUrl": ""}
        return req._run_llm_config
    monkeypatch.setattr("tlb_agent.core.chat_run_supervisor.prepare_run_llm", config)
    async def decide(_sid, _cfg, _schema, _guide, payload):
        from tlb_agent.core.companion_review_context import NextTaskReview
        if _schema is NextTaskReview:
            assert payload['evidence_catalog'][0]['evidence_id'] == 'main-run:prior-main'
            assert 'private output' not in str(payload)
            return NextTaskReview(action='execute', task='分析近期主运行线索', success_signal='区分线索和已确认缺陷', reason='有新运行摘要')
        assert payload["evidence"][0]["evidence_id"] == "main-run:prior-main"
        assert "private output" not in str(payload)
        return GoalCycleDecision(action="wait", reason="已检查近期运行线索，尚不能确认系统缺陷",
                                 public_update="已分析近期主运行记录，等待更多复现证据。")
    monkeypatch.setattr(companion_autonomy, "_structured", decide)
    async def exercise():
        chat_admission.reset()
        await controller.tick()
        runs = supervisor.companion_runs(goal_conversation(DEFAULT_GOAL_ID), "b")
        assert len(runs) == 1
        # tick no longer blocks on the cycle; wait for the run it submitted.
        await supervisor.wait_for_run(runs[0].run_id)
        assert supervisor.get_run(runs[0].run_id).status == "completed"
        assert runtime.store.goal(DEFAULT_GOAL_ID)["cycle_no"] == 1
        messages = controller.messages.messages_after(goal_conversation(DEFAULT_GOAL_ID), thread_id=f"{goal_conversation(DEFAULT_GOAL_ID)}:user-b")
        assert any("已分析近期主运行记录" in m["content"] for m in messages)
        assert supervisor.active_runs() == []
        await controller.tick()
        assert len(supervisor.companion_runs(goal_conversation(DEFAULT_GOAL_ID), "b")) == 1
    asyncio.run(exercise())


def test_shared_observer_records_only_public_main_turn_once(tmp_path, monkeypatch):
    from tlb_agent.core import chat_observer
    store = CompanionGoalStore(tmp_path / "runs.db")
    monkeypatch.setattr("tlb_agent.core.companion_desires.get_companion_desire_store", lambda: CompanionDesireStore(store.db_path))
    async def chat(_req):
        yield 'data: {"type":"tool_end","name":"read_file","ok":false,"output":"missing file"}\n\n'
        yield 'data: {"type":"token","content":"需要修复路径解析"}\n\n'
        yield 'data: {"type":"done"}\n\n'
    monkeypatch.setattr(chat_observer, "run_chat", chat)
    async def exercise():
        req = ChatRequest(session_id="main-1", run_id="main1", messages=[ChatMessage(role="user", content="这个路径又错了")])
        events = [e async for e in chat_observer.observe_chat(req)]
        assert events[-1]["type"] == "done"
        req.origin = "inner_b"
        req.run_id = "not-main"
        [e async for e in chat_observer.observe_chat(req)]
    asyncio.run(exercise())
    observations = store.observations()
    assert len(observations) == 1
    assert observations[0]["payload"]["user_message"] == "这个路径又错了"
    assert observations[0]["payload"]["failed_tools"][0]["error"] == "missing file"


def enqueue(messages, task_id, project="p1", desire_id=None):
    messages.create_task(task_id=task_id, conversation_id=HOME_CONVERSATION_ID,
        objective="执行", success_signal="验证", project_id=project, binding_version=1,
        origin="desire" if desire_id else "user", desire_id=desire_id)
    messages.append_agent(conversation_id=HOME_CONVERSATION_ID, task_id=task_id, channel="a_b", sender="agent_b",
                          kind="task", content="执行", idempotency_key=task_id)


def test_atomic_a_capacity_project_mutex_and_fair_goal_round_robin(tmp_path):
    messages = CompanionMessageStore(tmp_path / "runs.db")
    enqueue(messages, "one", "p1", "g1"); enqueue(messages, "same-project", "p1", "g2")
    enqueue(messages, "two", "p2", "g2"); enqueue(messages, "same-goal", "p3", "g1")
    assert messages.claim_a_task("one")
    assert messages.claim_a_task("same-project") is None
    assert messages.claim_a_task("same-goal") is None
    assert messages.claim_a_task("two")
    assert messages.claim_a_task("same-project") is None
    messages.set_task_status(HOME_CONVERSATION_ID, "one", "completed", allowed=("running",))
    messages.set_task_status(HOME_CONVERSATION_ID, "two", "completed", allowed=("running",))
    assert messages.claim_a_task("same-project") is None  # g1 was served earlier than g2.
    assert messages.claim_a_task("same-goal")


def test_global_stop_keeps_autonomous_queue_durable_but_allows_user_task(tmp_path):
    path = tmp_path / "runs.db"
    messages = CompanionMessageStore(path)
    enqueue(messages, "autonomous", "p1", "g1")
    CompanionDesireStore(path).control("pause")
    assert messages.claim_a_task("autonomous") is None
    enqueue(messages, "manual", "p2")
    assert messages.claim_a_task("manual")
    assert "autonomous" in CompanionMessageStore(path).pending_a_tasks()


def test_b_chat_proposes_goal_without_activating_or_delegating(tmp_path):
    messages = CompanionMessageStore(tmp_path / "runs.db")
    processor = companion_b.CompanionBProcessor(messages)
    trigger = messages.append_user(conversation_id="companion:b:one", content="把改进工具稳定性设为长期目标",
                                    idempotency_key="goal-u1", project_id=None, binding_version=None)
    decision = companion_b.BDecision(action="wait", goal_proposal=companion_b.GoalProposal(
        statement="改进工具稳定性", success_signal="重放错误场景通过"))
    processor._apply(trigger, decision); processor._apply(trigger, decision)
    goals = CompanionGoalStore(messages.db_path).snapshot()["goals"]
    assert len([g for g in goals if g["source"] == "user" and g["status"] == "proposed"]) == 1
    assert messages.recent_tasks("companion:b:one") == []


def test_unbound_chat_can_set_a_long_term_project_goal_before_project_selection(tmp_path, monkeypatch):
    messages = CompanionMessageStore(tmp_path / "runs.db")
    processor = companion_b.CompanionBProcessor(messages)
    trigger = messages.append_user(conversation_id="companion:b:one", content="设定长期目标：修复项目工具的恢复问题",
        idempotency_key="goal-setup", project_id=None, binding_version=None)
    async def must_not_execute(_req):
        raise AssertionError("Setting a goal must not execute project work before confirmation")
        yield
    async def decide(req, _trigger):
        assert "尚未执行" in req._b_react_report
        return companion_b.BDecision(action="wait", goal_proposal=companion_b.GoalProposal(
            statement="修复项目工具的恢复问题", success_signal="恢复测试通过"))
    monkeypatch.setattr(companion_b, "observe_chat", must_not_execute)
    monkeypatch.setattr(processor, "decide", decide)
    async def run():
        return [e async for e in processor._run_turn(ChatRequest(session_id=trigger["conversation_id"], messages=[]), trigger)]
    events = asyncio.run(run())
    assert not any(e["type"] == "project_selection_required" for e in events)
    assert any(g["status"] == "proposed" for g in CompanionGoalStore(messages.db_path).snapshot()["goals"])

def test_submit_cycle_returns_without_waiting_and_blocks_a_second_run(runtime_env, monkeypatch):
    """The tick must not hold the timer while a cycle runs."""
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    started = []

    class FakeSupervisor:
        async def start_companion_lane(self, req, **_):
            started.append(req.run_id)
            return SimpleNamespace(kind="admitted", run=SimpleNamespace(run_id=req.run_id))

        async def wait_for_run(self, run_id):
            return SimpleNamespace(status="running")

        def get_run(self, run_id):
            return SimpleNamespace(status="running")

    monkeypatch.setattr(companion_goal_runtime, "get_chat_supervisor", lambda: FakeSupervisor())
    monkeypatch.setattr(host_client, "ensure_companion_goal_conversation",
                        lambda gid, _: {"id": goal_conversation(gid)})
    monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {"binding": None})

    async def exercise():
        run_id = await runtime.submit_cycle(goal, None, [])
        assert run_id == started[0]
        # Submitting returned before the run finished, so the goal carries the marker.
        assert runtime.store.goal(goal["goal_id"])["inflight_run_id"] == run_id
        # A second submit for the same goal must be refused while the first is in flight.
        assert await runtime.submit_cycle(goal, None, []) is None
        assert len(started) == 1

    asyncio.run(exercise())


def test_settling_a_completed_run_keeps_the_wait_the_run_chose(runtime_env, monkeypatch):
    """Settlement releases the marker; it must not re-schedule the goal immediately."""
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    runtime.store.add_plan(goal["goal_id"], 1, [step(project_id="p1")], [], "拆分", set())
    node = runtime.store.nodes(goal["goal_id"])[0]
    runtime.store.begin(goal["goal_id"], goal["version"], node["node_id"], "run-done")
    assert runtime.store.note_pending_run(goal["goal_id"], goal["version"], "run-done")
    runtime.store.defer(goal["goal_id"], "等新的主运行证据", phase_id=goal["phase_id"], delay=300, stage="wait")
    before = runtime.store.goal(goal["goal_id"])

    class FakeSupervisor:
        def get_run(self, run_id):
            return SimpleNamespace(status="completed")

    monkeypatch.setattr(companion_goal_runtime, "get_chat_supervisor", lambda: FakeSupervisor())
    runtime.settle_finished_runs()

    after = runtime.store.goal(goal["goal_id"])
    assert after["inflight_run_id"] is None
    assert after["next_wake_at"] == before["next_wake_at"]
    assert after["stage"] == "wait"


def test_settling_a_failed_run_applies_node_backoff_and_releases_the_marker(runtime_env, monkeypatch):
    controller, runtime = runtime_env
    goal = user_goal(runtime.store)
    runtime.store.add_plan(goal["goal_id"], 1, [step(project_id="p1")], [], "拆分", set())
    node = runtime.store.nodes(goal["goal_id"])[0]
    runtime.store.begin(goal["goal_id"], goal["version"], node["node_id"], "run-broken")
    assert runtime.store.note_pending_run(goal["goal_id"], goal["version"], "run-broken")

    class FakeSupervisor:
        def get_run(self, run_id):
            return SimpleNamespace(status="interrupted")

    monkeypatch.setattr(companion_goal_runtime, "get_chat_supervisor", lambda: FakeSupervisor())
    runtime.settle_finished_runs()

    settled = runtime.store.goal(goal["goal_id"])
    assert settled["inflight_run_id"] is None
    failed = next(n for n in runtime.store.nodes(goal["goal_id"]) if n["node_id"] == node["node_id"])
    assert failed["status"] == "waiting"
    assert failed["attempts"] == 1
    assert failed["next_wake_at"] is not None
