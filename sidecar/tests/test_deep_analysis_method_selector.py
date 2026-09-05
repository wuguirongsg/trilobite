import asyncio

from langchain_core.messages import AIMessage

from inknote_agent.deep_analysis.method_registry import METHOD_REGISTRY
from inknote_agent.deep_analysis.method_selector import DeepAnalysisMethodSelector
from inknote_agent.deep_analysis.models import MethodSelectionOutput


class _BoundTools:
    def __init__(self, response: AIMessage) -> None:
        self.response = response

    async def ainvoke(self, _messages):
        return self.response


class _FakeLlm:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def bind_tools(self, _tools, **_kwargs):
        return _BoundTools(
            AIMessage(
                content="",
                tool_calls=[{
                    "name": MethodSelectionOutput.__name__,
                    "id": "select-method",
                    "args": self.payload,
                }],
            )
        )


def _selection(method: str, confidence: float = 0.9) -> dict:
    return {
        "should_run": True,
        "selected_method": method,
        "selection_reason": "任务特征与方法适配",
        "candidate_methods": ["systems_thinking", "first_principles"],
        "confidence": confidence,
    }


def test_router_selects_systems_thinking_for_dynamic_problem() -> None:
    selector = DeepAnalysisMethodSelector(METHOD_REGISTRY, _FakeLlm(_selection("systems_thinking")))

    result = asyncio.run(
        selector.select(problem="留存下降并伴随反馈回路和时间延迟", objective="分析长期副作用")
    )

    assert result.spec is not None
    assert result.spec.id == "systems_thinking"
    assert result.source.startswith("structured:")
    assert result.fallback_reason is None


def test_router_selects_first_principles_for_constraint_reconstruction() -> None:
    selector = DeepAnalysisMethodSelector(METHOD_REGISTRY, _FakeLlm(_selection("first_principles")))

    result = asyncio.run(
        selector.select(problem="在固定预算下从基础事实重构交付方案", objective="拆解假设并验证")
    )

    assert result.spec is not None
    assert result.spec.id == "first_principles"
    assert result.candidate_methods == ("systems_thinking", "first_principles")


def test_router_skips_simple_calculation_without_model_call() -> None:
    selector = DeepAnalysisMethodSelector(METHOD_REGISTRY)

    result = asyncio.run(selector.select(problem="计算 37 × 49，只给出结果。", objective="得到结果"))

    assert result.spec is None
    assert result.source == "deterministic_skip"


def test_low_confidence_and_invalid_structured_choice_use_deterministic_fallback() -> None:
    low_confidence = DeepAnalysisMethodSelector(
        METHOD_REGISTRY,
        _FakeLlm(_selection("first_principles", confidence=0.2)),
    )
    low = asyncio.run(low_confidence.select(problem="用户留存下降且有反馈回路", objective="分析"))
    assert low.spec is not None and low.spec.id == "systems_thinking"
    assert low.source == "deterministic_fallback"
    assert low.fallback_reason == "low_confidence:0.20"

    invalid = DeepAnalysisMethodSelector(
        METHOD_REGISTRY,
        _FakeLlm({**_selection("unknown"), "candidate_methods": ["unknown"]}),
    )
    recovered = asyncio.run(
        invalid.select(problem="固定预算下从基础事实重构方案", objective="分析")
    )
    assert recovered.spec is not None and recovered.spec.id == "first_principles"
    assert recovered.source == "deterministic_fallback"
    assert recovered.fallback_reason
