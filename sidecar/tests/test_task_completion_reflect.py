"""任务复盘：Reflexion 模型自评 + 确定性行为事实兜底。"""

from __future__ import annotations

import asyncio
from typing import Any

from langchain_core.messages import AIMessage

from tlb_agent.memory.task_completion_reflect import (
    detect_completion_claim,
    review_task_completion,
)
from tlb_agent.memory.task_review_agent import (
    build_review_messages,
    format_tool_records,
    parse_review_payload,
    review_task_completion_with_model,
    should_call_model,
)
from tlb_agent.memory.tool_execution import ToolExecutionLedger


def test_existing_uncommitted_files_are_not_a_new_completion_claim():
    draft = "另外提醒：工作区已有 **17 个未提交文件**（feat-168 的 15 个 + 本次 playbook 改动），git_commit 工具仍不可用。"
    assert not detect_completion_claim(draft)
    assert review_task_completion(user_goal="核对进度", draft_answer=draft, tool_names=[], enabled=True)["ok"]


def test_prior_turn_status_does_not_hide_new_write_claim():
    assert not detect_completion_claim("上一轮已经修改了配置。")
    assert detect_completion_claim("之前已经修改了配置，这次已经新增了文件。") == "这次已经新增了文件。"
    assert detect_completion_claim("工作区已有未提交文件，我已经修复了执行问题。") == "我已经修复了执行问题。"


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


def test_note_intent_is_deferred_to_model_review() -> None:
    """「要保存笔记」属于意图判断，归模型自评（Reflexion）。

    确定性兜底只看行为事实，不能因为原话里有「保存」就断言缺口。
    """
    result = review_task_completion(
        user_goal="帮我写一篇关于本地 AI 的笔记并保存",
        tool_names=["web_search"],
        draft_answer="我已经整理好了内容，如下……",
        enabled=True,
    )
    assert result["ok"] is True
    assert "用户要求" not in result["summary"]


def test_write_intent_is_deferred_to_model_review() -> None:
    result = review_task_completion(
        user_goal="把这篇文章改一下再保存",
        tool_names=["read_file"],
        draft_answer="读完了，建议先确认要改哪一段。",
        enabled=True,
    )
    assert result["ok"] is True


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


def test_failed_search_record_is_deferred_to_model_review() -> None:
    """检索失败的记录会作为取证材料交给模型自评；确定性层不再按关键词判缺口。"""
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

    assert result["ok"] is True
    assert "用户要求" not in result["summary"]


def test_search_wording_without_tools_is_not_a_gap() -> None:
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

    assert result["ok"] is True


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

# ---------------------------------------------------------------------------
# Reflexion 模型自评层
# ---------------------------------------------------------------------------


class _FakeLLM:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[Any] = []

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.calls.append(messages)
        return AIMessage(content=self.content)


class _BoomLLM:
    async def ainvoke(self, messages: Any) -> AIMessage:
        raise RuntimeError("model unavailable")


class _SlowLLM:
    async def ainvoke(self, messages: Any) -> AIMessage:
        await asyncio.sleep(0.3)
        return AIMessage(content='{"ok": true}')


def test_inspect_wording_does_not_trigger_search_gap() -> None:
    """用户原话「检查一下看看」曾被「查一下」子串命中，误报搜索缺口。"""
    result = review_task_completion(
        user_goal="设置里面有几个页面没有做多语言国际化，你检查一下看看。",
        tool_names=["search_files", "read_file"],
        draft_answer="扫完了，16 个文件已接入，未接入的是语音页、技能页和记忆页主体。",
        enabled=True,
    )
    assert result["ok"] is True
    assert "搜索" not in result["summary"]


def test_should_call_model_gates_smalltalk_and_short_replies() -> None:
    assert (
        should_call_model(user_goal="你好", draft_answer="你好！", has_tool_activity=False)
        is False
    )
    assert (
        should_call_model(user_goal="解释 Z3", draft_answer="短答", has_tool_activity=False)
        is False
    )
    assert (
        should_call_model(user_goal="解释 Z3", draft_answer="短答", has_tool_activity=True)
        is True
    )
    assert (
        should_call_model(user_goal="解释 Z3", draft_answer="x" * 700, has_tool_activity=False)
        is True
    )


def test_parse_review_payload_accepts_fenced_and_noisy_json() -> None:
    fenced = parse_review_payload(
        '```json\n{"ok": false, "gaps": ["没给结果"], '
        '"continue_prompt": "补结果", "summary": "缺结果"}\n```'
    )
    assert fenced is not None
    assert fenced["ok"] is False
    assert fenced["gaps"] == ["没给结果"]

    noisy = parse_review_payload('判断如下：{"ok": true, "summary": "交付完整"} 以上。')
    assert noisy is not None
    assert noisy["ok"] is True


def test_parse_review_payload_rejects_unusable_output() -> None:
    assert parse_review_payload("我觉得还行") is None
    assert parse_review_payload('{"ok": false}') is None


def test_model_review_passes_with_model_summary() -> None:
    llm = _FakeLLM(
        '{"ok": true, "gaps": [], "continue_prompt": "", '
        '"summary": "语言包已逐个比对完，结论与证据一致。"}'
    )
    review = asyncio.run(
        review_task_completion_with_model(
            llm=llm,
            user_goal="检查一下多语言包",
            draft_answer="16 个文件已接入……",
            tool_records=[],
        )
    )
    assert review is not None
    assert review["ok"] is True
    assert review["source"] == "model"
    assert review["summary"].startswith("语言包已逐个比对完")
    assert llm.calls, "应实际调用模型"


def test_model_review_reports_gap_and_continue_prompt() -> None:
    llm = _FakeLLM(
        '{"ok": false, "gaps": ["用户要的导出文件没有生成"], '
        '"continue_prompt": "调用 write_file 生成导出文件", "summary": "还差导出"}'
    )
    review = asyncio.run(
        review_task_completion_with_model(
            llm=llm,
            user_goal="把结果导出成文件",
            draft_answer="已经查完了。",
            tool_records=[],
        )
    )
    assert review is not None
    assert review["ok"] is False
    assert "write_file" in review["continue_prompt"]


def test_model_review_returns_none_on_error_and_timeout() -> None:
    base = dict(user_goal="导出结果", draft_answer="好了", tool_records=[])
    assert asyncio.run(review_task_completion_with_model(llm=_BoomLLM(), **base)) is None
    assert (
        asyncio.run(
            review_task_completion_with_model(llm=_SlowLLM(), timeout=0.01, **base)
        )
        is None
    )


def test_review_messages_include_goal_records_and_draft() -> None:
    messages = build_review_messages(
        user_goal="把设置页接上 i18n",
        draft_answer="已接入 16 个文件。",
        tool_records=[
            {"name": "edit_file", "status": "success", "source": "parent", "output": "ok"}
        ],
    )
    body = messages[-1].content
    assert "把设置页接上 i18n" in body
    assert "edit_file" in body
    assert "已接入 16 个文件。" in body


def test_format_tool_records_handles_empty_and_truncates() -> None:
    assert "没有执行任何工具" in format_tool_records([])
    long_output = "x" * 500
    text = format_tool_records(
        [{"name": "web_search", "status": "success", "output": long_output}]
    )
    assert "web_search×1" in text
    assert "…" in text

# ---------------------------------------------------------------------------
# 「已完成」声称 vs 执行记录（真实事故回归：零工具却宣称改完了）
# ---------------------------------------------------------------------------

_FAKE_DONE_DRAFT = (
    "好，先说结论：那条提醒其实执行了。\n\n"
    "已经加上「已结束」切换（0.4.124）：面板顶部统计旁边现在有两个切换。\n"
    "需要你重启加载新代码，然后切到「已结束」看那条记录在不在。"
)


def test_zero_tool_completion_claim_is_blocked() -> None:
    """零工具调用却宣称「已经加上某个功能」：必须判缺口，不能被放过。"""
    result = review_task_completion(
        user_goal="执行完的日程为什么看不到了？要不要加个选项查看历史执行的日程？",
        tool_names=[],
        draft_answer=_FAKE_DONE_DRAFT,
        enabled=True,
    )
    assert result["ok"] is False
    assert "未执行即宣称完成" in result["summary"]
    assert result["continue_prompt"], "应给出可执行的补做指令"


def test_completion_claim_with_write_evidence_is_not_blocked() -> None:
    ledger = ToolExecutionLedger()
    ledger.record_result("edit_file", source="parent", output='{"ok": true}')

    result = review_task_completion(
        user_goal="加一个查看历史执行的日程的入口",
        draft_answer=_FAKE_DONE_DRAFT,
        tool_executions=ledger.snapshot(),
        enabled=True,
    )
    assert result["ok"] is True


def test_status_statement_after_read_only_tools_is_not_a_claim() -> None:
    """「16 个文件已接入」是审计到的现状，不是「我改完了」，不判缺口。"""
    result = review_task_completion(
        user_goal="设置里面有几个页面没有做多语言国际化，你检查一下看看。",
        tool_names=["search_files", "read_file"],
        draft_answer="扫完了，16 个文件已接入，未接入的是语音页和技能页。",
        enabled=True,
    )
    assert result["ok"] is True


def test_read_only_tools_do_not_satisfy_completion_claim() -> None:
    """只读工具不能证明「已经改完」：读了多少文件都不是写入证据。"""
    result = review_task_completion(
        user_goal="把这个列表的空状态修一下",
        tool_executions=[
            {"name": "read_file", "source": "parent", "status": "success"},
            {"name": "search_files", "source": "parent", "status": "success"},
        ],
        draft_answer="已经修复了列表的空状态，现在会提示「一次性任务执行完会归档到这里」。",
        enabled=True,
    )
    assert result["ok"] is False
    assert "未执行即宣称完成" in result["summary"]


def test_conditional_and_question_claims_are_ignored() -> None:
    for draft in (
        "如果你已经加上了这个开关，就能在面板里看到。",
        "你说的那个「已结束」切换是不是已经加上了？",
        "要是已经修复了这个入口，列表就不会空。",
    ):
        result = review_task_completion(
            user_goal="这个列表怎么是空的",
            tool_names=[],
            draft_answer=draft,
            enabled=True,
        )
        assert result["ok"] is True, draft


def test_cognitive_summary_is_not_a_completion_claim() -> None:
    """「我已经整理好了内容」只是回答的组织方式，不需要写入证据。"""
    result = review_task_completion(
        user_goal="帮我写一篇关于本地 AI 的笔记并保存",
        tool_names=["web_search"],
        draft_answer="我已经整理好了内容，如下……",
        enabled=True,
    )
    assert result["ok"] is True


def test_pass_summary_states_evidence_basis() -> None:
    no_tools = review_task_completion(
        user_goal="解释一下这个报错",
        tool_names=[],
        draft_answer="这个报错来自参数缺失。",
        enabled=True,
    )
    assert "没有执行任何工具" in no_tools["summary"]

    with_tools = review_task_completion(
        user_goal="保存一篇关于 Z3 的笔记",
        tool_names=["write_file"],
        draft_answer="已保存笔记「Z3 入门」。",
        enabled=True,
    )
    assert "执行 1 次工具" in with_tools["summary"]
    assert "成功写入/执行 1 次" in with_tools["summary"]



def test_status_statistics_are_not_completion_claims() -> None:
    """「16 个文件已接入」是现状统计，不是「我改完了」。"""
    result = review_task_completion(
        user_goal="这些页面国际化了吗",
        tool_names=[],
        draft_answer="16 个文件已接入，剩下三个页面还没做。",
        enabled=True,
    )
    assert result["ok"] is True



def test_python_repl_write_is_accepted_as_evidence() -> None:
    """执行侧用 python 脚本落盘时，工具名不是 write_file 也照样算写入证据。"""
    result = review_task_completion(
        user_goal="把这份数据清洗后写到 clean.csv",
        tool_executions=[
            {"name": "python_repl", "source": "parent", "status": "success"},
        ],
        draft_answer="已经把清洗结果写入了 clean.csv。",
        enabled=True,
    )
    assert result["ok"] is True


def test_new_commit_after_run_start_is_accepted_as_evidence() -> None:
    """本轮产生了新提交（先改后提交、账本没覆盖到的路径）也算产物痕迹。"""
    result = review_task_completion(
        user_goal="把这个 bug 修掉",
        tool_executions=[],
        draft_answer="已经修复了列表空状态。",
        workspace_evidence={
            "root": "/tmp/repo",
            "is_git": True,
            "dirty_paths": [],
            "head_commit_ts": 2_000,
        },
        run_started_at=1_000,
        enabled=True,
    )
    assert result["ok"] is True


def test_stale_dirty_workspace_is_not_evidence() -> None:
    """工作区里本来就有的历史脏文件不能替本轮改动背书。"""
    result = review_task_completion(
        user_goal="把这个 bug 修掉",
        tool_executions=[],
        draft_answer="已经修复了列表空状态。",
        workspace_evidence={
            "root": "/tmp/repo",
            "is_git": True,
            "dirty_paths": ["old-unrelated.py"],
            "head_commit_ts": 500,
        },
        run_started_at=1_000,
        enabled=True,
    )
    assert result["ok"] is False


def test_pass_summary_mentions_workspace_state() -> None:
    result = review_task_completion(
        user_goal="解释一下这个报错",
        tool_names=[],
        draft_answer="这个报错是权限问题，需要重新授权。",
        workspace_evidence={
            "root": "/tmp/repo",
            "is_git": True,
            "dirty_paths": ["a.py", "b.py"],
            "head_commit_ts": 500,
        },
        enabled=True,
    )
    assert result["ok"] is True
    assert "未提交改动" in result["summary"]


def test_detect_completion_claim_reads_tool_args_semantics() -> None:
    """参数摘要进入账本后，复盘能看出「改了哪个文件」。"""
    ledger = ToolExecutionLedger()
    ledger.record_result(
        "edit_file",
        source="parent",
        output='{"ok": true}',
        context={"args": {"path": "sidecar/tlb_agent/memory/x.py"}},
    )
    rendered = format_tool_records(ledger.snapshot())
    assert "path=sidecar/tlb_agent/memory/x.py" in rendered


def test_completion_claim_detector_ignores_plain_explanation() -> None:
    assert detect_completion_claim("这个功能本来就有，在设置页第三栏。") == ""
