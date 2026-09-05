"""Registered contracts for Deep Analysis primary methods.

The execution engine deliberately knows nothing about a particular analytical
method.  A method owns its guide, output contract, deterministic artifact
assembler/validator, planner guidance and presentation metadata here instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

from inknote_agent.deep_analysis.method_guides import (
    CRITICAL_THINKING,
    FIRST_PRINCIPLES,
    SYSTEMS_THINKING,
)
from inknote_agent.deep_analysis.models import (
    CriticalThinkingArtifact,
    CriticalThinkingStageOutput,
    DeepAnalysisArtifact,
    FirstPrinciplesArtifact,
    FirstPrinciplesStageOutput,
    MethodGuide,
    StageModelOutput,
    SystemsThinkingStageOutput,
)
from inknote_agent.deep_analysis.validators import (
    validate_critical_thinking_artifact,
    validate_first_principles_artifact,
    validate_systems_artifact,
)

if TYPE_CHECKING:
    from inknote_agent.deep_analysis.executor import DeepAnalysisState
    from inknote_agent.deep_analysis.models import EvidenceRef


ArtifactAssembler = Callable[["DeepAnalysisState", bool, str | None], Any]
ArtifactValidator = Callable[[Any, MethodGuide, list["EvidenceRef"]], Any]


@dataclass(frozen=True)
class AnalysisMethodSpec:
    """Everything a primary method contributes without branching the runtime."""

    id: str
    display_name: str
    guide: MethodGuide
    stage_output_schema: type[StageModelOutput]
    artifact_schema: type[Any]
    artifact_assembler: ArtifactAssembler
    artifact_validator: ArtifactValidator
    planner_instructions: str
    stage_output_instructions: str


class MethodRegistry:
    def __init__(self, specs: list[AnalysisMethodSpec]) -> None:
        self._specs = {spec.id: spec for spec in specs}
        if len(self._specs) != len(specs):
            raise ValueError("Deep Analysis method id must be unique")

    def get(self, method_id: str) -> AnalysisMethodSpec | None:
        return self._specs.get(method_id)

    def require(self, method_id: str) -> AnalysisMethodSpec:
        spec = self.get(method_id)
        if spec is None:
            raise ValueError(f"未知的 Deep Analysis 方法: {method_id}")
        return spec

    def ids(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def default(self) -> AnalysisMethodSpec:
        # Auto routing is intentionally introduced in feat-147. Until then the
        # only registered method remains the deterministic default.
        return self.require("systems_thinking")


def _assemble_systems_artifact(
    state: "DeepAnalysisState", partial: bool, reason: str | None,
) -> DeepAnalysisArtifact:
    # Lazy import prevents the executor/registry contract from creating a
    # module-import cycle while keeping the system-specific assembler isolated.
    from inknote_agent.deep_analysis.executor import build_systems_thinking_artifact

    return build_systems_thinking_artifact(state, partial=partial, reason=reason)


def _assemble_first_principles_artifact(
    state: "DeepAnalysisState", partial: bool, reason: str | None,
) -> FirstPrinciplesArtifact:
    from inknote_agent.deep_analysis.executor import build_first_principles_artifact

    return build_first_principles_artifact(state, partial=partial, reason=reason)


def _assemble_critical_thinking_artifact(
    state: "DeepAnalysisState", partial: bool, reason: str | None,
) -> CriticalThinkingArtifact:
    from inknote_agent.deep_analysis.executor import build_critical_thinking_artifact

    return build_critical_thinking_artifact(state, partial=partial, reason=reason)


SYSTEMS_THINKING_SPEC = AnalysisMethodSpec(
    id=SYSTEMS_THINKING.id,
    display_name=SYSTEMS_THINKING.name,
    guide=SYSTEMS_THINKING,
    stage_output_schema=SystemsThinkingStageOutput,
    artifact_schema=DeepAnalysisArtifact,
    artifact_assembler=_assemble_systems_artifact,
    artifact_validator=validate_systems_artifact,
    planner_instructions=(
        "系统思考计划应优先用 1～4 个最小充分步骤，按序覆盖系统边界、"
        "动态建模、验证和杠杆点设计；仅在验证确需独立证据查询时拆出第四步。"
    ),
    stage_output_instructions=(
        "按强类型字段提交：system_boundary 为字符串；key_factors、causal_hypotheses、"
        "feedback_or_linear_dynamics、possible_delays、possible_side_effects、"
        "leverage_point_hypotheses 均为简洁字符串列表，不要输出嵌套对象或错误键名。"
        "只填写当前阶段能够支持的字段，避免重复前序阶段内容。"
    ),
)


FIRST_PRINCIPLES_SPEC = AnalysisMethodSpec(
    id=FIRST_PRINCIPLES.id,
    display_name=FIRST_PRINCIPLES.name,
    guide=FIRST_PRINCIPLES,
    stage_output_schema=FirstPrinciplesStageOutput,
    artifact_schema=FirstPrinciplesArtifact,
    artifact_assembler=_assemble_first_principles_artifact,
    artifact_validator=validate_first_principles_artifact,
    planner_instructions=(
        "第一性原理计划应以最少步骤按序覆盖问题与约束、假设和基础事实、"
        "从基础重构推导、最小验证；不得把类比或偏好伪装为基础事实。"
    ),
    stage_output_instructions=(
        "提交 constraints、assumptions_to_test、foundational_facts、derivation_steps、"
        "reconstructed_options、minimal_validation_steps 时均使用简洁字符串列表。"
        "明确区分基础事实、待验证假设与推导；基于现有事实自行判断结论是否足够可靠，"
        "信息不足时写入 unknowns 或 assumptions，不要把未经验证的前提伪装成基础事实。"
        "只有当前阶段支持的字段才填写。"
    ),
)


CRITICAL_THINKING_SPEC = AnalysisMethodSpec(
    id=CRITICAL_THINKING.id,
    display_name=CRITICAL_THINKING.name,
    guide=CRITICAL_THINKING,
    stage_output_schema=CriticalThinkingStageOutput,
    artifact_schema=CriticalThinkingArtifact,
    artifact_assembler=_assemble_critical_thinking_artifact,
    artifact_validator=validate_critical_thinking_artifact,
    planner_instructions=(
        "批判性思维计划应以最少步骤按序覆盖主张拆解、证据质量与映射、"
        "推理链与反论点、置信度与反证需求；仅在证据评估需要独立外部检索时拆出第四步。"
    ),
    stage_output_instructions=(
        "提交 core_claims、evidence_evaluations、reasoning_gaps、"
        "alternative_explanations、strongest_counterarguments、"
        "falsification_conditions 时使用简洁字符串列表；"
        "confidence_assessment 为简明置信度评估字符串。"
        "严格区分已证实事实、推论与假设；证据不足时不可直接认定结论必然为假；"
        "对支持和反对证据一视同仁。只填写当前阶段支持的字段。"
    ),
)


METHOD_REGISTRY = MethodRegistry([
    SYSTEMS_THINKING_SPEC,
    FIRST_PRINCIPLES_SPEC,
    CRITICAL_THINKING_SPEC,
])
