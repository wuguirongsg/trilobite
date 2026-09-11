from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalysisStrategy(StrEnum):
    SEQUENTIAL = "sequential_analysis"
    EVIDENCE = "evidence_investigation"


class StageExitCondition(StrEnum):
    OBJECTIVE_SATISFIED = "objective_satisfied"
    QUESTIONS_ANSWERED = "questions_answered"
    EVIDENCE_ASSESSED = "evidence_assessed"


class MethodPhase(StrictModel):
    id: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    name: str = Field(min_length=1, max_length=80)
    purpose: str = Field(min_length=1, max_length=500)
    analytical_moves: list[str] = Field(min_length=1)
    required_coverage: list[str] = Field(default_factory=list)
    semantic_hooks: list[str] = Field(default_factory=list)
    optional: bool = False


class MethodGuide(StrictModel):
    id: str
    name: str
    description: str
    applicable_when: list[str]
    avoid_when: list[str]
    principles: list[str]
    analytical_moves: list[str]
    planning_phases: list[MethodPhase] = Field(min_length=1, max_length=10)
    required_coverage: list[str]
    allowed_strategies: set[AnalysisStrategy]
    artifact_type: str
    # The method phase whose role is to validate/falsify the emerging model.
    # A fully-split plan (one stage per phase) is only allowed when this phase
    # genuinely needs independent evidence, otherwise it must merge with a
    # neighbour. Empty means the method has no such dedicated phase.
    evidence_validation_phase_id: str = ""


class LensRequirement(StrictModel):
    lens_id: str = Field(min_length=1)
    hook: str = Field(min_length=1)
    instructions: str = Field(min_length=1)


class PlannedStage(StrictModel):
    id: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_-]*$")
    title: str = Field(min_length=1, max_length=120)
    objective: str = Field(min_length=1, max_length=500)
    method_phases: list[str] = Field(min_length=1, max_length=10)
    questions: list[str] = Field(min_length=1, max_length=5)
    strategy: AnalysisStrategy
    depends_on: list[str] = Field(default_factory=list)
    expected_output: str = Field(min_length=1, max_length=500)
    exit_condition: StageExitCondition
    lens_requirements: list[LensRequirement] = Field(default_factory=list)


class AnalysisPlan(StrictModel):
    """提交本次系统思考分析的动态执行计划。"""

    primary_method: str
    supporting_method: str | None = None
    supporting_lenses: list[str] = Field(default_factory=list)
    selection_reason: str = Field(min_length=1, max_length=500)
    stages: list[PlannedStage] = Field(min_length=1)
    expected_artifact: str = Field(min_length=1, max_length=500)


class MethodSelectionOutput(StrictModel):
    """Provider-produced routing decision for an automatic Deep Analysis run."""

    should_run: bool
    selected_method: str | None = None
    selection_reason: str = Field(min_length=1, max_length=500)
    candidate_methods: list[str] = Field(min_length=1, max_length=10)
    confidence: float = Field(ge=0, le=1)


class EvidenceRef(StrictModel):
    id: str
    stage_id: str = ""
    tool_name: str
    query: str = ""
    summary: str


class StageModelOutput(StrictModel):
    """提交当前系统思考分析阶段的结构化结果。仅在证据已足够、无需继续调用工具时调用。"""

    summary: str
    facts: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    output: dict[str, Any] = Field(default_factory=dict)
    lens_outputs: dict[str, Any] = Field(default_factory=dict)


class FirstPrinciplesStageOutput(StageModelOutput):
    """A stage submission for first-principles analysis.

    The fields stay optional at stage level because a compact plan may merge
    stages, while the final artifact validator requires the complete chain.
    """

    problem_definition: str = ""
    constraints: list[str] = Field(default_factory=list)
    assumptions_to_test: list[str] = Field(default_factory=list)
    foundational_facts: list[str] = Field(default_factory=list)
    derivation_steps: list[str] = Field(default_factory=list)
    reconstructed_options: list[str] = Field(default_factory=list)
    minimal_validation_steps: list[str] = Field(default_factory=list)


class SystemsThinkingStageOutput(StageModelOutput):
    """A stage submission for systems-thinking analysis.

    The fields are strongly typed (unlike the legacy free-form ``output``
    dict) so that a malformed submission -- a misspelled key, a nested object
    instead of a list, or a wrong scalar type -- is rejected at stage level
    and returned to the model for self-correction instead of being silently
    coerced into the final artifact. They stay optional because a compact
    plan may merge several method phases into one stage.
    """

    system_boundary: str = ""
    key_factors: list[str] = Field(default_factory=list)
    causal_hypotheses: list[str] = Field(default_factory=list)
    feedback_or_linear_dynamics: list[str] = Field(default_factory=list)
    possible_delays: list[str] = Field(default_factory=list)
    possible_side_effects: list[str] = Field(default_factory=list)
    leverage_point_hypotheses: list[str] = Field(default_factory=list)


class CriticalThinkingStageOutput(StageModelOutput):
    """A stage submission for critical-thinking analysis.

    The fields stay optional at stage level because a compact plan may merge
    phases into fewer stages, while the final artifact validator requires the
    complete chain.
    """

    core_claims: list[str] = Field(default_factory=list)
    evidence_evaluations: list[str] = Field(default_factory=list)
    reasoning_gaps: list[str] = Field(default_factory=list)
    alternative_explanations: list[str] = Field(default_factory=list)
    strongest_counterarguments: list[str] = Field(default_factory=list)
    confidence_assessment: str = ""
    falsification_conditions: list[str] = Field(default_factory=list)


class DeepAnalysisStageResult(StrictModel):
    stage_id: str
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    output: dict[str, Any] = Field(default_factory=dict)


class SystemsThinkingOutput(StrictModel):
    system_boundary: str
    key_factors: list[str]
    causal_hypotheses: list[str]
    feedback_or_linear_dynamics: list[str]
    possible_delays: list[str] = Field(default_factory=list)
    possible_side_effects: list[str]
    leverage_point_hypotheses: list[str] = Field(default_factory=list)


class SteelmanLensOutput(StrictModel):
    strongest_interpretation: str = Field(min_length=1)
    key_counterexamples: list[str] = Field(min_length=1)
    conclusion_adjustment_space: str = Field(min_length=1)


class PremortemLensOutput(StrictModel):
    failure_scenarios: list[str] = Field(min_length=1)
    hidden_triggers: list[str] = Field(min_length=1)
    preventive_safeguards: list[str] = Field(min_length=1)


class DeepAnalysisArtifact(StrictModel):
    run_id: str
    method: str
    problem: str
    conclusion: str
    key_findings: list[str]
    evidence_refs: list[str]
    assumptions: list[str]
    unresolved_questions: list[str]
    recommended_next_actions: list[str]
    coverage: dict[str, bool]
    method_output: SystemsThinkingOutput
    lens_outputs: dict[str, Any] = Field(default_factory=dict)
    partial: bool = False
    stop_reason: str | None = None


class FirstPrinciplesOutput(StrictModel):
    problem_definition: str
    constraints: list[str]
    assumptions_to_test: list[str]
    foundational_facts: list[str]
    derivation_steps: list[str]
    reconstructed_options: list[str]
    minimal_validation_steps: list[str]


class FirstPrinciplesArtifact(StrictModel):
    run_id: str
    method: str
    problem: str
    conclusion: str
    key_findings: list[str]
    evidence_refs: list[str]
    assumptions: list[str]
    unresolved_questions: list[str]
    recommended_next_actions: list[str]
    coverage: dict[str, bool]
    method_output: FirstPrinciplesOutput
    lens_outputs: dict[str, Any] = Field(default_factory=dict)
    partial: bool = False
    stop_reason: str | None = None


class CriticalThinkingOutput(StrictModel):
    core_claims: list[str]
    evidence_evaluations: list[str]
    reasoning_gaps: list[str]
    alternative_explanations: list[str]
    strongest_counterarguments: list[str]
    confidence_assessment: str
    falsification_conditions: list[str]


class CriticalThinkingArtifact(StrictModel):
    run_id: str
    method: str
    problem: str
    conclusion: str
    key_findings: list[str]
    evidence_refs: list[str]
    facts: list[str] = Field(default_factory=list)
    assumptions: list[str]
    unresolved_questions: list[str]
    recommended_next_actions: list[str]
    coverage: dict[str, bool]
    method_output: CriticalThinkingOutput
    lens_outputs: dict[str, Any] = Field(default_factory=dict)
    partial: bool = False
    stop_reason: str | None = None


class DeepAnalysisExecutionResult(StrictModel):
    run_id: str
    plan: AnalysisPlan
    stages: list[DeepAnalysisStageResult]
    evidence: list[EvidenceRef]
    artifact: DeepAnalysisArtifact | FirstPrinciplesArtifact | CriticalThinkingArtifact
    model_calls: int
    tool_calls: int
    evidence_rounds: int
    elapsed_seconds: float
