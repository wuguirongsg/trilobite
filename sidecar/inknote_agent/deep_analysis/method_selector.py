"""Method-neutral primary-method routing with deterministic safety fallbacks."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from inknote_agent.deep_analysis.method_registry import AnalysisMethodSpec, MethodRegistry
from inknote_agent.deep_analysis.models import MethodSelectionOutput
from inknote_agent.deep_analysis.structured_output import (
    StructuredOutputCapabilities,
    invoke_structured_compat,
)


_MIN_CONFIDENCE = 0.65
_FIRST_PRINCIPLES_SIGNALS = (
    "第一性原理", "基础事实", "基本事实", "根本约束", "固定预算", "从零", "重构",
    "拆解假设", "假设拆解", "first principles", "foundational fact", "reconstruct",
)
_SYSTEMS_THINKING_SIGNALS = (
    "反馈回路", "反馈循环", "时间延迟", "系统动态", "相互影响", "副作用", "杠杆点",
    "因果关系", "留存", "活跃", "增长", "下降", "feedback loop", "system dynamics",
    "side effect", "causal", "retention",
)
_CRITICAL_THINKING_SIGNALS = (
    "批判性思维", "论点", "论证", "主张", "是否可靠", "偏见", "漏洞", "质疑", "反驳",
    "替代解释", "置信度", "反论点", "逻辑谬误", "钢人", "critical thinking", "fallacy",
    "counterargument", "claim", "rebuttal", "bias", "premise",
)
_SIMPLE_CALCULATION = re.compile(r"^\s*(?:计算|calc(?:ulate)?\s*)?[\d\s×xX*+\-÷/().=]+(?:，?只给出结果)?\s*[。.!！]?\s*$", re.I)


@dataclass(frozen=True)
class MethodSelection:
    spec: AnalysisMethodSpec | None
    source: str
    selection_reason: str
    candidate_methods: tuple[str, ...]
    confidence: float
    fallback_reason: str | None = None

    def trace_fields(self) -> dict[str, Any]:
        return {
            "selected_method": self.spec.id if self.spec else None,
            "selection_source": self.source,
            "selection_reason": self.selection_reason,
            "candidate_methods": list(self.candidate_methods),
            "selection_confidence": self.confidence,
            "selection_fallback_reason": self.fallback_reason,
        }


_ROUTER_SYSTEM_PROMPT = """你是 InkNote Deep Analysis 的主方法路由器。
只在任务确实复杂、需要多阶段分析时选择 should_run=true；简单计算、明确事实查询、
直接文件操作或格式转换必须 should_run=false。显式用户选择不由你处理。

当 should_run=true 时：
- 只从 candidate_methods 中选一个 selected_method；
- 系统动态、反馈、延迟、相互影响和长期副作用优先 systems_thinking；
- 从约束、待验证假设和基础事实重新推导方案优先 first_principles；
- 评估论点主张、论证可靠性、证据质量、逻辑漏洞与最强反驳优先 critical_thinking；
- 说明原因，列出实际比较过的候选，并给出校准的 0~1 confidence；
- 不要将缺少证据的猜测说成事实。
"""


class DeepAnalysisMethodSelector:
    def __init__(
        self,
        registry: MethodRegistry,
        llm: Any | None = None,
        *,
        capabilities: StructuredOutputCapabilities | None = None,
    ) -> None:
        self._registry = registry
        self._llm = llm
        self._capabilities = capabilities or StructuredOutputCapabilities()

    @staticmethod
    def explicit(spec: AnalysisMethodSpec) -> MethodSelection:
        return MethodSelection(
            spec=spec,
            source="explicit",
            selection_reason="用户显式指定主方法",
            candidate_methods=(spec.id,),
            confidence=1.0,
        )

    def _deterministic(self, problem: str, objective: str, *, fallback_reason: str | None) -> MethodSelection:
        text = f"{problem}\n{objective}".lower()
        if _SIMPLE_CALCULATION.match(problem.strip()):
            return MethodSelection(
                spec=None,
                source="deterministic_skip",
                selection_reason="任务是简单计算，不应启动深度分析",
                candidate_methods=self._registry.ids(),
                confidence=1.0,
                fallback_reason=fallback_reason,
            )
        first_score = sum(signal in text for signal in _FIRST_PRINCIPLES_SIGNALS)
        systems_score = sum(signal in text for signal in _SYSTEMS_THINKING_SIGNALS)
        critical_score = sum(signal in text for signal in _CRITICAL_THINKING_SIGNALS)
        if critical_score > first_score and critical_score > systems_score:
            method_id = "critical_thinking"
            reason = "检测到论点审查、证据质量、逻辑漏洞或反驳信号"
        elif first_score > systems_score:
            method_id = "first_principles"
            reason = "检测到约束、假设拆解或从基础重构信号"
        else:
            method_id = "systems_thinking"
            reason = "检测到多因素动态、反馈或长期影响信号；无明确差异时保持系统思考默认"
        return MethodSelection(
            spec=self._registry.require(method_id),
            source="deterministic_fallback",
            selection_reason=reason,
            candidate_methods=self._registry.ids(),
            confidence=0.5,
            fallback_reason=fallback_reason,
        )

    async def select(self, *, problem: str, objective: str) -> MethodSelection:
        if _SIMPLE_CALCULATION.match(problem.strip()):
            return self._deterministic(problem, objective, fallback_reason=None)
        if self._llm is None:
            return self._deterministic(
                problem,
                objective,
                fallback_reason="router_llm_not_configured",
            )
        payload = {
            "problem": problem,
            "objective": objective,
            "candidate_methods": [
                {
                    "id": spec.id,
                    "name": spec.display_name,
                    "applicable_when": spec.guide.applicable_when,
                    "avoid_when": spec.guide.avoid_when,
                }
                for spec in (self._registry.require(method_id) for method_id in self._registry.ids())
            ],
        }
        try:
            result = await invoke_structured_compat(
                self._llm,
                MethodSelectionOutput,
                [
                    SystemMessage(content=_ROUTER_SYSTEM_PROMPT),
                    HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
                ],
                max_model_calls=2,
                capabilities=self._capabilities,
                event_context={"operation": "method_router"},
            )
            decision = result.value
            candidates = tuple(dict.fromkeys(decision.candidate_methods))
            if not set(candidates).issubset(set(self._registry.ids())):
                raise ValueError("路由结果包含未知候选方法")
            if not decision.should_run:
                return MethodSelection(
                    spec=None,
                    source="structured",
                    selection_reason=decision.selection_reason,
                    candidate_methods=candidates,
                    confidence=decision.confidence,
                )
            if decision.selected_method is None:
                raise ValueError("路由结果缺少 selected_method")
            spec = self._registry.require(decision.selected_method)
            if spec.id not in candidates:
                raise ValueError("路由结果未将 selected_method 列为候选")
            if decision.confidence < _MIN_CONFIDENCE:
                return self._deterministic(
                    problem,
                    objective,
                    fallback_reason=f"low_confidence:{decision.confidence:.2f}",
                )
            return MethodSelection(
                spec=spec,
                source=f"structured:{result.mode}",
                selection_reason=decision.selection_reason,
                candidate_methods=candidates,
                confidence=decision.confidence,
            )
        except Exception as exc:
            return self._deterministic(problem, objective, fallback_reason=str(exc)[:300])
