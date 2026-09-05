import asyncio
import json

import pytest
from langchain_core.messages import AIMessage

from inknote_agent.deep_analysis.executor import DeepAnalysisExecutor
from inknote_agent.deep_analysis.method_registry import (
    FIRST_PRINCIPLES_SPEC,
    SYSTEMS_THINKING_SPEC,
    AnalysisMethodSpec,
)
from inknote_agent.deep_analysis.models import AnalysisPlan
from inknote_agent.deep_analysis.trace import DeepAnalysisTraceRecorder


def _plan(spec: AnalysisMethodSpec) -> AnalysisPlan:
    return AnalysisPlan.model_validate(
        {
            "primary_method": spec.id,
            "supporting_method": None,
            "selection_reason": "契约测试显式选择方法",
            "stages": [{
                "id": "all_phases",
                "title": "覆盖全部方法阶段",
                "objective": "形成可校验产物",
                "method_phases": [phase.id for phase in spec.guide.planning_phases],
                "questions": ["方法契约是否完整？"],
                "strategy": "sequential_analysis",
                "depends_on": [],
                "expected_output": spec.guide.artifact_type,
                "exit_condition": "objective_satisfied",
            }],
            "expected_artifact": spec.guide.artifact_type,
        }
    )


def _args(spec: AnalysisMethodSpec) -> dict:
    common = {
        "summary": f"{spec.display_name}契约测试结论",
        "facts": ["预算固定"],
        "assumptions": ["当前输入足以完成最小推导"],
        "unknowns": [],
    }
    if spec.id == "systems_thinking":
        return {
            **common,
            "output": {
                "system_boundary": "当前产品和目标用户",
                "key_factors": ["内容供给", "互动"],
                "causal_hypotheses": ["互动下降削弱供给激励"],
                "feedback_or_linear_dynamics": ["互动与供给形成强化关系"],
                "possible_side_effects": ["短期刺激损害长期质量"],
            },
        }
    return {
        **common,
        "problem_definition": "固定预算下提升可靠性交付",
        "constraints": ["预算固定"],
        "assumptions_to_test": ["返工是主要可控成本"],
        "foundational_facts": ["预算固定"],
        "derivation_steps": ["基于 #1（预算固定），新增人力不可行，因此先减少返工"],
        "reconstructed_options": ["建立返工工时反馈"],
        "minimal_validation_steps": ["统计两周返工工时"],
    }


class _Bound:
    def __init__(self, owner: "_Llm") -> None:
        self.owner = owner

    async def ainvoke(self, _messages):
        if isinstance(self.owner.response, Exception):
            raise self.owner.response
        return self.owner.response


class _Llm:
    def __init__(self, response: AIMessage | Exception) -> None:
        self.response = response
        self.bound_names: list[list[str]] = []

    def bind_tools(self, tools, **_kwargs):
        self.bound_names.append([getattr(item, "__name__", getattr(item, "name", "")) for item in tools])
        return _Bound(self)


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_share_completed_sse_and_trace_contract(
    spec: AnalysisMethodSpec,
    tmp_path,
) -> None:
    llm = _Llm(
        AIMessage(
            content="",
            tool_calls=[{
                "name": spec.stage_output_schema.__name__,
                "id": f"submit-{spec.id}",
                "args": _args(spec),
            }],
        )
    )
    events: list[tuple[str, dict]] = []
    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="契约测试问题",
            objective="验证共享运行时",
            plan=_plan(spec),
            spec=spec,
            event_sink=lambda event, fields: events.append((event, fields)),
        )
    )

    assert result.artifact.method == spec.id
    assert result.artifact.partial is False
    assert llm.bound_names == [[spec.stage_output_schema.__name__]]
    assert [event for event, _ in events if event in {"stage.start", "stage.done", "synthesis.done"}] == [
        "stage.start", "stage.done", "synthesis.done",
    ]

    trace = DeepAnalysisTraceRecorder(str(tmp_path), conversation_id="contract")
    path = trace.success(result)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["method"] == spec.id
    assert payload["status"] == "completed"
    assert payload["plan"][0]["id"] == "all_phases"


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_share_partial_contract(spec: AnalysisMethodSpec) -> None:
    result = asyncio.run(
        DeepAnalysisExecutor(llm=_Llm(RuntimeError("provider unavailable"))).run(
            problem="契约测试问题",
            objective="验证失败收口",
            plan=_plan(spec),
            spec=spec,
        )
    )

    assert result.artifact.method == spec.id
    assert result.artifact.partial is True
    assert result.artifact.stop_reason == "stage_llm_failed"


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_stop_after_bounded_stage_turns(spec: AnalysisMethodSpec) -> None:
    result = asyncio.run(
        DeepAnalysisExecutor(
            llm=_Llm(AIMessage(content="继续思考，不提交阶段结果")),
            max_stage_model_turns=2,
            max_model_calls=10,
            max_elapsed_seconds=10,
        ).run(
            problem="契约测试问题",
            objective="验证轮次预算",
            plan=_plan(spec),
            spec=spec,
        )
    )

    assert result.artifact.partial is True
    assert result.artifact.stop_reason == "stage_model_turn_budget_exhausted"
    assert result.model_calls == 3  # planner + two bounded stage turns


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_stop_after_total_model_call_budget(spec: AnalysisMethodSpec) -> None:
    result = asyncio.run(
        DeepAnalysisExecutor(
            llm=_Llm(AIMessage(content="继续思考，不提交阶段结果")),
            max_stage_model_turns=5,
            max_model_calls=2,
            max_elapsed_seconds=10,
        ).run(
            problem="契约测试问题",
            objective="验证总调用预算",
            plan=_plan(spec),
            spec=spec,
        )
    )

    assert result.artifact.partial is True
    assert result.artifact.stop_reason == "deep_analysis_model_call_budget_exhausted"
    assert result.model_calls == 2  # initial planner call + one stage turn


class _BlockingBound:
    def __init__(self, started: asyncio.Event) -> None:
        self.started = started

    async def ainvoke(self, _messages):
        self.started.set()
        await asyncio.Event().wait()


class _BlockingLlm:
    def __init__(self, started: asyncio.Event) -> None:
        self.started = started

    def bind_tools(self, _tools, **_kwargs):
        return _BlockingBound(self.started)


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_share_cancellation_contract(spec: AnalysisMethodSpec) -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        task = asyncio.create_task(
            DeepAnalysisExecutor(llm=_BlockingLlm(started)).run(
                problem="契约测试问题",
                objective="验证取消传播",
                plan=_plan(spec),
                spec=spec,
            )
        )
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_stop_after_single_model_timeout(spec: AnalysisMethodSpec) -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        events: list[tuple[str, dict]] = []
        result = await DeepAnalysisExecutor(
            llm=_BlockingLlm(started),
            stage_model_timeout_seconds=0.01,
            max_elapsed_seconds=1,
        ).run(
            problem="契约测试问题",
            objective="验证单轮超时",
            plan=_plan(spec),
            spec=spec,
            event_sink=lambda event, fields: events.append((event, fields)),
        )

        assert started.is_set()
        assert result.artifact.partial is True
        assert result.artifact.stop_reason == "stage_model_timeout"
        stage_errors = [fields for event, fields in events if event == "stage.error"]
        assert stage_errors[-1]["reason"] == "stage_model_timeout"

    asyncio.run(scenario())


@pytest.mark.parametrize("spec", [SYSTEMS_THINKING_SPEC, FIRST_PRINCIPLES_SPEC])
def test_registered_methods_report_global_budget_when_it_expires_during_model_call(
    spec: AnalysisMethodSpec,
) -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        events: list[tuple[str, dict]] = []
        result = await DeepAnalysisExecutor(
            llm=_BlockingLlm(started),
            stage_model_timeout_seconds=1,
            max_elapsed_seconds=0.01,
        ).run(
            problem="契约测试问题",
            objective="验证全程超时归因",
            plan=_plan(spec),
            spec=spec,
            event_sink=lambda event, fields: events.append((event, fields)),
        )

        assert started.is_set()
        assert result.artifact.partial is True
        assert result.artifact.stop_reason == "deep_analysis_time_budget_exhausted"
        stage_errors = [fields for event, fields in events if event == "stage.error"]
        assert stage_errors[-1]["reason"] == "deep_analysis_time_budget_exhausted"
        assert stage_errors[-1]["error_summary"] == "深度分析总时间预算已耗尽"

    asyncio.run(scenario())
