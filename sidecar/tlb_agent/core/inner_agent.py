"""内在智能体（B）与 A/B 双智能体循环协调器。

命题：把「单控制器自问自答」的最小欲望自循环，改造为两个智能体互相驱动的闭环。

- A = 伙伴智能体（现有 ReAct 链）：只接收 B 给出的一段文本目标，调用工具执行，
  把执行过程与结果文本化回传。A 看不到 B 的分析、读文件、搜索过程。
- B = 内在智能体（本模块新增）：持有欲望/目标，做只读的分析、读文件、搜索，
  输出结构化决策（下一步指令 / 终止）。B 只能看到 A 回传的「文本化过程+结果」。

信息隔离是物理保证而非逻辑过滤：A、B 各持一条独立 chat run，各自账本互不可见。

设计文档：docs/design/2026-09-23-companion-minimal-desire-loop.md

边界（刻意保持最小）：
- 不新建第二套 Agent 内核；A 的执行复用 ``observe_chat`` 作为 runner。
- 不新增数据库表；A/B 的事件各写入各自的 chat run 账本。
- 多轮 run 串行复用同一 conversation 活动槽，绝不并发。
- B 的工具集在 ``ChatRequest.tool_allowlist`` 层物理裁剪，不依赖提示词自律。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from tlb_agent.core.chat_observer import observe_chat
from tlb_agent.core.inner_context import (
    BContextCompactor,
    CycleRecord,
    DEFAULT_COMPACT_THRESHOLD_TOKENS,
)
from tlb_agent.core.llm import get_llm
from tlb_agent.core.models import ChatMessage, ChatRequest
from tlb_agent.core.observability import correlation

logger = logging.getLogger("tlb_agent.inner_agent")

# ── B 的只读工具集（方案 Y：只读 + python_repl 沙箱计算） ──────────────────────
# 显式列举，避免新增写工具时被误放行；B 在物理上拿不到 write/edit。
# ``shell_exec`` 在 A 侧本身就是免授权的只读通道（只读命令策略），B 复用同一
# runner 时该通道同样可用，因此纳入白名单；真正的写通道 ``shell_exec_global``
# 仍被排除，B 的写能力没有放宽。
READ_ONLY_TOOL_NAMES: frozenset[str] = frozenset({
    # 文件读取
    "list_dir",
    "read_file",
    "search_files",
    "search_workspace_semantic",
    "read_pdf",
    "read_word",
    "read_excel",
    "read_pptx",
    "read_text",
    # 目录/命令侦察（shell_exec 为只读命令策略；写通道 shell_exec_global 不在名单）
    "shell_exec",
    # 项目只读侦察
    "get_project_workspace_summary",
    "get_project_map",
    "search_project_items",
    # 网络只读
    "web_search",
    "search_arxiv",
    "search_github",
    "search_wikipedia",
    "fetch_webpage",
    "playwright_browse",
    "consult_world",
    "read_logs",
    # 计算/查询（沙箱，不落盘）
    "python_repl",
    "get_current_time",
    "calculator",
    # 只读的应用状态
    "get_app_state",
    "get_app_config",
})

# ── 循环领域事件类型（A/B 各自的 run 内） ─────────────────────────────────────
B_GOAL_RECEIVED = "inner_b_goal_received"
B_DECISION = "inner_b_decision"
B_TERMINATED = "inner_b_terminated"
A_INSTRUCTION_SENT = "inner_a_instruction_sent"
A_RESULT_NARRATED = "inner_a_result_narrated"
LOOP_STARTED = "inner_ab_loop_started"
LOOP_STOPPED = "inner_ab_loop_stopped"
LOOP_PAUSED = "inner_ab_loop_paused"
LOOP_ERROR = "inner_ab_loop_error"
B_PARENT_CONTEXT_INJECTED = "inner_b_parent_context_injected"

TerminateReason = Literal["", "goal_reached", "no_progress", "abandon"]

# B 的角色定义：显式的 system role，明确它是「分析/思考/提出行动目标」的只读智能体。
B_SYSTEM_ROLE = """你是「内在智能体」（B），一个负责分析、思考与提出行动目标的只读智能体。
你不是执行者：你无法直接写文件、改代码或运行有副作用的命令。你的职责是思考、取证与决策。

你的工作方式：
1. 你持有一个「欲望」——想达成的、可验证的目标状态。目标最初可能是模糊的方向，
   把它细化成清晰、可验证的欲望，是你自己的职责。
2. 你必须区分两类动作，不要混为一谈：
   a) **自己取证**：你拥有只读工具（列目录、读文件、搜索、查看项目概览与需求池、
      沙箱计算等）。凡是你自己就能确认的事实（目录结构、文件内容、依赖清单、
      现有实现、测试现状），都应当先用这些工具亲自查证，不要凭印象推断。
   b) **委托执行**：只有需要写文件、改代码、运行有副作用的命令，或需要长链路
      多步验证时，才给执行伙伴（A）一条指令。
3. 每一轮你必须做两件事之一：
   a) 给执行伙伴（A）一条明确的、可执行的指令，让它去做一件具体的事；
   b) 判断目标已达成 / 无进展 / 应放弃，终止循环。
   **在给出指令之前，先做必要的只读取证**。若你因能力边界无法自行取证，
   必须在 reflection 中显式写明「证据缺口是什么、为什么需要 A 去取」，
   而不是跳过取证直接下结论。不要为了显得有进展而发空泛指令。
4. A 会把它执行的「过程与结果」以文本形式回传给你。你据此分析、调整，再决定下一步。

重要约束：
- A 回传的叙述是**二手摘要**（工具名 + 结果节选），不能替代你自己的一手观察；
  两者冲突时，以你自己工具查到的原始事实为准。
- 你只能看到 A 回传的文本叙述，看不到 A 的原始工具事件；不要臆造 A 未报告的结果。
- 你的每一条指令都必须是单段、自足、可独立执行的文本，A 看不到你的思考过程。
- 终止由你结构化决定：goal_reached（达成）/ no_progress（连续无进展）/ abandon（应放弃）。
  不要为了"继续"而继续；当目标已满足或明显无解时，果断终止。"""


# ── 结构化决策 schema ─────────────────────────────────────────────────────────
class InnerDecision(BaseModel):
    """B 一轮决策的结构化输出。"""

    reflection: str = Field(default="", description="可公开的思考摘要（面向用户）")
    desire_statement: str = Field(default="", description="B 维护的欲望陈述（第一轮细化产出）")
    success_signal: str = Field(default="", description="什么证据出现即视为满足")
    next_instruction: str = Field(default="", description="给 A 的一段文本目标（终止时可为空）")
    terminate: TerminateReason = Field(default="", description="非空表示终止及理由类别")
    terminate_reason: str = Field(default="", description="终止的人类可读说明")


class _InstructionOut(BaseModel):
    """B 一轮决策的 LLM 结构化输出 schema。

    必须与 ``b_step`` 的消费契约一致：第一轮依赖 desire_statement/success_signal
    产出欲望与满足信号，缺失会导致 AttributeError（曾致启动即失败）。
    """

    reflection: str = Field(default="", description="可公开的思考摘要（面向用户）")
    desire_statement: str = Field(default="", description="第一轮细化出的欲望陈述")
    success_signal: str = Field(default="", description="什么证据出现即视为满足")
    next_instruction: str = Field(default="", description="给 A 的一段文本目标")
    terminate: TerminateReason = Field(default="", description="非空表示终止及理由类别")
    terminate_reason: str = Field(default="", description="终止的人类可读说明")


# ── 循环句柄 ─────────────────────────────────────────────────────────────────
@dataclass
class InnerLoopHandle:
    """一个会话上运行中的 A/B 循环句柄。"""

    conversation_id: str
    run_id: str  # 账本锚点（B 的首轮 run）
    b_session_id: str = ""
    a_session_id: str = ""
    desire_id: str = ""
    desire_statement: str = ""
    success_signal: str = ""
    task: asyncio.Task | None = None
    pause_requested: bool = False
    stop_requested: bool = False
    cycles_completed: int = 0
    # 续跑：来自父 run 的进度摘要（空串表示全新启动）。
    # 新 run 首轮由 B 主动取证；若首轮 B 未取证，则在决策前兜底注入本摘要。
    parent_summary: str = ""
    parent_run_id: str = ""
    parent_summary_consumed: bool = False


@dataclass
class InnerLoopRegistry:
    """进程内 A/B 循环注册表：一个 conversation 至多一个循环。"""

    _loops: dict[str, InnerLoopHandle] = field(default_factory=dict)

    def get(self, conversation_id: str) -> InnerLoopHandle | None:
        return self._loops.get(conversation_id)

    def register(self, handle: InnerLoopHandle) -> None:
        self._loops[handle.conversation_id] = handle

    def drop(self, conversation_id: str) -> None:
        self._loops.pop(conversation_id, None)


inner_loop_registry = InnerLoopRegistry()


def narrate_action(text: str, tool_trace: list[dict]) -> str:
    """把 A 的一轮产出归纳成一段可读叙述，供 B 消费（不含裸事件）。

    修复「只看到工具名、看不到结果」：优先用 A 的自然语言产出，工具轨迹作为补充。
    """
    text = (text or "").strip()
    lines: list[str] = []
    if tool_trace:
        names = [str(t.get("name") or "?") for t in tool_trace]
        lines.append("【执行过程】调用了工具：" + "、".join(names))
    if text:
        lines.append("【执行结果】" + text)
    else:
        lines.append("【执行结果】（本轮无自然语言输出，仅产生了工具调用；如需结论请让它总结。）")
    return "\n".join(lines)


# A 的执行软约束：优先只读命令，避免触发授权而中断循环。
# 物理隔离之外的双保险——真正卡点已由 shell_policy 的 fd 重定向修复解决。
A_EXECUTION_GUIDE = (
    "【执行偏好】你正在为内在智能体执行单步指令。请尽量使用**免授权的只读工具**"
    "（read_file / list_dir / search_files 等）与**只读 shell 命令**（cat/ls/grep/git log 等）。"
    "不要主动写文件、改代码或执行有副作用的命令——需要落盘时，先只汇报你打算做什么。"
    "这样可避免触发用户授权确认而中断自动循环。"
)

# B 的取证软约束：只侦察、不改动；结论必须基于工具原始输出。
B_RECON_GUIDE = (
    "【取证模式】你正在为内在智能体做只读取证。请使用只读工具（list_dir / read_file / "
    "search_files / shell_exec 只读命令 / get_project_workspace_summary / get_project_map 等）"
    "亲眼看项目的真实情况，然后**用简洁的要点汇报你观察到的一手事实**（路径、文件内容片段、"
    "命令输出），并明确标注哪些是观察到的、哪些是仍未知的。不要写文件、不要改代码、"
    "不要执行有副作用的命令；只读不到的内容直接说明读不到。"
)


@dataclass
class InnerReconResult:
    """B 一次只读取证的产出：给 B 自己看的一手观察 + 工具轨迹。"""

    text: str = ""
    tool_trace: list[dict] = field(default_factory=list)
    signal: str | None = None  # auth_required / cancelled / error 等中间态


class InnerAgentController:
    """A/B 双智能体循环协调器（薄编排层）。

    默认 runner 为 ``observe_chat``（结构化 dict 事件），A 的执行完全复用现有
    ReAct/工具/授权链；B 的决策通过结构化 LLM 调用完成。测试可注入 mock。
    """

    def __init__(
        self,
        *,
        runner: Callable[[ChatRequest], AsyncIterator[dict]] | None = None,
        emit: Callable[[str, dict], int] | None = None,
        llm_factory: Callable[[], object] | None = None,
        structured: Callable[..., object] | None = None,
        max_cycles: int = 6,
        recon_enabled: bool = True,
        max_recon_rounds: int = 2,
        compact_threshold_tokens: int = DEFAULT_COMPACT_THRESHOLD_TOKENS,
        compact_enabled: bool = True,
    ) -> None:
        self._runner = runner or observe_chat
        self._emit_impl = emit
        self._llm_factory = llm_factory or (lambda: get_llm(purpose="default"))
        if structured is None:
            from tlb_agent.deep_analysis.structured_output import invoke_structured_compat

            structured = invoke_structured_compat
        self._structured = structured
        self.max_cycles = max_cycles
        # B 的只读取证：默认开启。``max_recon_rounds`` 为 0 或 recon_enabled=False
        # 时退化为原「纯文本决策」行为（保留给离线/成本敏感场景与回归测试）。
        self.recon_enabled = recon_enabled and max_recon_rounds > 0
        self.max_recon_rounds = max_recon_rounds
        # B 侧上下文的滚动压缩：仅在 B 决策边界生效，超阈值才折叠早期轮次。
        # 关闭时退化为原「线性累积最近一轮叙述」行为（保留给回归测试）。
        self.compact_enabled = compact_enabled
        self.compact_threshold_tokens = compact_threshold_tokens

    def _emit(self, run_id: str, event: dict) -> int:
        if self._emit_impl is None:
            return 0
        return self._emit_impl(run_id, event)

    def _make_compactor(self) -> BContextCompactor | None:
        """为一次循环构造 B 上下文压缩器（关闭时返回 None，行为退回原状）。"""
        if not self.compact_enabled:
            return None
        return BContextCompactor(
            invoke_text=self._summarize_via_llm,
            threshold_tokens=self.compact_threshold_tokens,
        )

    async def _summarize_via_llm(self, system: str, user: str) -> str:
        """用主模型生成结构化摘要（压缩器注入的回调）。"""
        llm = self._llm_factory()
        result = await llm.ainvoke(
            [SystemMessage(content=system), HumanMessage(content=user)]
        )
        return str(getattr(result, "content", result) or "")

    async def _invoke_structured(self, schema: type[BaseModel], system: str, user: str):
        llm = self._llm_factory()
        result = await self._structured(
            llm,
            schema,
            [SystemMessage(content=system), HumanMessage(content=user)],
        )
        return result.value

    # -- B 的决策轮 --------------------------------------------------------- #
    async def b_step(
        self,
        *,
        goal: str,
        desire_statement: str,
        success_signal: str,
        last_narrative: str,
        cycle_no: int,
        run_id: str,
        recon_text: str = "",
        history_view: str = "",
        parent_context: str = "",
    ) -> InnerDecision:
        """B 做一次决策：细化欲望并给出指令，或终止。"""
        if cycle_no == 1:
            recon_block = (
                "你刚做的只读取证（你自己的一手观察）：\n"
                f"{recon_text}\n\n"
                if recon_text else ""
            )
            parent_block = (
                "你正在**续跑**上一次未完成的自驱循环。以下是父 run 的进度摘要，"
                "你必须先读懂它，判断已经做到哪一步、哪些结论仍有效、还有哪些未决问题，"
                "再决定后续动作；不要从头重复已完成的工作。\n"
                f"{parent_context}\n\n"
                if parent_context.strip() else ""
            )
            user = (
                f"用户给出的初始方向（可能模糊，需要你细化为可验证的欲望）：\n{goal}\n\n"
                f"{parent_block}"
                f"{recon_block}"
                "请：1) 把方向细化成清晰的欲望陈述；2) 给出可验证的满足信号；"
                "3) 决定第一步要 A 去执行什么（next_instruction）。"
                "若你已在取证中确认了某些事实，请基于这些真实观察细化目标，不要凭空假设。"
            )
        else:
            recon_block = (
                "你本轮开始前做的只读取证（你自己的一手观察）：\n"
                f"{recon_text}\n\n"
                if recon_text else ""
            )
            progress_block = history_view.strip() or last_narrative
            user = (
                f"当前欲望：{desire_statement}\n"
                f"满足信号：{success_signal}\n"
                f"这是第 {cycle_no} 轮。此前进展如下（早期轮次可能已被压缩为摘要）：\n"
                f"{progress_block}\n\n"
                f"{recon_block}"
                "请分析进展：判断目标是否达成/无进展/应放弃；若继续，给出下一步给 A 的指令。"
                "若要下指令而你自己还有未确认的关键事实，请先指出该证据缺口。"
            )
        out = await self._invoke_structured(_InstructionOut, B_SYSTEM_ROLE, user)
        # 用 getattr 读取：结构化输出在测试中可能是等价 mock，字段可缺省。
        decision = InnerDecision(
            reflection=getattr(out, "reflection", "") or "",
            desire_statement=desire_statement if cycle_no > 1 else (getattr(out, "desire_statement", "") or ""),
            success_signal=success_signal if cycle_no > 1 else (getattr(out, "success_signal", "") or ""),
            next_instruction=getattr(out, "next_instruction", "") or "",
            terminate=getattr(out, "terminate", "") or "",
            terminate_reason=getattr(out, "terminate_reason", "") or "",
        )
        # 第一轮若模型没回填欲望，用原始方向兜底。
        if cycle_no == 1 and not decision.desire_statement:
            decision.desire_statement = goal
        # 第一轮若模型没给满足信号，给一个显式占位（而非静默空串）。
        if cycle_no == 1 and not decision.success_signal:
            decision.success_signal = "由 B 在后续轮次根据进展自行判定"
        self._emit(run_id, {"type": B_DECISION, "cycle_no": cycle_no, "speaker": "B",
                            **decision.model_dump()})
        return decision

    # -- B 的取证轮（只读 ReAct） ------------------------------------------- #
    def _build_b_recon_request(
        self,
        req: ChatRequest,
        handle: InnerLoopHandle,
        cycle_no: int,
        *,
        parent_context: str = "",
    ) -> ChatRequest:
        """构造 B 的只读取证请求。

        必须沿用父会话的 session id：Host 持久化的 conversation binding 是项目工具
        的唯一权限来源（派生 ``:b`` session 没有该绑定，会被正确地判为未授权）。
        工具面在 ``tool_allowlist`` 层物理裁剪，不依赖提示词自律。
        """
        recon_prompt = "请对当前项目做一次只读取证，汇报你观察到的一手事实。"
        if parent_context.strip():
            recon_prompt = (
                "你正在续跑上一次未完成的自驱循环。以下是父 run 的进度摘要，"
                "请先读它，确认已经做到哪一步，再只读取证核实当前真实状态：\n"
                f"{parent_context}\n\n" + recon_prompt
            )
        return ChatRequest(
            messages=[ChatMessage(role="user", content=recon_prompt)],
            session_id=handle.conversation_id,
            run_id=str(uuid.uuid4()),
            turn_id=f"inner-b-recon:{handle.desire_id}:{cycle_no}",
            project_id=req.project_id,
            context_scope=req.context_scope,
            plugin_prompts=[B_RECON_GUIDE],
            origin="inner_b_recon",
            tool_allowlist=sorted(READ_ONLY_TOOL_NAMES),
        )

    async def b_recon(
        self, b_req: ChatRequest, *, run_id: str, cycle_no: int
    ) -> InnerReconResult:
        """B 自己用只读工具取证一轮，产出供 B 决策消费的一手观察。

        事件以 ``speaker='B'`` 入账，供 UI 左侧 B 列渲染工具卡片；这与 A 的
        ``speaker='A'`` 分开，A/B 的物理隔离不被打破。任何中间态（授权中断 /
        取消 / 异常）都不致命：直接返回已收集到的部分，循环退化为纯文本决策。
        """
        text_parts: list[str] = []
        tool_trace: list[dict] = []
        signal: str | None = None
        try:
            async for event in self._runner(b_req):
                etype = event.get("type")
                if etype == "token":
                    text_parts.append(str(event.get("content") or event.get("text") or ""))
                    self._emit(run_id, {"type": "token", "cycle_no": cycle_no,
                                        "speaker": "B", **event})
                elif etype == "thought":
                    self._emit(run_id, {"type": "thought", "cycle_no": cycle_no,
                                        "speaker": "B", **event})
                elif etype == "tool_start":
                    tool_trace.append({
                        "name": event.get("name") or event.get("tool") or "",
                        "input": event.get("input") or {},
                        "status": "running",
                    })
                    self._emit(run_id, {"type": "tool_start", "cycle_no": cycle_no,
                                        "speaker": "B", **event})
                elif etype == "tool_end":
                    if tool_trace:
                        tool_trace[-1]["status"] = event.get("status") or "done"
                        tool_trace[-1]["output"] = str(event.get("output") or "")[:600]
                    self._emit(run_id, {"type": "tool_end", "cycle_no": cycle_no,
                                        "speaker": "B", **event})
                elif etype in ("auth_required", "error", "cancelled"):
                    # 只读取证是非致命的辅助阶段：记录信号后带部分结果返回。
                    signal = etype
                    break
        except Exception as exc:  # noqa: BLE001 - 取证失败不得终止整个循环
            logger.warning(
                "inner b recon failed",
                extra=correlation(
                    run_id=run_id,
                    session_id=b_req.session_id,
                    event="inner_b.recon.failed",
                ),
            )
            signal = f"error:{exc}"
        return InnerReconResult(
            text="".join(text_parts).strip(),
            tool_trace=tool_trace,
            signal=signal,
        )

    # -- A 的执行轮 --------------------------------------------------------- #
    def _build_a_request(
        self, req: ChatRequest, handle: InnerLoopHandle, instruction: str, cycle_no: int
    ) -> ChatRequest:
        """构造给 A 的单段文本指令。A 看不到 B 的推理与只读过程。

        A 必须沿用用户当前伙伴会话的 session id。项目工具把 Host 中持久化的
        conversation binding 作为唯一权限来源；派生 ``:a`` session 没有该绑定，
        即使请求里带了 project_id 也会被正确地视为未授权。
        """
        return ChatRequest(
            messages=[ChatMessage(role="user", content=instruction)],
            session_id=handle.conversation_id,
            run_id=str(uuid.uuid4()),
            turn_id=f"inner-a:{handle.desire_id}:{cycle_no}",
            project_id=req.project_id,
            context_scope=req.context_scope,
            plugin_prompts=[A_EXECUTION_GUIDE],
            origin="inner_a",
        )

    async def run_a(
        self, a_req: ChatRequest, *, run_id: str, cycle_no: int
    ) -> tuple[str, list[dict], str | None]:
        """执行 A 的一轮，返回 (文本产出, 工具轨迹, 中间态信号)。"""
        text_parts: list[str] = []
        tool_trace: list[dict] = []
        signal: str | None = None

        async for event in self._runner(a_req):
            etype = event.get("type")
            if etype == "token":
                text_parts.append(str(event.get("content") or event.get("text") or ""))
                # 原样透传给 UI（带 speaker: A），让界面能用工具卡片/思考折叠还原过程。
                self._emit(run_id, {"type": "token", "cycle_no": cycle_no,
                                    "speaker": "A", **event})
            elif etype == "thought":
                # 思考过程同样透传：UI 折叠展示；A→B 通道不消费它（B 只看 narrative）。
                self._emit(run_id, {"type": "thought", "cycle_no": cycle_no,
                                    "speaker": "A", **event})
            elif etype == "tool_start":
                tool_trace.append({
                    "name": event.get("name") or event.get("tool") or "",
                    "input": event.get("input") or {},
                    "status": "running",
                })
                self._emit(run_id, {"type": "tool_start", "cycle_no": cycle_no,
                                    "speaker": "A", **event})
            elif etype == "tool_end":
                if tool_trace:
                    tool_trace[-1]["status"] = event.get("status") or "done"
                    tool_trace[-1]["output"] = str(event.get("output") or "")[:600]
                self._emit(run_id, {"type": "tool_end", "cycle_no": cycle_no,
                                    "speaker": "A", **event})
            elif etype in ("auth_required", "project_selection_required", "error"):
                signal = etype
                self._emit(run_id, {"type": etype, "cycle_no": cycle_no, "speaker": "A", **event})
                break
            elif etype == "cancelled":
                signal = "cancelled"
                break
            # done / queued / running 等内部事件在此过滤，不外泄。
        return "".join(text_parts).strip(), tool_trace, signal

    # -- 主循环 ------------------------------------------------------------- #
    async def run_loop(
        self,
        req: ChatRequest,
        handle: InnerLoopHandle,
        *,
        emit_loop_started: bool = True,
    ) -> None:
        """A/B 交替循环，直到 B 终止 / 暂停 / 停止 / 达上限。串行复用活动槽。"""
        run_id = handle.run_id
        goal = req.messages[-1].content if req.messages else ""
        if emit_loop_started:
            self._emit(run_id, {
                "type": LOOP_STARTED,
                "run_id": run_id,
                "conversation_id": handle.conversation_id,
                "goal": goal,
            })
        self._emit(run_id, {"type": B_GOAL_RECEIVED, "goal": goal, "speaker": "B"})
        try:
            handle.desire_id = f"desire-{uuid.uuid4().hex[:12]}"
            compactor = self._make_compactor()
            last_narrative = ""
            while handle.cycles_completed < self.max_cycles:
                if handle.stop_requested:
                    self._emit(run_id, {"type": LOOP_STOPPED,
                                        "cycle_no": handle.cycles_completed})
                    return
                if handle.pause_requested:
                    self._emit(run_id, {"type": LOOP_PAUSED,
                                        "cycle_no": handle.cycles_completed})
                    # 暂停保持同一个 supervisor run 和 registry handle 存活；
                    # resume 端点清掉标志后，循环从下一轮边界继续。
                    while handle.pause_requested and not handle.stop_requested:
                        await asyncio.sleep(0.1)
                    if handle.stop_requested:
                        self._emit(run_id, {"type": LOOP_STOPPED,
                                            "cycle_no": handle.cycles_completed})
                        return

                cycle_no = handle.cycles_completed + 1

                # 0) 给 B 的上下文设上限：超阈值则折叠最老的一批早期轮次。
                #    只影响喂给 B 的历史视图，不改 A 行为与决策协议。
                if compactor is not None:
                    await compactor.maybe_compact()

                # 1) B 自己先只读取证（一手观察），再决策。
                recon_text = ""
                if self.recon_enabled:
                    b_req = self._build_b_recon_request(
                        req, handle, cycle_no, parent_context=handle.parent_summary
                    )
                    recon = await self.b_recon(b_req, run_id=run_id, cycle_no=cycle_no)
                    recon_text = recon.text

                # 首轮兜底：B 主动取证后若未读到父 run 进度，则在决策前强制注入，
                # 避免「失忆续跑」——续跑语义要求 B 必须先知道此前做到哪一步。
                parent_context = ""
                if handle.parent_summary and not handle.parent_summary_consumed:
                    if cycle_no == 1:
                        parent_context = handle.parent_summary
                        handle.parent_summary_consumed = True
                        self._emit(run_id, {
                            "type": B_PARENT_CONTEXT_INJECTED,
                            "cycle_no": cycle_no,
                            "parent_run_id": handle.parent_run_id,
                            "speaker": "B",
                        })

                # 2) B 决策
                history_view = (
                    compactor.snapshot().render() if compactor is not None else ""
                )
                decision = await self.b_step(
                    goal=goal,
                    desire_statement=handle.desire_statement,
                    success_signal=handle.success_signal,
                    last_narrative=last_narrative,
                    cycle_no=cycle_no,
                    run_id=run_id,
                    recon_text=recon_text,
                    history_view=history_view,
                    parent_context=parent_context,
                )
                if cycle_no == 1:
                    handle.desire_statement = decision.desire_statement
                    handle.success_signal = decision.success_signal

                # 3) B 终止判定（结构化优先）
                if decision.terminate:
                    self._emit(run_id, {
                        "type": B_TERMINATED,
                        "cycle_no": cycle_no,
                        "terminate": decision.terminate,
                        "reason": decision.terminate_reason,
                        "speaker": "B",
                    })
                    return

                instruction = (decision.next_instruction or "").strip()
                if not instruction:
                    self._emit(run_id, {
                        "type": LOOP_ERROR,
                        "cycle_no": cycle_no,
                        "reason": "B 未给出指令也未终止（空指令）",
                    })
                    return

                self._emit(run_id, {"type": A_INSTRUCTION_SENT, "cycle_no": cycle_no,
                                    "instruction": instruction, "speaker": "B"})

                # 4) A 执行
                a_req = self._build_a_request(req, handle, instruction, cycle_no)
                text, tool_trace, signal = await self.run_a(
                    a_req, run_id=run_id, cycle_no=cycle_no
                )
                if signal == "auth_required":
                    self._emit(run_id, {"type": LOOP_PAUSED, "cycle_no": cycle_no,
                                        "reason": "auth_required"})
                    return
                if signal == "project_selection_required":
                    # 无项目可继承：不是错误，而是需要用户显式选择项目后重试。
                    self._emit(run_id, {"type": LOOP_ERROR, "cycle_no": cycle_no,
                                        "reason": "project_selection_required",
                                        "hint": "该自循环未指定项目。请在顶部选择项目后重新启动。"})
                    return
                if signal == "error":
                    self._emit(run_id, {"type": LOOP_ERROR, "cycle_no": cycle_no,
                                        "reason": signal})
                    return
                if signal == "cancelled":
                    self._emit(run_id, {"type": LOOP_STOPPED, "cycle_no": cycle_no})
                    return

                # 5) 文本化回传给 B
                narrative = narrate_action(text, tool_trace)
                last_narrative = narrative
                self._emit(run_id, {"type": A_RESULT_NARRATED, "cycle_no": cycle_no,
                                    "narrative": narrative, "speaker": "A"})
                if compactor is not None:
                    compactor.add(CycleRecord(
                        cycle_no=cycle_no,
                        b_decision=instruction,
                        a_narrative=narrative,
                    ))
                handle.cycles_completed = cycle_no

            self._emit(run_id, {"type": LOOP_STOPPED,
                                "cycle_no": handle.cycles_completed, "reason": "max_cycles"})
        except asyncio.CancelledError:
            self._emit(run_id, {"type": LOOP_STOPPED, "reason": "cancelled"})
            raise
        except Exception as exc:  # noqa: BLE001 - 显式展示异常并终止循环
            logger.warning(
                "inner ab loop failed",
                extra=correlation(
                    run_id=run_id,
                    conversation_id=handle.conversation_id,
                    session_id=handle.conversation_id,
                    event="inner_ab.loop.failed",
                ),
            )
            self._emit(run_id, {"type": LOOP_ERROR, "reason": str(exc)})
        finally:
            inner_loop_registry.drop(handle.conversation_id)
