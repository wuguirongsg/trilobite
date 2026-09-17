"""Run discipline: run-start brief + deterministic run_summary fallback.

条目 4 `feat-proc-run-discipline` 的实现。

设计约束（见 docs/design/2026-09-15-project-development-process-model.md §8）：

- **brief**：运行开始时，为绑定了项目的对话拼装一段「当前状态摘要」——
  当前阶段 + 未完成合约（任务/需求）+ 最近开发日志，注入 system 上下文。
- **run_summary 兜底**：运行结束时，由**运行时确定性推导**写一条 run_summary 日志，
  不依赖模型是否主动调用工具。Agent 若已自行写过 run_summary，则运行时不再重复。

本模块是**旁路模块**：所有外部调用都 best-effort，失败绝不影响 chat 主流程。
"""

from __future__ import annotations

import logging
from typing import Any

from tlb_agent.core import host_client

logger = logging.getLogger("tlb_agent.run_discipline")

# 运行开始时注入的日志条数上限
_BRIEF_LOG_LIMIT = 5
# 视为“未完成”的任务状态
_OPEN_TASK_STATUSES = {"backlog", "todo", "in_progress", "review"}


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - discipline must never break a chat run
        logger.debug("run_discipline best-effort call failed", exc_info=True)
        return default


def build_run_context(project_id: str, session_id: str) -> tuple[str | None, str]:
    """拼装运行开始摘要，并返回 ``(brief, stage)``。

    确定性：只依赖 host 侧已持久化的快照与日志，不做任何模型推理。
    ``stage`` 供过程指导层强调“当前阶段”；未知时为空字符串。
    """
    if not project_id or not session_id:
        return None, ""

    snapshot = _safe(
        lambda: host_client.get_project_snapshot(project_id, session_id), None
    )
    logs = _safe(
        lambda: host_client.list_dev_log(
            project_id, session_id, limit=_BRIEF_LOG_LIMIT
        ),
        None,
    )
    if not snapshot and not logs:
        return None, ""

    stage = ""
    lines: list[str] = ["【本次运行的起始状态（运行时自动汇总）】"]

    if isinstance(snapshot, dict):
        project = snapshot.get("project") or {}
        stage = str(project.get("stage") or "")
        status = project.get("status") or ""
        if stage or status:
            lines.append(f"- 项目阶段: {stage or '（未标注）'} / 状态: {status or '（未标注）'}")

        tasks = snapshot.get("tasks") or []
        open_tasks = [
            t for t in tasks if str(t.get("status") or "") in _OPEN_TASK_STATUSES
        ]
        if open_tasks:
            lines.append(f"- 未完成任务 {len(open_tasks)} 项：")
            for t in open_tasks[:8]:
                title = t.get("title") or t.get("id")
                tstatus = t.get("status") or "?"
                lines.append(f"    · [{tstatus}] {title}")
            if len(open_tasks) > 8:
                lines.append(f"    · …还有 {len(open_tasks) - 8} 项")

        reqs = snapshot.get("requirements") or []
        open_reqs = [
            r
            for r in reqs
            if str(r.get("status") or "") not in {"done", "rejected"}
        ]
        with_criteria = [
            r for r in open_reqs if (r.get("acceptance_criteria") or "").strip()
        ]
        if with_criteria:
            lines.append(
                f"- 待达成验收标准的需求 {len(with_criteria)} 项（共未完成需求 {len(open_reqs)} 项）"
            )

    if isinstance(logs, list) and logs:
        lines.append("- 最近开发日志：")
        for entry in logs[:_BRIEF_LOG_LIMIT]:
            etype = entry.get("type") or entry.get("kind") or "?"
            summary = entry.get("summary") or ""
            lines.append(f"    · [{etype}] {summary}")

    lines.append(
        "如需回读更早的决策/约束，请调用 search_dev_log；"
        "重要决策请用 append_dev_log 沉淀。"
    )
    return "\n".join(lines), stage


def build_run_brief(project_id: str, session_id: str) -> str | None:
    """向后兼容：仅返回 brief 文本。"""
    brief, _stage = build_run_context(project_id, session_id)
    return brief


def summarize_run(
    req: Any,
    *,
    status: str,
    error: str | None = None,
    event_counts: dict[str, int] | None = None,
) -> str:
    """由运行时事件确定性推导 run_summary 文案（不依赖模型）。"""
    parts: list[str] = [f"运行状态: {status}"]
    if error:
        parts.append(f"错误: {error[:300]}")
    counts = event_counts or {}
    if counts:
        tool_calls = counts.get("tool_start") or counts.get("tool_end") or 0
        if tool_calls:
            parts.append(f"工具调用 ~{tool_calls} 次")
        if counts.get("error"):
            parts.append(f"事件错误 {counts['error']} 次")
    return "；".join(parts)


def should_fallback_run_summary(
    *,
    status: str,
    error: str | None = None,
    event_counts: dict[str, int] | None = None,
) -> bool:
    """是否值得写兜底 run_summary（**仅异常运行**）。

    降噪裁决（feat-opt-devlog-run-summary-noise）：正常完成的一轮对话本身
    无需兜底——其内容对用户零信息量，且真正的恢复依据是 run brief（任务快照 +
    决策日志），不读 run_summary。因此只在本轮运行**异常**时留痕：

    - status 非 "completed"（如 failed）；
    - 显式 error 文案存在；
    - 事件流中出现过 error 事件（工具报错但整体 completed 也算，见裁决 2）。

    注意：硬杀进程（kill -9）时 finally 不会执行，本函数也无从触发——该场景
    的恢复依据是 brief 与既有日志，不依赖 run_summary。
    """
    if status and status != "completed":
        return True
    if error:
        return True
    counts = event_counts or {}
    return bool(counts.get("error"))


def write_run_summary(
    project_id: str,
    session_id: str,
    run_id: str,
    *,
    status: str,
    error: str | None = None,
    event_counts: dict[str, int] | None = None,
) -> bool:
    """运行时兜底写 run_summary；返回是否已写入。

    仅当 `should_fallback_run_summary` 判为异常时才写（降噪）。
    若本运行内 Agent 已用 append_dev_log 写过 run_summary，则跳过（避免重复）。
    """
    if not project_id or not session_id:
        return False
    if not should_fallback_run_summary(
        status=status, error=error, event_counts=event_counts
    ):
        return False

    existing = _safe(
        lambda: host_client.list_dev_log(
            project_id, session_id, kind="run_summary", limit=1
        ),
        None,
    )
    if isinstance(existing, list) and existing:
        latest = existing[0]
        refs = latest.get("refs") or latest.get("ref") or ""
        if isinstance(refs, list):
            has_run = any(run_id in str(r) for r in refs)
        else:
            has_run = run_id in str(refs)
        if has_run:
            return False

    summary = summarize_run(
        None, status=status, error=error, event_counts=event_counts
    )
    try:
        host_client.append_dev_log(
            project_id,
            session_id,
            kind="run_summary",
            summary=summary,
            detail="",
            refs=[f"run:{run_id}"],
            run_id=run_id,
        )
        return True
    except Exception:  # noqa: BLE001
        logger.debug("run_summary fallback write failed", exc_info=True)
        return False
