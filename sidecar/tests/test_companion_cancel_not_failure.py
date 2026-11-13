"""用户取消与进程重启不该被记成 A 的失败。

背景：A 侧原本按「run 终态不是 completed/awaiting_auth 就算失败」上报
kind='blocked'，目标侧再把 blocked 计成 failed、attempts+1 并退避。于是
用户点一次取消，系统就扣 A 一次重试预算，还对外写成「A 执行失败或中断」。
取消三次，一个节点就会被判死——那既不是目标的错，也不是 A 的错。

这里守的是分类口径：环境性停止（cancelled / interrupted）与真实失败
（failed）在任务状态与重试预算两处都必须区分开。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tlb_agent.core import companion_a, companion_b, companion_messages, host_client
from tlb_agent.core.companion_a import CompanionAProcessor
from tlb_agent.core.companion_b import CompanionBProcessor
from tlb_agent.core.companion_goal_runtime import CompanionGoalRuntime
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore


# --- A 侧分类口径 ---------------------------------------------------------

@pytest.mark.parametrize("run_status,expected", [
    ("cancelled", True),
    ("interrupted", True),
    ("failed", False),
    ("completed", False),
    (None, False),  # 缺记录时调用处已替换成 interrupted，这里不再兜底
])
def test_environmental_stops_are_recognised(run_status, expected):
    """取消与重启属环境性停止；failed / completed 不是。"""
    assert companion_a._is_environmental_stop(run_status) is expected


def test_missing_run_record_is_treated_as_restart():
    """run 记录缺失时按进程重启处理，不能算 A 的失败。

    调用处（_drain）在 finished is None 时把 outcome 置为 interrupted，这个
    映射是「缺失不等于失败」的实际落点，所以单独守一次。
    """
    import inspect
    source = inspect.getsource(CompanionAProcessor._drain)
    assert 'finished.status if finished else "interrupted"' in source


def test_cancel_report_does_not_claim_failure(tmp_path, monkeypatch):
    """取消上报的 kind 与其文案都不能写成「A 执行失败」。"""
    store = CompanionMessageStore(tmp_path / "runs.db")
    monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
    monkeypatch.setattr(companion_b, "get_companion_b_processor",
                        lambda: SimpleNamespace(kick=lambda _c: None))
    store.create_task(task_id="task-1", conversation_id="companion:one", objective="检查",
                      success_signal="有结果", project_id="project-1", binding_version=2)
    trigger = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_b", kind="task", content="检查", idempotency_key="b-task",
    )
    store.set_task_status("companion:one", "task-1", "running", allowed=("queued",))

    CompanionAProcessor(store)._report_environmental_stop(trigger, "cancelled", None)

    message = [m for m in store.messages_after("companion:one", thread_id="companion-task:task-1")
               if m["sender"] == "agent_a"][-1]
    assert message["kind"] == "interrupted", "环境性停止不能用 blocked 上报"
    assert "用户取消" in message["content"]
    assert "A 执行失败" not in message["content"], "取消不是失败，不能这样对外描述"
    assert "未消耗重试预算" in message["content"]


def test_real_failure_report_still_says_failure(tmp_path, monkeypatch):
    """真实失败的上报不能被削弱：它必须仍然是 blocked + 失败措辞。"""
    store = CompanionMessageStore(tmp_path / "runs.db")
    monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
    monkeypatch.setattr(companion_b, "get_companion_b_processor",
                        lambda: SimpleNamespace(kick=lambda _c: None))
    store.create_task(task_id="task-1", conversation_id="companion:one", objective="检查",
                      success_signal="有结果", project_id="project-1", binding_version=2)
    trigger = store.append_agent(
        conversation_id="companion:one", task_id="task-1", channel="a_b",
        sender="agent_b", kind="task", content="检查", idempotency_key="b-task",
    )
    store.set_task_status("companion:one", "task-1", "running", allowed=("queued",))

    CompanionAProcessor(store)._report_failure(trigger, "模型调用失败", None)

    message = [m for m in store.messages_after("companion:one", thread_id="companion-task:task-1")
               if m["sender"] == "agent_a"][-1]
    assert message["kind"] == "blocked"
    assert "A 执行失败" in message["content"]


# --- B 侧 kind → 任务状态映射 --------------------------------------------

@pytest.mark.parametrize("kind,expected", [
    ("result", "completed"),
    ("blocked", "blocked"),
    ("interrupted", "interrupted"),
    ("progress", "waiting_for_user"),
])
def test_b_maps_environmental_stop_without_failure_semantics(tmp_path, monkeypatch, kind, expected):
    """A 的 kind 决定任务落点：interrupted 不能变成 blocked（那是失败语义）。"""
    async def exercise():
        store = CompanionMessageStore(tmp_path / "runs.db")
        monkeypatch.setattr(companion_messages, "get_companion_message_store", lambda: store)
        monkeypatch.setattr(host_client, "get_companion_project_scope", lambda _: {
            "binding": {"projectId": "project-1", "bindingVersion": 2}
        })

        async def prepare(req):
            req._run_llm_config = {"provider": "openai", "model": "test", "baseUrl": ""}
            return req._run_llm_config

        monkeypatch.setattr("tlb_agent.core.chat_run_supervisor.prepare_run_llm", prepare)
        b = CompanionBProcessor(store)
        monkeypatch.setattr(companion_b, "get_companion_b_processor", lambda: b)
        store.create_task(task_id="task-1", conversation_id="companion:one", objective="检查",
                          success_signal="有结果", project_id="project-1", binding_version=2)
        goals = CompanionGoalStore(store.db_path)
        goal = goals.save_user(statement="交付报告", success_signal="证据可回查", start_enabled=True)
        nodes = goals.add_plan(goal["goal_id"], goal["version"], [
            {"key": "read", "title": "调查", "success_signal": "来源明确", "project_id": "project-1"},
        ], [], "先调查再报告", set())
        goals.link_task(goals.goal(goal["goal_id"]), nodes[0]["node_id"], "task-1")

        store.append_agent(conversation_id="companion:one", task_id="task-1", channel="a_b",
                           sender="agent_a", kind=kind, content="A 的结果",
                           idempotency_key=f"a-result:{kind}")
        store.set_task_status("companion:one", "task-1", "waiting_for_b",
                              allowed=("queued", "running"))
        b.kick("companion:one")
        for _ in range(200):
            if store.task_for_conversation("companion:one", "task-1")["status"] != "waiting_for_b":
                return store.task_for_conversation("companion:one", "task-1")["status"]
            await asyncio.sleep(0.02)
        raise AssertionError("B did not consume the A report")

    assert asyncio.run(exercise()) == expected


# --- 目标侧重试预算 -------------------------------------------------------

def _goal_env(tmp_path):
    path = tmp_path / "goal.db"
    messages = CompanionMessageStore(path)
    store = CompanionGoalStore(path)
    goal = store.save_user(statement="交付报告", success_signal="证据可回查", start_enabled=True)
    nodes = store.add_plan(goal["goal_id"], goal["version"], [
        {"key": "read", "title": "调查", "success_signal": "来源明确", "project_id": "p1"},
    ], [], "先调查再报告", set())
    runtime = CompanionGoalRuntime(SimpleNamespace(messages=messages))
    return store, runtime, goal, nodes[0]


def _attach_task(store, node, status):
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO companion_tasks(task_id,conversation_id,objective,success_signal,revision,status,created_at)"
            " VALUES ('t1','companion:one','调查','来源明确',1,?,0)", (status,))
        conn.execute("UPDATE companion_goal_nodes SET task_id='t1', status='running' WHERE node_id=?",
                     (node["node_id"],))


def _run_reconcile(runtime, monkeypatch, status):
    task_row = {"status": status, "task_id": "t1", "revision": 1}
    monkeypatch.setattr(runtime, "task", lambda task_id: task_row)
    monkeypatch.setattr(runtime.reviews, "unseen_control", lambda *a, **k: True)
    monkeypatch.setattr(runtime.reviews, "task_state", lambda task_id: task_row)
    monkeypatch.setattr(runtime.reviews, "due", lambda *a, **k: True)
    monkeypatch.setattr(runtime, "_run_in_flight", lambda run_id: False)
    runtime.reconcile()


def test_reconcile_treats_interrupted_as_environmental_not_failure(tmp_path, monkeypatch):
    """中断不消耗重试预算：节点 attempts 保持 0，但仍安排重新诊断。"""
    store, runtime, goal, node = _goal_env(tmp_path)
    _attach_task(store, node, "interrupted")
    _run_reconcile(runtime, monkeypatch, "interrupted")

    after = next(n for n in store.nodes(goal["goal_id"]) if n["node_id"] == node["node_id"])
    assert after["attempts"] == 0, "进程中断不是目标失败，不该消耗重试预算"
    assert after["status"] == "evaluating"
    current = store.goal(goal["goal_id"])
    assert current["next_wake_at"] is not None, "中断后仍要重新诊断，不能就此停住"
    assert current["next_wake_at"] - __import__("time").time() <= 30, "环境性停止应快速重试"


def test_reconcile_still_backs_off_on_real_failure(tmp_path, monkeypatch):
    """真正 blocked 仍要计数并退避：别为了取消问题把失败退避一起削掉。"""
    store, runtime, goal, node = _goal_env(tmp_path)
    _attach_task(store, node, "blocked")
    _run_reconcile(runtime, monkeypatch, "blocked")

    after = next(n for n in store.nodes(goal["goal_id"]) if n["node_id"] == node["node_id"])
    assert after["attempts"] == 1, "真实失败必须仍然计数"
    current = store.goal(goal["goal_id"])
    assert current["next_wake_at"] is not None
    import time
    assert current["next_wake_at"] - time.time() > 60, "真实失败应按退避延迟，而不是立刻重试"
