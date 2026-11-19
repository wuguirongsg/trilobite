"""经验成败回填（REQ-251）：前提成立才投票，拦不住要降格。

背景：全仓 `_bump(` 只有 `hit=True`，从不传 `success=True`，所以
`success_count` 恒为 0、`trusted` 不可达。真实数据里 4 条经验被注入
3719 次，成败计数全是 0——注入次数只说明它进了提示词，不说明它有没有用。

这批测试钉住两件事：
1. 没有前提的轮次不投票（否则 success 又变成「跑过多少次」）。
2. 反复拦不住的经验要退回 candidate，trusted 不是单向门。
"""

from __future__ import annotations

import pytest

from tlb_agent.memory.experience import AgentExperienceStore
from tlb_agent.memory.invariants import InvariantChecker


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """经验库一律写进临时目录。

    `AgentExperienceStore` 忽略入参 vault_path，实际写到当前项目 scratch；
    直接构造会把测试数据写进真实经验库（已踩过，只能手工回滚）。
    """
    monkeypatch.setenv("TLB_EXPERIENCE_DIR", str(tmp_path / "memory"))
    return AgentExperienceStore(str(tmp_path))


def _row(store: AgentExperienceStore, sig: str) -> dict:
    for row in store.list_all(include_disabled=True):
        if row["failure_signature"] == sig:
            return row
    raise AssertionError(f"未找到经验条目 {sig}")


def test_success_recorded_only_when_precondition_holds(store):
    """前提成立的轮次记 success；前提不成立的轮次不投票。"""
    store.add_candidate(failure_signature="protocol_leak_in_final",
                        candidate_rule="不要泄漏内部协议标记")

    # 空 applied：没有任何规则的前提成立，不能投票
    store.record_outcome(applied=set(), violated=set())
    assert _row(store, "protocol_leak_in_final")["success_count"] == 0

    store.record_outcome(applied={"protocol_leak_in_final"}, violated=set())
    assert _row(store, "protocol_leak_in_final")["success_count"] == 1


def test_three_successes_reach_trusted(store):
    store.add_candidate(failure_signature="protocol_leak_in_final",
                        candidate_rule="不要泄漏内部协议标记")
    for _ in range(3):
        store.record_outcome(applied={"protocol_leak_in_final"}, violated=set())
    row = _row(store, "protocol_leak_in_final")
    assert row["success_count"] == 3
    assert row["status"] == "trusted"


def test_repeated_failures_demote_trusted_back_to_candidate(store):
    """拦不住的经验不能一直挂着 trusted。

    这里的顺序很关键：如果先判 `success>=3` 再判失败，trusted 一旦拿到
    就再也降不下来（实测 3 次成功后连续 4 次失败仍是 trusted）。
    """
    store.add_candidate(failure_signature="protocol_leak_in_final",
                        candidate_rule="不要泄漏内部协议标记")
    for _ in range(3):
        store.record_outcome(applied={"protocol_leak_in_final"}, violated=set())
    assert _row(store, "protocol_leak_in_final")["status"] == "trusted"

    for _ in range(4):
        store.record_outcome(applied={"protocol_leak_in_final"},
                             violated={"protocol_leak_in_final"})
    row = _row(store, "protocol_leak_in_final")
    assert row["failure_count"] == 4
    assert row["status"] == "candidate"


def test_violated_and_unviolated_split_across_entries(store):
    """同一轮里一条规则成功、另一条失败，各记各的。"""
    store.add_candidate(failure_signature="mention_loaded_but_claimed_unknown",
                        candidate_rule="绑定当前 @ 条目")
    store.add_candidate(failure_signature="protocol_leak_in_final",
                        candidate_rule="不泄漏协议标记")
    store.record_outcome(
        applied={"mention_loaded_but_claimed_unknown", "protocol_leak_in_final"},
        violated={"protocol_leak_in_final"},
    )
    assert _row(store, "mention_loaded_but_claimed_unknown")["success_count"] == 1
    assert _row(store, "protocol_leak_in_final")["failure_count"] == 1


# ---------------------------------------------------------------- 前提判定

def test_mention_signatures_need_loaded_mentions():
    checker = InvariantChecker(mention_statuses=[])
    checker.check_tool_round(["search_files"])
    assert "mention_loaded_but_claimed_unknown" not in checker.applicable_signatures()


def test_mention_signatures_apply_after_loading():
    checker = InvariantChecker(mention_statuses=[{"path": "a.md", "title": "A", "status": "loaded"}])
    checker.check_tool_round(["read_file"])
    assert "mention_loaded_but_claimed_unknown" in checker.applicable_signatures()


def test_repeat_tool_applies_only_after_two_calls():
    """repeat_tool 要连续 3 次同参才触发，1 次调用谈不上「可能触发」。"""
    checker = InvariantChecker(mention_statuses=[])
    checker.check_tool_round(["read_file"])
    assert "repeat_tool:read_file" not in checker.applicable_signatures()
    checker.check_tool_round(["read_file"])
    assert "repeat_tool:read_file" in checker.applicable_signatures()


def test_tool_round_violation_is_remembered_for_final_settlement():
    """工具轮触发的签名必须留到收尾，否则会被误记成 success。

    收尾只看 check_final_answer 查不到 repeat_tool —— 那是工具轮的事，
    由 check_tool_results 判定。
    """
    checker = InvariantChecker(mention_statuses=[])
    for _ in range(3):
        checker.check_tool_results([{"name": "read_file", "args": {"path": "a.md"},
                                     "output": "same"}])
    assert "repeat_tool:read_file" in checker.violated_signatures
