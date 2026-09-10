import pytest

from inknote_agent.deep_analysis.method_guides import FIRST_PRINCIPLES, SYSTEMS_THINKING
from inknote_agent.deep_analysis.models import AnalysisPlan
from inknote_agent.deep_analysis.validators import PlanValidationError, validate_analysis_plan


def _plan(**changes) -> AnalysisPlan:
    data = {
        "primary_method": "systems_thinking",
        "supporting_method": None,
        "selection_reason": "问题包含相互影响的产品与行为因素",
        "stages": [
            {
                "id": "scope",
                "title": "界定留存下降的观察边界",
                "objective": "明确时间、人群和需要解释的变化",
                "method_phases": ["frame_system"],
                "questions": ["从何时开始下降？", "影响哪些用户？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "系统边界、关键指标和未知项",
                "exit_condition": "questions_answered",
            },
            {
                "id": "dynamics",
                "title": "分析内容供给与互动动态",
                "objective": "形成可验证的因果和反馈假设",
                "method_phases": [
                    "model_dynamics",
                    "validate_model",
                    "design_interventions",
                ],
                "questions": ["哪些因素相互强化或抑制？"],
                "strategy": "sequential_analysis",
                "depends_on": ["scope"],
                "expected_output": "因果假设、延迟、副作用和杠杆点",
                "exit_condition": "objective_satisfied",
            },
        ],
        "expected_artifact": "覆盖边界、因果、反馈、假设和副作用的系统思考报告",
    }
    data.update(changes)
    return AnalysisPlan.model_validate(data)


def test_valid_dynamic_plan_passes() -> None:
    plan = _plan()
    assert validate_analysis_plan(plan, SYSTEMS_THINKING) is plan


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda stages: stages[1].update(id="scope"), "唯一"),
        (lambda stages: stages[1].update(depends_on=["missing"]), "未知依赖"),
        (lambda stages: stages[0].update(depends_on=["dynamics"]), "先前阶段"),
    ],
)
def test_invalid_dependencies_are_rejected(mutate, message: str) -> None:
    stages = [stage.model_dump(mode="json") for stage in _plan().stages]
    mutate(stages)
    with pytest.raises(PlanValidationError, match=message):
        validate_analysis_plan(_plan(stages=stages), SYSTEMS_THINKING)


def test_plan_rejects_supporting_method_and_more_than_global_step_limit() -> None:
    stages = [stage.model_dump(mode="json") for stage in _plan().stages]
    stages.extend(
        [
            {**stages[-1], "id": "third", "depends_on": ["dynamics"]},
            {**stages[-1], "id": "fourth", "depends_on": ["third"]},
            {**stages[-1], "id": "fifth", "depends_on": ["fourth"]},
            {**stages[-1], "id": "sixth", "depends_on": ["fifth"]},
            {**stages[-1], "id": "seventh", "depends_on": ["sixth"]},
            {**stages[-1], "id": "eighth", "depends_on": ["seventh"]},
            {**stages[-1], "id": "ninth", "depends_on": ["eighth"]},
            {**stages[-1], "id": "tenth", "depends_on": ["ninth"]},
            {**stages[-1], "id": "eleventh", "depends_on": ["tenth"]},
        ]
    )
    with pytest.raises(PlanValidationError) as exc:
        validate_analysis_plan(
            _plan(stages=stages, supporting_method="first_principles"),
            SYSTEMS_THINKING,
        )
    assert "supporting_method" in str(exc.value)
    assert "步骤数" in str(exc.value)


def test_single_step_and_four_step_systems_plans_are_valid() -> None:
    base = [stage.model_dump(mode="json") for stage in _plan().stages]
    single = _plan(
        stages=[
            {
                **base[0],
                "method_phases": [
                    "frame_system",
                    "model_dynamics",
                    "validate_model",
                    "design_interventions",
                ],
                "depends_on": [],
            }
        ]
    )
    assert validate_analysis_plan(single, SYSTEMS_THINKING) is single

    phases = ["frame_system", "model_dynamics", "validate_model", "design_interventions"]
    stages = []
    for index, phase in enumerate(phases, start=1):
        stages.append(
            {
                **base[0 if index == 1 else -1],
                "id": f"step_{index}",
                "method_phases": [phase],
                "strategy": (
                    "evidence_investigation"
                    if phase == "validate_model"
                    else "sequential_analysis"
                ),
                "depends_on": [] if index == 1 else [f"step_{index - 1}"],
            }
        )
    four_steps = _plan(stages=stages)
    assert validate_analysis_plan(four_steps, SYSTEMS_THINKING) is four_steps


def test_four_steps_require_an_independent_evidence_validation_stage() -> None:
    base = [stage.model_dump(mode="json") for stage in _plan().stages]
    phases = ["frame_system", "model_dynamics", "validate_model", "design_interventions"]
    stages = [
        {
            **base[0 if index == 0 else -1],
            "id": f"step_{index + 1}",
            "method_phases": [phase],
            "strategy": "sequential_analysis",
            "depends_on": [] if index == 0 else [f"step_{index}"],
        }
        for index, phase in enumerate(phases)
    ]
    with pytest.raises(PlanValidationError, match="独立查询证据"):
        validate_analysis_plan(_plan(stages=stages), SYSTEMS_THINKING)


def _first_principles_four_steps(validate_strategy: str) -> AnalysisPlan:
    phases = [
        "frame_problem",
        "decompose_assumptions",
        "reconstruct_solution",
        "validate_derivation",
    ]
    stages = [
        {
            "id": f"fp_{index}",
            "title": f"阶段 {phase}",
            "objective": "覆盖本方法阶段",
            "method_phases": [phase],
            "questions": ["需要什么证据？"],
            "strategy": (
                validate_strategy if phase == "validate_derivation" else "sequential_analysis"
            ),
            "depends_on": [] if index == 1 else [f"fp_{index - 1}"],
            "expected_output": "结构化输出",
            "exit_condition": "objective_satisfied",
        }
        for index, phase in enumerate(phases, start=1)
    ]
    return AnalysisPlan.model_validate(
        {
            "primary_method": "first_principles",
            "supporting_method": None,
            "selection_reason": "需要从约束和事实重建方案",
            "stages": stages,
            "expected_artifact": "第一性原理产物",
        }
    )


def test_first_principles_four_steps_follow_the_same_evidence_validation_rule() -> None:
    assert (
        validate_analysis_plan(_first_principles_four_steps("evidence_investigation"), FIRST_PRINCIPLES)
        is not None
    )
    with pytest.raises(PlanValidationError, match="独立查询证据"):
        validate_analysis_plan(_first_principles_four_steps("sequential_analysis"), FIRST_PRINCIPLES)


@pytest.mark.parametrize(
    ("method_phases", "match"),
    [
        # Missing required phase validate_model
        (["frame_system", "model_dynamics", "design_interventions"], "覆盖"),
        # Wrong order
        (
            [
                "frame_system",
                "validate_model",
                "model_dynamics",
                "design_interventions",
            ],
            "顺序",
        ),
        # Duplicate phase
        (
            [
                "frame_system",
                "model_dynamics",
                "model_dynamics",
                "validate_model",
                "design_interventions",
            ],
            "只能出现一次",
        ),
    ],
)
def test_method_phases_must_be_complete_ordered_and_unique(
    method_phases: list[str], match: str,
) -> None:
    base = _plan().stages[0].model_dump(mode="json")
    plan = _plan(stages=[{**base, "method_phases": method_phases, "depends_on": []}])
    with pytest.raises(PlanValidationError, match=match):
        validate_analysis_plan(plan, SYSTEMS_THINKING)


def test_optional_phase_can_be_skipped() -> None:
    """Plans that skip the optional design_interventions phase should pass."""
    plan = _plan(
        stages=[
            {
                "id": "scope",
                "title": "界定边界",
                "objective": "明确系统范围",
                "method_phases": ["frame_system"],
                "questions": ["边界是什么？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "边界",
                "exit_condition": "questions_answered",
            },
            {
                "id": "dynamics",
                "title": "分析动态",
                "objective": "形成因果假设",
                "method_phases": ["model_dynamics", "validate_model"],
                "questions": ["变量如何影响？"],
                "strategy": "sequential_analysis",
                "depends_on": ["scope"],
                "expected_output": "因果假设",
                "exit_condition": "objective_satisfied",
            },
        ],
    )
    assert validate_analysis_plan(plan, SYSTEMS_THINKING) is plan


def test_required_phase_cannot_be_skipped() -> None:
    """Plans that skip a required phase (validate_model) should fail."""
    plan = _plan(
        stages=[
            {
                "id": "scope",
                "title": "界定边界",
                "objective": "明确系统范围",
                "method_phases": ["frame_system"],
                "questions": ["边界是什么？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "边界",
                "exit_condition": "questions_answered",
            },
            {
                "id": "dynamics",
                "title": "分析动态",
                "objective": "形成因果假设",
                "method_phases": ["model_dynamics", "design_interventions"],
                "questions": ["变量如何影响？"],
                "strategy": "sequential_analysis",
                "depends_on": ["scope"],
                "expected_output": "因果假设",
                "exit_condition": "objective_satisfied",
            },
        ],
    )
    with pytest.raises(PlanValidationError, match="覆盖"):
        validate_analysis_plan(plan, SYSTEMS_THINKING)

