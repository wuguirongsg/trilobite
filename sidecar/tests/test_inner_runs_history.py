"""自驱轨迹历史列表接口（REQ-57）单测。

验证：按会话列出含 inner_* 事件的 run（含终态）、初始目标可解析、
分页正确、且只读不改变 run 状态。
"""

from __future__ import annotations

import json
import time

from tlb_agent.core.chat_run_supervisor import ChatRunRecord, ChatRunStore


def _make_store(tmp_path):
    return ChatRunStore(tmp_path / "runs.db")


def _seed_run(store, run_id, conversation_id, goal, *, status="completed"):
    store.create_run(ChatRunRecord(
        run_id=run_id,
        conversation_id=conversation_id,
        turn_id=f"companion-loop:{run_id}:1",
        status="running",
        created_at=time.time(),
    ))
    store.append_event(run_id, {
        "type": "inner_ab_loop_started", "run_id": run_id, "goal": goal,
    })
    store.append_event(run_id, {
        "type": "inner_b_goal_received", "goal": goal, "speaker": "B",
    })
    store.update_run(run_id, status=status)


def test_list_inner_runs_returns_terminal_runs_with_goal(tmp_path):
    store = _make_store(tmp_path)
    _seed_run(store, "run-1", "companion:primary", "研究重复实现")
    _seed_run(store, "run-2", "companion:primary", "优化性能")

    runs = store.list_inner_runs("companion:primary")
    ids = [r["run_id"] for r in runs]
    assert set(ids) == {"run-1", "run-2"}
    # 终态 run 也在列表里（这正是 active_runs 覆盖不到的场景）
    assert all(r["status"] == "completed" for r in runs)
    # 初始目标可解析
    goals = {r["run_id"]: store.inner_run_goal(r["run_id"]) for r in runs}
    assert goals["run-1"] == "研究重复实现"
    assert goals["run-2"] == "优化性能"


def test_list_inner_runs_excludes_non_inner_runs(tmp_path):
    store = _make_store(tmp_path)
    # 普通对话 run：没有 inner_* 事件，不应出现在自驱轨迹列表
    store.create_run(ChatRunRecord(
        run_id="plain-1", conversation_id="companion:primary",
        turn_id="t", status="running", created_at=time.time(),
    ))
    store.append_event("plain-1", {"type": "token", "content": "hi"})
    store.update_run("plain-1", status="completed")

    _seed_run(store, "run-1", "companion:primary", "目标A")

    runs = store.list_inner_runs("companion:primary")
    assert [r["run_id"] for r in runs] == ["run-1"]


def test_list_inner_runs_scopes_by_conversation(tmp_path):
    store = _make_store(tmp_path)
    _seed_run(store, "run-a", "companion:primary", "A")
    _seed_run(store, "run-b", "companion:other", "B")
    only_a = store.list_inner_runs("companion:primary")
    assert [r["run_id"] for r in only_a] == ["run-a"]
    all_runs = store.list_inner_runs(None)
    assert {r["run_id"] for r in all_runs} == {"run-a", "run-b"}


def test_list_inner_runs_pagination(tmp_path):
    store = _make_store(tmp_path)
    for i in range(5):
        _seed_run(store, f"run-{i}", "companion:primary", f"目标{i}")
        time.sleep(0.001)
    page1 = store.list_inner_runs("companion:primary", limit=2, offset=0)
    page2 = store.list_inner_runs("companion:primary", limit=2, offset=2)
    assert len(page1) == 2 and len(page2) == 2
    # 按 created_at 降序，两页不重叠
    assert {r["run_id"] for r in page1}.isdisjoint({r["run_id"] for r in page2})


def test_list_inner_runs_is_read_only(tmp_path):
    store = _make_store(tmp_path)
    _seed_run(store, "run-1", "companion:primary", "目标")
    before = store.get_run("run-1").as_dict()
    store.list_inner_runs("companion:primary")
    store.inner_run_goal("run-1")
    after = store.get_run("run-1").as_dict()
    assert before == after  # 只读：状态与字段均未被触碰
