from __future__ import annotations

import pytest

from inknote_agent.plans.storage import PlanStore


@pytest.fixture
def store(tmp_path):
    PlanStore._instance = None
    instance = PlanStore(db_path=tmp_path / "plans.db")
    PlanStore._instance = instance
    yield instance
    PlanStore._instance = None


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
