"""任务结束前的确定性兜底检查（Reflexion 的执行事实层）。

复盘判断权在模型：由模型对照「用户目标 / 实际执行 / 待发出的回答」做反思
（见 task_review_agent.review_task_completion_with_model）。这里不做意图判断，
只校验能从本轮记录直接读出的事实——已调工具却回答为空、分析开了大纲却没交
检查点、检查点仍标记为未完成。早先用关键词匹配用户原话猜意图的做法已废弃
（它把「检查一下」里的「查一下」判成了要求搜索）。

纯函数、不调用大模型；模型自评不可用时由调用方回退到这里。
visible=False 时前端不展示复盘气泡（关闭功能或纯寒暄时静默）。
"""

from __future__ import annotations

import re
from typing import Any

from tlb_agent.memory.tool_execution import ToolExecutionRecord
from tlb_agent.memory.workspace_evidence import WorkspaceEvidence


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

# ── 「已完成」声称与执行证据的一致性 ────────────────────────────────
# 这一层只做可核对的矛盾检测，不猜用户意图（历史教训：用关键词猜「用户是
# 不是要写笔记」把「检查一下」判成了搜索，已废弃）。判据是单向的：草稿里
# 出现「我已经改/加/修/提交了某个东西」，而本轮没有任何成功的写入类工具
# 记录 —— 那么无论用户原本想要什么，这句话在这一轮都不成立。
#
# 动词只收「对外部世界产生改动」的那一类。整理、分析、阅读、总结属于认知
# 动作，只是回答的组织方式，不需要写入证据，否则「我已经整理好了内容」会
# 被误判。
_COMPLETION_CLAIM = re.compile(
    r"(?:已经|已|刚刚|刚才|刚)"
    r"[^，。；！？\n]{0,10}?"
    r"(?:加上|加进|添加|新增|加入|接上|接入|修复|修好|改好|改成|改为|修改|更新|升级"
    r"|实现|落地|保存|写入|写到|存到|提交|发布|部署|上线|删除|移除|替换|重构|补上|补齐)"
)
_COMPLETION_CLAIM_EN = re.compile(
    r"\b(?:i(?:'ve| have)?|already)\b[^.!?\n]{0,24}?"
    r"\b(?:added|fixed|implemented|updated|submitted|pushed|committed|created|removed|renamed|deployed|saved)\b",
    re.I,
)
# 条件句、假设句、转述用户的句子都不是「我完成了」的声称。
_CLAIM_EXCLUDE = re.compile(
    r"(如果|假如|要是|假设|一旦|是否|你(?:说|问|提到|认为|要求))"
)
# 「16 个文件已接入」这类是统计/审计式现状陈述，不是「我改完了」。
_STATUS_STATEMENT = re.compile(
    r"\d+\s*(?:个|项|处|条|次|张|篇|页|份)[^，。；！？\n]{0,12}?(?:已经|已|刚刚|刚才)"
)
_EXISTING_WORKSPACE_STATUS = re.compile(
    r"(?:工作区|仓库|目录)[^，。；！？\n]{0,8}(?:已有|已经有|已存在)"
    r"[^，。；！？\n]{0,40}(?:未提交|脏文件|既有改动)"
)
_PAST_TURN_STATUS = re.compile(r"(?:上一轮|上次|此前|之前|先前).{0,12}(?:已经|已)")
_CURRENT_TURN_STATUS = re.compile(r"(?:本轮|本次|这次|刚才|刚刚)")
# 带标点切句，保留句末问号以便排除疑问句。
_CLAIM_SENTENCE = re.compile(r"[^。！？；\n]+[。！？；\n]?")

# 能产生可核对改动的工具。写文件、跑命令、落库、提交计划与项目实体都算；
# 只读工具（read_file / list_dir / web_search / fetch_*）不算。
_WRITE_TOOL_NAMES = frozenset({
    "write_file",
    "edit_file",
    # shell / python 都能落盘：工具名本身说明不了改了哪个文件，但它确实是
    # 「本轮执行过可能产生副作用的动作」的证据，不能算作只读。
    "shell_exec",
    "shell_exec_global",
    "python_repl",
    "start_python_job",
    "curl_fetch",
    "wget_download",
    "save_local_image_to_vault",
    "save_data_file",
    "manage_local_models",
    "manage_schedule",
    "update_assigned_task_status",
    "update_project_overview",
    "import_asset",
})
_WRITE_TOOL_PREFIXES = (
    "write_", "edit_", "create_", "insert_", "update_", "delete_",
    "save_", "add_", "append_", "manage_", "generate_", "render_", "import_",
)


def _is_write_tool(name: str) -> bool:
    return bool(name) and (name in _WRITE_TOOL_NAMES or name.startswith(_WRITE_TOOL_PREFIXES))


def _has_write_evidence(records: list[dict[str, Any]]) -> bool:
    """本轮是否有成功的、可能产生落盘副作用的工具记录。"""
    return any(
        record.get("status") == "success" and _is_write_tool(str(record.get("name") or ""))
        for record in records
    )


def _artifact_changed(
    evidence: WorkspaceEvidence | dict[str, Any] | None,
    run_started_at: float | None,
) -> bool:
    """本轮开始之后是否留下过提交痕迹。

    只看「最近一次提交时间 ≥ 本轮开始时间」：工作区里本来就可能有历史脏文件，
    把 ``dirty_paths`` 当成改动证据会让常驻脏仓库永远放行，反而制造漏判。
    未提交的落盘改动由「成功的写类工具记录」覆盖（shell/python 已计入）。
    """
    if evidence is None:
        return False
    if isinstance(evidence, WorkspaceEvidence):
        head_ts = evidence.head_commit_ts
    elif isinstance(evidence, dict):
        head_ts = evidence.get("head_commit_ts")
    else:
        return False
    if run_started_at is None or not isinstance(head_ts, int):
        return False
    return head_ts >= int(run_started_at)


def detect_completion_claim(draft_answer: str) -> str:
    """返回草稿中第一处「我已经改完某个东西」的句子；没有则返回空串。"""
    for match in _CLAIM_SENTENCE.finditer(draft_answer or ""):
        sentence = match.group(0).strip()
        if not sentence:
            continue
        if "？" in sentence or "?" in sentence:
            continue
        if _CLAIM_EXCLUDE.search(sentence):
            continue
        # Verify new completion claims against this run's evidence. A reminder
        # about existing dirty files or a previous turn is not a new write claim.
        # Split clauses so a historical preface cannot hide a new claim after it.
        for clause in re.split(r"[，,]", sentence):
            if _STATUS_STATEMENT.search(clause) or _EXISTING_WORKSPACE_STATUS.search(clause):
                continue
            if _PAST_TURN_STATUS.search(clause) and not _CURRENT_TURN_STATUS.search(clause):
                continue
            if _COMPLETION_CLAIM.search(clause) or _COMPLETION_CLAIM_EN.search(clause):
                return clause.strip()[:80]
    return ""


def is_smalltalk(user_goal: str) -> bool:
    """纯寒暄不进入复盘，避免白花一次模型自评调用。"""
    return bool(_GREETING_GOAL.search((user_goal or "").strip()))


def review_task_completion(
    *,
    user_goal: str,
    draft_answer: str,
    tool_names: list[str] | None = None,
    tool_executions: list[ToolExecutionRecord | dict[str, Any]] | None = None,
    workspace_evidence: WorkspaceEvidence | dict[str, Any] | None = None,
    run_started_at: float | None = None,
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

    if tools and not draft:
        issues.append("已调用工具但最终回答为空，尚未向用户交代结果")

    # 声称已完成改动却没有执行证据：这是本轮可核对的事实矛盾，与用户原话
    # 是否在「要求写」无关——不需要猜意图，也不能被模型自评的「不确定判 ok」放过。
    #
    # 证据链（任一成立即可放行）：
    # 1) 本轮有成功的写类工具记录（含 shell / python，它们都可能落盘）；
    # 2) 本轮开始后产生了新的 git 提交。
    # 只读工具不构成证据：读了多少文件都不能证明「已经改完」。
    claim = detect_completion_claim(draft)
    if claim and not _has_write_evidence(normalized_records):
        if not _artifact_changed(workspace_evidence, run_started_at):
            issues.append(
                f"回答声称已完成改动（「{claim}」），但本轮既没有成功的写入类工具记录，"
                "工作区也没有本轮产生的提交痕迹，属于未执行即宣称完成"
            )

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
        # 通过时给出判定依据，不再只写「未发现明显缺口」这种无法核对的套话：
        # 用户需要一眼看出这次通过是「有执行记录支撑」还是「只基于对话内容」。
        if normalized_records:
            write_count = sum(
                1 for record in normalized_records
                if record.get("status") == "success"
                and _is_write_tool(str(record.get("name") or ""))
            )
            basis = (
                f"本轮执行 {len(normalized_records)} 次工具"
                f"（成功写入/执行 {write_count} 次），交付与执行记录一致"
            )
        else:
            basis = "本轮没有执行任何工具，结论仅基于对话内容与已加载上下文"
        # 让用户看到复盘实际核对了什么：工具次数之外，工作区痕迹也一并说明。
        if isinstance(workspace_evidence, WorkspaceEvidence):
            evidence_is_git = workspace_evidence.is_git
            evidence_dirty = len(workspace_evidence.dirty_paths)
        elif isinstance(workspace_evidence, dict):
            evidence_is_git = bool(workspace_evidence.get("is_git"))
            evidence_dirty = len(workspace_evidence.get("dirty_paths") or [])
        else:
            evidence_is_git, evidence_dirty = False, 0
        if evidence_is_git:
            if evidence_dirty:
                basis += f"；工作区当前有 {evidence_dirty} 个未提交改动"
            elif _artifact_changed(workspace_evidence, run_started_at):
                basis += "；本轮产生了新的提交"
        # 有实质任务且通过：展示轻量状态，前端默认折叠详情。
        return {
            "ok": True,
            "issues": [],
            "continue_prompt": "",
            "summary": f"任务复盘通过：{basis}。{source_note}",
            "visible": True,
        }

    continue_prompt = (
        "【任务复盘未通过，请继续完成后再结束】问题："
        + "；".join(issues)
        + "。请立刻补做缺失步骤（必要时调用工具），完成后用简洁中文向用户说明结果。"
        "不要声称已完成尚未执行的写入或搜索。"
    )
    return {
        "ok": False,
        "issues": issues,
        "continue_prompt": continue_prompt,
        "summary": "任务复盘发现缺口：" + "；".join(issues),
        "visible": True,
    }
