from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    LensRequirement,
    MethodGuide,
    PlannedStage,
    PremortemLensOutput,
    SteelmanLensOutput,
)


class CompositionError(ValueError):
    """Raised when lens composition fails validation."""


@dataclass(frozen=True)
class SupportingLensSpec:
    """Supporting lens specification.

    A supporting lens attaches review / challenge requirements to compatible
    phases of an existing primary method. It does NOT have an independent execution
    graph, does NOT create extra stages, and does NOT expand tool privileges.
    """

    id: str
    name: str
    description: str
    compatible_methods: tuple[str, ...]
    semantic_hooks: tuple[str, ...]
    instructions: str
    conflicts_with: tuple[str, ...] = ()
    applicable_when: tuple[str, ...] = ()
    avoid_when: tuple[str, ...] = ()
    output_schema: type[Any] | None = None
    output_validator: Any | None = None
    cost_tier: str = "low"


class LensRegistry:
    def __init__(self, specs: Sequence[SupportingLensSpec] = ()) -> None:
        self._specs: dict[str, SupportingLensSpec] = {spec.id: spec for spec in specs}

    def register(self, spec: SupportingLensSpec) -> None:
        self._specs[spec.id] = spec

    def get(self, lens_id: str) -> SupportingLensSpec | None:
        return self._specs.get(lens_id)

    def require(self, lens_id: str) -> SupportingLensSpec:
        spec = self.get(lens_id)
        if spec is None:
            raise CompositionError(f"未知的辅助视角: {lens_id}")
        return spec

    def ids(self) -> tuple[str, ...]:
        return tuple(self._specs.keys())


class Compositor:
    """Composes supporting lenses onto a validated primary method plan.

    Guarantees:
    - At most 2 explicit supporting lenses per run.
    - No duplicate or unknown lenses.
    - Strict method compatibility.
    - Conflict rejection between lenses.
    - Each lens attaches to exactly one compatible stage via semantic hooks.
    - Stages are never added, removed, or reordered.
    """

    @classmethod
    def attach_lenses(
        cls,
        plan: AnalysisPlan,
        guide: MethodGuide,
        requested_lenses: Sequence[str],
        registry: LensRegistry,
    ) -> AnalysisPlan:
        if not requested_lenses:
            return plan.model_copy(deep=True)

        if len(requested_lenses) > 2:
            raise CompositionError("单次最多只允许挂载 2 个显式辅助视角")

        seen: set[str] = set()
        for lens_id in requested_lenses:
            if lens_id in seen:
                raise CompositionError(f"不能重复挂载相同辅助视角: {lens_id}")
            seen.add(lens_id)

        lens_specs = [registry.require(lens_id) for lens_id in requested_lenses]

        for spec in lens_specs:
            if guide.id not in spec.compatible_methods:
                raise CompositionError(
                    f"辅助视角 {spec.id}（{spec.name}）不兼容主方法 {guide.id}（{guide.name}）"
                )

        for i, a in enumerate(lens_specs):
            for b in lens_specs[i + 1 :]:
                if b.id in a.conflicts_with or a.id in b.conflicts_with:
                    raise CompositionError(
                        f"辅助视角 {a.id} 与 {b.id} 存在冲突，不能同时挂载"
                    )

        # Build a mapping of phase_id -> set of semantic_hooks
        phase_hooks_map: dict[str, set[str]] = {
            phase.id: set(phase.semantic_hooks) for phase in guide.planning_phases
        }

        # Clone stages for mutation, resetting lens_requirements so planner hallucinations do not leak
        new_stages: list[PlannedStage] = [
            stage.model_copy(update={"lens_requirements": []}, deep=True)
            for stage in plan.stages
        ]

        for spec in lens_specs:
            attached = False
            # Search backwards so lenses attach to the latest applicable stage
            for stage in reversed(new_stages):
                stage_hooks: set[str] = set()
                for phase_id in stage.method_phases:
                    stage_hooks.update(phase_hooks_map.get(phase_id, ()))

                matched_hooks = [hook for hook in spec.semantic_hooks if hook in stage_hooks]
                if matched_hooks:
                    req = LensRequirement(
                        lens_id=spec.id,
                        hook=matched_hooks[0],
                        instructions=spec.instructions,
                    )
                    stage.lens_requirements.append(req)
                    attached = True
                    break

            if not attached:
                raise CompositionError(
                    f"主方法当前计划中无匹配的语义 Hook 可供辅助视角 {spec.id} 挂载"
                )

        updated_plan = plan.model_copy(
            update={
                "supporting_lenses": list(requested_lenses),
                "stages": new_stages,
            },
            deep=True,
        )

        CompositionValidator.validate_plan_composition(updated_plan, guide, registry)
        return updated_plan


class CompositionValidator:
    """Validates that a composed plan adheres strictly to composition semantics."""

    @classmethod
    def validate_plan_composition(
        cls,
        plan: AnalysisPlan,
        guide: MethodGuide,
        registry: LensRegistry,
    ) -> None:
        if len(plan.supporting_lenses) > 2:
            raise CompositionError("单次最多只允许挂载 2 个显式辅助视角")

        seen: set[str] = set()
        for lens_id in plan.supporting_lenses:
            if lens_id in seen:
                raise CompositionError(f"计划中包含重复辅助视角: {lens_id}")
            seen.add(lens_id)

        lens_specs = [registry.require(lens_id) for lens_id in plan.supporting_lenses]

        for spec in lens_specs:
            if guide.id not in spec.compatible_methods:
                raise CompositionError(
                    f"辅助视角 {spec.id} 不兼容主方法 {guide.id}"
                )

        for i, a in enumerate(lens_specs):
            for b in lens_specs[i + 1 :]:
                if b.id in a.conflicts_with or a.id in b.conflicts_with:
                    raise CompositionError(
                        f"辅助视角 {a.id} 与 {b.id} 存在冲突"
                    )

        phase_hooks_map: dict[str, set[str]] = {
            phase.id: set(phase.semantic_hooks) for phase in guide.planning_phases
        }

        # Track attached lens requirements
        attached_lenses: list[str] = []
        for stage in plan.stages:
            stage_hooks: set[str] = set()
            for phase_id in stage.method_phases:
                stage_hooks.update(phase_hooks_map.get(phase_id, ()))

            for req in stage.lens_requirements:
                if req.lens_id not in plan.supporting_lenses:
                    raise CompositionError(
                        f"步骤 {stage.id} 包含未在 supporting_lenses 中声明的视角: {req.lens_id}"
                    )
                if req.hook not in stage_hooks:
                    raise CompositionError(
                        f"步骤 {stage.id} 未提供视角 {req.lens_id} 所需的 Hook: {req.hook}"
                    )
                attached_lenses.append(req.lens_id)

        # Each declared lens must be attached exactly once
        for lens_id in plan.supporting_lenses:
            count = attached_lenses.count(lens_id)
            if count == 0:
                raise CompositionError(f"辅助视角 {lens_id} 未挂载到任何步骤")
            if count > 1:
                raise CompositionError(f"辅助视角 {lens_id} 被重复挂载了 {count} 次")

    @classmethod
    def validate_artifact_lenses(
        cls,
        artifact: Any,
        plan: AnalysisPlan,
        registry: LensRegistry,
    ) -> None:
        if not getattr(plan, "supporting_lenses", None):
            return
        lens_outputs = getattr(artifact, "lens_outputs", {})
        for lens_id in plan.supporting_lenses:
            spec = registry.require(lens_id)
            if lens_id not in lens_outputs:
                raise CompositionError(f"产物缺少辅助视角 {lens_id} 的输出")
            if spec.output_validator is not None:
                spec.output_validator(lens_outputs[lens_id])


def validate_steelman_output(data: Any) -> SteelmanLensOutput:
    if isinstance(data, SteelmanLensOutput):
        output = data
    elif isinstance(data, dict):
        try:
            output = SteelmanLensOutput.model_validate(data)
        except Exception as exc:
            err_str = str(exc)
            if "strongest_interpretation" in err_str:
                raise CompositionError("钢人化视角缺少最强合理性解释 (strongest_interpretation)") from exc
            if "key_counterexamples" in err_str:
                raise CompositionError("钢人化视角缺少关键反例 (key_counterexamples)") from exc
            if "conclusion_adjustment_space" in err_str:
                raise CompositionError("钢人化视角缺少结论调整空间 (conclusion_adjustment_space)") from exc
            raise CompositionError(f"钢人化视角字段校验失败: {exc}") from exc
    else:
        raise CompositionError(f"钢人化视角输出必须为字典或模型，实际为: {type(data)}")

    if not output.strongest_interpretation.strip():
        raise CompositionError("钢人化视角缺少最强合理性解释 (strongest_interpretation)")
    if not output.key_counterexamples:
        raise CompositionError("钢人化视角缺少关键反例 (key_counterexamples)")
    if not output.conclusion_adjustment_space.strip():
        raise CompositionError("钢人化视角缺少结论调整空间 (conclusion_adjustment_space)")
    return output


def validate_premortem_output(data: Any) -> PremortemLensOutput:
    if isinstance(data, PremortemLensOutput):
        output = data
    elif isinstance(data, dict):
        try:
            output = PremortemLensOutput.model_validate(data)
        except Exception as exc:
            err_str = str(exc)
            if "failure_scenarios" in err_str:
                raise CompositionError("失败预演视角缺少失败情景 (failure_scenarios)") from exc
            if "hidden_triggers" in err_str:
                raise CompositionError("失败预演视角缺少隐蔽诱因 (hidden_triggers)") from exc
            if "preventive_safeguards" in err_str:
                raise CompositionError("失败预演视角缺少预防熔断动作 (preventive_safeguards)") from exc
            raise CompositionError(f"失败预演视角字段校验失败: {exc}") from exc
    else:
        raise CompositionError(f"失败预演视角输出必须为字典或模型，实际为: {type(data)}")

    if not output.failure_scenarios:
        raise CompositionError("失败预演视角缺少失败情景 (failure_scenarios)")
    if not output.hidden_triggers:
        raise CompositionError("失败预演视角缺少隐蔽诱因 (hidden_triggers)")
    if not output.preventive_safeguards:
        raise CompositionError("失败预演视角缺少预防熔断动作 (preventive_safeguards)")
    return output


STEELMAN_LENS = SupportingLensSpec(
    id="steelman",
    name="钢人化",
    description="寻找对立或被分析论点的最强合理版本，构建最有说服力的支持论据，指出结论的调整空间而非简单挑错。",
    compatible_methods=("critical_thinking", "systems_thinking", "first_principles"),
    semantic_hooks=(
        "claim_review",
        "synthesis_review",
        "risk_review",
        "assumption_review",
        "dynamics_review",
    ),
    instructions=(
        "【辅助视角：钢人化（steelman）要求】\n"
        "在当前阶段输出的 lens_outputs.steelman 中，必须提交：\n"
        "- strongest_interpretation: 对分析对象或对立观点的最强、最合理、最有同理心的解释版本；\n"
        "- key_counterexamples: 必须面对的最强关键反例或硬边界（至少 1 条）；\n"
        "- conclusion_adjustment_space: 基于最强版本解释，原结论或判断应当如何保留调整与修正空间。"
    ),
    output_schema=SteelmanLensOutput,
    output_validator=validate_steelman_output,
    applicable_when=("存在争议主张", "需要避免轻率驳斥对立观点", "防止稻草人谬误"),
    avoid_when=("纯技术无争议事实检索",),
    cost_tier="low",
)

PREMORTEM_LENS = SupportingLensSpec(
    id="premortem",
    name="失败预演",
    description="假设所提方案或判断在未来已彻底失败，反推关键致败路径、隐蔽诱因和提前预防熔断机制。",
    compatible_methods=("systems_thinking", "first_principles", "critical_thinking"),
    semantic_hooks=("option_review", "risk_review", "synthesis_review"),
    instructions=(
        "【辅助视角：失败预演（premortem）要求】\n"
        "在当前阶段输出的 lens_outputs.premortem 中，必须提交：\n"
        "- failure_scenarios: 假设方案已发生灾难性失败的具体失败情景（至少 1 条）；\n"
        "- hidden_triggers: 导致失败的隐蔽诱因或连锁反应盲区（至少 1 条）；\n"
        "- preventive_safeguards: 必须提前布设的预防规避与熔断报警机制（至少 1 条）。"
    ),
    output_schema=PremortemLensOutput,
    output_validator=validate_premortem_output,
    applicable_when=("涉及方案决策与执行路径", "高成本不可逆操作", "需要提前发现隐蔽系统风险"),
    avoid_when=("仅进行纯概念拆解",),
    cost_tier="low",
)

LENS_REGISTRY = LensRegistry([STEELMAN_LENS, PREMORTEM_LENS])

