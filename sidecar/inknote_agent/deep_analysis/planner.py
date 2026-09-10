from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from inknote_agent.core.llm import get_llm
from inknote_agent.deep_analysis.method_registry import AnalysisMethodSpec, SYSTEMS_THINKING_SPEC
from inknote_agent.deep_analysis.models import AnalysisPlan, MethodGuide
from inknote_agent.deep_analysis.structured_output import (
    EventSink,
    StructuredOutputCapabilities,
    StructuredOutputError,
    invoke_structured_compat,
)
from inknote_agent.deep_analysis.validators import PlanValidationError, validate_analysis_plan


_PLANNER_SYSTEM_PROMPT = """你是 InkNote Deep Analysis Planner。
你只负责根据当前问题生成短小、动态、可执行的分析计划，不直接回答问题。

规则：
- MethodGuide.planning_phases 是有序的方法阶段。每个方法阶段必须且只能出现一次，并保持原顺序。
- 一个执行步骤可以通过 method_phases 合并相邻的方法阶段；不得拆分或重复同一方法阶段。
- 使用满足分析需求的最少步骤：默认 3 步，常规为 2～4 步；只有范围很窄时才合并为 1 步。
- 只有 method_guide.evidence_validation_phase_id 标明的验证阶段确实需要独立查询证据时
  才生成 4 步，并将该步骤设为 evidence_investigation；否则把它与相邻阶段合并。
- 不得因为变量、指标、参与者或候选假设不同而分别建立步骤；它们应在同一方法阶段内比较。
- 全局 10 步只是安全上限；当前方法步骤数不得超过 planning_phases 数量。
- 每阶段最多 3 个问题，字段内容保持简洁，避免重复解释。
- strategy 只能是 sequential_analysis 或 evidence_investigation。
- 只有确实存在可查询的信息需求时才使用 evidence_investigation。
- depends_on 只能引用已经出现的阶段 ID，计划不得成环。
- 明确区分事实、假设和未知项，并确保整体计划覆盖 MethodGuide.required_coverage。
- 不按工具名称拆步骤，也不把调用工具本身当成方法阶段；具体工具由阶段智能体自主选择。
- 不生成普通聊天、最终排版、计划管理或递归分析步骤。
- 标记为 optional 的方法阶段可以在目标不需要时省略；省略时不在 method_phases 中列出。
- 纯分析型问题（如"为什么会出现X"、"分析一下Y的原因"）通常可以省略设计干预或最终综合阶段。
- 只有当目标明确涉及该可选阶段的产出时才保留（如"给出解决方案"需要保留干预设计阶段）。
- lens_requirements 必须保持为空列表 []；辅助视角由系统在规划后统一编排挂载，严禁在此阶段自行填充。
"""


def _clean_plan(plan: AnalysisPlan) -> AnalysisPlan:
    """Strip any lens_requirements hallucinated by the planner LLM."""
    cleaned_stages = [
        stage.model_copy(update={"lens_requirements": []})
        for stage in plan.stages
    ]
    return plan.model_copy(update={"stages": cleaned_stages, "supporting_lenses": []})


class DeepAnalysisPlanner:
    def __init__(
        self,
        llm: Any | None = None,
        *,
        call_timeout_seconds: float | None = None,
        capabilities: StructuredOutputCapabilities | None = None,
    ) -> None:
        self._llm = llm
        self.call_timeout_seconds = call_timeout_seconds
        self.last_model_calls = 0
        self.capabilities = capabilities or StructuredOutputCapabilities()

    async def _invoke(
        self,
        messages: list[Any],
        *,
        event_sink: EventSink | None,
        plan_pass: str,
    ) -> AnalysisPlan:
        llm = self._llm or get_llm()
        try:
            result = await invoke_structured_compat(
                llm,
                AnalysisPlan,
                messages,
                max_model_calls=2,
                timeout_seconds=self.call_timeout_seconds,
                event_sink=event_sink,
                event_context={"operation": "planner", "plan_pass": plan_pass},
                capabilities=self.capabilities,
            )
        except StructuredOutputError as exc:
            self.last_model_calls += exc.model_calls
            raise
        self.last_model_calls += result.model_calls
        return result.value

    async def build_plan(
        self,
        *,
        problem: str,
        objective: str,
        context_summary: str = "",
        available_tools: list[str] | None = None,
        available_read_tools: list[str] | None = None,
        guide: MethodGuide | None = None,
        spec: AnalysisMethodSpec | None = None,
        event_sink: EventSink | None = None,
    ) -> AnalysisPlan:
        self.last_model_calls = 0
        resolved_spec = spec or SYSTEMS_THINKING_SPEC
        resolved_guide = guide or resolved_spec.guide
        resolved_tools = available_tools if available_tools is not None else available_read_tools
        payload = {
            "problem": problem,
            "objective": objective,
            "context_summary": context_summary[:4000],
            "available_tools": sorted(resolved_tools or []),
            "method_guide": resolved_guide.model_dump(mode="json"),
            "method_instructions": resolved_spec.planner_instructions,
            "planning_policy": {
                "preferred_steps": 3,
                "method_max_steps": len(resolved_guide.planning_phases),
                "global_safety_max_steps": 10,
                "rule": "覆盖全部有序方法阶段所需的最少步骤",
            },
            "optional_phases": [p.id for p in resolved_guide.planning_phases if p.optional],
        }
        messages: list[Any] = [
            SystemMessage(content=_PLANNER_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ]
        try:
            plan = await self._invoke(
                messages,
                event_sink=event_sink,
                plan_pass="initial",
            )
            return validate_analysis_plan(_clean_plan(plan), resolved_guide)
        except Exception as first_error:
            if isinstance(first_error, StructuredOutputError) and not first_error.retryable:
                raise
            detail = (
                first_error.errors
                if isinstance(first_error, PlanValidationError)
                else [str(first_error)]
            )
            messages.append(
                HumanMessage(
                    content=(
                        "上一个计划未通过确定性校验。只修复计划结构，不回答原问题。"
                        f"\n校验错误：{json.dumps(detail, ensure_ascii=False)}"
                    )
                )
            )
            repaired = await self._invoke(
                messages,
                event_sink=event_sink,
                plan_pass="repair",
            )
            return validate_analysis_plan(_clean_plan(repaired), resolved_guide)
