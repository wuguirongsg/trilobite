from __future__ import annotations

from collections.abc import Iterable

from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    CriticalThinkingArtifact,
    DeepAnalysisArtifact,
    EvidenceRef,
    FirstPrinciplesArtifact,
    MethodGuide,
)


MAX_ANALYSIS_STEPS = 10


class PlanValidationError(ValueError):
    def __init__(self, errors: Iterable[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _has_dependency_cycle(plan: AnalysisPlan) -> bool:
    graph = {stage.id: list(stage.depends_on) for stage in plan.stages}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(stage_id: str) -> bool:
        if stage_id in visiting:
            return True
        if stage_id in visited:
            return False
        visiting.add(stage_id)
        for dependency in graph.get(stage_id, []):
            if dependency in graph and visit(dependency):
                return True
        visiting.remove(stage_id)
        visited.add(stage_id)
        return False

    return any(visit(stage_id) for stage_id in graph)


def validate_analysis_plan(
    plan: AnalysisPlan,
    guide: MethodGuide,
) -> AnalysisPlan:
    errors: list[str] = []
    if plan.primary_method != guide.id:
        errors.append(f"primary_method 必须是 {guide.id}")
    if plan.supporting_method is not None:
        errors.append("MVP 不支持 supporting_method")
    if not 1 <= len(plan.stages) <= MAX_ANALYSIS_STEPS:
        errors.append(f"步骤数必须在 1～{MAX_ANALYSIS_STEPS} 之间")

    # Phase coverage: required phases must all appear in order; optional phases may be skipped.
    required_phases = [phase.id for phase in guide.planning_phases if not phase.optional]
    optional_phase_ids = {phase.id for phase in guide.planning_phases if phase.optional}
    all_phase_ids = {phase.id for phase in guide.planning_phases}
    actual_phases = [phase for stage in plan.stages for phase in stage.method_phases]
    
    # No unknown phases
    unknown = set(actual_phases) - all_phase_ids
    if unknown:
        errors.append(f"method_phases 包含未知阶段：{sorted(unknown)}")
    
    # Required phases must all appear exactly once and in order
    actual_required = [p for p in actual_phases if p in set(required_phases)]
    if actual_required != required_phases:
        errors.append(
            "必选 method_phases 必须按顺序且恰好覆盖一次："
            f"期望 {required_phases}，实际 {actual_required}"
        )
    
    # Optional phases may appear at most once, and must maintain relative order with all phases
    full_order = [phase.id for phase in guide.planning_phases]
    actual_positions = []
    for phase_id in actual_phases:
        if phase_id in all_phase_ids:
            expected_pos = full_order.index(phase_id)
            actual_positions.append(expected_pos)
    if actual_positions != sorted(actual_positions):
        errors.append("method_phases 的相对顺序必须与方法定义一致")
    
    # Duplicates check
    if len(actual_phases) != len(set(actual_phases)):
        errors.append("每个 method_phase 只能出现一次")
    
    # Stage count: cannot exceed the total number of method phases, nor actual phases included
    if len(plan.stages) > len(full_order):
        errors.append(
            f"{guide.name} 只有 {len(full_order)} 个方法阶段，"
            "应合并相邻分析内容而不是按变量拆分步骤"
        )
    elif len(plan.stages) > len(actual_phases):
        errors.append(
            f"步骤数 ({len(plan.stages)}) 不得超过实际包含的方法阶段数 ({len(actual_phases)})"
        )

    # 4-step hardlock only applies when ALL phases (including optional) are present
    if len(actual_phases) == len(full_order) and guide.evidence_validation_phase_id:
        validation_stage = next(
            (
                stage
                for stage in plan.stages
                if stage.method_phases == [guide.evidence_validation_phase_id]
            ),
            None,
        )
        if (
            validation_stage is not None
            and validation_stage.strategy.value != "evidence_investigation"
        ):
            errors.append(
                f"只有当 {guide.evidence_validation_phase_id} 阶段需要独立查询证据时"
                "才允许四步骤计划；否则应将验证与相邻方法阶段合并"
            )

    stage_ids = [stage.id for stage in plan.stages]
    id_set = set(stage_ids)
    if len(id_set) != len(stage_ids):
        errors.append("Stage ID 必须唯一")

    allowed = set(guide.allowed_strategies)
    for index, stage in enumerate(plan.stages):
        if stage.strategy not in allowed:
            errors.append(f"阶段 {stage.id} 使用了未授权策略 {stage.strategy}")
        for dependency in stage.depends_on:
            if dependency not in id_set:
                errors.append(f"阶段 {stage.id} 引用了未知依赖 {dependency}")
            elif dependency == stage.id:
                errors.append(f"阶段 {stage.id} 不能依赖自身")
            elif stage_ids.index(dependency) >= index:
                errors.append(f"阶段 {stage.id} 只能依赖先前阶段 {dependency}")

    if _has_dependency_cycle(plan):
        errors.append("阶段依赖不得成环")
    if errors:
        raise PlanValidationError(errors)
    return plan


class ArtifactValidationError(ValueError):
    def __init__(self, errors: Iterable[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def validate_systems_artifact(
    artifact: DeepAnalysisArtifact,
    guide: MethodGuide,
    evidence: list[EvidenceRef],
) -> DeepAnalysisArtifact:
    errors: list[str] = []
    if artifact.method != guide.id:
        errors.append(f"Artifact method 必须是 {guide.id}")

    output = artifact.method_output
    actual_coverage = {
        "system_boundary": bool(output.system_boundary.strip()),
        "key_factors": bool(output.key_factors),
        "causal_hypotheses": bool(output.causal_hypotheses),
        "assumptions": bool(artifact.assumptions),
        "feedback_or_linear_dynamics": bool(output.feedback_or_linear_dynamics),
        "possible_side_effects": bool(output.possible_side_effects),
    }
    for field in guide.required_coverage:
        if not actual_coverage.get(field, False):
            errors.append(f"缺少必要覆盖项 {field}")
        if artifact.coverage.get(field) is not True:
            errors.append(f"coverage 未确认 {field}")

    evidence_ids = {item.id for item in evidence}
    unknown_refs = set(artifact.evidence_refs) - evidence_ids
    if unknown_refs:
        errors.append(f"Artifact 引用了不存在的证据: {sorted(unknown_refs)}")
    if errors:
        raise ArtifactValidationError(errors)
    return artifact


def validate_first_principles_artifact(
    artifact: FirstPrinciplesArtifact,
    guide: MethodGuide,
    evidence: list[EvidenceRef],
) -> FirstPrinciplesArtifact:
    errors: list[str] = []
    if artifact.method != guide.id:
        errors.append(f"Artifact method 必须是 {guide.id}")
    output = artifact.method_output
    actual_coverage = {
        "problem_definition": bool(output.problem_definition.strip()),
        "constraints": bool(output.constraints),
        "assumptions_to_test": bool(output.assumptions_to_test),
        "foundational_facts": bool(output.foundational_facts),
        "derivation_steps": bool(output.derivation_steps),
        "reconstructed_options": bool(output.reconstructed_options),
        "minimal_validation_steps": bool(output.minimal_validation_steps),
    }
    for field in guide.required_coverage:
        if not actual_coverage.get(field, False):
            errors.append(f"缺少必要覆盖项 {field}")
        if artifact.coverage.get(field) is not True:
            errors.append(f"coverage 未确认 {field}")
    # 推导是否由基础事实充分支撑属于方法执行时的语义判断，交由模型在
    # `unknowns` / `assumptions` 中如实暴露不确定性。这里仅校验产物结构：
    # 强制要求逐条手写 #编号 会因编号格式、阶段合并等展示差异造成误判。
    evidence_ids = {item.id for item in evidence}
    unknown_refs = set(artifact.evidence_refs) - evidence_ids
    if unknown_refs:
        errors.append(f"Artifact 引用了不存在的证据: {sorted(unknown_refs)}")
    if errors:
        raise ArtifactValidationError(errors)
    return artifact


def validate_critical_thinking_artifact(
    artifact: CriticalThinkingArtifact,
    guide: MethodGuide,
    evidence: list[EvidenceRef],
) -> CriticalThinkingArtifact:
    errors: list[str] = []
    if artifact.method != guide.id:
        errors.append(f"Artifact method 必须是 {guide.id}")
    output = artifact.method_output
    actual_coverage = {
        "core_claims": bool(output.core_claims),
        "evidence_evaluations": bool(output.evidence_evaluations),
        "reasoning_gaps": bool(output.reasoning_gaps),
        "alternative_explanations": bool(output.alternative_explanations),
        "strongest_counterarguments": bool(output.strongest_counterarguments),
        "confidence_assessment": bool(output.confidence_assessment.strip()),
        "falsification_conditions": bool(output.falsification_conditions),
    }
    for field in guide.required_coverage:
        if not actual_coverage.get(field, False):
            errors.append(f"缺少必要覆盖项 {field}")
        if artifact.coverage.get(field) is not True:
            errors.append(f"coverage 未确认 {field}")

    evidence_ids = {item.id for item in evidence}
    unknown_refs = set(artifact.evidence_refs) - evidence_ids
    if unknown_refs:
        errors.append(f"Artifact 引用了不存在的证据: {sorted(unknown_refs)}")
    if errors:
        raise ArtifactValidationError(errors)
    return artifact
