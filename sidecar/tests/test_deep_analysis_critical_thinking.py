import asyncio
import pytest

from langchain_core.messages import AIMessage

from inknote_agent.deep_analysis.executor import DeepAnalysisExecutor
from inknote_agent.deep_analysis.method_guides import CRITICAL_THINKING
from inknote_agent.deep_analysis.method_registry import CRITICAL_THINKING_SPEC, METHOD_REGISTRY
from inknote_agent.deep_analysis.method_selector import DeepAnalysisMethodSelector
from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    CriticalThinkingArtifact,
    EvidenceRef,
)
from inknote_agent.deep_analysis.validators import (
    ArtifactValidationError,
    PlanValidationError,
    validate_analysis_plan,
    validate_critical_thinking_artifact,
)


def _artifact() -> CriticalThinkingArtifact:
    return CriticalThinkingArtifact.model_validate(
        {
            "run_id": "da-critical",
            "method": "critical_thinking",
            "problem": "某团队声称采用新技术后研发效率提升了 300%，该结论是否可信？",
            "conclusion": "该效率提升结论缺乏对照与独立度量，存在归因谬误风险，当前置信度较低。",
            "key_findings": ["样本量过小且缺乏基线对照", "可能将正常业务回暖误归因为工具效果"],
            "evidence_refs": [],
            "facts": ["该团队发布了技术改造成果报告"],
            "assumptions": ["效率提升完全由新工具带来"],
            "unresolved_questions": ["未说明对照组实验设计", "度量指标具体计算公式未知"],
            "recommended_next_actions": ["获取基线对照周期的度量数据", "验证同一时期其他变量的变化"],
            "coverage": {field: True for field in CRITICAL_THINKING.required_coverage},
            "method_output": {
                "core_claims": ["新技术使得整体研发效率提升 300%"],
                "evidence_evaluations": [
                    "支持证据仅来自该团队自述单次发布耗时缩短，无外部审计与长期对照",
                ],
                "reasoning_gaps": [
                    "存在把单一指标改善等同于整体研发效率提升的过度概括",
                    "缺少排除同期业务需求减少等混淆因素的证据",
                ],
                "alternative_explanations": [
                    "可能恰逢需求相对简单的维护周期导致产出显得更快",
                    "前期存在积压需求在当期集中发布产生的统计假象",
                ],
                "strongest_counterarguments": [
                    "技术改造确实缩短了构建部署链耗时，局部效率提升真实存在，但不能外推为 300% 全局效率",
                ],
                "confidence_assessment": "低置信度：现有公开数据不足以支撑 300% 全局效率提升主张，但亦不能断定毫无改进。",
                "falsification_conditions": [
                    "提供包含相同复杂度需求的多季度双盲/平行对照组度量数据",
                    "第三方审计独立度量端到端交付周期",
                ],
            },
        }
    )


def test_critical_thinking_artifact_has_deterministic_coverage() -> None:
    artifact = _artifact()
    assert validate_critical_thinking_artifact(artifact, CRITICAL_THINKING, []) is artifact


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("core_claims", "core_claims"),
        ("evidence_evaluations", "evidence_evaluations"),
        ("reasoning_gaps", "reasoning_gaps"),
        ("alternative_explanations", "alternative_explanations"),
        ("strongest_counterarguments", "strongest_counterarguments"),
        ("falsification_conditions", "falsification_conditions"),
    ],
)
def test_critical_thinking_artifact_rejects_missing_required_list(field: str, message: str) -> None:
    artifact = _artifact()
    setattr(artifact.method_output, field, [])
    with pytest.raises(ArtifactValidationError, match=message):
        validate_critical_thinking_artifact(artifact, CRITICAL_THINKING, [])


def test_critical_thinking_artifact_rejects_empty_confidence() -> None:
    artifact = _artifact()
    artifact.method_output.confidence_assessment = "   "
    with pytest.raises(ArtifactValidationError, match="confidence_assessment"):
        validate_critical_thinking_artifact(artifact, CRITICAL_THINKING, [])


def test_critical_thinking_artifact_rejects_unknown_evidence_ref() -> None:
    artifact = _artifact()
    artifact.evidence_refs = ["missing-ref-1"]
    with pytest.raises(ArtifactValidationError, match="missing-ref-1"):
        validate_critical_thinking_artifact(artifact, CRITICAL_THINKING, [])


def test_critical_thinking_artifact_accepts_valid_evidence_ref() -> None:
    artifact = _artifact()
    artifact.evidence_refs = ["ev-1"]
    evidence = [EvidenceRef(id="ev-1", tool_name="fetch_webpage", summary="报告文本")]
    assert validate_critical_thinking_artifact(artifact, CRITICAL_THINKING, evidence) is artifact


def test_critical_thinking_plan_can_compact_all_ordered_phases() -> None:
    plan = {
        "primary_method": "critical_thinking",
        "supporting_method": None,
        "selection_reason": "需要对争议论断展开主张、证据与反论点审查",
        "stages": [
            {
                "id": "critical_audit",
                "title": "论证严密性与证据审查",
                "objective": "解构主张、评估证据、审查推理漏洞并评估置信度",
                "method_phases": [
                    "deconstruct_claims",
                    "map_evidence_and_sources",
                    "analyze_reasoning_and_counterarguments",
                    "synthesize_confidence",
                ],
                "questions": ["主张是否有足够且独立的证据支持？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "主张映射、反驳与置信度评估",
                "exit_condition": "objective_satisfied",
            }
        ],
        "expected_artifact": "批判性思维结构化产物",
    }
    validated = validate_analysis_plan(AnalysisPlan.model_validate(plan), CRITICAL_THINKING)
    assert validated.stages[0].id == "critical_audit"


def test_critical_thinking_plan_rejects_out_of_order_phases() -> None:
    plan = {
        "primary_method": "critical_thinking",
        "supporting_method": None,
        "selection_reason": "测试乱序阶段",
        "stages": [
            {
                "id": "step1",
                "title": "先评估证据",
                "objective": "证据评估",
                "method_phases": ["map_evidence_and_sources", "deconstruct_claims"],
                "questions": ["证据？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "证据",
                "exit_condition": "objective_satisfied",
            },
            {
                "id": "step2",
                "title": "后综合置信",
                "objective": "置信度",
                "method_phases": [
                    "analyze_reasoning_and_counterarguments",
                    "synthesize_confidence",
                ],
                "questions": ["置信度？"],
                "strategy": "sequential_analysis",
                "depends_on": ["step1"],
                "expected_output": "结论",
                "exit_condition": "objective_satisfied",
            },
        ],
        "expected_artifact": "产物",
    }
    with pytest.raises(PlanValidationError, match="method_phases 必须按顺序且恰好覆盖一次"):
        validate_analysis_plan(AnalysisPlan.model_validate(plan), CRITICAL_THINKING)


class _BoundTools:
    def __init__(self, owner: "_FakeLlm") -> None:
        self.owner = owner

    async def ainvoke(self, _messages):
        return self.owner.responses.pop(0)


class _FakeLlm:
    def __init__(self, responses: list[AIMessage]) -> None:
        self.responses = responses
        self.bound_tool_names: list[list[str]] = []

    def bind_tools(self, tools, **_kwargs):
        self.bound_tool_names.append([item.__name__ for item in tools])
        return _BoundTools(self)


def test_executor_runs_critical_thinking_through_shared_control_flow() -> None:
    plan = AnalysisPlan.model_validate(
        {
            "primary_method": "critical_thinking",
            "supporting_method": None,
            "selection_reason": "审查技术效率提升主张真实性",
            "stages": [
                {
                    "id": "audit",
                    "title": "完整批判性思维审查",
                    "objective": "全面分析主张、证据、逻辑漏洞与反驳",
                    "method_phases": [
                        "deconstruct_claims",
                        "map_evidence_and_sources",
                        "analyze_reasoning_and_counterarguments",
                        "synthesize_confidence",
                    ],
                    "questions": ["300% 效率提升的论证是否成立？"],
                    "strategy": "sequential_analysis",
                    "depends_on": [],
                    "expected_output": "主张、证据、反驳及置信度评估",
                    "exit_condition": "objective_satisfied",
                }
            ],
            "expected_artifact": "批判性思维产物",
        }
    )
    response = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "CriticalThinkingStageOutput",
                "id": "submit-critical",
                "args": {
                    "summary": "该主张缺乏对照实验与独立度量，存在过度外推风险。",
                    "facts": ["团队提交了改造报告"],
                    "assumptions": ["效率提升完全归因于该技术"],
                    "unknowns": ["无对照组数据"],
                    "core_claims": ["新技术带来 300% 整体研发效率提升"],
                    "evidence_evaluations": ["仅有单点发布耗时数据，缺乏端到端指标"],
                    "reasoning_gaps": ["将单环节优化推论为全局效率"],
                    "alternative_explanations": ["业务需求复杂度阶段性降低"],
                    "strongest_counterarguments": ["单点工具提效应被认可，但不可过度泛化为 300% 全局提升"],
                    "confidence_assessment": "中低置信度：单点有效但全局主张证据不足。",
                    "falsification_conditions": ["出具长期跨部门双盲对照指标"],
                },
            }
        ],
    )
    llm = _FakeLlm([response])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="某团队声称研发效率提升 300%，是否可信？",
            objective="审查论证有效性并给出置信度",
            plan=plan,
            spec=CRITICAL_THINKING_SPEC,
        )
    )

    assert isinstance(result.artifact, CriticalThinkingArtifact)
    assert result.artifact.method == "critical_thinking"
    assert result.artifact.partial is False
    assert result.artifact.facts == ["团队提交了改造报告"]
    assert result.artifact.assumptions == ["效率提升完全归因于该技术"]
    assert result.artifact.unresolved_questions == ["无对照组数据"]
    assert result.artifact.method_output.core_claims == ["新技术带来 300% 整体研发效率提升"]
    assert llm.bound_tool_names == [["CriticalThinkingStageOutput"]]


def test_critical_thinking_registered_in_method_registry() -> None:
    spec = METHOD_REGISTRY.require("critical_thinking")
    assert spec.id == "critical_thinking"
    assert spec.display_name == "批判性思维"
    assert spec.artifact_schema.__name__ == "CriticalThinkingArtifact"
    assert spec.stage_output_schema.__name__ == "CriticalThinkingStageOutput"


def test_method_selector_picks_critical_thinking_from_signals() -> None:
    selector = DeepAnalysisMethodSelector(METHOD_REGISTRY, llm=None)
    selection = selector._deterministic(
        problem="分析某论文关于超导现象论点的逻辑漏洞、偏见与最强反驳论证",
        objective="审查论证链条是否可靠",
        fallback_reason="test",
    )
    assert selection.spec is not None
    assert selection.spec.id == "critical_thinking"
    assert "论点审查" in selection.selection_reason
