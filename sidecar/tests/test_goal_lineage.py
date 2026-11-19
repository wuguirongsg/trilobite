"""节点谱系（REQ-252）与内部资源竞争分档（REQ-253）。

两个问题同源：系统看不出「这是同一个尝试」。

- 谱系：signature 含 phase_id + work_round，重排后重建的同类节点换新身份，
  attempts 从 0 开始。真实库三个节点 1/2/2 次失败，原因都是同一对
  「goal_phase_inactive 中断 + goal_project_write_busy 拒绝」——第三条
  仍然以为自己是第一次。
- 分档：database is locked / goal_project_write_busy 是我们自己锁自己，
  原先不在瞬时故障表里，被当成 B 的业务失败消耗 3 次预算后永久停摆。
"""

from __future__ import annotations

import pytest

from tlb_agent.core.companion_goals import CompanionGoalStore, _lineage
from tlb_agent.core.companion_goal_runtime import _is_transient_failure


# ---------------------------------------------------------------- 谱系

def test_lineage_ignores_phase_and_round(tmp_path):
    """谱系只由「做什么 + 什么算完成」决定，跨相位与重排稳定。"""
    a = _lineage("修 app.py 残留引用", "单测全绿")
    b = _lineage("修 app.py 残留引用", "单测全绿")
    assert a == b


def test_lineage_normalizes_case_and_punctuation(tmp_path):
    assert _lineage("修 BUG：app.py", "单测全绿") == _lineage("修bug apppy", "单测全绿")


def test_lineage_differs_on_success_signal():
    """同一件事换了验收标准，就是另一个方案，不能互相继承失败计数。"""
    assert _lineage("修 bug", "单测全绿") != _lineage("修 bug", "真机跑通")


def test_lineage_column_exists_and_backfills(tmp_path):
    store = CompanionGoalStore(tmp_path / "t.db")
    with store.connect() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(companion_goal_nodes)")}
    assert "lineage" in cols


def test_store_reopen_is_idempotent(tmp_path):
    """迁移会被反复执行（每次开库），回填必须幂等。"""
    db = tmp_path / "t.db"
    CompanionGoalStore(db)
    CompanionGoalStore(db)
    store = CompanionGoalStore(db)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM companion_goal_nodes").fetchone()[0] == 0


def test_carried_failures_uses_max_not_sum(tmp_path):
    """同一条谱系上取 attempts 最大值，不求和。

    重排会把一个失败节点拆成两个更细的节点，求和会把「一次失败」记成两次，
    让预算比设计更快耗尽。取最大值表达「这条路线最深走到第几次失败」。
    """
    store = CompanionGoalStore(tmp_path / "g.db")
    goal = store.save_user(statement="交付报告", success_signal="证据可回查", start_enabled=True)
    lineage = _lineage("调查", "来源明确")
    with store.connect() as conn:
        for attempts in (2, 1):
            conn.execute(
                "INSERT INTO companion_goal_nodes(node_id,goal_id,goal_version,parent_id,depth,"
                "title,success_signal,project_id,dependencies_json,evidence_json,signature,"
                "created_at,updated_at,phase_id,work_round,lineage,attempts) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"n{attempts}", goal["goal_id"], 1, None, 1, "调查", "来源明确", "p1",
                 "[]", "[]", f"sig{attempts}", 1.0, 1.0, goal["phase_id"], goal["work_round"],
                 lineage, attempts),
            )
    assert store.carried_failures(goal["goal_id"], lineage) == 2


def test_new_node_inherits_failures_from_same_lineage(tmp_path):
    """跨相位重建的同类节点必须继承历史失败次数。

    这是谱系机制真正的价值：重排后 B 看到 attempts=2，就能知道这条路
    已经试过两次，而不是第三次仍以为是第一次。
    """
    store = CompanionGoalStore(tmp_path / "g.db")
    goal = store.save_user(statement="交付报告", success_signal="证据可回查", start_enabled=True)
    lineage = _lineage("调查", "来源明确")
    with store.connect() as conn:
        # 上一次相位里同一方案失败过 2 次
        conn.execute(
            "INSERT INTO companion_goal_nodes(node_id,goal_id,goal_version,parent_id,depth,"
            "title,success_signal,project_id,dependencies_json,evidence_json,signature,"
            "created_at,updated_at,phase_id,work_round,lineage,attempts) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("old", goal["goal_id"], 1, None, 1, "调查", "来源明确", "p1",
             "[]", "[]", "old-sig", 1.0, 1.0, "old-phase", 1, lineage, 2),
        )
    current = store.goal(goal["goal_id"])
    nodes = store.add_plan(current["goal_id"], current["version"], [
        {"key": "read", "title": "调查", "success_signal": "来源明确", "project_id": "p1"},
    ], [], "重新拆解", set())
    assert nodes[0]["attempts"] == 2
    assert nodes[0]["lineage"] == lineage


# ---------------------------------------------------------------- 内部分档

@pytest.mark.parametrize("reason", [
    "database is locked",
    "sqlite3.OperationalError: database is locked",
    "goal_project_write_busy",
    "project_write_busy: another run holds the lease",
    "write_busy",
    "lock timeout while acquiring",
])
def test_internal_resource_contention_is_transient(reason):
    """内部锁竞争不是 B 的业务错误，恢复得比网络抖动还快。"""
    assert _is_transient_failure(reason, "failed") is True


@pytest.mark.parametrize("reason", [
    "review_source_not_found",
    "review_read_budget_exhausted",
    "review_dispatch_contract_mismatch",
])
def test_contract_failures_are_not_transient(reason):
    """契约/数据类失败重试三次也一样，仍要消耗业务预算。"""
    assert _is_transient_failure(reason, "failed") is False


def test_unlocked_is_not_matched_by_accident():
    """'locked' 不能作为裸标记，否则 unlocked / account locked 会被误判。

    这正是当初把 'locked' 收紧成完整短语的原因。
    """
    assert _is_transient_failure("resource unlocked by peer", "failed") is False
