from __future__ import annotations

from tlb_agent.memory.tool_execution import ToolExecutionLedger, classify_tool_result


def test_classifies_explicit_tool_failures_and_denials() -> None:
    assert classify_tool_result("web_search", "搜索失败: timeout") == "error"
    assert classify_tool_result("query_database", '{"ok": false, "error": "denied"}') == "error"
    assert classify_tool_result("curl_fetch", "用户拒绝了执行授权，该操作已取消。") == "denied"


def test_refused_destructive_write_is_not_a_success() -> None:
    refusal = "拒绝写入：新内容为空，会清空原文件（3593 字符）。若确需清空，请传 force=true。"
    assert classify_tool_result("edit_file", refusal) == "error"


def test_deep_analysis_partial_is_preserved() -> None:
    status = classify_tool_result(
        "run_deep_analysis",
        '{"ok": true, "artifact": {"partial": true}}',
    )
    assert status == "partial"


def test_ledger_returns_only_successful_tool_names() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result("search_arxiv", source="deep_analysis", output="5 results")
    ledger.record_result("web_search", source="plan", output="搜索失败: offline")
    ledger.record_error("python_repl", source="parent", error="sandbox failed")

    assert ledger.successful_tool_names() == ["search_arxiv"]
    assert [record.source for record in ledger.snapshot()] == [
        "deep_analysis",
        "plan",
        "parent",
    ]

