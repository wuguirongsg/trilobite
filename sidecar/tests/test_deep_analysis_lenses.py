import asyncio
import json
import pytest

from inknote_agent.deep_analysis.lenses import (
    CompositionError,
    CompositionValidator,
    Compositor,
    LensRegistry,
    SupportingLensSpec,
)
from inknote_agent.deep_analysis.method_guides import (
    CRITICAL_THINKING,
    FIRST_PRINCIPLES,
    SYSTEMS_THINKING,
)
from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    AnalysisStrategy,
    LensRequirement,
    PlannedStage,
    StageExitCondition,
)
from inknote_agent.deep_analysis.tool import build_deep_analysis_tool


def _sample_plan(primary_method: str = "systems_thinking") -> AnalysisPlan:
    return AnalysisPlan(
        primary_method=primary_method,
        selection_reason="测试规划",
        stages=[
            PlannedStage(
                id="step1",
                title="步骤一",
                objective="系统界定与建模",
                method_phases=["frame_system", "model_dynamics"],
                questions=["核心变量？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="模型",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            ),
            PlannedStage(
                id="step2",
                title="步骤二",
                objective="验证与干预设计",
                method_phases=["validate_model", "design_interventions"],
                questions=["干预点？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=["step1"],
                expected_output="方案与风险",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            ),
        ],
        expected_artifact="产物",
    )


def _sample_registry() -> LensRegistry:
    return LensRegistry(
        [
            SupportingLensSpec(
                id="lens_risk",
                name="风险视角",
                description="风险与副作用审查",
                compatible_methods=("systems_thinking", "first_principles"),
                semantic_hooks=("risk_review",),
                instructions="强化风险审查",
                conflicts_with=("lens_anti_risk",),
            ),
            SupportingLensSpec(
                id="lens_option",
                name="选项视角",
                description="备选方案审查",
                compatible_methods=("systems_thinking", "first_principles"),
                semantic_hooks=("option_review",),
                instructions="探索更多替代方案",
            ),
            SupportingLensSpec(
                id="lens_anti_risk",
                name="激进视角",
                description="忽略风险追求极致",
                compatible_methods=("systems_thinking",),
                semantic_hooks=("risk_review",),
                instructions="激进推进",
                conflicts_with=("lens_risk",),
            ),
            SupportingLensSpec(
                id="lens_claim_only",
                name="主张视角",
                description="仅用于主张拆解",
                compatible_methods=("critical_thinking",),
                semantic_hooks=("claim_review",),
                instructions="审查主张定义",
            ),
            SupportingLensSpec(
                id="lens_unsupported_hook",
                name="无钩子视角",
                description="提供一个不存在的钩子",
                compatible_methods=("systems_thinking",),
                semantic_hooks=("non_existent_hook",),
                instructions="无处安放",
            ),
        ]
    )


def test_lens_registry_registration_and_lookup() -> None:
    registry = _sample_registry()
    assert "lens_risk" in registry.ids()
    spec = registry.require("lens_risk")
    assert spec.name == "风险视角"
    assert registry.get("non_existent") is None
    with pytest.raises(CompositionError, match="未知的辅助视角"):
        registry.require("non_existent")


def test_compositor_rejects_more_than_two_lenses() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    with pytest.raises(CompositionError, match="最多只允许挂载 2 个显式辅助视角"):
        Compositor.attach_lenses(
            plan,
            SYSTEMS_THINKING,
            ["lens_risk", "lens_option", "lens_anti_risk"],
            registry,
        )


def test_compositor_rejects_duplicate_lenses() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    with pytest.raises(CompositionError, match="不能重复挂载相同辅助视角"):
        Compositor.attach_lenses(
            plan,
            SYSTEMS_THINKING,
            ["lens_risk", "lens_risk"],
            registry,
        )


def test_compositor_rejects_unknown_lens() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    with pytest.raises(CompositionError, match="未知的辅助视角"):
        Compositor.attach_lenses(
            plan,
            SYSTEMS_THINKING,
            ["unknown_lens"],
            registry,
        )


def test_compositor_rejects_incompatible_method() -> None:
    registry = _sample_registry()
    plan = _sample_plan("critical_thinking")
    with pytest.raises(CompositionError, match="不兼容主方法"):
        Compositor.attach_lenses(
            plan,
            CRITICAL_THINKING,
            ["lens_risk"],
            registry,
        )


def test_compositor_rejects_conflicting_lenses() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    with pytest.raises(CompositionError, match="存在冲突，不能同时挂载"):
        Compositor.attach_lenses(
            plan,
            SYSTEMS_THINKING,
            ["lens_risk", "lens_anti_risk"],
            registry,
        )


def test_compositor_rejects_lens_when_no_stage_provides_matching_hook() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    with pytest.raises(CompositionError, match="无匹配的语义 Hook 可供辅助视角"):
        Compositor.attach_lenses(
            plan,
            SYSTEMS_THINKING,
            ["lens_unsupported_hook"],
            registry,
        )


def test_compositor_attaches_lenses_to_compatible_stages_without_adding_stages() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    original_stage_count = len(plan.stages)

    composed = Compositor.attach_lenses(
        plan,
        SYSTEMS_THINKING,
        ["lens_risk", "lens_option"],
        registry,
    )

    assert len(composed.stages) == original_stage_count
    assert composed.supporting_lenses == ["lens_risk", "lens_option"]

    # step2 has validate_model (risk_review) and design_interventions (option_review, risk_review)
    step2 = composed.stages[1]
    attached_lens_ids = [req.lens_id for req in step2.lens_requirements]
    assert "lens_risk" in attached_lens_ids
    assert "lens_option" in attached_lens_ids
    assert step2.lens_requirements[0].instructions


def test_composition_validator_rejects_unannounced_lens_requirement() -> None:
    registry = _sample_registry()
    plan = _sample_plan()
    plan.stages[0].lens_requirements.append(
        LensRequirement(
            lens_id="lens_risk",
            hook="risk_review",
            instructions="test",
        )
    )
    with pytest.raises(CompositionError, match="未在 supporting_lenses 中声明"):
        CompositionValidator.validate_plan_composition(plan, SYSTEMS_THINKING, registry)


def test_tool_handles_supporting_lenses() -> None:
    registry = _sample_registry()

    class _Planner:
        last_model_calls = 1

        async def build_plan(self, **_kwargs):
            return _sample_plan()

    class _Executor:
        async def run(self, **kwargs):
            class _Result:
                class _Artifact:
                    method = "systems_thinking"
                    conclusion = "系统结论"
                    unresolved_questions: list = []

                    def model_dump(self, **_kwargs):
                        return {
                            "method": self.method,
                            "conclusion": self.conclusion,
                            "unresolved_questions": self.unresolved_questions,
                        }

                run_id = kwargs.get("run_id", "da-test")
                plan = kwargs.get("plan")
                artifact = _Artifact()
                stages: list = []
                evidence: list = []
                model_calls = 1
                tool_calls = 0
                evidence_rounds = 0
                elapsed_seconds = 0.1

            return _Result()

    tool = build_deep_analysis_tool(
        [],
        planner=_Planner(),
        executor=_Executor(),
        lens_registry=registry,
    )

    # 1. Unknown lens is rejected
    payload = json.loads(
        asyncio.run(
            tool.ainvoke(
                {
                    "problem": "复杂系统问题",
                    "objective": "分析",
                    "method": "systems_thinking",
                    "supporting_lenses": ["ghost_lens"],
                }
            )
        )
    )
    assert payload["ok"] is False
    assert "未知的辅助视角" in payload["error"]

    # 2. Conflicting lenses are rejected
    payload = json.loads(
        asyncio.run(
            tool.ainvoke(
                {
                    "problem": "复杂系统问题",
                    "objective": "分析",
                    "method": "systems_thinking",
                    "supporting_lenses": ["lens_risk", "lens_anti_risk"],
                }
            )
        )
    )
    assert payload["ok"] is False
    assert "存在冲突" in payload["error"]

    # 3. Compatible lens is accepted and attached
    stream_events = []

    def sink(event, data):
        stream_events.append((event, data))

    tool_with_sink = build_deep_analysis_tool(
        [],
        planner=_Planner(),
        executor=_Executor(),
        lens_registry=registry,
        stream_event_sink=sink,
    )
    payload = json.loads(
        asyncio.run(
            tool_with_sink.ainvoke(
                {
                    "problem": "复杂系统问题",
                    "objective": "分析",
                    "method": "systems_thinking",
                    "supporting_lenses": ["lens_risk"],
                }
            )
        )
    )
    assert payload["ok"] is True
    plan_events = [data for event, data in stream_events if event == "deep_analysis_plan"]
    assert len(plan_events) == 1
    assert plan_events[0]["supporting_lenses"] == ["lens_risk"]
    assert any(
        req["lens_id"] == "lens_risk"
        for stage in plan_events[0]["stages"]
        for req in stage.get("lens_requirements", [])
    )
