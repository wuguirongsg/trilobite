from __future__ import annotations

import pytest

from inknote_agent.plans.storage import PlanStore


@pytest.fixture
def store(tmp_path):
    from inknote_agent.plans import plan_tools as pt

    PlanStore._instance = None
    instance = PlanStore(db_path=tmp_path / "plans.db")
    PlanStore._instance = instance
    pt.reset_plan_turn_guard()
    yield instance
    PlanStore._instance = None
    pt.reset_plan_turn_guard()


def _create(store: PlanStore) -> object:
    return store.create_plan_from_steps(
        conversation_id="conv-1",
        title="调研方案",
        goal="写一份对比",
        rationale="先搜再写",
        mode="mixed",
        steps=[
            {"title": "检索资料", "description": "搜索来源"},
            {"title": "写对比", "description": "写入工作区文件"},
        ],
    )


def test_create_plan_is_ready(store: PlanStore) -> None:
    plan = _create(store)
    assert plan.status == "ready"
    assert all(step.status == "pending" for step in plan.steps)


def test_start_plan_ready_to_running(store: PlanStore) -> None:
    plan = _create(store)
    started = store.start_plan(plan.id)
    assert started is not None
    assert started.status == "running"


def test_start_plan_running_is_idempotent(store: PlanStore) -> None:
    plan = _create(store)
    store.start_plan(plan.id)
    again = store.start_plan(plan.id)
    assert again is not None
    assert again.status == "running"


def test_start_plan_rejects_cancelled(store: PlanStore) -> None:
    plan = _create(store)
    store.cancel_plan(plan.id)
    assert store.start_plan(plan.id) is None


def test_replace_steps_returns_to_ready(store: PlanStore) -> None:
    plan = _create(store)
    store.start_plan(plan.id)
    updated = store.replace_steps(
        plan.id,
        [{"title": "改后的步骤", "description": "只改这一步"}],
    )
    assert updated is not None
    assert updated.status == "ready"


def test_all_steps_complete_marks_plan_completed(store: PlanStore) -> None:
    plan = _create(store)
    store.start_plan(plan.id)
    for step in plan.steps:
        store.mark_step_status(plan.id, step.id, "completed")
    assert store.get_plan(plan.id).status == "completed"


def test_has_running_plan(store: PlanStore) -> None:
    plan = _create(store)
    assert store.has_running_plan("conv-1") is False
    store.start_plan(plan.id)
    assert store.has_running_plan("conv-1") is True
    assert store.has_running_plan("other") is False


import json

from inknote_agent.plans import plan_tools as pt


def test_create_plan_blocks_start_and_complete_same_request(store: PlanStore) -> None:
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    plan_id = created["plan_id"]
    started = json.loads(tools["start_plan"].invoke({"plan_id": plan_id}))
    assert started["ok"] is False
    assert "等待" in started["error"]
    complete = json.loads(
        pt.mark_step_complete.invoke({
            "plan_id": plan_id,
            "step_id": store.get_plan(plan_id).steps[0].id,
            "summary": "不应发生",
        })
    )
    assert complete["ok"] is False


def test_reset_plan_turn_guard_isolates_across_requests(store: PlanStore) -> None:
    """reset_plan_turn_guard 必须按请求隔离：新请求 reset 后，旧请求创建的 plan_id
    不应再被"本轮刚创建"阻塞，且不会残留到下一次 reset 之后。"""
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    plan_id = created["plan_id"]

    # 同一轮内 start_plan 应被阻止（复现既有行为）
    blocked = json.loads(tools["start_plan"].invoke({"plan_id": plan_id}))
    assert blocked["ok"] is False
    assert "等待" in blocked["error"]

    # 模拟下一次 /chat 请求开始时调用 reset：同一个 plan_id 不应再被视为"本轮刚创建"
    pt.reset_plan_turn_guard()
    started = json.loads(tools["start_plan"].invoke({"plan_id": plan_id}))
    assert started["ok"] is True
    assert started["status"] == "running"

    # 再模拟一次新请求的 reset：guard 不应残留上一个 plan_id
    pt.reset_plan_turn_guard()
    assert pt._created_this_turn(plan_id) is False


def test_update_then_start_same_request_allowed(store: PlanStore) -> None:
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    plan_id = created["plan_id"]
    pt.reset_plan_turn_guard()
    updated = json.loads(
        tools["update_plan"].invoke({
            "plan_id": plan_id,
            "steps": [{"title": "新一步", "description": "改过了"}],
            "title": "",
            "rationale": "",
        })
    )
    assert updated["ok"] is True
    started = json.loads(tools["start_plan"].invoke({"plan_id": plan_id}))
    assert started["ok"] is True
    assert started["status"] == "running"


def test_mark_step_complete_requires_running(store: PlanStore) -> None:
    plan = _create(store)
    pt.reset_plan_turn_guard()
    result = json.loads(
        pt.mark_step_complete.invoke({
            "plan_id": plan.id,
            "step_id": plan.steps[0].id,
            "summary": "太早了",
        })
    )
    assert result["ok"] is False


def test_cancel_plan_tool(store: PlanStore) -> None:
    tools = {tool.name: tool for tool in pt.build_conversation_plan_tools("conv-1")}
    created = json.loads(
        tools["create_plan"].invoke({
            "title": "T",
            "goal": "G",
            "rationale": "R",
            "steps": [
                {"title": "一步", "description": "说明"},
                {"title": "二步", "description": "说明"},
                {"title": "三步", "description": "说明"},
            ],
        })
    )
    pt.reset_plan_turn_guard()
    cancelled = json.loads(tools["cancel_plan"].invoke({"plan_id": created["plan_id"]}))
    assert cancelled["ok"] is True
    assert store.get_plan(created["plan_id"]).status == "cancelled"


def test_save_step_artifact_removed_from_plan_tools() -> None:
    assert "save_step_artifact" not in {tool.name for tool in pt.PLAN_TOOLS}
    names = {tool.name for tool in pt.build_conversation_plan_tools("conv-1")}
    assert "start_plan" in names
    assert "cancel_plan" in names


def test_conversation_plans_block_includes_full_plan_id(store: PlanStore) -> None:
    plan = _create(store)
    block = pt.format_conversation_plans_block("conv-1")
    assert "【当前对话计划】" in block
    assert plan.id in block
    assert plan.title in block
    assert "ready" in block
    assert "禁止截断" in block
    assert pt.format_conversation_plans_block("other") == ""
    assert pt.format_conversation_plans_block("") == ""
