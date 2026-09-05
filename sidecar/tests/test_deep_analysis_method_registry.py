from inknote_agent.deep_analysis.method_registry import (
    FIRST_PRINCIPLES_SPEC,
    METHOD_REGISTRY,
    SYSTEMS_THINKING_SPEC,
)


def test_systems_thinking_is_a_complete_registered_method_contract() -> None:
    spec = METHOD_REGISTRY.require("systems_thinking")

    assert spec is SYSTEMS_THINKING_SPEC
    assert spec.guide.id == spec.id
    assert spec.display_name == "系统思考"
    assert spec.stage_output_schema.__name__ == "SystemsThinkingStageOutput"
    assert spec.artifact_schema.__name__ == "DeepAnalysisArtifact"
    assert spec.planner_instructions
    assert spec.stage_output_instructions


def test_first_principles_is_a_complete_registered_method_contract() -> None:
    spec = METHOD_REGISTRY.require("first_principles")

    assert spec is FIRST_PRINCIPLES_SPEC
    assert spec.guide.id == spec.id
    assert spec.display_name == "第一性原理"
    assert spec.stage_output_schema.__name__ == "FirstPrinciplesStageOutput"
    assert spec.artifact_schema.__name__ == "FirstPrinciplesArtifact"
    assert spec.planner_instructions
    assert spec.stage_output_instructions


def test_registry_exposes_all_registered_methods() -> None:
    assert METHOD_REGISTRY.ids() == ("systems_thinking", "first_principles", "critical_thinking")
