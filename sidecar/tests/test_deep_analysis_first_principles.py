import pytest
import asyncio

from langchain_core.messages import AIMessage

from inknote_agent.deep_analysis.executor import DeepAnalysisExecutor
from inknote_agent.deep_analysis.method_guides import FIRST_PRINCIPLES
from inknote_agent.deep_analysis.method_registry import FIRST_PRINCIPLES_SPEC
from inknote_agent.deep_analysis.models import AnalysisPlan, FirstPrinciplesArtifact
from inknote_agent.deep_analysis.validators import (
    ArtifactValidationError,
    validate_analysis_plan,
    validate_first_principles_artifact,
)


def _artifact() -> FirstPrinciplesArtifact:
    return FirstPrinciplesArtifact.model_validate(
        {
            "run_id": "da-first",
            "method": "first_principles",
            "problem": "如何在固定预算内提升交付可靠性？",
            "conclusion": "先减少返工，再验证交付周期是否缩短。",
            "key_findings": ["返工是主要可控成本"],
            "evidence_refs": [],
            "assumptions": ["返工占用了主要可调配时间"],
            "unresolved_questions": [],
            "recommended_next_actions": ["统计返工工时"],
            "coverage": {field: True for field in FIRST_PRINCIPLES.required_coverage},
            "method_output": {
                "problem_definition": "在不增加预算下提升可靠性交付",
                "constraints": ["预算固定"],
                "assumptions_to_test": ["返工是主要可控成本"],
                "foundational_facts": ["预算固定"],
                "derivation_steps": ["基于 #1（预算固定），新增人力不可作为方案，因此优先减少返工"],
                "reconstructed_options": ["先建立返工工时反馈"],
                "minimal_validation_steps": ["统计两周返工工时"],
            },
        }
    )


def test_first_principles_artifact_has_deterministic_coverage() -> None:
    artifact = _artifact()
    assert validate_first_principles_artifact(artifact, FIRST_PRINCIPLES, []) is artifact


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("foundational_facts", "foundational_facts"),
        ("derivation_steps", "derivation_steps"),
        ("minimal_validation_steps", "minimal_validation_steps"),
    ],
)
def test_first_principles_artifact_rejects_missing_required_content(field: str, message: str) -> None:
    artifact = _artifact()
    setattr(artifact.method_output, field, [])
    with pytest.raises(ArtifactValidationError, match=message):
        validate_first_principles_artifact(artifact, FIRST_PRINCIPLES, [])


def test_first_principles_artifact_accepts_derivation_without_display_numbering() -> None:
    artifact = _artifact()
    artifact.method_output.derivation_steps = [
        "固定预算排除了新增人力，因此先量化返工并优先减少可控返工。"
    ]
    assert validate_first_principles_artifact(artifact, FIRST_PRINCIPLES, []) is artifact


def test_first_principles_plan_can_compact_all_ordered_phases() -> None:
    plan = {
        "primary_method": "first_principles",
        "supporting_method": None,
        "selection_reason": "需要从固定约束和事实重新推导方案",
        "stages": [
            {
                "id": "rebuild",
                "title": "从约束和事实重建方案",
                "objective": "覆盖问题、事实、推导和验证",
                "method_phases": [
                    "frame_problem",
                    "decompose_assumptions",
                    "reconstruct_solution",
                    "validate_derivation",
                ],
                "questions": ["哪些前提必须被证实？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "基础事实、推导链与最小验证",
                "exit_condition": "objective_satisfied",
            }
        ],
        "expected_artifact": "第一性原理结构化产物",
    }
    assert validate_analysis_plan(AnalysisPlan.model_validate(plan), FIRST_PRINCIPLES).stages[0].id == "rebuild"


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


def test_executor_runs_first_principles_through_shared_control_flow() -> None:
    plan = AnalysisPlan.model_validate(
        {
            "primary_method": "first_principles",
            "supporting_method": None,
            "selection_reason": "需要从固定约束重建方案",
            "stages": [{
                "id": "rebuild",
                "title": "重建方案",
                "objective": "完整推导",
                "method_phases": [
                    "frame_problem", "decompose_assumptions", "reconstruct_solution", "validate_derivation",
                ],
                "questions": ["哪些事实足够支持结论？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "可检验的推导链",
                "exit_condition": "objective_satisfied",
            }],
            "expected_artifact": "第一性原理结构化产物",
        }
    )
    response = AIMessage(
        content="",
        tool_calls=[{
            "name": "FirstPrinciplesStageOutput",
            "id": "submit-first",
            "args": {
                "summary": "先测量返工，再决定是否调整流程。",
                "facts": ["预算固定"],
                "assumptions": ["返工是主要可控成本"],
                "unknowns": [],
                "problem_definition": "固定预算下提升可靠性交付",
                "constraints": ["预算固定"],
                "assumptions_to_test": ["返工是主要可控成本"],
                "foundational_facts": ["预算固定"],
                "derivation_steps": ["基于 #1（预算固定），新增人力不可行，因此先减少返工"],
                "reconstructed_options": ["建立返工工时反馈"],
                "minimal_validation_steps": ["统计两周返工工时"],
            },
        }],
    )
    llm = _FakeLlm([response])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="如何在固定预算内提升交付可靠性？",
            objective="给出可验证方案",
            plan=plan,
            spec=FIRST_PRINCIPLES_SPEC,
        )
    )

    assert isinstance(result.artifact, FirstPrinciplesArtifact)
    assert result.artifact.method == "first_principles"
    assert result.artifact.partial is False
    assert llm.bound_tool_names == [["FirstPrinciplesStageOutput"]]
