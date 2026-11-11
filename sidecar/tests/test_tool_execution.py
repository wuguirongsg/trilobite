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


def test_shell_exit_status_takes_precedence_over_log_keywords() -> None:
    for name in ("shell_exec", "shell_exec_global"):
        assert classify_tool_result(name, "shell=cmd.exe exit_code=0\n操作已取消\n执行错误: sample") == "success"
        assert classify_tool_result(name, "shell=cmd.exe exit_code=7\nfailed") == "error"
        assert classify_tool_result(name, "执行错误: shell=cmd.exe exit_code=0 timed_out=true\n操作已取消") == "error"
        assert classify_tool_result(name, "shell=cmd.exe\n命令执行超时（30s，已终止整个进程树）") == "error"


def test_timed_out_shell_is_not_successful_in_completion_ledger() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result("shell_exec", source="parent", output="执行错误: shell=cmd.exe timed_out=true\nchecking")
    assert ledger.successful_tool_names() == []


def test_explicit_protocol_status_preserves_business_error_field() -> None:
    ledger = ToolExecutionLedger()
    record = ledger.record_result("mcp_example__query", source="parent", output='{"error": "a field"}', status="success")
    assert record.status == "success"

