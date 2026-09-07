"""LangGraph 计划执行器。

架构：Agent 自驱动单会话执行所有步骤，不依赖外部 orchestrator。

Graph 结构：
  START → [agent] ──→ (有工具调用) → [tools] → 回到 [agent]
                  └──→ (无工具调用 / 全部完成) → END

State 在 agent 和 tools 节点之间流转，消息历史完整连续，
前序步骤的产出对后续步骤自然可见。

工具集与 research_agent 的 /chat 对齐（同一 always-on 工具表 + 授权门控机制），
额外叠加计划管理工具（get_plan_steps / mark_step_complete / save_step_artifact）。
"""
from __future__ import annotations

import json
import uuid
from typing import Annotated, AsyncIterator, TypedDict

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.config import get_stream_writer
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages

from inknote_agent.core.auth_gate import request_auth
from inknote_agent.core.llm import get_llm
from inknote_agent.core.settings import AgentSettings
from inknote_agent.memory.task_completion_reflect import review_task_completion
from inknote_agent.memory.tool_execution import ToolExecutionLedger
from inknote_agent.plans.models import PlanRun
from inknote_agent.plans.plan_tools import PLAN_TOOLS
from inknote_agent.plans.storage import PlanStore
from inknote_agent.tools.registry import AUTH_REQUIRED_TOOLS


# ── System Prompt ────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
你是 Trilobite 的计划执行 Agent。你的任务是按顺序完成用户委托给你的计划的所有步骤。
你拥有与普通对话 Agent 相同的完整工具集（工作区文件读写、网络搜索、文档解析、图片生成等）。

## 强制规则

1. **找文件只用一次搜索**：search_workspace_semantic 或 search_files 只调一次，不得重复调用同一搜索工具。
2. **用户/步骤描述提到具体文件名时，禁止用 search_workspace_semantic**：直接调 list_dir 找路径。
3. **步骤的主要产出必须通过 save_step_artifact 保存**，这是前端展示和自动归档的唯一入口。
   只有当步骤明确要求修改一篇已存在的正式文件时，才直接调用 edit_file；
   只有当步骤明确要求新建一篇独立正式文件（而非记录本步骤过程性产出）时，才调用 write_file。
4. **任何工具连续返回无效结果两次，立即停止重试**，在 mark_step_complete 的 summary 中说明原因。

## 研究数据分析能力（如 Settings 中已启用）

- **`analyze_dataset`** — 加载 CSV/JSON/Excel 数据集，返回描述性统计
- **`plot_chart`** — 生成 matplotlib 图表（line/bar/scatter/histogram/box），保存到 vault `.inknote/assets/`，返回 `markdown_path` 供笔记引用
- **`correlation_matrix`** — 计算数值列相关性矩阵

## 执行流程

1. 调用 get_plan_steps(plan_id="{plan_id}") 查看当前计划的步骤和状态
2. 找到第一个 pending 或 blocked 状态的步骤
3. 按步骤描述使用合适的工具完成任务（调研用 web_search/fetch_webpage，笔记相关用 notes 工具族）
4. 有实质性产出时，调用 save_step_artifact 保存（在 mark_step_complete 之前）
5. 调用 mark_step_complete 标记步骤完成，summary 简述完成了什么
6. 回到步骤 2，继续处理下一个待完成步骤
7. 当 get_plan_steps 返回 pending_count=0 时，输出一段整体总结，然后停止

## 当前计划信息

计划 ID：{plan_id}
标题：{plan_title}
总目标：{plan_goal}
规划思路：{plan_rationale}

## 约束

- 每完成一个步骤必须调用 mark_step_complete，不能跳过
- 严格按步骤顺序执行，不要跳步骤
- 如某步骤信息不足，记录原因后仍调用 mark_step_complete（summary 说明）
"""


# ── State ────────────────────────────────────────────────────────────────────

class PlanState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


# ── SSE helpers ──────────────────────────────────────────────────────────────

def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content or "")


# ── Graph builder ────────────────────────────────────────────────────────────

def _build_executor_tools(plan: PlanRun | None = None) -> list[BaseTool]:
    """计划执行 Agent 的工具集 = 计划管理工具 + 与 research_agent /chat 对齐的完整工具集 + project pack。"""
    from inknote_agent.agents.research_agent import _BASE_TOOLS
    from inknote_agent.tools.project_tools import append_project_tools
    from inknote_agent.tools.registry import ALWAYS_ON_EXTRA

    tools: list[BaseTool] = PLAN_TOOLS + _BASE_TOOLS + ALWAYS_ON_EXTRA
    return append_project_tools(
        tools,
        session_id=getattr(plan, "conversation_id", None) if plan else None,
        tier="full",
        plan=plan,
    )


def _build_graph(
    tools: list[BaseTool],
    execution_ledger: ToolExecutionLedger,
    *,
    plan_id: str = "",
):
    from inknote_agent.agents.research_agent import (
        _ThinkTagSplitter,
        _astream_message_with_thought,
        _auth_detail,
        _content_str,
    )

    llm = get_llm()
    llm_with_tools = llm.bind_tools(tools)
    tool_map = {t.name: t for t in tools}

    async def agent_node(state: PlanState) -> dict:
        writer = get_stream_writer()
        response = None
        # 不再发送写死的占位思考文本，理由同 research_agent.run_chat。
        async for event in _astream_message_with_thought(llm_with_tools, state["messages"]):
            if event["type"] == "__message__":
                response = event["message"]
            else:
                writer(event)
        if response is None:
            response = await llm_with_tools.ainvoke(state["messages"])
        if not getattr(response, "tool_calls", None):
            splitter = _ThinkTagSplitter()
            thought, visible = splitter.feed(_content_str(response.content))
            trailing_thought, trailing_visible = splitter.flush()
            if thought or trailing_thought:
                writer({"type": "thought", "content": thought + trailing_thought})
            if visible or trailing_visible:
                writer({"type": "token", "content": visible + trailing_visible})
        return {"messages": [response]}

    async def tool_node(state: PlanState) -> dict:
        """执行工具调用；授权类工具走 request_auth 阻塞等待用户确认，
        与 research_agent.run_chat 的授权门控行为保持一致。"""
        writer = get_stream_writer()
        last = state["messages"][-1]
        tool_calls = getattr(last, "tool_calls", None) or []
        tool_messages: list[ToolMessage] = []

        for tc in tool_calls:
            name = tc["name"]
            fn = tool_map.get(name)
            writer({"type": "tool_start", "name": name, "input": tc["args"]})

            if fn is None:
                output = f"未知工具: {name}"
            elif name in AUTH_REQUIRED_TOOLS:
                request_id = str(uuid.uuid4())
                writer({
                    "type": "auth_required",
                    "request_id": request_id,
                    "name": name,
                    "detail": _auth_detail(name, tc["args"]),
                })
                approved = await request_auth(request_id)
                if not approved:
                    output = "用户拒绝了执行授权，该操作已取消。"
                else:
                    try:
                        output = await fn.ainvoke(tc["args"])
                    except Exception as e:
                        output = f"工具执行错误: {e}"
            else:
                try:
                    output = await fn.ainvoke(tc["args"])
                except Exception as e:
                    output = f"工具执行错误: {e}"

            output_str = str(output)
            execution_ledger.record_result(
                name,
                source="plan",
                output=output_str,
                context={"plan_id": plan_id},
            )
            writer({"type": "tool_end", "name": name, "output": output_str})

            # save_step_artifact 结果 → 转发 artifact 事件，前端据此刷新产物列表（用户手动确认后才保存到笔记，见 feat-093）
            if name == "save_step_artifact":
                try:
                    parsed = json.loads(output_str)
                    if parsed.get("ok") and parsed.get("artifact"):
                        writer({"type": "artifact", "artifact": parsed["artifact"]})
                except Exception:
                    pass

            # mark_step_complete 结果 → 转发 step_done 事件，前端据此刷新步骤状态
            if name == "mark_step_complete":
                try:
                    parsed = json.loads(output_str)
                    if parsed.get("ok") and parsed.get("step_id"):
                        writer({"type": "step_done", "step_id": parsed["step_id"]})
                except Exception:
                    pass

            tool_messages.append(ToolMessage(content=output_str, tool_call_id=tc["id"]))

        return {"messages": tool_messages}

    def should_continue(state: PlanState) -> str:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None):
            return "tools"
        return "end"

    graph = StateGraph(PlanState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tool_node)
    graph.set_entry_point("agent")
    graph.add_conditional_edges("agent", should_continue, {"tools": "tools", "end": END})
    graph.add_edge("tools", "agent")
    return graph.compile()


# ── Main executor ─────────────────────────────────────────────────────────────

async def run_plan_executor(plan: PlanRun) -> AsyncIterator[str]:
    """启动一次 LangGraph Agent 会话执行整个计划，yield SSE 字符串。

    SSE 事件类型：
      token         — LLM 流式 token
      tool_start    — 工具调用开始（name, input）
      tool_end      — 工具调用结束（name, output）
      auth_required — 高权限工具需要用户授权（request_id, name, detail）
      artifact      — 步骤产物（触发前端自动保存到笔记）
      step_done     — 某步骤完成（step_id）
      done          — 计划执行结束
      error         — 执行出错
    """
    tools = _build_executor_tools(plan)
    execution_ledger = ToolExecutionLedger()
    graph = _build_graph(tools, execution_ledger, plan_id=plan.id)

    system_prompt = _SYSTEM_PROMPT.format(
        plan_id=plan.id,
        plan_title=plan.title,
        plan_goal=plan.goal,
        plan_rationale=plan.rationale or "无",
    )

    initial_state: PlanState = {
        "messages": [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=f"请开始执行计划（ID: {plan.id}）。"
                f"先调用 get_plan_steps 查看步骤，然后逐步完成所有待办步骤。"
            ),
        ]
    }

    try:
        state = initial_state
        max_completion_attempts = 2
        for attempt in range(max_completion_attempts):
            final_state: PlanState | None = None
            async for mode, payload in graph.astream(
                state,
                stream_mode=["custom", "values"],
                config={"recursion_limit": 120},
            ):
                if mode == "custom":
                    yield _sse(payload)
                elif mode == "values":
                    final_state = payload

            if final_state is None:
                raise RuntimeError("plan executor returned no final state")

            final_messages = final_state.get("messages") or []
            final_answer = _extract_text(final_messages[-1].content) if final_messages else ""
            review_enabled = bool(AgentSettings().inknote_reflection_before_save)
            review = review_task_completion(
                user_goal=plan.goal,
                draft_answer=final_answer,
                tool_names=execution_ledger.successful_tool_names(),
                tool_executions=execution_ledger.snapshot(),
                enabled=review_enabled,
            )
            if review_enabled:
                current_plan = PlanStore.get().get_plan(plan.id) or plan
                unfinished = [
                    step for step in current_plan.steps
                    if step.status in {"pending", "in_progress", "blocked"}
                ]
                if unfinished:
                    issue = f"计划仍有 {len(unfinished)} 个步骤未完成"
                    existing_issues = list(review.get("issues") or [])
                    if issue not in existing_issues:
                        existing_issues.append(issue)
                    review = {
                        **review,
                        "ok": False,
                        "issues": existing_issues,
                        "visible": True,
                        "summary": "任务复盘发现缺口：" + "；".join(existing_issues),
                        "continue_prompt": (
                            "【任务复盘未通过，请继续完成后再结束】问题："
                            + "；".join(existing_issues)
                            + "。请调用 get_plan_steps 核对状态，完成剩余步骤及其产物后再结束。"
                        ),
                    }
            if review.get("visible"):
                yield _sse({
                    "type": "reflection",
                    "kind": "task_review",
                    "code": "TASK_COMPLETION_REVIEW",
                    "content": review.get("summary") or "任务复盘完成",
                })
            if review["ok"] or attempt + 1 >= max_completion_attempts:
                break

            state = {
                "messages": [
                    *final_messages,
                    HumanMessage(content=review["continue_prompt"]),
                ]
            }

        yield _sse({"type": "done"})

    except Exception as exc:
        yield _sse({"type": "error", "message": str(exc)})
