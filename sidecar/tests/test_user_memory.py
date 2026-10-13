"""UserMemory / InvariantChecker / pre_save / experience 单元测试。"""

from __future__ import annotations

from pathlib import Path

from tlb_agent.memory.experience import AgentExperienceStore
from tlb_agent.memory.invariants import InvariantChecker
from tlb_agent.memory.pre_save_reflect import pre_save_check
from tlb_agent.memory.run_trace import RunTraceRecorder
from tlb_agent.memory.user_memory import UserMemoryStore


def test_user_memory_remember_and_recall(tmp_path: Path) -> None:
    store = UserMemoryStore(str(tmp_path))
    store.remember("我喜欢用中文输出研究结论", kind="preference")
    store.remember("正在研究 Trilobite Agent 架构", kind="topic")
    hits = store.recall("中文输出", k=3)
    assert hits
    assert "中文" in hits[0]["content"]
    prompt = store.format_for_prompt("研究结论偏好")
    assert "【用户相关记忆】" in prompt


def test_user_memory_remember_is_idempotent(tmp_path: Path) -> None:
    """相同 kind+content 重复写入不应新增行，只刷新 last_used_at。"""
    store = UserMemoryStore(str(tmp_path))
    first = store.remember("我喜欢用中文输出研究结论", kind="preference")
    second = store.remember("我喜欢用中文输出研究结论", kind="preference")
    assert first["id"] == second["id"]
    assert len(store.list_all()) == 1
    # 同内容不同 kind 视为两条不同记忆
    store.remember("我喜欢用中文输出研究结论", kind="topic")
    assert len(store.list_all()) == 2
    # 空内容仍然报错
    import pytest as _pytest

    with _pytest.raises(ValueError):
        store.remember("   ")


def test_invariant_mention_contradiction() -> None:
    checker = InvariantChecker(
        mention_statuses=[{"path": "a.md", "title": "Marketing Plan", "status": "loaded"}]
    )
    vs = checker.check_narration("我不确定是哪一篇笔记")
    assert any(v.code == "MENTION_IDENTITY_CONTRADICTION" for v in vs)

    vs2 = checker.check_tool_round(["list_dir"], narration="")
    assert any(v.code == "REDUNDANT_NOTE_LOOKUP" for v in vs2)


def test_repeated_tool_name_with_changing_args_is_progress() -> None:
    checker = InvariantChecker()
    for query in ("候选方向 A", "候选方向 B", "候选方向 C", "候选方向 D"):
        violations = checker.check_tool_results([
            {"name": "web_search", "args": {"query": query}, "output": query}
        ])
        assert not any(v.code == "REPEATED_TOOL_LOOP" for v in violations)


def test_same_tool_and_args_with_changing_results_is_progress() -> None:
    checker = InvariantChecker()
    for result in ("任务仍在运行 10%", "任务仍在运行 40%", "任务已完成"):
        violations = checker.check_tool_results([
            {"name": "poll_status", "args": {"task_id": "1"}, "output": result}
        ])
        assert not any(v.code == "REPEATED_TOOL_LOOP" for v in violations)


def test_same_tool_attempt_only_warns_after_three_stalled_results() -> None:
    checker = InvariantChecker()
    call = {"name": "web_search", "args": {"query": "same"}, "output": "same result"}

    assert checker.check_tool_results([call]) == []
    assert checker.check_tool_results([call]) == []
    violations = checker.check_tool_results([call])

    assert [v.code for v in violations] == ["REPEATED_TOOL_LOOP"]
    assert checker.check_tool_results([call]) == []


def test_repeated_failures_ignore_dynamic_error_text() -> None:
    checker = InvariantChecker()
    violations = []
    for request_id in ("req-1", "req-2", "req-3"):
        violations = checker.check_tool_results([
            {
                "name": "web_search",
                "args": {"query": "same"},
                "output": f"搜索失败: timeout ({request_id})",
            }
        ])

    assert [v.code for v in violations] == ["REPEATED_TOOL_LOOP"]


def test_pre_save_blocks_short_content() -> None:
    bad = pre_save_check(title="t", content="", enabled=True)
    assert bad["ok"] is False
    ok = pre_save_check(title="完整标题", content="任意非空正文", enabled=True)
    assert ok["ok"] is True
    skipped = pre_save_check(title="", content="", enabled=False)
    assert skipped["ok"] is True


def test_experience_and_trace(tmp_path: Path) -> None:
    exp = AgentExperienceStore(str(tmp_path))
    e1 = exp.add_candidate(
        failure_signature="mention_loaded_but_claimed_unknown",
        candidate_rule="loaded mention 时不得声称未知",
        provider="deepseek",
    )
    assert e1["status"] == "candidate"
    e2 = exp.add_candidate(
        failure_signature="mention_loaded_but_claimed_unknown",
        candidate_rule="loaded mention 时不得声称未知",
        provider="deepseek",
    )
    assert e2["hit_count"] >= 2
    assert e2["status"] == "active"
    block = exp.format_for_prompt(query="这篇笔记", provider="deepseek")
    assert "【本次运行相关经验】" in block

    trace = RunTraceRecorder(str(tmp_path), conversation_id="c1")
    trace.set_meta(provider="deepseek", model="x", context={"mentions": []})
    trace.add_round(narration="hi", tool_calls=["list_dir"])
    trace.add_violations(["REDUNDANT_NOTE_LOOKUP"])
    path = trace.finalize("done")
    assert path.exists()

def test_user_memory_delete_and_clear(tmp_path: Path) -> None:
    store = UserMemoryStore(str(tmp_path))
    a = store.remember("偏好 A", kind="preference")
    b = store.remember("主题 B", kind="topic")
    # 重复写入同一内容不应再新增行（幂等）
    store.remember("偏好 A", kind="preference")
    assert len(store.list_all()) == 2
    assert store.delete(a["id"]) is True
    remaining = store.list_all()
    assert len(remaining) == 1
    assert remaining[0]["id"] == b["id"]
    assert store.delete("missing") is False
    n = store.clear()
    assert n == 1
    assert store.list_all() == []



def test_final_answer_protocol_leak_guard_covers_fullwidth_and_double_bars() -> None:
    """REQ-77：自检要认全角/双竖线/空格变体，但不能把「DSML」一词当泄漏。"""
    checker = InvariantChecker()

    for leaked in (
        "<|DSML|tool_calls>",
        "<｜DSML｜invoke name=\"shell_exec\">",
        "<｜｜DSML｜｜ calls>",
        "< | DSML | invoke>",
    ):
        codes = [v.code for v in checker.check_final_answer(f"结论如下。{leaked}")]
        assert "PROTOCOL_LEAK" in codes, leaked

    assert not any(
        v.code == "PROTOCOL_LEAK"
        for v in checker.check_final_answer("DSML 标记是 DeepSeek 的工具调用格式。")
    )
