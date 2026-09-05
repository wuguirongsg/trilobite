import asyncio

from langchain_core.messages import AIMessage

from inknote_agent.deep_analysis.models import AnalysisPlan
from inknote_agent.deep_analysis.planner import DeepAnalysisPlanner


def _valid_plan(prefix: str = "scope") -> dict:
    return {
        "primary_method": "systems_thinking",
        "supporting_method": None,
        "selection_reason": "存在多因素动态关系",
        "stages": [
            {
                "id": prefix,
                "title": f"界定{prefix}问题边界",
                "objective": "明确需要解释的系统变化",
                "method_phases": ["frame_system"],
                "questions": ["边界和关键变量是什么？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": "边界、因素、事实和未知项",
                "exit_condition": "questions_answered",
            },
            {
                "id": f"{prefix}_dynamics",
                "title": f"分析{prefix}动态关系",
                "objective": "形成因果、反馈和副作用假设",
                "method_phases": [
                    "model_dynamics",
                    "validate_model",
                    "design_interventions",
                ],
                "questions": ["变量如何相互影响？"],
                "strategy": "sequential_analysis",
                "depends_on": [prefix],
                "expected_output": "因果假设、反馈、延迟和副作用",
                "exit_condition": "objective_satisfied",
            },
        ],
        "expected_artifact": "系统思考结构化产物",
    }


class _BoundTools:
    def __init__(self, owner) -> None:
        self.owner = owner

    async def ainvoke(self, messages):
        self.owner.prompts.append(messages[-1].content)
        args = self.owner.outputs.pop(0)
        return AIMessage(
            content="",
            tool_calls=[{"name": AnalysisPlan.__name__, "args": args, "id": "call_1"}],
        )


class _FakeLlm:
    def __init__(self, outputs: list[dict]) -> None:
        self.outputs = outputs
        self.prompts: list[str] = []

    def bind_tools(self, _tools, **_kwargs):
        return _BoundTools(self)


def test_planner_repairs_an_invalid_plan_once() -> None:
    invalid = _valid_plan()
    invalid["stages"][1]["depends_on"] = ["missing"]
    llm = _FakeLlm([invalid, _valid_plan("repaired")])

    plan = asyncio.run(
        DeepAnalysisPlanner(llm).build_plan(
            problem="为什么用户留存持续下降？",
            objective="找到可验证的系统性原因",
        )
    )

    assert plan.stages[0].id == "repaired"
    assert len(llm.prompts) == 2
    assert "未知依赖" in llm.prompts[1]


def test_planner_receives_problem_and_read_tool_names() -> None:
    llm = _FakeLlm([_valid_plan("delivery")])
    plan = asyncio.run(
        DeepAnalysisPlanner(llm).build_plan(
            problem="为什么团队交付速度越来越慢？",
            objective="识别反馈循环和可验证杠杆点",
            available_read_tools=["read_note", "search_notes_semantic"],
        )
    )

    assert plan.stages[0].id == "delivery"
    assert "团队交付速度" in llm.prompts[0]
    assert "search_notes_semantic" in llm.prompts[0]
    assert '"preferred_steps": 3' in llm.prompts[0]
    assert '"frame_system"' in llm.prompts[0]


def test_planner_repairs_variable_based_over_decomposition() -> None:
    over_decomposed = _valid_plan()
    base_stage = over_decomposed["stages"][1]
    over_decomposed["stages"] = [over_decomposed["stages"][0]]
    previous = over_decomposed["stages"][0]["id"]
    for index in range(1, 7):
        stage_id = f"factor_{index}"
        over_decomposed["stages"].append(
            {
                **base_stage,
                "id": stage_id,
                "title": f"分析变量 {index}",
                "method_phases": ["model_dynamics"],
                "depends_on": [previous],
            }
        )
        previous = stage_id
    llm = _FakeLlm([over_decomposed, _valid_plan("compact")])

    plan = asyncio.run(
        DeepAnalysisPlanner(llm).build_plan(
            problem="为什么功能增加但活跃、内容供给和互动都在下降？",
            objective="找到系统性原因和可验证杠杆点",
        )
    )

    assert len(plan.stages) == 2
    assert len(llm.prompts) == 2
    assert "应合并相邻分析内容" in llm.prompts[1]
