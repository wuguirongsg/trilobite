"""任务结束前复盘：对照用户目标判断本轮是否真的完成。

不调用第二个大模型；用确定性启发式。不达标时返回 continue_prompt
供 ReAct 再跑有限轮次。

visible=False 时前端不展示复盘气泡（关闭功能或纯寒暄时静默）。
"""

from __future__ import annotations

import re
from typing import Any

from tlb_agent.memory.tool_execution import ToolExecutionRecord


_NOTE_SAVE_GOAL = re.compile(
    r"(保存|写入|创建|整理成|写成|记一?篇|做一?篇).{0,12}(笔记|文档|md)|"
    r"(笔记|文档).{0,8}(保存|写入|创建)|create[_\s-]?note|save.*(note|markdown)",
    re.I,
)
_SEARCH_GOAL = re.compile(
    r"(搜索|检索|查一下|查找|调研|搜一下|search|google|找资料)",
    re.I,
)
_EDIT_GOAL = re.compile(
    r"(修改|编辑|改写|翻译|更新).{0,12}(笔记|文章|文档)|edit[_\s-]?note",
    re.I,
)
_GREETING_GOAL = re.compile(
    r"^(你好|您好|hi|hello|hey|哈喽|嗨)[!！。.\s]*$",
    re.I,
)
# 复盘只校验「已经做了什么」是否自洽，不猜「用户是不是要求了什么」。
# 早先这里用正则匹配用户目标里的「深度分析」等字样，把「提及」当成了「要求」，
# 还在用户可见的复盘里断言一个未发生的事实（用户只是说面板太难看）。
# 意图判断归模型（REQ-122），代码不越权替它决定该不该分析。
_ANALYSIS_CHECKPOINT_TOOLS = frozenset({
    "submit_analysis_checkpoint",
    "run_deep_analysis",
})

_NOTE_WRITE_TOOLS = frozenset({
    "write_file",
    "edit_file",
})
_SEARCH_TOOLS = frozenset({
    "web_search",
    "search_workspace_semantic",
    "search_files",
    "search_arxiv",
    "search_github",
    "search_wikipedia",
    "fetch_webpage",
})


def review_task_completion(
    *,
    user_goal: str,
    draft_answer: str,
    tool_names: list[str] | None = None,
    tool_executions: list[ToolExecutionRecord | dict[str, Any]] | None = None,
    enabled: bool = True,
) -> dict[str, Any]:
    """返回 {ok, issues, continue_prompt, summary, visible}。"""
    if not enabled:
        return {
            "ok": True,
            "issues": [],
            "continue_prompt": "",
            "summary": "",
            "visible": False,
        }

    goal = (user_goal or "").strip()
    draft = (draft_answer or "").strip()
    execution_records = list(tool_executions or [])
    if execution_records:
        normalized_records = [
            record.model_dump() if isinstance(record, ToolExecutionRecord) else dict(record)
            for record in execution_records
        ]
        tools = [
            str(record.get("name") or "")
            for record in normalized_records
            if record.get("status") == "success" and record.get("name")
        ]
    else:
        # Backward-compatible path for callers/tests that only know direct names.
        normalized_records = [
            {"name": name, "source": "parent", "status": "success"}
            for name in (tool_names or [])
        ]
        tools = list(tool_names or [])
    tool_set = set(tools)

    # 纯寒暄静默通过；短但有实际内容的问题也应展示复盘状态。
    if _GREETING_GOAL.search(goal):
        return {
            "ok": True,
            "issues": [],
            "continue_prompt": "",
            "summary": "",
            "visible": False,
        }

    issues: list[str] = []

    if _NOTE_SAVE_GOAL.search(goal) and not (tool_set & _NOTE_WRITE_TOOLS):
        issues.append("用户要求保存/创建笔记，但尚未调用 write_file / edit_file 等写入工具")

    if _EDIT_GOAL.search(goal) and "edit_file" not in tool_set:
        if not (tool_set & _NOTE_WRITE_TOOLS):
            issues.append("用户要求修改笔记，但尚未调用 edit_file")

    if (
        _SEARCH_GOAL.search(goal)
        and (execution_records or tools)
        and not (tool_set & _SEARCH_TOOLS)
    ):
        issues.append("用户要求搜索/调研，但本轮未成功使用搜索类工具")

    if tools and not draft:
        issues.append("已调用工具但最终回答为空，尚未向用户交代结果")

    analysis_records = [
        record for record in normalized_records
        if record.get("name") in _ANALYSIS_CHECKPOINT_TOOLS
    ]
    outline_records = [
        record for record in normalized_records
        if record.get("name") == "submit_analysis_outline"
    ]
    # 只在「分析已经开场」时校验收口情况：开了大纲却没有检查点，是真实缺口；
    # 完全没开分析则不加要求——那属于模型对「要不要用方法」的判断，代码不越权。
    if any(record.get("status") == "partial" for record in analysis_records):
        issues.append("已提交的分析检查点仍标记为未完成，尚有未决阶段")
    elif outline_records and not analysis_records:
        issues.append("已提交分析大纲，但还没有提交分析检查点，分析结论尚未收口")
    elif any(
        record.get("status") in {"error", "denied", "cancelled"}
        for record in analysis_records
    ):
        issues.append("分析检查点提交失败或被取消，结论尚未成立")

    if not issues:
        nested_sources = {
            str(record.get("source") or "")
            for record in normalized_records
            if record.get("status") == "success"
            and record.get("source") in {"deep_analysis", "plan"}
        }
        source_labels = [
            label
            for source, label in (
                ("deep_analysis", "Deep Analysis"),
                ("plan", "Plan"),
            )
            if source in nested_sources
        ]
        source_note = f"（已计入{'、'.join(source_labels)}内部执行）" if source_labels else ""
        # 有实质任务且通过：展示轻量状态，前端默认折叠详情。
        return {
            "ok": True,
            "issues": [],
            "continue_prompt": "",
            "summary": f"任务复盘通过：已对照用户目标检查，本轮交付未发现明显缺口。{source_note}",
            "visible": True,
        }

    continue_prompt = (
        "【任务复盘未通过，请继续完成后再结束】问题："
        + "；".join(issues)
        + "。请立刻补做缺失步骤（必要时调用工具），完成后用简洁中文向用户说明结果。"
        "不要声称已完成尚未执行的写入或搜索。"
    )
    if _NOTE_SAVE_GOAL.search(goal) and not (tool_set & _NOTE_WRITE_TOOLS):
        continue_prompt += " 若内容已就绪，请调用 write_file 保存。"

    return {
        "ok": False,
        "issues": issues,
        "continue_prompt": continue_prompt,
        "summary": "任务复盘发现缺口：" + "；".join(issues),
        "visible": True,
    }
