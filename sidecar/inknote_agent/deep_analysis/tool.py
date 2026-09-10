from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from inknote_agent.core.llm import get_llm
from inknote_agent.deep_analysis.executor import DeepAnalysisExecutor
from inknote_agent.deep_analysis.method_registry import METHOD_REGISTRY, MethodRegistry
from inknote_agent.deep_analysis.method_selector import DeepAnalysisMethodSelector
from inknote_agent.deep_analysis.structured_output import (
    EventSink,
    StructuredOutputCapabilities,
)
from inknote_agent.deep_analysis.lenses import (
    CompositionError,
    Compositor,
    LENS_REGISTRY,
    LensRegistry,
)
from inknote_agent.deep_analysis.planner import DeepAnalysisPlanner
from inknote_agent.deep_analysis.trace import (
    DeepAnalysisTraceRecorder,
    _safe_fields,
    sanitize_visible_text,
)


# Deep Analysis inherits the parent's resolved tool surface. Only tools that
# would recurse, mutate orchestration state, or produce a specialised final
# presentation are hidden from the analysis role itself.
DEEP_ANALYSIS_EXCLUDED_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "run_deep_analysis",
        "create_handwriting_note",
        "create_skill_tool",
        "edit_skill_tool",
        "create_plan",
        "update_plan",
        "list_conversation_plans",
        "get_plan_steps",
        "mark_step_complete",
        "start_plan",
        "cancel_plan",
        "get_plan_artifacts",
    }
)

ToolProvider = Callable[[], list[Any]]
ToolInvoker = Callable[[Any, dict[str, Any]], Awaitable[Any]]
ToolGuidanceProvider = Callable[[], str]


class DeepAnalysisToolInput(BaseModel):
    problem: str = Field(
        min_length=1,
        max_length=8000,
        description="待分析的核心问题，应详细描述背景、现象与矛盾点",
    )
    objective: str = Field(
        min_length=1,
        max_length=2000,
        description="本次深度分析的具体目标（如：定位反馈回路根因、评估方案可行性等）",
    )
    method: str = Field(
        default="auto",
        min_length=1,
        max_length=80,
        description="主分析方法。可选值：auto（自动推荐）、systems_thinking（系统思考）、first_principles（第一性原理）、critical_thinking（批判性思维）。默认为 auto",
    )
    context_refs: list[str] | None = Field(
        default=None,
        max_length=20,
        description="前序检索到的关键背景事实或数据参考列表",
    )
    supporting_lenses: list[str] | None = Field(
        default=None,
        max_length=2,
        description="可选辅助视角（最多2个）。可选值：steelman（钢人化反方立场）、premortem（失败预演隐患推演）。仅在确需视角审查时填写，默认不填或为 None",
    )


_deep_analysis_active: ContextVar[bool] = ContextVar(
    "deep_analysis_active",
    default=False,
)


@dataclass
class DeepAnalysisRunGuard:
    """One mutable guard is shared when the parent ReAct rebinds its tools.

    A successful subrun remains single-use. A failed/cancelled subrun releases
    the guard for one bounded retry so a provider compatibility failure cannot
    permanently poison the parent run.
    """

    attempts: int = 0
    running: bool = False
    succeeded: bool = False
    max_attempts: int = 2
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def claim(self) -> bool:
        async with self.lock:
            if self.running or self.succeeded or self.attempts >= self.max_attempts:
                return False
            self.running = True
            self.attempts += 1
            return True

    async def finish(self, *, success: bool) -> None:
        async with self.lock:
            self.running = False
            if success:
                self.succeeded = True


def select_deep_analysis_tools(bound_tools: list[Any]) -> dict[str, Any]:
    return {
        item.name: item
        for item in bound_tools
        if getattr(item, "name", "")
        and getattr(item, "name", "") not in DEEP_ANALYSIS_EXCLUDED_TOOL_NAMES
    }


def build_deep_analysis_tool(
    bound_tools: list[Any],
    *,
    planner: DeepAnalysisPlanner | None = None,
    executor: DeepAnalysisExecutor | None = None,
    guard: DeepAnalysisRunGuard | None = None,
    trace_vault_path: str = "",
    parent_run_id: str = "",
    conversation_id: str = "",
    provider: str = "",
    model: str = "",
    stream_event_sink: EventSink | None = None,
    tool_provider: ToolProvider | None = None,
    tool_invoker: ToolInvoker | None = None,
    tool_guidance_provider: ToolGuidanceProvider | None = None,
    method_registry: MethodRegistry = METHOD_REGISTRY,
    method_selector: DeepAnalysisMethodSelector | None = None,
    lens_registry: LensRegistry = LENS_REGISTRY,
    inference: Any | None = None,
) -> StructuredTool:
    analysis_tools = select_deep_analysis_tools(bound_tools)

    def current_analysis_tools() -> dict[str, Any]:
        source = tool_provider() if tool_provider is not None else bound_tools
        return select_deep_analysis_tools(source)

    capabilities = StructuredOutputCapabilities()
    # Deep Analysis 的规划与阶段执行属于 final_answer 类型调用（需要最高强度推理），
    # 方法选择属于 background 调用（用轻量推理即可）。
    _da_llm = None
    if planner is None or executor is None:
        try:
            _da_llm = get_llm(inference=inference, purpose="final_answer")
        except Exception:
            _da_llm = None
    _da_bg_llm = None
    if method_selector is None:
        try:
            _da_bg_llm = get_llm(inference=inference, purpose="background")
        except Exception:
            _da_bg_llm = None
    runtime_planner = planner or DeepAnalysisPlanner(llm=_da_llm, capabilities=capabilities)
    runtime_executor = executor or DeepAnalysisExecutor(
        llm=_da_llm,
        evidence_tools=analysis_tools,
        tool_provider=current_analysis_tools,
        tool_invoker=tool_invoker,
        tool_guidance_provider=tool_guidance_provider,
    )
    runtime_guard = guard or DeepAnalysisRunGuard()
    runtime_selector = method_selector or DeepAnalysisMethodSelector(
        method_registry,
        # Injected planners are used by deterministic tests and host-side
        # adapters; their selector intentionally falls back without a second
        # external model call. Normal production construction uses get_llm()
        # with background purpose (lightweight reasoning is sufficient).
        llm=None if planner is not None else _da_bg_llm,
    )
    trace = DeepAnalysisTraceRecorder(
        trace_vault_path,
        parent_run_id=parent_run_id,
        conversation_id=conversation_id,
        provider=provider,
        model=model,
    )

    async def _run_deep_analysis(
        problem: str,
        objective: str,
        method: str = "auto",
        context_refs: list[str] | None = None,
        supporting_lenses: list[str] | None = None,
    ) -> str:
        if supporting_lenses:
            try:
                for lid in supporting_lenses:
                    lens_registry.require(lid)
            except CompositionError as exc:
                return json.dumps(
                    {
                        "ok": False,
                        "error": str(exc),
                        "available_lenses": list(lens_registry.ids()),
                    },
                    ensure_ascii=False,
                )
        try:
            selection = (
                await runtime_selector.select(problem=problem, objective=objective)
                if method == "auto"
                else runtime_selector.explicit(method_registry.require(method))
            )
        except ValueError as exc:
            return json.dumps(
                {"ok": False, "error": str(exc), "available_methods": method_registry.ids()},
                ensure_ascii=False,
            )
        if selection.spec is None:
            return json.dumps(
                {
                    "ok": True,
                    "skipped": True,
                    "status": "not_applicable",
                    "selection": selection.trace_fields(),
                },
                ensure_ascii=False,
            )
        spec = selection.spec
        selected_method = spec.id
        if _deep_analysis_active.get():
            return json.dumps(
                {"ok": False, "error": "deep_analysis_recursion_denied"},
                ensure_ascii=False,
            )
        if not await runtime_guard.claim():
            return json.dumps(
                {"ok": False, "error": "deep_analysis_already_run_for_parent"},
                ensure_ascii=False,
            )

        run_id = f"da-{uuid.uuid4()}"
        started_at = time.monotonic()
        token = _deep_analysis_active.set(True)
        run_succeeded = False
        context_summary = "\n".join(context_refs or [])
        trace_event_sink = trace.bind(run_id)

        def emit_stream(event: str, **fields: Any) -> None:
            if stream_event_sink is None:
                return
            try:
                thought = fields.pop("content", None) if event == "deep_analysis_thought" else None
                payload = {
                    "run_id": run_id,
                    "parent_run_id": parent_run_id,
                    "method": selected_method,
                    "method_display_name": spec.display_name,
                    **selection.trace_fields(),
                    **_safe_fields(fields),
                }
                if thought is not None:
                    payload["content"] = sanitize_visible_text(str(thought))
                stream_event_sink(event, payload)
            except Exception:
                pass

        def event_sink(event: str, fields: dict[str, Any]) -> None:
            if event not in {"stage.thought", "planner.thought"}:
                trace_event_sink(event, fields)
            public_event = {
                "stage.start": "deep_analysis_stage_start",
                "stage.done": "deep_analysis_stage_complete",
                "stage.error": "deep_analysis_stage_error",
                "stage.thought": "deep_analysis_thought",
                "stage.model_start": "deep_analysis_model_start",
                "stage.model_done": "deep_analysis_model_complete",
                "stage.model_error": "deep_analysis_model_error",
                "planner.thought": "deep_analysis_thought",
                "evidence.start": "deep_analysis_evidence_needed",
                "evidence.done": "deep_analysis_evidence_complete",
                "evidence.error": "deep_analysis_evidence_error",
                "synthesis.start": "deep_analysis_synthesis_start",
            }.get(event)
            if public_event:
                emit_stream(public_event, **fields)

        trace.event(
            run_id,
            "run.start",
            method=selected_method,
            method_display_name=spec.display_name,
            supporting_lenses=supporting_lenses or [],
            **selection.trace_fields(),
            max_steps=10,
            context_ref_count=len(context_refs or []),
        )
        emit_stream(
            "deep_analysis_start",
            max_steps=10,
            supporting_lenses=supporting_lenses or [],
        )
        try:
            trace.event(run_id, "plan.start", operation="planner")
            plan = await runtime_planner.build_plan(
                problem=problem,
                objective=objective,
                context_summary=context_summary,
                available_tools=sorted(current_analysis_tools()),
                spec=spec,
                event_sink=event_sink,
            )
            trace.event(
                run_id,
                "plan.done",
                operation="planner",
                stage_count=len(getattr(plan, "stages", [])),
                model_calls_used=runtime_planner.last_model_calls,
                supporting_lenses=getattr(plan, "supporting_lenses", []),
            )
            if supporting_lenses:
                try:
                    plan = Compositor.attach_lenses(
                        plan, spec.guide, supporting_lenses, lens_registry
                    )
                except CompositionError as exc:
                    trace.failure(
                        run_id,
                        error=str(exc),
                        elapsed_seconds=time.monotonic() - started_at,
                    )
                    emit_stream(
                        "deep_analysis_error",
                        status="error",
                        error=str(exc)[:500],
                        elapsed_seconds=round(time.monotonic() - started_at, 3),
                    )
                    return json.dumps(
                        {
                            "ok": False,
                            "error": str(exc),
                            "available_lenses": list(lens_registry.ids()),
                        },
                        ensure_ascii=False,
                    )
            emit_stream(
                "deep_analysis_plan",
                selection_reason=str(getattr(plan, "selection_reason", "")),
                model_calls_used=runtime_planner.last_model_calls,
                supporting_lenses=getattr(plan, "supporting_lenses", []),
                stages=[
                    {
                        "id": stage.id,
                        "title": stage.title,
                        "strategy": str(stage.strategy),
                        "depends_on": stage.depends_on,
                        "lens_requirements": [
                            req.model_dump(mode="json")
                            for req in getattr(stage, "lens_requirements", [])
                        ],
                    }
                    for stage in getattr(plan, "stages", [])
                ],
            )
            result = await runtime_executor.run(
                problem=problem,
                objective=objective,
                plan=plan,
                run_id=run_id,
                initial_model_calls=runtime_planner.last_model_calls,
                spec=spec,
                event_sink=event_sink,
                started_at=started_at,
            )
            artifact = result.artifact
            trace.success(result)
            run_succeeded = True
            emit_stream(
                "deep_analysis_complete",
                status="partial" if getattr(artifact, "partial", False) else "completed",
                summary=artifact.conclusion[:1000],
                stop_reason=getattr(artifact, "stop_reason", None),
                unresolved_questions=artifact.unresolved_questions[:20],
                supporting_lenses=getattr(plan, "supporting_lenses", []),
                lens_outputs=getattr(artifact, "lens_outputs", {}),
                usage={
                    "model_calls": result.model_calls,
                    "tool_calls": result.tool_calls,
                    "elapsed_seconds": round(result.elapsed_seconds, 3),
                },
            )
            return json.dumps(
                {
                    "ok": True,
                    "run_id": result.run_id,
                    "method": artifact.method,
                    "method_selection": selection.trace_fields(),
                    "summary": artifact.conclusion,
                    "artifact": artifact.model_dump(mode="json"),
                    "unresolved_questions": artifact.unresolved_questions,
                    "usage": {
                        "model_calls": result.model_calls,
                        "tool_calls": result.tool_calls,
                        "elapsed_seconds": round(result.elapsed_seconds, 3),
                    },
                },
                ensure_ascii=False,
            )
        except asyncio.CancelledError:
            trace.cancelled(
                run_id,
                elapsed_seconds=time.monotonic() - started_at,
            )
            emit_stream(
                "deep_analysis_cancelled",
                status="cancelled",
                elapsed_seconds=round(time.monotonic() - started_at, 3),
            )
            raise
        except Exception as exc:
            # The parent ReAct receives an ordinary tool failure and can continue.
            trace.failure(
                run_id,
                error=str(exc),
                elapsed_seconds=time.monotonic() - started_at,
            )
            emit_stream(
                "deep_analysis_error",
                status="error",
                error=str(exc)[:500],
                elapsed_seconds=round(time.monotonic() - started_at, 3),
            )
            return json.dumps(
                {
                    "ok": False,
                    "run_id": run_id,
                    "error": str(exc),
                    "fallback": "continue_parent_react",
                },
                ensure_ascii=False,
            )
        finally:
            _deep_analysis_active.reset(token)
            await runtime_guard.finish(success=run_succeeded)

    return StructuredTool.from_function(
        name="run_deep_analysis",
        description=(
            "对复杂、模糊、多因素因果或高影响问题执行有边界的深度分析。"
            "适合需要方法化推理、竞争性解释、关键假设和长期副作用的问题；"
            "简单事实查询、明确文件读取、格式转换、已定位根因的直接修复不要调用。"
            f"默认使用当前注册方法（{', '.join(method_registry.ids())}）。子运行继承父 Agent 的工具权限，"
            "但以分析为职责，只有目标明确要求时才执行有副作用的操作。"
        ),
        coroutine=_run_deep_analysis,
        args_schema=DeepAnalysisToolInput,
    )
