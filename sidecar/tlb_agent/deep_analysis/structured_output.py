from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Callable, Generic, TypeVar

from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
EventSink = Callable[[str, dict[str, Any]], None]


@dataclass
class StructuredOutputCapabilities:
    """Request-scoped Provider capability memory shared by one analysis run."""

    function_calling: bool | None = None


@dataclass(frozen=True)
class StructuredOutputResult(Generic[T]):
    value: T
    model_calls: int
    provider_attempts: int
    mode: str


class StructuredOutputError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        model_calls: int,
        provider_attempts: int = 0,
        retryable: bool,
    ) -> None:
        super().__init__(message)
        self.model_calls = model_calls
        self.provider_attempts = provider_attempts
        self.retryable = retryable


def _response_text(response: Any) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                text = getattr(item, "text", None)
                parts.append(str(text if text is not None else item))
        return "".join(parts)
    return str(content or "")


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()

    # 1. 优先正则匹配包含在 ```json ... ``` 或 ``` ... ``` 围栏中的 JSON 对象
    markdown_json_match = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cleaned, re.IGNORECASE)
    if markdown_json_match:
        json_str = markdown_json_match.group(1).strip()
        try:
            val = json.loads(json_str)
            if isinstance(val, dict):
                return val
        except json.JSONDecodeError:
            pass

    # 2. 寻找最外层以 '{' 开始、以 '}' 结束的大括号代码块（过滤思考过程与前置文本）
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = cleaned[first_brace : last_brace + 1]
        try:
            val = json.loads(candidate)
            if isinstance(val, dict):
                return val
        except json.JSONDecodeError:
            pass

    # 3. 兜底方案：逐位置尝试 raw_decode
    decoder = json.JSONDecoder()
    for index, character in enumerate(cleaned):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(cleaned[index:])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            continue

    raise ValueError("模型未返回可解析的 JSON object")


def _coerce_schema(value: Any, schema: type[T]) -> T:
    if isinstance(value, schema):
        return value
    if isinstance(value, dict):
        return schema.model_validate(value)
    return schema.model_validate(_extract_json_object(_response_text(value)))


def _extract_schema_tool_call(message: Any, schema: type[T]) -> T:
    """Pull the schema's own tool call out of a bind_tools() response.

    tool_choice is intentionally left as "auto" (never forced) because some
    providers reject a forced tool_choice outright, e.g. DeepSeek thinking
    mode returns HTTP 400 for tool_choice="required"/"any"/a specific
    function while "auto" works normally.
    """
    tool_calls = getattr(message, "tool_calls", None) or []
    for call_ in tool_calls:
        name = call_.get("name") if isinstance(call_, dict) else getattr(call_, "name", None)
        if name == schema.__name__:
            args = call_.get("args") if isinstance(call_, dict) else getattr(call_, "args", None)
            return schema.model_validate(args or {})
    raise ValueError(f"模型未调用预期的结构化输出工具 {schema.__name__}")


def _is_non_fallback_error(exc: Exception) -> bool:
    text = str(exc).lower()
    hard_failure_markers = (
        "401",
        "403",
        "429",
        "authentication",
        "unauthorized",
        "forbidden",
        "api key",
        "rate limit",
        "insufficient quota",
    )
    return any(marker in text for marker in hard_failure_markers)


def _is_capability_unsupported_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return False
    text = str(exc).lower()
    markers = (
        "tool_choice",
        "tool",
        "function",
        "response_format",
        "schema",
        "thinking mode",
        "reasoning",
        "not supported",
        "not allowed",
        "unsupported",
        "unavailable",
        "invalid argument",
        "invalid_request_error",
        "400",
    )
    return any(marker in text for marker in markers)


def _error_message(exc: Exception) -> str:
    if isinstance(exc, StructuredInvocationTimeout):
        return f"structured output timeout ({exc.kind})"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "structured output timeout"
    return str(exc) or exc.__class__.__name__


def _json_instruction(schema: type[BaseModel]) -> str:
    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    return (
        "请只返回一个 JSON object，不要使用 Markdown 代码围栏，不要添加解释文字。"
        "输出必须符合下面的 JSON Schema；无法确认的内容使用 schema 允许的空值或空列表，"
        "不要虚构字段。\nJSON Schema:\n"
        f"{schema_json}"
    )


def _emit_event(
    event_sink: EventSink | None,
    event: str,
    context: dict[str, Any],
    **fields: Any,
) -> None:
    if event_sink is None:
        return
    try:
        event_sink(event, {**context, **fields})
    except Exception:
        # Diagnostics must not change provider fallback behavior.
        pass


def _emit_thought(
    event_sink: EventSink | None,
    context: dict[str, Any],
    text: str,
) -> None:
    if not text:
        return
    event = "planner.thought" if context.get("operation") == "planner" else "stage.thought"
    _emit_event(event_sink, event, context, content=text)


_DEFAULT_CHUNK_IDLE_TIMEOUT_SECONDS = 35.0


class StructuredInvocationTimeout(TimeoutError):
    def __init__(self, kind):
        self.kind = kind
        super().__init__(f'structured output timeout ({kind})')


async def _stream_with_idle_timeout(
    stream: Any,
    idle_timeout: float,
) -> AsyncGenerator[Any, None]:
    """Yield items from an async stream, raising asyncio.TimeoutError if idle for too long."""
    aiter = stream.__aiter__()
    while True:
        idle = asyncio.timeout(idle_timeout)
        try:
            async with idle:
                item = await aiter.__anext__()
        except StopAsyncIteration:
            break
        except asyncio.TimeoutError as exc:
            if idle.expired():
                raise StructuredInvocationTimeout('idle') from exc
            raise
        yield item


async def invoke_bound_with_thought(
    bound: Any,
    messages: list[Any],
    *,
    timeout_seconds: float | None,
    on_thought: Callable[[str], None] | None = None,
    chunk_idle_timeout: float = _DEFAULT_CHUNK_IDLE_TIMEOUT_SECONDS,
    on_activity: Callable[[], None] | None = None,
    on_progress: Callable[[dict], None] | None = None,
) -> Any:
    """Invoke a chat model, streaming thought deltas when astream is available.

    Fake test doubles that only implement ainvoke keep working. Live providers
    with thinking/reasoner modes stream reasoning_content through the same
    splitter the parent ReAct loop already uses.

    Includes a chunk-level idle timeout watchdog and automatic non-streaming fallback
    if streaming stalls or times out while sufficient budget remains.
    """
    start_time = time.monotonic()
    last_report = start_time
    stats = {'stream_chunks': 0, 'text_chars': 0, 'reasoning_chars': 0, 'tool_argument_chars': 0,
             'last_activity_ms': None, 'last_content_ms': None, 'transport_fallbacks': 0, 'phase': 'invoke',
             'provider_input_tokens': None, 'provider_output_tokens': None}

    def report(*, outcome=None):
        nonlocal last_report
        now = time.monotonic()
        if on_progress and (outcome is not None or now-last_report >= 5):
            elapsed = (now-start_time)*1000
            try:
                on_progress({**stats, 'duration_ms': round(elapsed,1), 'outcome': outcome or 'running',
                    'idle_ms': round(elapsed-(stats['last_activity_ms'] or 0),1)})
            except Exception:
                pass  # Diagnostics cannot change invocation/cancellation outcomes.
            last_report = now

    async def _run() -> Any:
        astream = getattr(bound, "astream", None)
        if astream is None:
            return await bound.ainvoke(messages)

        from tlb_agent.agents.research_agent import _astream_message_with_thought
        stats['phase'] = 'stream'

        pending: list[str] = []
        message = None

        def flush() -> None:
            if on_thought and pending:
                on_thought("".join(pending))
                pending.clear()

        effective_idle = chunk_idle_timeout
        if timeout_seconds is not None:
            effective_idle = min(chunk_idle_timeout, timeout_seconds)

        try:
            stream = _astream_message_with_thought(bound, messages, emit_activity=True)
            activity_reported = False
            async for event in _stream_with_idle_timeout(stream, effective_idle):
                if event['type'] == '__activity__':
                    stats['stream_chunks'] += 1
                    stats['last_activity_ms'] = round((time.monotonic()-start_time)*1000,1)
                    for key in ('text_chars','reasoning_chars','tool_argument_chars'):
                        stats[key] += event.get(key, 0)
                    if any(event.get(k) for k in ('text_chars','reasoning_chars','tool_argument_chars')):
                        stats['last_content_ms'] = stats['last_activity_ms']
                    if not activity_reported:
                        activity_reported = True
                        if on_activity:
                            on_activity()
                    report()
                if event["type"] == "thought":
                    text = str(event.get("content") or "")
                    if text:
                        pending.append(text)
                        flush()
                elif event["type"] == "__message__":
                    message = event["message"]
        except asyncio.CancelledError:
            flush()
            raise
        except (asyncio.TimeoutError, Exception) as stream_err:
            flush()
            elapsed = time.monotonic() - start_time
            remaining = (timeout_seconds - elapsed) if timeout_seconds is not None else None
            # Only attempt non-streaming fallback if at least 15s remain and bound supports ainvoke
            if (remaining is None or remaining >= 15.0) and hasattr(bound, "ainvoke"):
                stats['transport_fallbacks'] += 1
                stats['phase'] = 'invoke_fallback'
                logger.warning(
                    "invoke_bound_with_thought: stream stalled or failed (%s: %s). "
                    "Attempting non-streaming ainvoke fallback (remaining: %ss)...",
                    type(stream_err).__name__,
                    stream_err,
                    round(remaining, 1) if remaining else "inf",
                )
                try:
                    if remaining is not None:
                        fallback_msg = await asyncio.wait_for(bound.ainvoke(messages), timeout=remaining)
                    else:
                        fallback_msg = await bound.ainvoke(messages)
                    if fallback_msg is not None:
                        reasoning = (
                            getattr(fallback_msg, "additional_kwargs", {}).get("reasoning_content")
                            or ""
                        )
                        if reasoning and on_thought:
                            on_thought(f"\n[流式中断，已自动转非流式完成]\n{reasoning}")
                        return fallback_msg
                except Exception as fb_err:
                    logger.warning("invoke_bound_with_thought: non-streaming fallback also failed: %s", fb_err)
                    raise fb_err from stream_err
            raise
        finally:
            flush()
        return message if message is not None else AIMessage(content="")

    outcome = 'error'
    deadline = asyncio.timeout(timeout_seconds)
    try:
        async with deadline:
            result = await _run()
        from tlb_agent.core.context_usage import usage_metadata
        input_tokens, output_tokens, _ = usage_metadata(result)
        stats.update(provider_input_tokens=input_tokens, provider_output_tokens=output_tokens)
        outcome = 'completed'
        return result
    except StructuredInvocationTimeout as exc:
        outcome = 'timeout_' + exc.kind
        raise
    except asyncio.TimeoutError as exc:
        kind = 'overall' if deadline.expired() else 'provider'
        outcome = 'timeout_' + kind
        raise StructuredInvocationTimeout(kind) from exc
    except asyncio.CancelledError:
        outcome = 'cancelled'
        raise
    finally:
        report(outcome=outcome)


async def invoke_structured_compat(
    llm: Any,
    schema: type[T],
    messages: list[Any],
    *,
    max_model_calls: int = 2,
    timeout_seconds: float | None = None,
    event_sink: EventSink | None = None,
    event_context: dict[str, Any] | None = None,
    capabilities: StructuredOutputCapabilities | None = None,
) -> StructuredOutputResult[T]:
    """Provider-neutral structured output with a bounded plain-JSON fallback.

    Native tool calling with tool_choice="auto" is the broadest shared
    capability across current OpenAI, Anthropic, DeepSeek and OpenAI-compatible
    chat models -- including thinking/reasoner modes that reject a forced
    tool_choice. Providers that reject tool calling entirely fall back to an
    ordinary completion plus local JSON/Pydantic validation.
    """

    context = {
        "schema": schema.__name__,
        **(event_context or {}),
    }
    if max_model_calls < 1:
        _emit_event(
            event_sink,
            "budget.exhausted",
            context,
            remaining_model_calls=0,
        )
        raise StructuredOutputError(
            "没有剩余模型调用预算",
            model_calls=0,
            retryable=False,
        )

    runtime_capabilities = capabilities or StructuredOutputCapabilities()
    deadline = time.monotonic() + timeout_seconds if timeout_seconds is not None else None

    def remaining_timeout():
        return max(0.0, deadline - time.monotonic()) if deadline is not None else None

    calls = 0
    provider_attempts = 0
    last_error: Exception | None = None

    if runtime_capabilities.function_calling is False:
        _emit_event(
            event_sink,
            "capability.cached_skip",
            context,
            mode="function_calling",
            reason="provider_capability_unsupported",
        )
    else:
        native_started = time.monotonic()
        native_call_counted = False
        timeout_fields = (
            {"timeout_seconds": round(remaining_timeout(), 3)}
            if timeout_seconds is not None
            else {}
        )
        _emit_event(
            event_sink,
            "llm.attempt.start",
            context,
            mode="function_calling",
            attempt=1,
            remaining_model_calls=max_model_calls,
            **timeout_fields,
        )
        try:
            bound = llm.bind_tools([schema], tool_choice="auto")
            provider_attempts += 1
            native = await invoke_bound_with_thought(
                bound,
                messages,
                timeout_seconds=remaining_timeout(),
                on_thought=lambda text: _emit_thought(event_sink, context, text),
                on_activity=lambda: _emit_event(event_sink, 'llm.first_activity', context, mode='function_calling',
                    attempt=1, duration_ms=round((time.monotonic()-native_started)*1000, 1)),
                on_progress=lambda fields: _emit_event(event_sink, 'llm.stream.progress', context,
                    mode='function_calling', attempt=1, **fields),
            )
            calls += 1
            native_call_counted = True
            value = _extract_schema_tool_call(native, schema)
            runtime_capabilities.function_calling = True
            _emit_event(
                event_sink,
                "llm.attempt.done",
                context,
                mode="function_calling",
                attempt=1,
                duration_ms=round((time.monotonic() - native_started) * 1000, 1),
                model_calls_used=calls,
                provider_attempts=provider_attempts,
                response_chars=len(_response_text(native)),
            )
            return StructuredOutputResult(
                value=value,
                model_calls=calls,
                provider_attempts=provider_attempts,
                mode="function_calling",
            )
        except asyncio.CancelledError:
            _emit_event(
                event_sink,
                "llm.attempt.cancelled",
                context,
                mode="function_calling",
                attempt=1,
                duration_ms=round((time.monotonic() - native_started) * 1000, 1),
                provider_attempts=provider_attempts,
            )
            raise
        except Exception as exc:
            last_error = exc
            capability_unsupported = _is_capability_unsupported_error(exc)
            if capability_unsupported:
                runtime_capabilities.function_calling = False
            elif not native_call_counted:
                calls += 1
            _emit_event(
                event_sink,
                "llm.attempt.error",
                context,
                mode="function_calling",
                attempt=1,
                duration_ms=round((time.monotonic() - native_started) * 1000, 1),
                error_type=exc.__class__.__name__,
                error_summary=_error_message(exc),
                capability_unsupported=capability_unsupported,
                model_calls_used=calls,
                provider_attempts=provider_attempts,
            )
            if _is_non_fallback_error(exc):
                raise StructuredOutputError(
                    _error_message(exc),
                    model_calls=calls,
                    provider_attempts=provider_attempts,
                    retryable=False,
                ) from exc
            if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
                raise StructuredOutputError(_error_message(exc), model_calls=calls,
                    provider_attempts=provider_attempts, retryable=True) from exc

    if calls >= max_model_calls:
        _emit_event(
            event_sink,
            "fallback.skipped",
            context,
            reason="model_call_budget_exhausted",
            model_calls_used=calls,
        )
        raise StructuredOutputError(
            str(last_error or "structured output failed"),
            model_calls=calls,
            provider_attempts=provider_attempts,
            retryable=True,
        ) from last_error

    _emit_event(
        event_sink,
        "fallback.triggered",
        context,
        from_mode="function_calling",
        to_mode="prompted_json",
        reason_type=last_error.__class__.__name__ if last_error else "cached_capability",
        reason_summary=_error_message(last_error) if last_error else "function_calling_unsupported",
        remaining_model_calls=max_model_calls - calls,
    )

    while calls < max_model_calls:
        raw_started = time.monotonic()
        timeout_fields = (
            {"timeout_seconds": round(remaining_timeout(), 3)}
            if timeout_seconds is not None
            else {}
        )
        _emit_event(
            event_sink,
            "llm.attempt.start",
            context,
            mode="prompted_json",
            attempt=provider_attempts + 1,
            remaining_model_calls=max_model_calls - calls,
            **timeout_fields,
        )
        try:
            provider_attempts += 1
            calls += 1
            raw = await invoke_bound_with_thought(
                llm,
                list(messages) + [HumanMessage(content=_json_instruction(schema))],
                timeout_seconds=remaining_timeout(),
                on_thought=lambda text: _emit_thought(event_sink, context, text),
                on_activity=lambda: _emit_event(event_sink, 'llm.first_activity', context, mode='prompted_json',
                    attempt=provider_attempts, duration_ms=round((time.monotonic()-raw_started)*1000, 1)),
                on_progress=lambda fields: _emit_event(event_sink, 'llm.stream.progress', context,
                    mode='prompted_json', attempt=provider_attempts, **fields),
            )
            value = _coerce_schema(raw, schema)
            _emit_event(
                event_sink,
                "llm.attempt.done",
                context,
                mode="prompted_json",
                attempt=provider_attempts,
                duration_ms=round((time.monotonic() - raw_started) * 1000, 1),
                model_calls_used=calls,
                provider_attempts=provider_attempts,
                response_chars=len(_response_text(raw)),
            )
            return StructuredOutputResult(
                value=value,
                model_calls=calls,
                provider_attempts=provider_attempts,
                mode="prompted_json",
            )
        except asyncio.CancelledError:
            _emit_event(
                event_sink,
                "llm.attempt.cancelled",
                context,
                mode="prompted_json",
                attempt=provider_attempts,
                duration_ms=round((time.monotonic() - raw_started) * 1000, 1),
                model_calls_used=calls,
                provider_attempts=provider_attempts,
            )
            raise
        except Exception as exc:
            last_error = exc
            _emit_event(
                event_sink,
                "llm.attempt.error",
                context,
                mode="prompted_json",
                attempt=provider_attempts,
                duration_ms=round((time.monotonic() - raw_started) * 1000, 1),
                error_type=exc.__class__.__name__,
                error_summary=_error_message(exc),
                model_calls_used=calls,
                provider_attempts=provider_attempts,
            )
            if _is_non_fallback_error(exc):
                raise StructuredOutputError(
                    _error_message(exc),
                    model_calls=calls,
                    provider_attempts=provider_attempts,
                    retryable=False,
                ) from exc
            if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
                raise StructuredOutputError(_error_message(exc), model_calls=calls,
                    provider_attempts=provider_attempts, retryable=True) from exc

    raise StructuredOutputError(
        _error_message(last_error or ValueError("模型未返回可解析的 JSON object")),
        model_calls=calls,
        provider_attempts=provider_attempts,
        retryable=True,
    ) from last_error
