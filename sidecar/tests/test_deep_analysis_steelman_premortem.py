import asyncio
import pytest

from langchain_core.messages import AIMessage

from inknote_agent.deep_analysis.executor import DeepAnalysisExecutor
from inknote_agent.deep_analysis.lenses import (
    CompositionError,
    CompositionValidator,
    Compositor,
    LENS_REGISTRY,
    PREMORTEM_LENS,
    STEELMAN_LENS,
    validate_premortem_output,
    validate_steelman_output,
)
from inknote_agent.deep_analysis.method_guides import (
    CRITICAL_THINKING,
    FIRST_PRINCIPLES,
    SYSTEMS_THINKING,
)
from inknote_agent.deep_analysis.method_registry import (
    CRITICAL_THINKING_SPEC,
    FIRST_PRINCIPLES_SPEC,
    SYSTEMS_THINKING_SPEC,
)
from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    AnalysisStrategy,
    CriticalThinkingArtifact,
    DeepAnalysisArtifact,
    FirstPrinciplesArtifact,
    PlannedStage,
    PremortemLensOutput,
    StageExitCondition,
    SteelmanLensOutput,
)
from inknote_agent.deep_analysis.validators import (
    validate_critical_thinking_artifact,
    validate_first_principles_artifact,
    validate_systems_artifact,
)


def test_steelman_validator_enforces_required_fields() -> None:
    # 1. Valid data passes
    valid_data = {
        "strongest_interpretation": "该方案在特定低吞吐场景下具备显著的成本优势",
        "key_counterexamples": ["高并发突发流量下延迟将呈指数级增加"],
        "conclusion_adjustment_space": "结论应限定在非高并发核心链路的前提下才成立",
    }
    output = validate_steelman_output(valid_data)
    assert isinstance(output, SteelmanLensOutput)
    assert output.strongest_interpretation == valid_data["strongest_interpretation"]

    # 2. Missing strongest_interpretation raises
    with pytest.raises(CompositionError, match="最强合理性解释"):
        validate_steelman_output({**valid_data, "strongest_interpretation": ""})

    # 3. Missing key_counterexamples raises
    with pytest.raises(CompositionError, match="关键反例"):
        validate_steelman_output({**valid_data, "key_counterexamples": []})

    # 4. Missing conclusion_adjustment_space raises
    with pytest.raises(CompositionError, match="结论调整空间"):
        validate_steelman_output({**valid_data, "conclusion_adjustment_space": "  "})


def test_premortem_validator_enforces_required_fields() -> None:
    valid_data = {
        "failure_scenarios": ["服务在升级数据库时因锁超时导致级联雪崩"],
        "hidden_triggers": ["历史长事务未设置超时保护"],
        "preventive_safeguards": ["部署前引入只读隔离副本并在脚本中增加单表锁超时限额"],
    }
    output = validate_premortem_output(valid_data)
    assert isinstance(output, PremortemLensOutput)

    # 1. Missing failure_scenarios
    with pytest.raises(CompositionError, match="失败情景"):
        validate_premortem_output({**valid_data, "failure_scenarios": []})

    # 2. Missing hidden_triggers
    with pytest.raises(CompositionError, match="隐蔽诱因"):
        validate_premortem_output({**valid_data, "hidden_triggers": []})

    # 3. Missing preventive_safeguards
    with pytest.raises(CompositionError, match="预防熔断动作"):
        validate_premortem_output({**valid_data, "preventive_safeguards": []})


def test_composition_critical_thinking_with_steelman() -> None:
    plan = AnalysisPlan(
        primary_method="critical_thinking",
        selection_reason="审查论点",
        stages=[
            PlannedStage(
                id="audit",
                title="论证审查",
                objective="全面解构主张与综合置信",
                method_phases=[
                    "deconstruct_claims",
                    "map_evidence_and_sources",
                    "analyze_reasoning_and_counterarguments",
                    "synthesize_confidence",
                ],
                questions=["主张？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="审查产物",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            )
        ],
        expected_artifact="产物",
    )
    composed = Compositor.attach_lenses(
        plan,
        CRITICAL_THINKING,
        ["steelman"],
        LENS_REGISTRY,
    )
    assert composed.supporting_lenses == ["steelman"]
    assert len(composed.stages[0].lens_requirements) == 1
    req = composed.stages[0].lens_requirements[0]
    assert req.lens_id == "steelman"
    assert req.hook in ("claim_review", "synthesis_review")


def test_composition_first_principles_with_premortem() -> None:
    plan = AnalysisPlan(
        primary_method="first_principles",
        selection_reason="从底层重构方案",
        stages=[
            PlannedStage(
                id="rebuild",
                title="推导与验证",
                objective="基础事实与方案重构",
                method_phases=[
                    "frame_problem",
                    "decompose_assumptions",
                    "reconstruct_solution",
                    "validate_derivation",
                ],
                questions=["事实？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="方案",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            )
        ],
        expected_artifact="产物",
    )
    composed = Compositor.attach_lenses(
        plan,
        FIRST_PRINCIPLES,
        ["premortem"],
        LENS_REGISTRY,
    )
    assert composed.supporting_lenses == ["premortem"]
    req = composed.stages[0].lens_requirements[0]
    assert req.lens_id == "premortem"
    assert req.hook in ("option_review", "risk_review")


def test_composition_systems_thinking_with_premortem() -> None:
    plan = AnalysisPlan(
        primary_method="systems_thinking",
        selection_reason="动态分析",
        stages=[
            PlannedStage(
                id="system_stage",
                title="系统分析与干预",
                objective="因果回路与干预设计",
                method_phases=[
                    "frame_system",
                    "model_dynamics",
                    "validate_model",
                    "design_interventions",
                ],
                questions=["变量？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="系统产物",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            )
        ],
        expected_artifact="产物",
    )
    composed = Compositor.attach_lenses(
        plan,
        SYSTEMS_THINKING,
        ["premortem"],
        LENS_REGISTRY,
    )
    assert composed.supporting_lenses == ["premortem"]
    assert composed.stages[0].lens_requirements[0].lens_id == "premortem"


def test_composition_systems_thinking_with_steelman_and_premortem() -> None:
    plan = AnalysisPlan(
        primary_method="systems_thinking",
        selection_reason="动态分析与视角审查",
        stages=[
            PlannedStage(
                id="system_stage",
                title="系统分析与验证",
                objective="因果回路与风险审查",
                method_phases=[
                    "frame_system",
                    "model_dynamics",
                    "validate_model",
                ],
                questions=["核心因果？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="系统产物",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            )
        ],
        expected_artifact="产物",
    )
    composed = Compositor.attach_lenses(
        plan,
        SYSTEMS_THINKING,
        ["steelman", "premortem"],
        LENS_REGISTRY,
    )
    assert composed.supporting_lenses == ["steelman", "premortem"]
    assert len(composed.stages[0].lens_requirements) == 2
    lens_ids = [req.lens_id for req in composed.stages[0].lens_requirements]
    assert "steelman" in lens_ids
    assert "premortem" in lens_ids


class _BoundTools:
    def __init__(self, owner: "_FakeLlm") -> None:
        self.owner = owner

    async def ainvoke(self, _messages):
        return self.owner.responses.pop(0)


class _FakeLlm:
    def __init__(self, responses: list[AIMessage]) -> None:
        self.responses = responses

    def bind_tools(self, _tools, **_kwargs):
        return _BoundTools(self)


def test_executor_preserves_lens_outputs_without_polluting_primary_method() -> None:
    plan = AnalysisPlan(
        primary_method="critical_thinking",
        selection_reason="测试带视角的批判性分析",
        stages=[
            PlannedStage(
                id="audit",
                title="完整审查",
                objective="主张分析",
                method_phases=[
                    "deconstruct_claims",
                    "map_evidence_and_sources",
                    "analyze_reasoning_and_counterarguments",
                    "synthesize_confidence",
                ],
                questions=["主张真实性？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="产物",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            )
        ],
        expected_artifact="产物",
    )
    composed_plan = Compositor.attach_lenses(
        plan,
        CRITICAL_THINKING,
        ["steelman"],
        LENS_REGISTRY,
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
                    "lens_outputs": {
                        "steelman": {
                            "strongest_interpretation": "该技术确实在代码构建和镜像分发环节消除了瓶颈，局部提效可信。",
                            "key_counterexamples": ["全链路交付耗时依然受制于人工测试与审批周期"],
                            "conclusion_adjustment_space": "若结论调整为‘构建流水线环节效率提升 300%’，则成立概率高。",
                        }
                    },
                },
            }
        ],
    )
    llm = _FakeLlm([response])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="某团队声称研发效率提升 300%，是否可信？",
            objective="审查论证有效性并给出置信度",
            plan=composed_plan,
            spec=CRITICAL_THINKING_SPEC,
        )
    )

    artifact = result.artifact
    assert isinstance(artifact, CriticalThinkingArtifact)
    # 1. Primary method validator passes without interference
    assert validate_critical_thinking_artifact(artifact, CRITICAL_THINKING, []) is artifact

    # 2. Lens output is preserved in artifact.lens_outputs
    assert "steelman" in artifact.lens_outputs
    steelman_output = artifact.lens_outputs["steelman"]
    assert "构建流水线环节效率提升 300%" in steelman_output["conclusion_adjustment_space"]

    # 3. CompositionValidator validates artifact lenses cleanly
    CompositionValidator.validate_artifact_lenses(artifact, composed_plan, LENS_REGISTRY)

    # 4. If lens output is missing from an artifact where lens was requested, it raises CompositionError
    bad_artifact = artifact.model_copy(update={"lens_outputs": {}}, deep=True)
    with pytest.raises(CompositionError, match="缺少辅助视角 steelman 的输出"):
        CompositionValidator.validate_artifact_lenses(bad_artifact, composed_plan, LENS_REGISTRY)


class _ProviderLlm:
    def __init__(self, provider: str, stage_payload: dict) -> None:
        self.provider = provider
        self.stage_payload = stage_payload

    def bind_tools(self, _tools, **kwargs):
        class _Bound:
            def __init__(self, owner: "_ProviderLlm") -> None:
                self.owner = owner

            async def ainvoke(self, _messages):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "FirstPrinciplesStageOutput",
                            "id": f"call_{self.owner.provider}_123",
                            "args": self.owner.stage_payload,
                        }
                    ],
                )

        return _Bound(self)


def test_cross_provider_fallback_preserves_lens_outputs() -> None:
    plan = AnalysisPlan(
        primary_method="first_principles",
        selection_reason="测试跨 Provider 的第一性原理分析与失败预演",
        stages=[
            PlannedStage(
                id="reconstruct",
                title="方案重构与风险",
                objective="推导与验证",
                method_phases=[
                    "frame_problem",
                    "decompose_assumptions",
                    "reconstruct_solution",
                    "validate_derivation",
                ],
                questions=["核心事实与解法？"],
                strategy=AnalysisStrategy.SEQUENTIAL,
                depends_on=[],
                expected_output="产物",
                exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
            )
        ],
        expected_artifact="产物",
    )
    composed_plan = Compositor.attach_lenses(
        plan,
        FIRST_PRINCIPLES,
        ["premortem"],
        LENS_REGISTRY,
    )

    stage_payload = {
        "summary": "重构方案基于不可变事件溯源，具有高可审计性。",
        "facts": ["写操作频率相对较低"],
        "assumptions": ["存储成本在可接受范围内"],
        "unknowns": ["极端归档压力未测"],
        "problem_definition": "重构高一致性账户系统",
        "constraints": ["强数据一致性"],
        "assumptions_to_test": ["快照机制能有效缓解回放延迟"],
        "foundational_facts": ["状态机由有序事件决定"],
        "derivation_steps": ["事件持久化 -> 内存状态机应用 -> 定期快照"],
        "reconstructed_options": ["方案A：轻量事件溯源 + 定期快照"],
        "minimal_validation_steps": ["搭建千级 TPS 回放测试验证快照加载耗时"],
        "lens_outputs": {
            "premortem": {
                "failure_scenarios": ["历史事件损坏导致状态机启动完全失败"],
                "hidden_triggers": ["快照文件校验和缺失导致脏快照加载"],
                "preventive_safeguards": ["在快照落盘前增加双重校验与冷备隔离回退机制"],
            }
        },
    }

    # Verify across simulated Claude, OpenAI, Gemini, and DeepSeek provider interfaces
    providers = ["anthropic", "openai", "google_genai", "deepseek"]
    for provider in providers:
        llm = _ProviderLlm(provider, stage_payload)
        result = asyncio.run(
            DeepAnalysisExecutor(llm=llm).run(
                problem="如何重构账户系统？",
                objective="从底层重构方案并进行失败预演",
                plan=composed_plan,
                spec=FIRST_PRINCIPLES_SPEC,
            )
        )

        artifact = result.artifact
        assert isinstance(artifact, FirstPrinciplesArtifact)
        # 1. Validator passes without interference
        assert validate_first_principles_artifact(artifact, FIRST_PRINCIPLES, []) is artifact

        # 2. Lens output is properly preserved and valid
        assert "premortem" in artifact.lens_outputs
        premortem_data = artifact.lens_outputs["premortem"]
        assert "历史事件损坏导致状态机启动完全失败" in premortem_data["failure_scenarios"]
        CompositionValidator.validate_artifact_lenses(artifact, composed_plan, LENS_REGISTRY)
