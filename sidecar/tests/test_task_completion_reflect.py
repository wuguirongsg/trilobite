"""任务结束前复盘（替代「仅写笔记前反思」重心）。"""

from __future__ import annotations

from tlb_agent.memory.task_completion_reflect import review_task_completion
from tlb_agent.memory.tool_execution import ToolExecutionLedger


def test_disabled_always_ok() -> None:
    result = review_task_completion(
        user_goal="写一篇关于 Rust 的笔记",
        tool_names=[],
        draft_answer="好的",
        enabled=False,
    )
    assert result["ok"] is True
    assert result.get("visible") is False


def test_simple_greeting_ok_without_tools() -> None:
    result = review_task_completion(
        user_goal="你好",
        tool_names=[],
        draft_answer="你好，我是 InkAgent。",
        enabled=True,
    )
    assert result["ok"] is True
    assert result.get("visible") is False


def test_incomplete_note_task_is_visible() -> None:
    result = review_task_completion(
        user_goal="帮我写一篇关于本地 AI 的笔记并保存",
        tool_names=["web_search"],
        draft_answer="我已经整理好了内容，如下……",
        enabled=True,
    )
    assert result["ok"] is False
    assert result.get("visible") is True


def test_create_note_requested_but_not_called() -> None:
    result = review_task_completion(
        user_goal="帮我写一篇关于本地 AI 的笔记并保存",
        tool_names=["web_search"],
        draft_answer="我已经整理好了内容，如下……",
        enabled=True,
    )
    assert result["ok"] is False
    assert "write_file" in result["continue_prompt"] or "保存" in result["continue_prompt"]
    assert result["summary"]


def test_empty_draft_after_tools_incomplete() -> None:
    result = review_task_completion(
        user_goal="搜索一下 Trilobite 是什么并总结",
        tool_names=["web_search"],
        draft_answer="",
        enabled=True,
    )
    assert result["ok"] is False


def test_completed_note_task_ok() -> None:
    result = review_task_completion(
        user_goal="保存一篇关于 Z3 的笔记",
        tool_names=["write_file"],
        draft_answer="已保存笔记「Z3 入门」。",
        enabled=True,
    )
    assert result["ok"] is True
    assert result.get("visible") is True
    assert result["summary"].startswith("任务复盘通过")


def test_short_substantive_task_is_visible() -> None:
    result = review_task_completion(
        user_goal="解释Z3",
        tool_names=[],
        draft_answer="Z3 是一个 SMT 求解器。",
        enabled=True,
    )
    assert result["ok"] is True
    assert result.get("visible") is True


def test_nested_deep_analysis_search_counts_as_completed_search() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result(
        "search_arxiv",
        source="deep_analysis",
        output="返回 5 篇 GraphRAG 论文",
    )
    ledger.record_result(
        "run_deep_analysis",
        source="parent",
        output='{"ok": true, "artifact": {"partial": false}}',
    )

    result = review_task_completion(
        user_goal="请深入调研并调用 search_arxiv 比较 GraphRAG 论文",
        draft_answer="已完成论文检索和比较。",
        tool_executions=ledger.snapshot(),
        enabled=True,
    )

    assert result["ok"] is True
    assert "已计入Deep Analysis内部执行" in result["summary"]


def test_failed_nested_search_does_not_count_as_completed_search() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result(
        "search_arxiv",
        source="deep_analysis",
        output="搜索失败: network unavailable",
    )
    ledger.record_result(
        "run_deep_analysis",
        source="parent",
        output='{"ok": true, "artifact": {"partial": false}}',
    )

    result = review_task_completion(
        user_goal="请调研并调用 search_arxiv 查找论文",
        draft_answer="没有取得论文结果。",
        tool_executions=ledger.snapshot(),
        enabled=True,
    )

    assert result["ok"] is False
    assert "未成功使用搜索类工具" in result["summary"]


def test_failed_search_is_not_hidden_when_no_other_tool_succeeded() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result(
        "web_search",
        source="parent",
        output="搜索失败: timeout",
    )

    result = review_task_completion(
        user_goal="搜索一下最新资料",
        draft_answer="搜索服务暂时不可用。",
        tool_executions=ledger.snapshot(),
        enabled=True,
    )

    assert result["ok"] is False
    assert "未成功使用搜索类工具" in result["summary"]


def test_partial_deep_analysis_requires_completion_retry() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result(
        "web_search",
        source="deep_analysis",
        output="返回 3 个来源",
    )
    ledger.record_result(
        "run_deep_analysis",
        source="parent",
        output='{"ok": true, "artifact": {"partial": true}}',
    )

    result = review_task_completion(
        user_goal="请深入调研这个问题",
        draft_answer="目前只完成了部分分析。",
        tool_executions=ledger.snapshot(),
        enabled=True,
    )

    assert result["ok"] is False
    assert "仍标记为未完成" in result["summary"]


def test_mentioning_deep_analysis_is_not_a_requirement() -> None:
    """用户只是提到「深度分析」这个词（例如在评价结果面板），不等于要求做分析。

    复盘不应据此断言「用户明确要求深度分析」——那是代码在猜意图，
    还会在用户可见处陈述一个没发生的事实。
    """
    result = review_task_completion(
        user_goal="现在深度分析给出的结果包括主张证据反例，用个面板包装一下",
        draft_answer="已改成六分区面板。",
        tool_names=["edit_file"],
        enabled=True,
    )
    assert result["ok"] is True
    assert "深度分析" not in result["summary"]


def test_outline_without_checkpoint_is_still_reported() -> None:
    """分析已经开场却没交检查点：这是真实缺口，与用户措辞无关。"""
    result = review_task_completion(
        user_goal="帮我看下这个报错",
        draft_answer="可能是反馈回路。",
        tool_names=["web_search", "submit_analysis_outline"],
        enabled=True,
    )
    assert result["ok"] is False
    assert "分析检查点" in result["summary"]

    passed = review_task_completion(
        user_goal="帮我看下这个报错",
        draft_answer="检查点已记录当前判断。",
        tool_names=["web_search", "submit_analysis_outline", "submit_analysis_checkpoint"],
        enabled=True,
    )
    assert passed["ok"] is True


def test_plan_executor_tools_are_included_in_review() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result(
        "get_plan_steps",
        source="plan",
        output='{"pending_count": 1}',
    )
    ledger.record_result(
        "web_search",
        source="plan",
        output="返回调研结果",
    )
    ledger.record_result(
        "write_file",
        source="plan",
        output='{"ok": true, "artifact": {"id": "a1"}}',
    )

    result = review_task_completion(
        user_goal="调研本地 AI 并形成计划产物",
        draft_answer="计划研究步骤已经完成。",
        tool_executions=ledger.snapshot(),
        enabled=True,
    )

    assert result["ok"] is True
    assert "已计入Plan内部执行" in result["summary"]
