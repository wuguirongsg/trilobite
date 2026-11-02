import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from tlb_agent.deep_analysis.structured_output import (
    StructuredOutputCapabilities,
    StructuredOutputError,
    invoke_structured_compat,
)


class _Answer(BaseModel):
    summary: str = Field(min_length=1)
    assumptions: list[str]


class _BoundTools:
    def __init__(self, outcome) -> None:
        self.outcome = outcome

    async def ainvoke(self, _messages):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class _CompatLlm:
    """Fake chat model exercising the two code paths invoke_structured_compat uses:
    bind_tools(..., tool_choice="auto") for the native attempt, and plain ainvoke()
    for the prompted-JSON fallback."""

    def __init__(self, native, raw=None) -> None:
        self.native = native
        self.raw = raw
        self.bind_tools_calls: list[tuple] = []
        self.raw_messages = None

    def bind_tools(self, tools, **kwargs):
        self.bind_tools_calls.append((tools, kwargs))
        return _BoundTools(self.native)

    async def ainvoke(self, messages):
        self.raw_messages = messages
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw


def _tool_call_message(schema: type[BaseModel], args: dict) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": schema.__name__, "args": args, "id": "call_1"}],
    )


def test_native_tool_call_is_the_primary_path_and_never_forces_tool_choice() -> None:
    llm = _CompatLlm(_tool_call_message(_Answer, {"summary": "完成", "assumptions": []}))

    result = asyncio.run(
        invoke_structured_compat(
            llm,
            _Answer,
            [HumanMessage(content="分析")],
        )
    )

    assert result.value.summary == "完成"
    assert result.model_calls == 1
    assert result.mode == "function_calling"
    assert llm.raw_messages is None
    # tool_choice must stay "auto": some providers (e.g. DeepSeek thinking mode)
    # reject a forced tool_choice ("required"/"any"/a specific function) with 400.
    assert len(llm.bind_tools_calls) == 1
    _, kwargs = llm.bind_tools_calls[0]
    assert kwargs.get("tool_choice") == "auto"


def test_deepseek_response_format_error_falls_back_to_validated_json() -> None:
    error = RuntimeError(
        "Error code: 400 - {'error': {'message': "
        "'This response_format type is unavailable now', "
        "'type': 'invalid_request_error'}}"
    )
    llm = _CompatLlm(
        error,
        AIMessage(
            content='说明如下：\n```json\n{"summary":"已兼容","assumptions":[]}\n```'
        ),
    )
    events = []

    result = asyncio.run(
        invoke_structured_compat(
            llm,
            _Answer,
            [HumanMessage(content="分析")],
            event_sink=lambda event, fields: events.append((event, fields)),
            event_context={"operation": "stage", "stage_id": "dynamics"},
        )
    )

    assert result.value.summary == "已兼容"
    assert result.model_calls == 1
    assert result.provider_attempts == 2
    assert result.mode == "prompted_json"
    assert "JSON Schema" in llm.raw_messages[-1].content
    assert [event for event, _ in events] == [
        "llm.attempt.start",
        "llm.attempt.error",
        "fallback.triggered",
        "llm.attempt.start",
        "llm.attempt.done",
    ]
    assert events[1][1]["mode"] == "function_calling"
    assert events[3][1]["mode"] == "prompted_json"
    assert events[3][1]["stage_id"] == "dynamics"
    assert events[4][1]["duration_ms"] >= 0


def test_model_not_calling_the_tool_can_use_plain_json_fallback() -> None:
    llm = _CompatLlm(
        AIMessage(content="我先说明一下情况，暂不调用工具。", tool_calls=[]),
        AIMessage(content='{"summary":"修复完成","assumptions":["待验证"]}'),
    )

    result = asyncio.run(
        invoke_structured_compat(
            llm,
            _Answer,
            [HumanMessage(content="分析")],
        )
    )

    assert result.value.assumptions == ["待验证"]
    assert result.model_calls == 2


def test_authentication_failure_does_not_hide_itself_with_fallback() -> None:
    llm = _CompatLlm(RuntimeError("401 Unauthorized: invalid API key"))

    with pytest.raises(StructuredOutputError) as captured:
        asyncio.run(
            invoke_structured_compat(
                llm,
                _Answer,
                [HumanMessage(content="分析")],
            )
        )

    assert captured.value.model_calls == 1
    assert captured.value.retryable is False
    assert llm.raw_messages is None


def test_capability_probe_does_not_consume_logical_model_budget() -> None:
    llm = _CompatLlm(
        RuntimeError("response_format unavailable"),
        AIMessage(content='{"summary":"兼容成功","assumptions":[]}'),
    )

    result = asyncio.run(
        invoke_structured_compat(
            llm,
            _Answer,
            [HumanMessage(content="分析")],
            max_model_calls=1,
        )
    )

    assert result.model_calls == 1
    assert result.provider_attempts == 2
    assert llm.raw_messages is not None


def test_unsupported_tool_calling_is_cached_for_later_steps() -> None:
    capabilities = StructuredOutputCapabilities()
    first = _CompatLlm(
        RuntimeError("Thinking mode does not support this tool_choice"),
        AIMessage(content='{"summary":"第一次","assumptions":[]}'),
    )
    second = _CompatLlm(
        RuntimeError("should not be called"),
        AIMessage(content='{"summary":"第二次","assumptions":[]}'),
    )

    first_result = asyncio.run(
        invoke_structured_compat(
            first,
            _Answer,
            [HumanMessage(content="分析")],
            capabilities=capabilities,
        )
    )
    second_result = asyncio.run(
        invoke_structured_compat(
            second,
            _Answer,
            [HumanMessage(content="继续")],
            capabilities=capabilities,
        )
    )

    assert first_result.provider_attempts == 2
    assert second_result.provider_attempts == 1
    assert second.bind_tools_calls == []
    assert second_result.value.summary == "第二次"


def test_timeout_is_counted_once_and_does_not_poison_provider_capabilities() -> None:
    capabilities = StructuredOutputCapabilities()
    llm = _CompatLlm(asyncio.TimeoutError(), AIMessage(content='{"summary":"不能静默重试","assumptions":[]}'))
    with pytest.raises(StructuredOutputError) as captured:
        asyncio.run(invoke_structured_compat(llm, _Answer, [HumanMessage(content='分析')], capabilities=capabilities))
    assert captured.value.model_calls == 1 and captured.value.provider_attempts == 1
    assert captured.value.retryable
    assert capabilities.function_calling is None and llm.raw_messages is None


def test_native_and_json_fallback_share_one_total_deadline() -> None:
    class SlowNative:
        async def ainvoke(self, messages):
            await asyncio.sleep(0.06)
            return AIMessage(content='missing required schema tool')
    class Llm:
        def bind_tools(self, *_args, **_kwargs): return SlowNative()
        async def ainvoke(self, messages):
            await asyncio.sleep(0.06)
            return AIMessage(content='{"summary":"would only fit a second fresh deadline","assumptions":[]}')
    with pytest.raises(StructuredOutputError, match='timeout') as captured:
        asyncio.run(invoke_structured_compat(Llm(), _Answer, [], timeout_seconds=0.10))
    assert captured.value.model_calls == 2 and captured.value.provider_attempts == 2


def test_tool_argument_stream_activity_does_not_trigger_idle_fallback() -> None:
    from langchain_core.messages import AIMessageChunk
    from tlb_agent.deep_analysis.structured_output import invoke_bound_with_thought
    class ToolStream:
        async def astream(self, _messages):
            for index, text in enumerate(['{"summary":', '"ok",', '"assumptions":[]', '}']):
                await asyncio.sleep(0.015)
                yield AIMessageChunk(content='', tool_call_chunks=[{'name':'_Answer' if index == 0 else None,
                    'args':text,'id':'c' if index == 0 else None,'index':0}])
        async def ainvoke(self, _messages):
            raise AssertionError('active tool arguments are not a stalled stream')
    activities=[]
    result=asyncio.run(invoke_bound_with_thought(ToolStream(), [], timeout_seconds=1,
        chunk_idle_timeout=0.04, on_activity=lambda: activities.append(1)))
    assert result.tool_calls[0]['args']=={'summary':'ok','assumptions':[]}
    assert activities==[1]


def test_invoke_bound_with_thought_streams_reasoning_deltas() -> None:
    from langchain_core.messages import AIMessageChunk

    from tlb_agent.deep_analysis.structured_output import invoke_bound_with_thought

    class _StreamBound:
        async def astream(self, _messages):
            yield AIMessageChunk(content="", additional_kwargs={"reasoning_content": "先看系统边界"})
            yield AIMessageChunk(content="ok")

    thoughts: list[str] = []
    message = asyncio.run(
        invoke_bound_with_thought(
            _StreamBound(),
            [HumanMessage(content="分析")],
            timeout_seconds=2,
            on_thought=thoughts.append,
        )
    )

    assert "先看系统边界" in "".join(thoughts)
    assert getattr(message, "content", "") == "ok"


def test_invoke_bound_with_thought_stalled_stream_falls_back_to_ainvoke() -> None:
    from langchain_core.messages import AIMessage, AIMessageChunk

    from tlb_agent.deep_analysis.structured_output import invoke_bound_with_thought

    class _StalledStreamBound:
        def __init__(self):
            self.ainvoke_called = False

        async def astream(self, _messages):
            yield AIMessageChunk(content="", additional_kwargs={"reasoning_content": "分析中..."})
            # Simulate a network stall mid-stream
            await asyncio.sleep(10)
            yield AIMessageChunk(content="should_not_reach")

        async def ainvoke(self, _messages):
            self.ainvoke_called = True
            return AIMessage(content="from_ainvoke_fallback")

    bound = _StalledStreamBound()
    thoughts: list[str] = []
    message = asyncio.run(
        invoke_bound_with_thought(
            bound,
            [HumanMessage(content="分析")],
            timeout_seconds=30,
            chunk_idle_timeout=0.05,
            on_thought=thoughts.append,
        )
    )

    assert bound.ainvoke_called is True
    assert getattr(message, "content", "") == "from_ainvoke_fallback"
    assert "分析中..." in "".join(thoughts)


def test_invoke_bound_with_thought_stalled_stream_raises_when_budget_low() -> None:
    import pytest
    from langchain_core.messages import AIMessageChunk

    from tlb_agent.deep_analysis.structured_output import invoke_bound_with_thought

    class _StalledStreamBound:
        async def astream(self, _messages):
            await asyncio.sleep(10)
            yield AIMessageChunk(content="never")

        async def ainvoke(self, _messages):
            return AIMessage(content="should_not_call")

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(
            invoke_bound_with_thought(
                _StalledStreamBound(),
                [HumanMessage(content="分析")],
                timeout_seconds=2,  # Low budget (< 15s) skips fallback
                chunk_idle_timeout=0.05,
            )
        )

