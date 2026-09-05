from __future__ import annotations

import asyncio
import json

from langchain_core.messages import AIMessage

from inknote_agent.plans import executor as plan_executor
from inknote_agent.plans.models import PlanRun, PlanStep


class _EmptyPlanStore:
    def get_plan(self, _plan_id: str):
        return None


def _plan(goal: str) -> PlanRun:
    return PlanRun(
        title="测试计划",
        goal=goal,
        rationale="验证任务复盘",
        mode="research",
        created_at=1,
        updated_at=1,
    )


async def _events(stream) -> list[dict]:
    result: list[dict] = []
    async for chunk in stream:
        assert chunk.startswith("data: ")
        result.append(json.loads(chunk[6:]))
    return result


def test_plan_review_counts_successful_plan_tools(monkeypatch) -> None:
    calls = {"count": 0}

    class _Graph:
        async def astream(self, state, **kwargs):
            calls["count"] += 1
            yield "values", {"messages": [AIMessage(content="已完成调研。")]}

    def _build_graph(tools, ledger, *, plan_id=""):
        ledger.record_result(
            "web_search",
            source="plan",
            output="返回 3 个来源",
            context={"plan_id": plan_id},
        )
        return _Graph()

    monkeypatch.setattr(plan_executor, "_build_executor_tools", lambda plan: [])
    monkeypatch.setattr(plan_executor, "_build_graph", _build_graph)
    monkeypatch.setattr(
        plan_executor.PlanStore,
        "get",
        staticmethod(lambda: _EmptyPlanStore()),
    )

    events = asyncio.run(_events(plan_executor.run_plan_executor(_plan("调研 Agent 评测方法"))))

    reviews = [event for event in events if event.get("type") == "reflection"]
    assert calls["count"] == 1
    assert reviews
    assert "已计入Plan内部执行" in reviews[0]["content"]


def test_plan_review_retries_once_when_search_was_not_executed(monkeypatch) -> None:
    calls = {"count": 0}

    class _Graph:
        async def astream(self, state, **kwargs):
            calls["count"] += 1
            yield "values", {"messages": [AIMessage(content="给出了一段普通回答。")]}

    def _build_graph(tools, ledger, *, plan_id=""):
        ledger.record_result(
            "get_plan_steps",
            source="plan",
            output='{"pending_count": 1}',
            context={"plan_id": plan_id},
        )
        return _Graph()

    monkeypatch.setattr(plan_executor, "_build_executor_tools", lambda plan: [])
    monkeypatch.setattr(plan_executor, "_build_graph", _build_graph)
    monkeypatch.setattr(
        plan_executor.PlanStore,
        "get",
        staticmethod(lambda: _EmptyPlanStore()),
    )

    events = asyncio.run(_events(plan_executor.run_plan_executor(_plan("搜索并调研 Agent 评测方法"))))

    reviews = [event for event in events if event.get("type") == "reflection"]
    assert calls["count"] == 2
    assert reviews[0]["content"].startswith("任务复盘发现缺口")


def test_plan_review_retries_when_persisted_steps_are_unfinished(monkeypatch) -> None:
    calls = {"count": 0}
    pending_plan = _plan("调研 Agent 评测方法")
    pending_plan.steps = [
        PlanStep(
            index=1,
            title="检索资料",
            description="搜索论文",
            status="pending",
            created_at=1,
            updated_at=1,
        )
    ]

    class _Graph:
        async def astream(self, state, **kwargs):
            calls["count"] += 1
            yield "values", {"messages": [AIMessage(content="已经给出总结。")]}

    class _PendingStore:
        def get_plan(self, _plan_id: str):
            return pending_plan

    def _build_graph(tools, ledger, *, plan_id=""):
        ledger.record_result(
            "web_search",
            source="plan",
            output="返回 3 个来源",
            context={"plan_id": plan_id},
        )
        return _Graph()

    monkeypatch.setattr(plan_executor, "_build_executor_tools", lambda plan: [])
    monkeypatch.setattr(plan_executor, "_build_graph", _build_graph)
    monkeypatch.setattr(
        plan_executor.PlanStore,
        "get",
        staticmethod(lambda: _PendingStore()),
    )

    events = asyncio.run(_events(plan_executor.run_plan_executor(pending_plan)))

    reviews = [event for event in events if event.get("type") == "reflection"]
    assert calls["count"] == 2
    assert "计划仍有 1 个步骤未完成" in reviews[0]["content"]
