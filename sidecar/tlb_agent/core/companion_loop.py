"""最小欲望自循环控制器（伙伴智能体实验）。

只验证一条最小命题：在没有新的用户消息时，伙伴能否形成一个持续存在的
未满足状态，并让它自动驱动多轮「思考摘要 → 真实行动 → 结果评估 → 下一轮」。

设计文档：docs/design/2026-09-23-companion-minimal-desire-loop.md

边界（刻意保持最小）：
- 不新建第二套 Agent 内核；行动阶段复用 ``observe_chat`` 作为 runner。
- 不新增数据库表；DesireState/循环阶段/评价都作为事件写入同一个 chat run。
- 多轮 run 串行复用同一 conversation 活动槽，绝不并发。
- 仍保留现有工具授权、审计与不可逆副作用边界。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict, dataclass, field
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from tlb_agent.core.chat_observer import observe_chat
from tlb_agent.core.llm import get_llm
from tlb_agent.core.models import ChatMessage, ChatRequest
from tlb_agent.core.observability import correlation

logger = logging.getLogger("tlb_agent.companion_loop")

# 内部轮次事件里不应外泄给 UI 的中间态（由控制器统一收口）。
_INTERNAL_EVENT_TYPES = frozenset({"done", "queued", "running"})

# 自循环的领域事件类型（写入同一 run 的事件流，UI 据此渲染轨迹）。
DESIRE_FORMED = "desire_formed"
CYCLE_STARTED = "cycle_started"
CYCLE_REFLECTION = "cycle_reflection"
CYCLE_EVALUATED = "cycle_evaluated"
DESIRE_REFRAMED = "desire_reframed"
DESIRE_SATISFIED = "desire_satisfied"
LOOP_STARTED = "companion_loop_started"
LOOP_PAUSED = "companion_loop_paused"
LOOP_STOPPED = "companion_loop_stopped"
LOOP_ERROR = "companion_loop_error"

DesireStatus = Literal["active", "satisfied", "paused", "failed"]
CycleDecision = Literal["continue", "satisfied", "reframe"]


# --------------------------------------------------------------------------- #
# 领域数据结构（第 2、4 节）
# --------------------------------------------------------------------------- #
class DesireState(BaseModel):
    """一个由程序持久维护的功能状态：想达到的可验证状态 - 当前观察到的状态。"""

    desire_id: str
    statement: str  # 想弄清或推进什么
    why_now: str = ""  # 为什么当前上下文使它值得处理
    success_signal: str = ""  # 什么证据出现时可以认为已满足
    tension: float = Field(default=0.7, ge=0.0, le=1.0)  # 0..1，未满足程度
    status: DesireStatus = "active"
    cycle_no: int = 0

    def as_event(self) -> dict:
        return asdict(self) if hasattr(self, "__dataclass_fields__") else self.model_dump()


class CycleReflection(BaseModel):
    """可公开的「在想什么」——面向用户生成，不是隐藏思维链。"""

    summary: str
    hypothesis: str = ""
    next_action: str = ""


class CycleEvaluation(BaseModel):
    """一轮行动后的结果评价与张力变化。"""

    result_summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    tension_before: float = 0.0
    tension_after: float = 0.0
    decision: CycleDecision = "continue"
    reason: str = ""


class DesireFormation(BaseModel):
    """form_desire 阶段的结构化 LLM 输出。"""

    statement: str
    why_now: str = ""
    success_signal: str = ""
    initial_tension: float = Field(default=0.7, ge=0.0, le=1.0)


class _ReflectionOut(BaseModel):
    summary: str
    hypothesis: str = ""
    next_action: str = ""


class _EvaluationOut(BaseModel):
    result_summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    tension_after: float = Field(default=0.5, ge=0.0, le=1.0)
    decision: CycleDecision = "continue"
    reason: str = ""


class _ReframeOut(BaseModel):
    statement: str
    reason: str = ""


# --------------------------------------------------------------------------- #
# 控制器
# --------------------------------------------------------------------------- #
@dataclass
class _LoopHandle:
    """一个会话上运行中的自循环句柄。"""

    conversation_id: str
    desire_id: str
    run_id: str  # 首轮 run（账本锚点）
    task: asyncio.Task | None = None
    pause_requested: bool = False
    stop_requested: bool = False
    cycles_completed: int = 0


@dataclass
class CompanionLoopRegistry:
    """进程内自循环注册表：一个 conversation 至多一个自循环。"""

    _loops: dict[str, _LoopHandle] = field(default_factory=dict)

    def get(self, conversation_id: str) -> _LoopHandle | None:
        return self._loops.get(conversation_id)

    def register(self, handle: _LoopHandle) -> None:
        self._loops[handle.conversation_id] = handle

    def drop(self, conversation_id: str) -> None:
        self._loops.pop(conversation_id, None)


companion_loop_registry = CompanionLoopRegistry()


class CompanionLoopController:
    """薄编排层：保存欲望、串联循环、发出结构化事件。

    ``runner`` 默认注入 ``observe_chat``（结构化 dict 事件），因此行动阶段
    完全复用现有 ReAct/工具/授权链；测试可注入 mock runner。
    """

    def __init__(
        self,
        *,
        runner: Callable[[ChatRequest], AsyncIterator[dict]] | None = None,
        emit: Callable[[str, dict], int] | None = None,
        llm_factory: Callable[[], object] | None = None,
        structured: Callable[..., object] | None = None,
        max_cycles: int = 6,
    ) -> None:
        self._runner = runner or observe_chat
        # emit(run_id, event) -> seq：默认由调用方（server）绑定到 supervisor._emit。
        self._emit_impl = emit
        self._llm_factory = llm_factory or (lambda: get_llm(purpose="default"))
        if structured is None:
            from tlb_agent.deep_analysis.structured_output import invoke_structured_compat

            structured = invoke_structured_compat
        self._structured = structured
        self.max_cycles = max_cycles

    # -- 事件发出 ---------------------------------------------------------- #
    def _emit(self, run_id: str, event: dict) -> int:
        if self._emit_impl is None:
            return 0
        return self._emit_impl(run_id, event)

    # -- 结构化 LLM 调用 ---------------------------------------------------- #
    async def _invoke_structured(self, schema: type[BaseModel], system: str, user: str):
        llm = self._llm_factory()
        result = await self._structured(
            llm,
            schema,
            [SystemMessage(content=system), HumanMessage(content=user)],
        )
        return result.value

    # -- 阶段一：形成欲望 --------------------------------------------------- #
    async def form_desire(self, req: ChatRequest, *, run_id: str) -> DesireState:
        context = self._collect_context(req)
        system = (
            "你是伙伴智能体的自驱内核。只形成一个值得推进的欲望："
            "降低一个重要但证据不足的问题所造成的认知张力。"
            "必须给出 statement（想弄清什么）、why_now（为何此刻值得处理）、"
            "success_signal（什么证据出现即视为满足）与 initial_tension（0..1）。"
            "只输出结构化字段，不要寒暄。"
        )
        user = f"当前最小上下文：\n{context}\n\n请形成一个欲望。"
        out = await self._invoke_structured(DesireFormation, system, user)
        desire = DesireState(
            desire_id=f"desire-{uuid.uuid4().hex[:12]}",
            statement=out.statement,
            why_now=out.why_now,
            success_signal=out.success_signal,
            tension=out.initial_tension,
            status="active",
            cycle_no=0,
        )
        self._emit(run_id, {"type": DESIRE_FORMED, **desire.model_dump()})
        return desire

    # -- 阶段二：可公开思考摘要 --------------------------------------------- #
    async def reflect_cycle(
        self, req: ChatRequest, desire: DesireState, *, run_id: str, prior: str = ""
    ) -> CycleReflection:
        system = (
            "你是伙伴智能体的自驱内核。基于当前欲望与上一轮结果，生成一段"
            "面向用户、可公开的思考摘要，并提出下一步假设与要执行的真实行动。"
            "不要输出隐藏思维链，只输出 summary/hypothesis/next_action。"
        )
        user = (
            f"欲望：{desire.statement}\n"
            f"满足信号：{desire.success_signal}\n"
            f"当前张力：{desire.tension}\n"
            f"上一轮结果：{prior or '（这是第一轮）'}\n"
        )
        out = await self._invoke_structured(_ReflectionOut, system, user)
        reflection = CycleReflection(
            summary=out.summary, hypothesis=out.hypothesis, next_action=out.next_action
        )
        self._emit(run_id, {"type": CYCLE_REFLECTION, **reflection.model_dump()})
        return reflection

    # -- 阶段三：真实行动（复用 ReAct 链） ---------------------------------- #
    def _build_action_request(
        self, req: ChatRequest, desire: DesireState, reflection: CycleReflection, cycle_no: int
    ) -> ChatRequest:
        """构造一轮内部指令。turn_id 每轮独立，保证串行复用活动槽。"""
        instruction = (
            f"[自驱循环 第{cycle_no}轮]\n"
            f"当前欲望：{desire.statement}\n"
            f"满足信号：{desire.success_signal}\n"
            f"本轮假设：{reflection.hypothesis}\n"
            f"请执行这个行动并给出可验证结果：{reflection.next_action}"
        )
        return ChatRequest(
            messages=[ChatMessage(role="user", content=instruction)],
            session_id=req.session_id,
            run_id=str(uuid.uuid4()),
            turn_id=f"companion-loop:{desire.desire_id}:{cycle_no}",
            project_id=req.project_id,
            context_scope=req.context_scope,
            origin="companion_loop",
        )

    async def _run_action(
        self, action_req: ChatRequest, *, run_id: str, cycle_no: int
    ) -> tuple[str, list[dict], str | None]:
        """执行一轮真实行动，返回 (文本结果, 工具轨迹, 中间态信号)。

        中间态信号（第 5.1.1 节）：
        - ``auth_required`` → 返回 "auth_required"，调用方暂停循环；
        - ``project_selection_required`` → 返回 "project_selection_required"，终止；
        - ``error`` → 返回 "error"，终止。
        """
        text_parts: list[str] = []
        tool_trace: list[dict] = []
        signal: str | None = None

        async for event in self._runner(action_req):
            etype = event.get("type")
            if etype == "token":
                text_parts.append(str(event.get("content") or event.get("text") or ""))
            elif etype == "tool_start":
                tool_trace.append(
                    {
                        "name": event.get("name") or event.get("tool") or "",
                        "input": event.get("input") or {},
                        "status": "running",
                    }
                )
                # 透传工具行动事件，UI 显示「欲望驱动的行动」。
                self._emit(run_id, {"type": "tool_start", "cycle_no": cycle_no, **event})
            elif etype == "tool_end":
                if tool_trace:
                    tool_trace[-1]["status"] = event.get("status") or "done"
                    tool_trace[-1]["output"] = str(event.get("output") or "")[:600]
                self._emit(run_id, {"type": "tool_end", "cycle_no": cycle_no, **event})
            elif etype in ("auth_required", "project_selection_required", "error"):
                signal = etype
                self._emit(run_id, {"type": etype, "cycle_no": cycle_no, **event})
                if etype == "error":
                    break
                # auth_required / project_selection_required：本轮到此为止。
                break
            elif etype == "cancelled":
                signal = "cancelled"
                break
            # done / queued / running 等内部事件在此被过滤，不外泄。

        return "".join(text_parts).strip(), tool_trace, signal

    # -- 阶段四：评价并更新欲望 --------------------------------------------- #
    async def evaluate_cycle(
        self,
        req: ChatRequest,
        desire: DesireState,
        *,
        run_id: str,
        action_result: str,
        tool_trace: list[dict],
    ) -> CycleEvaluation:
        system = (
            "你是伙伴智能体的自驱内核。基于本轮真实行动结果评价欲望是否推进，"
            "给出 result_summary、evidence_refs（工具/证据引用）、tension_after（0..1）"
            "与 decision：continue（继续）/satisfied（满足）/reframe（问题被证伪需重构）。"
        )
        user = (
            f"欲望：{desire.statement}\n"
            f"满足信号：{desire.success_signal}\n"
            f"张力（评价前）：{desire.tension}\n"
            f"行动结果：{action_result[:4000] or '（无文本输出）'}\n"
            f"工具轨迹：{tool_trace}\n"
        )
        out = await self._invoke_structured(_EvaluationOut, system, user)
        evaluation = CycleEvaluation(
            result_summary=out.result_summary,
            evidence_refs=out.evidence_refs,
            tension_before=desire.tension,
            tension_after=out.tension_after,
            decision=out.decision,
            reason=out.reason,
        )
        self._emit(run_id, {"type": CYCLE_EVALUATED, **evaluation.model_dump()})
        return evaluation

    async def _reframe(
        self, req: ChatRequest, desire: DesireState, *, run_id: str, reason: str
    ) -> DesireState:
        system = (
            "原欲望的问题被证伪，但出现了更准确的问题。保持同一身份，"
            "只更新 statement，并说明原因。输出 statement/reason。"
        )
        user = f"原欲望：{desire.statement}\n证伪原因：{reason}"
        out = await self._invoke_structured(_ReframeOut, system, user)
        old = desire.statement
        desire.statement = out.statement
        self._emit(
            run_id,
            {
                "type": DESIRE_REFRAMED,
                "desire_id": desire.desire_id,
                "old_statement": old,
                "new_statement": out.statement,
                "reason": out.reason or reason,
            },
        )
        return desire

    # -- 上下文收集 --------------------------------------------------------- #
    def _collect_context(self, req: ChatRequest) -> str:
        parts: list[str] = []
        for message in req.messages[-6:]:
            role = "用户" if message.role == "user" else "伙伴"
            content = (message.content or "").strip()
            if content:
                parts.append(f"{role}：{content[:800]}")
        if req.project_id:
            parts.append(f"已绑定项目：{req.project_id}")
        return "\n".join(parts) or "（暂无历史上下文）"

    # -- 主循环 ------------------------------------------------------------- #
    async def run_loop(
        self,
        req: ChatRequest,
        handle: _LoopHandle,
        *,
        emit_loop_started: bool = True,
    ) -> None:
        """驱动多轮循环，直到满足/终止/暂停/达上限。串行复用活动槽。"""
        run_id = handle.run_id
        if emit_loop_started:
            self._emit(
                run_id,
                {
                    "type": LOOP_STARTED,
                    "run_id": run_id,
                    "conversation_id": handle.conversation_id,
                },
            )
        try:
            desire = await self.form_desire(req, run_id=run_id)
            handle.desire_id = desire.desire_id
            prior_result = ""
            while handle.cycles_completed < self.max_cycles:
                if handle.stop_requested:
                    self._emit(run_id, {"type": LOOP_STOPPED, "cycle_no": desire.cycle_no})
                    return
                if handle.pause_requested:
                    desire.status = "paused"
                    self._emit(
                        run_id, {"type": LOOP_PAUSED, "cycle_no": desire.cycle_no}
                    )
                    return

                cycle_no = handle.cycles_completed + 1
                desire.cycle_no = cycle_no
                self._emit(
                    run_id,
                    {"type": CYCLE_STARTED, "desire_id": desire.desire_id, "cycle_no": cycle_no},
                )

                reflection = await self.reflect_cycle(
                    req, desire, run_id=run_id, prior=prior_result
                )
                action_req = self._build_action_request(req, desire, reflection, cycle_no)
                action_result, tool_trace, signal = await self._run_action(
                    action_req, run_id=run_id, cycle_no=cycle_no
                )

                if signal == "auth_required":
                    desire.status = "paused"
                    self._emit(
                        run_id,
                        {
                            "type": LOOP_PAUSED,
                            "cycle_no": cycle_no,
                            "reason": "auth_required",
                        },
                    )
                    return
                if signal in ("project_selection_required", "error"):
                    desire.status = "failed"
                    self._emit(
                        run_id,
                        {
                            "type": LOOP_ERROR,
                            "cycle_no": cycle_no,
                            "reason": signal,
                        },
                    )
                    return
                if signal == "cancelled":
                    self._emit(run_id, {"type": LOOP_STOPPED, "cycle_no": cycle_no})
                    return

                evaluation = await self.evaluate_cycle(
                    req,
                    desire,
                    run_id=run_id,
                    action_result=action_result,
                    tool_trace=tool_trace,
                )
                desire.tension = evaluation.tension_after
                prior_result = evaluation.result_summary
                handle.cycles_completed = cycle_no

                if evaluation.decision == "satisfied":
                    desire.status = "satisfied"
                    self._emit(
                        run_id,
                        {
                            "type": DESIRE_SATISFIED,
                            "desire_id": desire.desire_id,
                            "cycle_no": cycle_no,
                            "result_summary": evaluation.result_summary,
                            "evidence_refs": evaluation.evidence_refs,
                        },
                    )
                    return
                if evaluation.decision == "reframe":
                    desire = await self._reframe(
                        req, desire, run_id=run_id, reason=evaluation.reason
                    )
                # continue → 进入下一轮

            # 达到上限仍未满足
            self._emit(
                run_id,
                {"type": LOOP_STOPPED, "cycle_no": desire.cycle_no, "reason": "max_cycles"},
            )
        except asyncio.CancelledError:
            self._emit(run_id, {"type": LOOP_STOPPED, "reason": "cancelled"})
            raise
        except Exception as exc:  # noqa: BLE001 - 显式展示异常并终止循环
            logger.warning(
                "companion loop failed",
                extra=correlation(
                    run_id=run_id,
                    conversation_id=handle.conversation_id,
                    session_id=handle.conversation_id,
                    event="companion.loop.failed",
                ),
            )
            self._emit(run_id, {"type": LOOP_ERROR, "reason": str(exc)})
        finally:
            companion_loop_registry.drop(handle.conversation_id)
