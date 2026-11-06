"""大模型调用的重试与退避。

上游给出的失败分两类：

- **瞬时**：429（限流 / 容量拒绝，例如 OpenCode 的 ``ttft_admission_refused``）、
  5xx、连接中断、读超时。请求本身没错，等一会儿重发就好。
- **确定性**：400 / 401 / 402 / 403 / 404 / 422。凭据、余额、模型名、参数的问题，
  重试只会把同一个错误拖得更长，还多花 token。

两条硬约束：

1. **只重试「一个 chunk 都还没吐出」的失败**。流式回答一旦已经显示给用户，重放会
   让同一段话出现两遍；这时候宁可如实报错。
2. **重试要让人看得见**。默认退避会安静地等十几秒，不说明就与「卡死」无法区分，
   所以每次重试都产出一条 ``RetryNotice``，由调用方转成流里的事件。

本模块不碰认证、不改客户端构造参数，只决定「要不要再试一次、等多久」。
"""

from __future__ import annotations

import asyncio
import random
import re
from dataclasses import dataclass
from contextlib import contextmanager, aclosing
from contextvars import ContextVar
from typing import Any, AsyncIterator, Awaitable, Callable, Iterable


# Trusted voice transport policy, not a tool/task budget. Ordinary chat keeps
# its existing retry behavior; accepted tools are outside this stream deadline.
_interactive_stream: ContextVar[bool] = ContextVar("interactive_llm_stream", default=False)
INTERACTIVE_CHUNK_TIMEOUT = 15.0


@contextmanager
def interactive_stream(enabled: bool = True):
    token = _interactive_stream.set(enabled)
    try:
        yield
    finally:
        _interactive_stream.reset(token)


async def _chunks(llm, messages):
    stream = llm.astream(messages)
    try:
        while True:
            try:
                if _interactive_stream.get():
                    async with asyncio.timeout(INTERACTIVE_CHUNK_TIMEOUT):
                        chunk = await anext(stream)
                else:
                    chunk = await anext(stream)
            except StopAsyncIteration:
                return
            yield chunk
    finally:
        close = getattr(stream, "aclose", None)
        if close is not None:
            await close()

# 可以重发的上游状态码。
RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 529})

# 请求或凭据本身有问题，重发无意义。
NON_RETRYABLE_STATUS = frozenset({400, 401, 402, 403, 404, 405, 406, 410, 413, 415, 422})

# 上游把状态码藏进正文时（OpenCode 网关常见）靠这些标记识别瞬时故障。
_TRANSIENT_MARKERS = (
    "ttft_admission_refused",
    "at capacity",
    "overloaded",
    "rate limit",
    "rate_limit",
    "too many requests",
    "timed out",
    "timeout",
    "temporarily unavailable",
    "service unavailable",
    "connection reset",
    "connection aborted",
    "connection refused",
    "remote end closed",
    "try again",
    "try_again",
    "retry shortly",
)

# 这些异常类名来自 openai / httpx / anthropic SDK，拿到类名即可判断，
# 免得为了 isinstance 把各 SDK 都导入一遍。
_TRANSIENT_CLASS_NAMES = (
    "APITimeoutError",
    "APIConnectionError",
    "InternalServerError",
    "ReadTimeout",
    "WriteTimeout",
    "ConnectTimeout",
    "PoolTimeout",
    "ConnectError",
    "ReadError",
    "RemoteProtocolError",
    "ServerDisconnectedError",
)

_RETRY_AFTER_PATTERNS = (
    re.compile(r"retry[- ]after[:\s=]+(\d+(?:\.\d+)?)", re.IGNORECASE),
    re.compile(r"retry shortly \(after (\d+(?:\.\d+)?)\s*s", re.IGNORECASE),
    re.compile(r"after (\d+(?:\.\d+)?)\s*seconds", re.IGNORECASE),
)


@dataclass(frozen=True)
class RetryNotice:
    """一次即将发生的重试。``attempt`` 是**下一次**尝试的序号（2 表示第一次重试）。"""

    attempt: int
    max_attempts: int
    delay: float
    error: str
    status: int | None = None

    def describe(self) -> str:
        reason = self.error.strip().splitlines()[0] if self.error.strip() else "未知错误"
        if len(reason) > 160:
            reason = reason[:159] + "…"
        return (
            f"模型调用失败，{self.delay:.0f} 秒后重试"
            f"（第 {self.attempt}/{self.max_attempts} 次）：{reason}"
        )


def _status_of(exc: BaseException | None) -> int | None:
    """从异常对象里挖出 HTTP 状态码（属性或 SDK 的 ``response``）。"""
    if exc is None:
        return None
    for attr in ("status_code", "http_status", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int):
        return value
    return None


def _exception_chain(exc: BaseException | None, depth: int = 4) -> Iterable[BaseException]:
    """沿 ``__cause__`` / ``__context__`` 展开，langchain 常把真正的 SDK 错误包一层。"""
    seen: set[int] = set()
    current = exc
    for _ in range(depth):
        if current is None or id(current) in seen:
            return
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _first_status(exc: BaseException) -> int | None:
    for item in _exception_chain(exc):
        status = _status_of(item)
        if status is not None:
            return status
    return None


def _message_text(exc: BaseException) -> str:
    parts = []
    for item in _exception_chain(exc):
        text = str(item).strip()
        if text:
            parts.append(text)
    return " ".join(parts).lower()


def is_retryable_error(exc: BaseException) -> bool:
    """这个失败值得再试一次吗？（判断顺序：状态码 → 超时/连接类 → 正文标记）"""
    if isinstance(exc, asyncio.CancelledError):
        return False
    status = _first_status(exc)
    if status is not None:
        if status in RETRYABLE_STATUS:
            return True
        if status in NON_RETRYABLE_STATUS:
            return False
        if 500 <= status < 600:
            return True

    for item in _exception_chain(exc):
        if isinstance(item, (asyncio.TimeoutError, TimeoutError, ConnectionError)):
            return True
        if type(item).__name__ in _TRANSIENT_CLASS_NAMES:
            return True

    text = _message_text(exc)
    if not text:
        return False
    return any(marker in text for marker in _TRANSIENT_MARKERS)


def retry_after_seconds(exc: BaseException) -> float | None:
    """上游明确要求的等待时长（``Retry-After`` 头或正文里的「after N s」）。"""
    for item in _exception_chain(exc):
        raw = getattr(item, "retry_after", None)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw >= 0:
            return float(raw)
        headers = getattr(getattr(item, "response", None), "headers", None)
        if headers is not None:
            try:
                raw_header = headers.get("retry-after") or headers.get("Retry-After")
            except Exception:  # noqa: BLE001 - 非映射型 headers 直接跳过
                raw_header = None
            if raw_header is not None:
                try:
                    return max(0.0, float(str(raw_header).strip()))
                except (TypeError, ValueError):
                    pass
    text = str(exc)
    for pattern in _RETRY_AFTER_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                return max(0.0, float(match.group(1)))
            except (TypeError, ValueError):
                continue
    return None


def retry_delay(
    attempt: int,
    *,
    base_delay: float = 1.0,
    max_delay: float = 20.0,
    retry_after: float | None = None,
    jitter: float | None = None,
) -> float:
    """第 ``attempt`` 次失败后的等待秒数：指数退避 + jitter，优先遵循 retry-after。

    ``jitter`` 传具体数值时按该值抖动（测试用），传 ``None`` 时随机。
    """
    cap = max(0.0, float(max_delay))
    if retry_after is not None and retry_after > 0:
        return min(float(retry_after), cap)
    exponent = max(0, int(attempt) - 1)
    if base_delay <= 0:
        return 0.0
    raw = float(base_delay) * (2 ** exponent)
    spread = raw * 0.25
    extra = random.uniform(0.0, spread) if jitter is None else max(0.0, float(jitter))
    return min(raw + extra, cap)


def _plan_delay(attempt: int, exc: BaseException, *, base_delay: float, max_delay: float) -> float:
    return retry_delay(
        attempt,
        base_delay=base_delay,
        max_delay=max_delay,
        retry_after=retry_after_seconds(exc),
    )


SleepFn = Callable[[float], Awaitable[Any]]


async def astream_with_retry(
    llm: Any,
    messages: Any,
    *,
    max_attempts: int = 4,
    base_delay: float = 1.0,
    max_delay: float = 20.0,
    sleep: SleepFn | None = None,
) -> AsyncIterator[tuple[str, Any]]:
    """``llm.astream`` 的可重试外壳。

    逐项产出 ``("chunk", chunk)``；决定重试时先产出 ``("retry", RetryNotice)``，
    等退避结束再开始下一次尝试。已经产出过 chunk 之后再失败一律直接抛出。
    """
    wait = sleep or asyncio.sleep
    attempts = max(1, int(max_attempts))
    if _interactive_stream.get():
        attempts = min(attempts, 2)
    attempt = 0
    while True:
        attempt += 1
        emitted = False
        try:
            async with aclosing(_chunks(llm, messages)) as stream:
                async for chunk in stream:
                    emitted = True
                    yield ("chunk", chunk)
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 分类后决定重试或上抛
            if emitted or attempt >= attempts or not is_retryable_error(exc):
                raise
            delay = _plan_delay(attempt, exc, base_delay=base_delay, max_delay=max_delay)
            yield (
                "retry",
                RetryNotice(
                    attempt=attempt + 1,
                    max_attempts=attempts,
                    delay=delay,
                    error=str(exc) or type(exc).__name__,
                    status=_first_status(exc),
                ),
            )
            if delay > 0:
                await wait(delay)


async def ainvoke_with_retry(
    llm: Any,
    messages: Any,
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 12.0,
    sleep: SleepFn | None = None,
    on_retry: Callable[[RetryNotice], None] | None = None,
) -> Any:
    """非流式调用的可重试外壳（压缩、审核等后台用途）。

    非流式没有「半个回答」问题，但重放仍可能重复计费，所以默认只给 3 次。
    """
    wait = sleep or asyncio.sleep
    attempts = max(1, int(max_attempts))
    attempt = 0
    while True:
        attempt += 1
        try:
            return await llm.ainvoke(messages)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            if attempt >= attempts or not is_retryable_error(exc):
                raise
            delay = _plan_delay(attempt, exc, base_delay=base_delay, max_delay=max_delay)
            if on_retry is not None:
                try:
                    on_retry(
                        RetryNotice(
                            attempt=attempt + 1,
                            max_attempts=attempts,
                            delay=delay,
                            error=str(exc),
                            status=_first_status(exc),
                        )
                    )
                except Exception:  # noqa: BLE001 - 回调不能影响重试本身
                    pass
            if delay > 0:
                await wait(delay)
