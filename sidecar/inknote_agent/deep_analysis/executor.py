from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.tool import invalid_tool_call

from inknote_agent.core.llm import get_llm
from inknote_agent.deep_analysis.method_registry import AnalysisMethodSpec, SYSTEMS_THINKING_SPEC
from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    CriticalThinkingArtifact,
    CriticalThinkingOutput,
    DeepAnalysisArtifact,
    DeepAnalysisExecutionResult,
    DeepAnalysisStageResult,
    EvidenceRef,
    FirstPrinciplesArtifact,
    FirstPrinciplesOutput,
    MethodGuide,
    SystemsThinkingOutput,
)
from inknote_agent.deep_analysis.strategies import build_stage_messages, call_stage_llm
from inknote_agent.deep_analysis.structured_output import EventSink
from inknote_agent.deep_analysis.validators import (
    ArtifactValidationError,
    validate_analysis_plan,
)


# Deep analysis is intentionally more deliberate than a normal chat turn, but
# must still return control to the user. These limits cover provider calls,
# not tool execution: a timeout always produces a truthful partial artifact.
_DEFAULT_STAGE_MODEL_TIMEOUT_SECONDS = 120.0
_DEFAULT_MAX_STAGE_MODEL_TURNS = 3
_DEFAULT_MAX_MODEL_CALLS = 20
# 深度分析允许跨多个阶段检索、计算和收束；保留单轮限制以隔离卡死调用，
# 但为正常的多阶段任务提供 30 分钟全程窗口。
# 每阶段 3 轮（末轮强制提交）× 最多 4 阶段 + 规划，需要约 13–15 次模型调用。
_DEFAULT_MAX_ELAPSED_SECONDS = 1800.0


class DeepAnalysisState(TypedDict):
    run_id: str
    problem: str
    stage_results: list[DeepAnalysisStageResult]
    evidence: list[EvidenceRef]
    model_calls: int
    tool_calls: int
    evidence_rounds: int
    started_at: float


class _ToolCache:
    """Run-scoped tool result cache keyed by (tool_name, args_hash)."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    @staticmethod
    def _key(tool_name: str, args: dict[str, Any]) -> str:
        normalized = json.dumps(args, sort_keys=True, ensure_ascii=False)
        return f"{tool_name}:{normalized}"

    def get(self, tool_name: str, args: dict[str, Any]) -> str | None:
        return self._store.get(self._key(tool_name, args))

    def put(self, tool_name: str, args: dict[str, Any], result: str) -> None:
        self._store[self._key(tool_name, args)] = result


def _raw_tool_call_fields(raw_call: Any) -> tuple[str | None, str | None, str | None]:
    if not isinstance(raw_call, dict):
        return None, None, None
    function = raw_call.get("function")
    function = function if isinstance(function, dict) else {}
    call_id = raw_call.get("id")
    name = function.get("name") or raw_call.get("name")
    arguments = function.get("arguments", raw_call.get("args"))
    if arguments is not None and not isinstance(arguments, str):
        arguments = json.dumps(arguments, ensure_ascii=False)
    return (
        str(call_id) if call_id else None,
        str(name) if name else None,
        arguments,
    )


def _normalize_stage_ai_message(
    message: AIMessage,
) -> tuple[AIMessage, list[Any], int]:
    """Make every provider-visible tool call explicit and answerable.

    LangChain separates malformed calls into ``invalid_tool_calls`` while also
    retaining their raw OpenAI representation in ``additional_kwargs``.  The
    provider serializes those raw calls on the next turn even when
    ``message.tool_calls`` is empty, so the stage loop must keep every call with
    an id and later append a matching ToolMessage. Calls without an id cannot be
    answered and are removed from the history before retrying.
    """
    normalized_calls: list[Any] = []
    normalized_invalid: list[Any] = []
    seen_ids: set[str] = set()
    dropped_without_id = 0

    for call in message.tool_calls or []:
        call_id = call.get("id")
        if not call_id:
            dropped_without_id += 1
            continue
        call_id = str(call_id)
        if call_id in seen_ids:
            continue
        seen_ids.add(call_id)
        normalized = dict(call)
        normalized["id"] = call_id
        normalized_calls.append(normalized)

    for call in message.invalid_tool_calls or []:
        call_id = call.get("id")
        if not call_id:
            dropped_without_id += 1
            continue
        call_id = str(call_id)
        if call_id in seen_ids:
            continue
        seen_ids.add(call_id)
        normalized_invalid.append(
            invalid_tool_call(
                name=call.get("name"),
                args=call.get("args"),
                id=call_id,
                error=call.get("error") or "工具调用参数无法解析",
            )
        )

    additional_kwargs = dict(message.additional_kwargs or {})
    raw_calls = additional_kwargs.pop("tool_calls", [])
    if isinstance(raw_calls, list):
        for raw_call in raw_calls:
            call_id, name, arguments = _raw_tool_call_fields(raw_call)
            if not call_id:
                dropped_without_id += 1
                continue
            if call_id in seen_ids:
                continue
            seen_ids.add(call_id)
            normalized_invalid.append(
                invalid_tool_call(
                    name=name,
                    args=arguments,
                    id=call_id,
                    error="原始工具调用未被 LangChain 解析",
                )
            )

    normalized_message = message.model_copy(
        update={
            "additional_kwargs": additional_kwargs,
            "tool_calls": normalized_calls,
            "invalid_tool_calls": normalized_invalid,
        }
    )
    return normalized_message, normalized_invalid, dropped_without_id


def _append_invalid_tool_messages(
    messages: list[Any],
    invalid_calls: list[Any],
    *,
    stage_completed: bool = False,
) -> None:
    for call in invalid_calls:
        name = call.get("name") or "unknown"
        error = str(call.get("error") or "参数无法解析")[:500]
        content = (
            f"工具 {name} 的调用参数无法解析，且本阶段已经提交结果，未执行该调用：{error}"
            if stage_completed
            else f"工具 {name} 的调用参数无法解析，未执行。请修正参数后重新调用：{error}"
        )
        messages.append(ToolMessage(content=content, tool_call_id=call["id"]))


def _stage_result(
    stage_id: str,
    output: Any,
    evidence: list[EvidenceRef],
) -> DeepAnalysisStageResult:
    model_data = output.model_dump(mode="json")
    extra_output = {
        key: value
        for key, value in model_data.items()
        if key not in {"summary", "facts", "assumptions", "unknowns", "output"}
        and value
    }
    return DeepAnalysisStageResult(
        stage_id=stage_id,
        summary=output.summary,
        evidence_refs=[item.id for item in evidence],
        assumptions=output.assumptions,
        unknowns=output.unknowns,
        output={"facts": output.facts, **output.output, **extra_output},
    )


def _text_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        parts: list[str] = []
        for key in ("name", "title", "statement", "description", "summary", "mechanism", "text"):
            text = _text_value(value.get(key))
            if text and text not in parts:
                parts.append(text)
        if parts:
            return "；".join(parts)
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, (list, tuple, set)):
        return "；".join(item for item in (_text_value(entry) for entry in value) if item)
    return str(value).strip()


def _text_list(value: Any) -> list[str]:
    entries = value if isinstance(value, (list, tuple, set)) else [value]
    result: list[str] = []
    for entry in entries:
        text = _text_value(entry)
        if text and text not in result:
            result.append(text)
    return result


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def build_systems_thinking_artifact(
    state: DeepAnalysisState,
    *,
    partial: bool,
    reason: str | None = None,
) -> DeepAnalysisArtifact:
    results = state["stage_results"]
    summaries = [item.summary for item in results if item.summary]
    assumptions = _unique([value for item in results for value in item.assumptions])
    unknowns = _unique([value for item in results for value in item.unknowns])
    boundary = ""
    factors: list[str] = []
    causal: list[str] = []
    dynamics: list[str] = []
    delays: list[str] = []
    side_effects: list[str] = []
    leverage_points: list[str] = []
    for item in results:
        boundary = boundary or _text_value(item.output.get("system_boundary"))
        factors.extend(_text_list(item.output.get("key_factors")))
        causal.extend(_text_list(item.output.get("causal_hypotheses")))
        dynamics.extend(_text_list(item.output.get("feedback_or_linear_dynamics")))
        delays.extend(_text_list(item.output.get("possible_delays")))
        side_effects.extend(_text_list(item.output.get("possible_side_effects")))
        leverage_points.extend(_text_list(item.output.get("leverage_point_hypotheses")))
    factors = _unique(factors)
    causal = _unique(causal)
    dynamics = _unique(dynamics)
    delays = _unique(delays)
    side_effects = _unique(side_effects)
    leverage_points = _unique(leverage_points)
    coverage = {
        "system_boundary": bool(boundary),
        "key_factors": bool(factors),
        "causal_hypotheses": bool(causal),
        "assumptions": bool(assumptions),
        "feedback_or_linear_dynamics": bool(dynamics),
        "possible_side_effects": bool(side_effects),
    }
    lens_outputs: dict[str, Any] = {}
    for item in results:
        lo = item.output.get("lens_outputs")
        if isinstance(lo, dict):
            lens_outputs.update(lo)
    next_actions = (
        [f"验证杠杆点假设：{value}" for value in leverage_points[:3]]
        or [f"补充证据：{value}" for value in unknowns[:3]]
        or ["基于关键指标开展最小验证"]
    )
    return DeepAnalysisArtifact(
        run_id=state["run_id"],
        method="systems_thinking",
        problem=state["problem"],
        conclusion=summaries[-1] if summaries else "分析未能形成结论。",
        key_findings=summaries,
        evidence_refs=[item.id for item in state["evidence"]],
        assumptions=assumptions,
        unresolved_questions=unknowns,
        recommended_next_actions=next_actions,
        coverage=coverage,
        method_output=SystemsThinkingOutput(
            system_boundary=boundary,
            key_factors=factors,
            causal_hypotheses=causal,
            feedback_or_linear_dynamics=dynamics,
            possible_delays=delays,
            possible_side_effects=side_effects,
            leverage_point_hypotheses=leverage_points,
        ),
        lens_outputs=lens_outputs,
        partial=partial,
        stop_reason=reason,
    )


def build_first_principles_artifact(
    state: DeepAnalysisState,
    *,
    partial: bool,
    reason: str | None = None,
) -> FirstPrinciplesArtifact:
    results = state["stage_results"]
    summaries = [item.summary for item in results if item.summary]
    assumptions = _unique([value for item in results for value in item.assumptions])
    unknowns = _unique([value for item in results for value in item.unknowns])
    problem_definition = ""
    constraints: list[str] = []
    assumptions_to_test: list[str] = []
    foundational_facts: list[str] = []
    derivation_steps: list[str] = []
    reconstructed_options: list[str] = []
    minimal_validation_steps: list[str] = []
    for item in results:
        problem_definition = problem_definition or _text_value(item.output.get("problem_definition"))
        constraints.extend(_text_list(item.output.get("constraints")))
        assumptions_to_test.extend(_text_list(item.output.get("assumptions_to_test")))
        foundational_facts.extend(_text_list(item.output.get("foundational_facts")))
        derivation_steps.extend(_text_list(item.output.get("derivation_steps")))
        reconstructed_options.extend(_text_list(item.output.get("reconstructed_options")))
        minimal_validation_steps.extend(_text_list(item.output.get("minimal_validation_steps")))
    constraints = _unique(constraints)
    assumptions_to_test = _unique(assumptions_to_test)
    foundational_facts = _unique(foundational_facts)
    derivation_steps = _unique(derivation_steps)
    reconstructed_options = _unique(reconstructed_options)
    minimal_validation_steps = _unique(minimal_validation_steps)
    coverage = {
        "problem_definition": bool(problem_definition),
        "constraints": bool(constraints),
        "assumptions_to_test": bool(assumptions_to_test),
        "foundational_facts": bool(foundational_facts),
        "derivation_steps": bool(derivation_steps),
        "reconstructed_options": bool(reconstructed_options),
        "minimal_validation_steps": bool(minimal_validation_steps),
    }
    lens_outputs: dict[str, Any] = {}
    for item in results:
        lo = item.output.get("lens_outputs")
        if isinstance(lo, dict):
            lens_outputs.update(lo)
    return FirstPrinciplesArtifact(
        run_id=state["run_id"],
        method="first_principles",
        problem=state["problem"],
        conclusion=summaries[-1] if summaries else "分析未能形成结论。",
        key_findings=summaries,
        evidence_refs=[item.id for item in state["evidence"]],
        assumptions=assumptions,
        unresolved_questions=unknowns,
        recommended_next_actions=(
            minimal_validation_steps[:3]
            or [f"验证待检验假设：{value}" for value in assumptions_to_test[:3]]
            or [f"补充基础事实：{value}" for value in unknowns[:3]]
            or ["补充可检验的基础事实"]
        ),
        coverage=coverage,
        method_output=FirstPrinciplesOutput(
            problem_definition=problem_definition,
            constraints=constraints,
            assumptions_to_test=assumptions_to_test,
            foundational_facts=foundational_facts,
            derivation_steps=derivation_steps,
            reconstructed_options=reconstructed_options,
            minimal_validation_steps=minimal_validation_steps,
        ),
        lens_outputs=lens_outputs,
        partial=partial,
        stop_reason=reason,
    )


def build_critical_thinking_artifact(
    state: DeepAnalysisState,
    *,
    partial: bool,
    reason: str | None = None,
) -> CriticalThinkingArtifact:
    results = state["stage_results"]
    summaries = [item.summary for item in results if item.summary]
    facts = _unique([value for item in results for value in _text_list(item.output.get("facts"))])
    assumptions = _unique([value for item in results for value in item.assumptions])
    unknowns = _unique([value for item in results for value in item.unknowns])
    core_claims: list[str] = []
    evidence_evaluations: list[str] = []
    reasoning_gaps: list[str] = []
    alternative_explanations: list[str] = []
    strongest_counterarguments: list[str] = []
    confidence_assessment = ""
    falsification_conditions: list[str] = []
    for item in results:
        core_claims.extend(_text_list(item.output.get("core_claims")))
        evidence_evaluations.extend(_text_list(item.output.get("evidence_evaluations")))
        reasoning_gaps.extend(_text_list(item.output.get("reasoning_gaps")))
        alternative_explanations.extend(_text_list(item.output.get("alternative_explanations")))
        strongest_counterarguments.extend(_text_list(item.output.get("strongest_counterarguments")))
        confidence_assessment = confidence_assessment or _text_value(item.output.get("confidence_assessment"))
        falsification_conditions.extend(_text_list(item.output.get("falsification_conditions")))
    core_claims = _unique(core_claims)
    evidence_evaluations = _unique(evidence_evaluations)
    reasoning_gaps = _unique(reasoning_gaps)
    alternative_explanations = _unique(alternative_explanations)
    strongest_counterarguments = _unique(strongest_counterarguments)
    falsification_conditions = _unique(falsification_conditions)
    coverage = {
        "core_claims": bool(core_claims),
        "evidence_evaluations": bool(evidence_evaluations),
        "reasoning_gaps": bool(reasoning_gaps),
        "alternative_explanations": bool(alternative_explanations),
        "strongest_counterarguments": bool(strongest_counterarguments),
        "confidence_assessment": bool(confidence_assessment),
        "falsification_conditions": bool(falsification_conditions),
    }
    lens_outputs: dict[str, Any] = {}
    for item in results:
        lo = item.output.get("lens_outputs")
        if isinstance(lo, dict):
            lens_outputs.update(lo)
    return CriticalThinkingArtifact(
        run_id=state["run_id"],
        method="critical_thinking",
        problem=state["problem"],
        conclusion=summaries[-1] if summaries else "分析未能形成结论。",
        key_findings=summaries,
        evidence_refs=[item.id for item in state["evidence"]],
        facts=facts,
        assumptions=assumptions,
        unresolved_questions=unknowns,
        recommended_next_actions=(
            falsification_conditions[:3]
            or [f"验证替代解释：{value}" for value in alternative_explanations[:3]]
            or [f"补充评估证据：{value}" for value in unknowns[:3]]
            or ["检验最强反驳论点与证据"]
        ),
        coverage=coverage,
        method_output=CriticalThinkingOutput(
            core_claims=core_claims,
            evidence_evaluations=evidence_evaluations,
            reasoning_gaps=reasoning_gaps,
            alternative_explanations=alternative_explanations,
            strongest_counterarguments=strongest_counterarguments,
            confidence_assessment=confidence_assessment,
            falsification_conditions=falsification_conditions,
        ),
        lens_outputs=lens_outputs,
        partial=partial,
        stop_reason=reason,
    )


def _partial_artifact(
    state: DeepAnalysisState,
    spec: AnalysisMethodSpec,
    reason: str,
) -> DeepAnalysisArtifact | FirstPrinciplesArtifact | CriticalThinkingArtifact:
    return spec.artifact_assembler(state, True, reason)


def _model_turn_summary(
    tool_calls: list[dict[str, Any]],
    invalid_tool_calls: list[Any],
    *,
    stage_output_name: str,
) -> str:
    """Return a safe, inspectable account of a model turn.

    This deliberately describes only observable control-flow decisions. Raw
    assistant content and hidden reasoning must not be sent to the client.
    """
    if any(call.get("name") == stage_output_name for call in tool_calls):
        return "已提交本阶段结构化结果，正在校验。"
    names = list(dict.fromkeys(
        str(call.get("name")) for call in tool_calls if call.get("name")
    ))
    if names:
        return f"本轮计划调用工具：{'、'.join(names[:4])}。"
    if invalid_tool_calls:
        return "本轮工具调用格式无效，正在要求模型修正。"
    return "本轮未产生可执行工具调用，正在要求提交结构化阶段结果。"


def _emit_event(event_sink: EventSink | None, event: str, **fields: Any) -> None:
    if event_sink is None:
        return
    try:
        event_sink(event, fields)
    except Exception:
        pass


class DeepAnalysisExecutor:
    """Sub-Agent execution engine for Deep Analysis.

    Executes analysis plans in a deterministic, linear stage-by-stage async loop
    without LangGraph overhead. Each stage runs a native tool-calling ReAct loop
    (tool_choice="auto", never forced) where the model either calls one of the
    parent-authorized tools or submits its method-registered stage result.
    """

    def __init__(
        self,
        *,
        llm: Any | None = None,
        synthesis_llm: Any | None = None,
        evidence_tools: dict[str, Any] | None = None,
        tool_provider: Callable[[], dict[str, Any]] | None = None,
        tool_invoker: Callable[[Any, dict[str, Any]], Awaitable[Any]] | None = None,
        tool_guidance_provider: Callable[[], str] | None = None,
        stage_model_timeout_seconds: float = _DEFAULT_STAGE_MODEL_TIMEOUT_SECONDS,
        max_stage_model_turns: int = _DEFAULT_MAX_STAGE_MODEL_TURNS,
        max_model_calls: int = _DEFAULT_MAX_MODEL_CALLS,
        max_elapsed_seconds: float = _DEFAULT_MAX_ELAPSED_SECONDS,
    ) -> None:
        if stage_model_timeout_seconds <= 0:
            raise ValueError("stage_model_timeout_seconds 必须大于 0")
        if max_stage_model_turns < 1:
            raise ValueError("max_stage_model_turns 必须至少为 1")
        if max_model_calls < 1:
            raise ValueError("max_model_calls 必须至少为 1")
        if max_elapsed_seconds <= 0:
            raise ValueError("max_elapsed_seconds 必须大于 0")
        self._llm = llm
        self._synthesis_llm = synthesis_llm
        self._evidence_tools = evidence_tools or {}
        self._tool_provider = tool_provider
        self._tool_invoker = tool_invoker
        self._tool_guidance_provider = tool_guidance_provider
        self._stage_model_timeout_seconds = stage_model_timeout_seconds
        self._max_stage_model_turns = max_stage_model_turns
        self._max_model_calls = max_model_calls
        self._max_elapsed_seconds = max_elapsed_seconds
        self.stage_model_timeout_seconds = stage_model_timeout_seconds
        self.max_stage_model_turns = max_stage_model_turns
        self.max_model_calls = max_model_calls
        self.max_elapsed_seconds = max_elapsed_seconds
        self._cache = _ToolCache()

    def _current_tools(self) -> dict[str, Any]:
        if self._tool_provider is None:
            return dict(self._evidence_tools)
        try:
            return dict(self._tool_provider())
        except Exception:
            return dict(self._evidence_tools)

    async def _invoke_tool(self, tool: Any, args: dict[str, Any]) -> Any:
        if self._tool_invoker is not None:
            return await self._tool_invoker(tool, args)
        return await tool.ainvoke(args)

    def _tool_guidance(self) -> str:
        if self._tool_guidance_provider is None:
            return ""
        try:
            return str(self._tool_guidance_provider() or "")[:12000]
        except Exception:
            return ""

    async def run(
        self,
        *,
        problem: str,
        objective: str,
        plan: AnalysisPlan,
        guide: MethodGuide | None = None,
        spec: AnalysisMethodSpec | None = None,
        run_id: str | None = None,
        initial_model_calls: int = 1,
        event_sink: EventSink | None = None,
        started_at: float | None = None,
    ) -> DeepAnalysisExecutionResult:
        resolved_spec = spec or SYSTEMS_THINKING_SPEC
        resolved_guide = guide or resolved_spec.guide
        validate_analysis_plan(plan, resolved_guide)
        run_started_at = started_at or time.monotonic()

        state: DeepAnalysisState = {
            "run_id": run_id or f"da-{uuid.uuid4()}",
            "problem": problem,
            "stage_results": [],
            "evidence": [],
            "model_calls": initial_model_calls,
            "tool_calls": 0,
            "evidence_rounds": 0,
            "started_at": run_started_at,
        }

        self._cache = _ToolCache()
        stop_reason: str | None = None
        llm = self._llm or get_llm()

        def stop_stage_for_budget(
            *,
            reason: str,
            stage_id: str,
            stage_started: float,
            turn: int,
        ) -> None:
            nonlocal stop_reason
            stop_reason = reason
            _emit_event(
                event_sink,
                "stage.error",
                operation="stage",
                stage_id=stage_id,
                reason=reason,
                error_type="DeepAnalysisBudgetExceeded",
                duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                model_calls_used=turn,
            )

        # ── 阶段级 ReAct 自主智能体探索循环 ─────────────────────────────────────────
        for stage_idx, stage in enumerate(plan.stages):
            stage_started = time.monotonic()
            completed: DeepAnalysisStageResult | None = None
            stage_messages = build_stage_messages(
                problem=problem,
                objective=objective,
                guide=resolved_guide,
                stage=stage,
                previous_results=state["stage_results"],
                evidence=state["evidence"],
                stage_output_instructions=resolved_spec.stage_output_instructions,
                tool_guidance=self._tool_guidance(),
            )
            _emit_event(
                event_sink,
                "stage.start",
                operation="stage",
                stage_id=stage.id,
                stage_index=stage_idx + 1,
                stage_count=len(plan.stages),
                strategy=str(stage.strategy),
            )

            # 内层 Stage ReAct 循环由智能体自主决定需要多少轮：模型每轮原生调用
            # 一个或多个父运行当前允许的工具，或调用方法注册的结果工具提交本阶段结果。
            # tool_choice 始终保持 auto，不强制指定某个工具——DeepSeek 等 thinking
            # mode Provider 会对被强制的 tool_choice 返回 400，但接受 auto。
            # stage.start 只在进入阶段时发一次，避免多轮证据把 UI 已完成状态打回 running。
            turn_idx = 0
            while completed is None:
                elapsed_seconds = time.monotonic() - run_started_at
                if elapsed_seconds >= self._max_elapsed_seconds:
                    stop_stage_for_budget(
                        reason="deep_analysis_time_budget_exhausted",
                        stage_id=stage.id,
                        stage_started=stage_started,
                        turn=turn_idx,
                    )
                    break
                if state["model_calls"] >= self._max_model_calls:
                    stop_stage_for_budget(
                        reason="deep_analysis_model_call_budget_exhausted",
                        stage_id=stage.id,
                        stage_started=stage_started,
                        turn=turn_idx,
                    )
                    break
                if turn_idx >= self._max_stage_model_turns:
                    stop_stage_for_budget(
                        reason="stage_model_turn_budget_exhausted",
                        stage_id=stage.id,
                        stage_started=stage_started,
                        turn=turn_idx,
                    )
                    break
                turn_idx += 1
                current_tools = self._current_tools()
                final_submission_turn = turn_idx == self._max_stage_model_turns
                if final_submission_turn:
                    # Reserve the last allowed turn for synthesis. This keeps
                    # evidence-heavy tasks from spending their full budget on
                    # one more search and then failing without an artifact.
                    stage_messages.append(
                        HumanMessage(
                            content=(
                                "这是本阶段最后一次模型回合。请基于已有证据立即调用 "
                                f"{resolved_spec.stage_output_schema.__name__} 提交结构化阶段结果；"
                                "不要再调用证据工具。证据不足之处应写入 unknowns/assumptions，"
                                "不得因继续检索而放弃提交。"
                            )
                        )
                    )
                    available_tools: list[Any] = [resolved_spec.stage_output_schema]
                else:
                    available_tools = [resolved_spec.stage_output_schema, *current_tools.values()]
                model_started = time.monotonic()
                model_interaction_id = f"{stage.id}:model:{turn_idx}"
                _emit_event(
                    event_sink,
                    "stage.model_start",
                    operation="stage_model",
                    stage_id=stage.id,
                    interaction_id=model_interaction_id,
                    turn=turn_idx,
                    model_call_index=state["model_calls"] + 1,
                )

                try:
                    response = await call_stage_llm(
                        llm,
                        stage_messages,
                        available_tools=available_tools,
                        timeout_seconds=min(
                            self._stage_model_timeout_seconds,
                            self._max_elapsed_seconds - elapsed_seconds,
                        ),
                        on_thought=lambda text, stage_id=stage.id, interaction_id=model_interaction_id: _emit_event(
                            event_sink,
                            "stage.thought",
                            operation="stage",
                            stage_id=stage_id,
                            interaction_id=interaction_id,
                            content=text,
                        ),
                    )
                except asyncio.TimeoutError as exc:
                    # The current call receives the remaining global budget as
                    # its timeout. Attribute that boundary to the whole run,
                    # rather than presenting it as an independent stage timeout.
                    elapsed_after_timeout = time.monotonic() - run_started_at
                    stop_reason = (
                        "deep_analysis_time_budget_exhausted"
                        if elapsed_after_timeout >= self._max_elapsed_seconds
                        else "stage_model_timeout"
                    )
                    state["model_calls"] += 1
                    timeout_summary = (
                        "深度分析总时间预算已耗尽"
                        if stop_reason == "deep_analysis_time_budget_exhausted"
                        else str(exc) or f"模型单轮响应超时（超过 {int(self._stage_model_timeout_seconds)}s 或流式连接中断）"
                    )
                    _emit_event(
                        event_sink,
                        "stage.model_error",
                        operation="stage_model",
                        stage_id=stage.id,
                        interaction_id=model_interaction_id,
                        turn=turn_idx,
                        model_call_index=state["model_calls"],
                        error_summary=timeout_summary,
                        duration_ms=round((time.monotonic() - model_started) * 1000, 1),
                    )
                    _emit_event(
                        event_sink,
                        "stage.error",
                        operation="stage",
                        stage_id=stage.id,
                        reason=stop_reason,
                        error_type=exc.__class__.__name__,
                        error_summary=timeout_summary,
                        duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                        model_calls_used=turn_idx,
                    )
                    break
                except Exception as exc:
                    stop_reason = "stage_llm_failed"
                    state["model_calls"] += 1
                    _emit_event(
                        event_sink,
                        "stage.model_error",
                        operation="stage_model",
                        stage_id=stage.id,
                        interaction_id=model_interaction_id,
                        turn=turn_idx,
                        model_call_index=state["model_calls"],
                        error_summary=str(exc),
                        duration_ms=round((time.monotonic() - model_started) * 1000, 1),
                    )
                    _emit_event(
                        event_sink,
                        "stage.error",
                        operation="stage",
                        stage_id=stage.id,
                        reason=stop_reason,
                        error_type=exc.__class__.__name__,
                        error_summary=str(exc),
                        duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                        model_calls_used=1,
                    )
                    break

                response, invalid_tool_calls, dropped_tool_calls = _normalize_stage_ai_message(response)
                stage_messages.append(response)
                tool_calls = response.tool_calls or []
                state["model_calls"] += 1
                _emit_event(
                    event_sink,
                    "stage.model_done",
                    operation="stage_model",
                    stage_id=stage.id,
                    interaction_id=model_interaction_id,
                    turn=turn_idx,
                    model_call_index=state["model_calls"],
                    duration_ms=round((time.monotonic() - model_started) * 1000, 1),
                    summary=_model_turn_summary(
                        tool_calls,
                        invalid_tool_calls,
                        stage_output_name=resolved_spec.stage_output_schema.__name__,
                    ),
                )
                submit_call = next(
                    (tc for tc in tool_calls if tc.get("name") == resolved_spec.stage_output_schema.__name__),
                    None,
                )

                if submit_call is not None:
                    # 同一轮里模型可能并行调用了其他工具：即使即将结束本阶段，也要给
                    # 每个 tool_call_id 补一条 ToolMessage，保持消息历史自洽。
                    try:
                        output = resolved_spec.stage_output_schema.model_validate(submit_call.get("args") or {})
                    except Exception as exc:
                        for sibling_call in tool_calls:
                            content = (
                                f"提交结果未通过校验，请修正后再次提交：{exc}"
                                if sibling_call is submit_call
                                else "本轮包含结果提交，未执行该工具调用。"
                            )
                            stage_messages.append(
                                ToolMessage(content=content, tool_call_id=sibling_call["id"])
                            )
                        _append_invalid_tool_messages(stage_messages, invalid_tool_calls)
                        _emit_event(
                            event_sink,
                            "stage.retry",
                            operation="stage",
                            stage_id=stage.id,
                            reason="stage_output_validation_failed",
                            error_type=exc.__class__.__name__,
                            error_summary=str(exc),
                            duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                        )
                        continue
                    for sibling_call in tool_calls:
                        stage_messages.append(
                            ToolMessage(
                                content=(
                                    "本阶段结果已接收。"
                                    if sibling_call is submit_call
                                    else "本阶段已提交结果，未执行该工具调用。"
                                ),
                                tool_call_id=sibling_call["id"],
                            )
                        )
                    _append_invalid_tool_messages(
                        stage_messages,
                        invalid_tool_calls,
                        stage_completed=True,
                    )
                    completed = _stage_result(stage.id, output, state["evidence"])
                    _emit_event(
                        event_sink,
                        "stage.done",
                        operation="stage",
                        stage_id=stage.id,
                        mode="tool_calling",
                        turn=turn_idx,
                        duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                        model_calls_used=1,
                        summary=completed.summary[:1000],
                        evidence_refs=completed.evidence_refs,
                        assumptions=completed.assumptions[:20],
                        unknowns=completed.unknowns[:20],
                    )
                    break

                if not tool_calls:
                    if invalid_tool_calls:
                        _append_invalid_tool_messages(stage_messages, invalid_tool_calls)
                        _emit_event(
                            event_sink,
                            "stage.retry",
                            operation="stage",
                            stage_id=stage.id,
                            reason="invalid_tool_call",
                            error_type="InvalidToolCall",
                            error_summary="模型返回的工具参数无法解析，已要求在本阶段重试",
                            duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                        )
                        continue
                    # 模型既没有提交结果也没有调用任何工具：提醒后继续运行。
                    stage_messages.append(
                        HumanMessage(
                            content=(
                                (
                                    "刚才的工具调用缺少 tool_call_id，已从历史中清理。"
                                    if dropped_tool_calls
                                    else ""
                                )
                                + f"必须调用 {resolved_spec.stage_output_schema.__name__} 提交本阶段结果，"
                                "或调用一个当前可用的工具；不要输出纯文本。"
                            )
                        )
                    )
                    continue

                # OpenAI 兼容 API 要求：一条带 tool_calls 的 assistant 消息之后，
                # 必须为其中每一个 tool_call_id 补齐一条 ToolMessage，一个都不能漏，
                # 否则下一轮请求会被 Provider 直接拒绝（DeepSeek 会返回 400）。
                # 因此这里遍历全部 tool_calls，而不是只挑选认识的证据工具。
                state["evidence_rounds"] += 1
                if invalid_tool_calls:
                    _append_invalid_tool_messages(stage_messages, invalid_tool_calls)
                    _emit_event(
                        event_sink,
                        "stage.retry",
                        operation="stage",
                        stage_id=stage.id,
                        reason="invalid_tool_call",
                        error_type="InvalidToolCall",
                        error_summary="本轮部分工具参数无法解析，合法调用继续执行",
                        duration_ms=round((time.monotonic() - stage_started) * 1000, 1),
                    )
                # ── 工具并发执行 ────────────────────────────────────────
                async def _run_single_tool(
                    tool_call: dict[str, Any],
                    tool_index: int,
                ) -> tuple[dict[str, Any], int, str | None, str | None, float]:
                    """Execute one tool call, return (tool_call, index, result, error, duration_ms)."""
                    tool_name = tool_call.get("name")
                    tool_args = tool_call.get("args") or {}
                    tool_interaction_id = f"{stage.id}:tool:{turn_idx}:{tool_index}"
                    
                    cached = self._cache.get(tool_name, tool_args)
                    if cached is not None:
                        duration_ms = 0.0
                        _emit_event(
                            event_sink,
                            "evidence.done",
                            operation="evidence",
                            stage_id=stage.id,
                            interaction_id=tool_interaction_id,
                            turn=turn_idx,
                            tool_name=tool_name,
                            output=cached[:1000],
                            duration_ms=duration_ms,
                        )
                        return tool_call, tool_index, cached, None, duration_ms

                    evidence_started = time.monotonic()
                    _emit_event(
                        event_sink,
                        "evidence.start",
                        operation="evidence",
                        stage_id=stage.id,
                        interaction_id=tool_interaction_id,
                        turn=turn_idx,
                        tool_name=tool_name,
                        input=tool_args,
                    )
                    try:
                        tool = current_tools[tool_name]
                        tool_out = await self._invoke_tool(tool, tool_args)
                        duration_ms = round((time.monotonic() - evidence_started) * 1000, 1)
                        result_str = str(tool_out)[:4000]
                        self._cache.put(tool_name, tool_args, result_str)
                        _emit_event(
                            event_sink,
                            "evidence.done",
                            operation="evidence",
                            stage_id=stage.id,
                            interaction_id=tool_interaction_id,
                            turn=turn_idx,
                            tool_name=tool_name,
                            output=str(tool_out)[:1000],
                            duration_ms=duration_ms,
                        )
                        return tool_call, tool_index, result_str, None, duration_ms
                    except Exception as exc:
                        duration_ms = round((time.monotonic() - evidence_started) * 1000, 1)
                        reason = f"evidence_error: {exc}"
                        _emit_event(
                            event_sink,
                            "evidence.error",
                            operation="evidence",
                            stage_id=stage.id,
                            interaction_id=tool_interaction_id,
                            turn=turn_idx,
                            tool_name=tool_name,
                            reason=reason,
                            error_summary=str(exc),
                            duration_ms=duration_ms,
                        )
                        return tool_call, tool_index, None, reason, duration_ms

                # Separate unavailable tools, handle immediately
                available_calls: list[tuple[dict[str, Any], int]] = []
                for tool_index, tool_call in enumerate(tool_calls, start=1):
                    tool_name = tool_call.get("name")
                    if tool_name not in current_tools:
                        stage_messages.append(
                            ToolMessage(
                                content=f"工具 {tool_name} 当前不可用或未授权，已跳过。",
                                tool_call_id=tool_call["id"],
                            )
                        )
                        continue
                    state["tool_calls"] += 1
                    available_calls.append((tool_call, tool_index))

                # Execute available tools concurrently
                if available_calls:
                    gather_results = await asyncio.gather(
                        *[_run_single_tool(tc, idx) for tc, idx in available_calls],
                    )
                    for tool_call, tool_index, result, error, duration_ms in gather_results:
                        tool_name = tool_call.get("name")
                        tool_args = tool_call.get("args") or {}
                        if result is not None:
                            state["evidence"].append(
                                EvidenceRef(
                                    id=f"ev-{len(state['evidence']) + 1}",
                                    stage_id=stage.id,
                                    tool_name=tool_name,
                                    query=json.dumps(tool_args, ensure_ascii=False)[:200],
                                    summary=result,
                                )
                            )
                            stage_messages.append(
                                ToolMessage(content=result, tool_call_id=tool_call["id"])
                            )
                        else:
                            stage_messages.append(
                                ToolMessage(
                                    content=f"工具执行失败：{error}",
                                    tool_call_id=tool_call["id"],
                                )
                            )

            if completed is not None:
                state["stage_results"].append(completed)
            if stop_reason:
                break

        # ── 成果组装与 LLM 综合总结 ──────────────────────────────────────────────────
        if stop_reason:
            artifact = _partial_artifact(state, resolved_spec, stop_reason)
        else:
            synthesis_started = time.monotonic()
            _emit_event(
                event_sink,
                "synthesis.start",
                operation="synthesis",
                mode="llm_enhanced",
            )
            # 第一步：确定性拼装（保留为兜底）
            artifact = resolved_spec.artifact_assembler(state, False, None)
            try:
                if not isinstance(artifact, resolved_spec.artifact_schema):
                    raise ArtifactValidationError(["Artifact 不符合方法注册的 Schema"])
                resolved_spec.artifact_validator(artifact, resolved_guide, state["evidence"])
            except ArtifactValidationError as exc:
                _emit_event(
                    event_sink,
                    "synthesis.error",
                    operation="synthesis",
                    reason="artifact_validation_failed",
                    error_type=exc.__class__.__name__,
                    duration_ms=round((time.monotonic() - synthesis_started) * 1000, 1),
                    model_calls_used=0,
                )
                artifact = _partial_artifact(
                    state,
                    resolved_spec,
                    f"artifact_validation_failed: {exc}",
                )

            # 第二步：LLM 综合总结——将各阶段发现融汇为统一结论
            if not getattr(artifact, "partial", False):
                try:
                    synthesis_llm = self._synthesis_llm or get_llm(purpose="background")
                    synthesis_payload = {
                        "problem": problem,
                        "objective": objective,
                        "method": resolved_spec.id,
                        "stage_findings": [
                            {
                                "stage_id": sr.stage_id,
                                "summary": sr.summary,
                                "assumptions": sr.assumptions[:5],
                                "unknowns": sr.unknowns[:5],
                            }
                            for sr in state["stage_results"]
                        ],
                        "evidence_highlights": [
                            {
                                "id": ev.id,
                                "tool": ev.tool_name,
                                "query": ev.query[:100],
                                "finding": ev.summary[:300],
                            }
                            for ev in state["evidence"][:8]
                        ],
                        "draft_conclusion": artifact.conclusion[:500],
                        "key_findings": artifact.key_findings[:5],
                    }
                    synthesis_messages = [
                        SystemMessage(content=(
                            "你是深度分析的综合总结引擎。根据各阶段发现和证据，生成一段统一、连贯的最终结论。\n"
                            "规则：\n"
                            "- 结论必须跨阶段整合，不是简单重复某个阶段的小结\n"
                            "- 明确区分已证实的事实、合理推断和未解决的问题\n"
                            "- 引用关键证据支撑核心判断（用 ev-X 编号）\n"
                            "- 保持简洁，300字以内\n"
                            "- 只输出结论文本，不要输出 JSON 或其他格式"
                        )),
                        HumanMessage(content=json.dumps(synthesis_payload, ensure_ascii=False)),
                    ]
                    synthesis_response = await asyncio.wait_for(
                        synthesis_llm.ainvoke(synthesis_messages),
                        timeout=90.0,
                    )
                    synthesis_text = str(getattr(synthesis_response, "content", synthesis_response) or "").strip()
                    if synthesis_text and len(synthesis_text) > 20:
                        # 用 LLM 综合结论替换机械截取的结论
                        artifact = artifact.model_copy(update={"conclusion": synthesis_text})
                        state["model_calls"] += 1
                        _emit_event(
                            event_sink,
                            "synthesis.done",
                            operation="synthesis",
                            mode="llm_enhanced",
                            duration_ms=round((time.monotonic() - synthesis_started) * 1000, 1),
                            model_calls_used=1,
                        )
                    else:
                        _emit_event(
                            event_sink,
                            "synthesis.done",
                            operation="synthesis",
                            mode="deterministic_fallback",
                            duration_ms=round((time.monotonic() - synthesis_started) * 1000, 1),
                            model_calls_used=1,
                        )
                except Exception:
                    # LLM 总结失败时静默回退到确定性结论，不影响整体结果
                    _emit_event(
                        event_sink,
                        "synthesis.done",
                        operation="synthesis",
                        mode="deterministic_fallback",
                        duration_ms=round((time.monotonic() - synthesis_started) * 1000, 1),
                        model_calls_used=0,
                    )
            else:
                _emit_event(
                    event_sink,
                    "synthesis.done",
                    operation="synthesis",
                    mode="partial_skip",
                    duration_ms=round((time.monotonic() - synthesis_started) * 1000, 1),
                    model_calls_used=0,
                )

        return DeepAnalysisExecutionResult(
            run_id=state["run_id"],
            plan=plan,
            stages=state["stage_results"],
            evidence=state["evidence"],
            artifact=artifact,
            model_calls=state["model_calls"],
            tool_calls=state["tool_calls"],
            evidence_rounds=state["evidence_rounds"],
            elapsed_seconds=time.monotonic() - run_started_at,
        )

