"""证据行规则：历史工具轨迹只保留一行可核对结论。"""

from __future__ import annotations

from tlb_agent.core.tool_evidence import (
    MAX_EVIDENCE_CHARS,
    build_tool_evidence,
    summarize_tool_args,
)


def test_summarize_args_keeps_verifiable_fields_and_clips_long_values():
    summary = summarize_tool_args({
        "command": "git log --oneline -1",
        "path": "src/" + "a" * 300,
    })
    assert 'command="git log --oneline -1"' in summary
    assert "…" in summary
    assert len(summary) <= MAX_EVIDENCE_CHARS + 120


def test_summarize_args_reports_bulk_values_as_size_only():
    summary = summarize_tool_args({
        "path": "note.md",
        "content": "正文" * 5000,
        "old_str": "x" * 100,
    })
    assert "path=note.md" in summary
    assert "content=<10000字符>" in summary
    assert "正文" not in summary


def test_summarize_args_keeps_small_unknown_scalars():
    summary = summarize_tool_args({"path": "a.md", "offset": 1, "limit": 40})
    assert "offset=1" in summary
    assert "limit=40" in summary


def test_summarize_args_empty_for_non_dict():
    assert summarize_tool_args(None) == ""
    assert summarize_tool_args({}) == ""


def test_shell_evidence_reports_exit_code_and_first_output_line():
    output = (
        'shell=/bin/sh exit_code=0 timeout_seconds=120 encoding=utf-8\n'
        "ui/src/a.ts:51: const TOOL_TRACE_MAX_ENTRIES = 12;\n"
        "more lines"
    )
    assert build_tool_evidence("shell_exec", output) == (
        "exit=0 · ui/src/a.ts:51: const TOOL_TRACE_MAX_ENTRIES = 12;"
    )


def test_shell_evidence_handles_empty_body():
    output = "shell=/bin/sh exit_code=0 timeout_seconds=120 encoding=utf-8\n"
    assert build_tool_evidence("shell_exec", output) == "exit=0"


def test_read_file_evidence_reports_line_count_and_first_line():
    output = (
        'path_meta: unit=line offset=30 lines=30-149/541 total_lines=541 next_line=150\n'
        "\n"
        "import re\n"
        "more"
    )
    evidence = build_tool_evidence("read_file", output)
    assert evidence.startswith("已读 541 行 · import re")
    assert "\n" not in evidence


def test_search_evidence_reports_hit_count_and_first_hit():
    output = "搜索「reasoning_content」，返回 22 条：\nsidecar/a.py:2033: x = 1\n"
    assert build_tool_evidence("search_files", output) == (
        "命中 22 条 · sidecar/a.py:2033: x = 1"
    )


def test_write_evidence_keeps_result_line():
    output = "已更新：sidecar/a.py updated=true mode=str_replace body_chars=176308 delta=64"
    assert build_tool_evidence("edit_file", output).startswith("已更新：sidecar/a.py")


def test_failure_reports_reason_before_result():
    output = "shell=/bin/sh exit_code=2\nfatal: not a git repository"
    evidence = build_tool_evidence("shell_exec", output, ok=False)
    assert evidence.startswith("失败：")
    assert "fatal: not a git repository" in evidence


def test_empty_output_and_generic_tool():
    assert build_tool_evidence("get_current_time", "") == "无输出"
    assert build_tool_evidence("get_current_time", "\n\n2026-12-11 09:52:24\n") == "2026-12-11 09:52:24"


def test_evidence_is_single_line_and_bounded():
    output = "已更新：" + ("很长的结果行" * 100)
    evidence = build_tool_evidence("write_file", output)
    assert "\n" not in evidence
    assert len(evidence) <= MAX_EVIDENCE_CHARS


def test_tool_end_event_carries_evidence_and_extra_fields():
    from tlb_agent.agents.research_agent import _tool_end_event

    event = _tool_end_event(
        "read_file", "call-1",
        'path_meta: unit=line lines=1-2/20\n\nhello\n',
    )
    assert event["type"] == "tool_end"
    assert event["call_id"] == "call-1"
    assert event["ok"] is True
    assert event["evidence"].startswith("已读 20 行")

    # 等待用户决定不是失败：显式证据覆盖自动生成，且附加字段原样保留。
    pending = _tool_end_event(
        "shell_exec", None, "等待用户决定，工具尚未执行。",
        ok=False, evidence="等待用户决定，尚未执行", pending_decision="d1",
    )
    assert pending["evidence"] == "等待用户决定，尚未执行"
    assert pending["pending_decision"] == "d1"
