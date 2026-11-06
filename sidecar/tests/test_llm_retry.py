import asyncio

import pytest

from tlb_agent.core import llm_retry as retry_module

from tlb_agent.core.llm_retry import (
    RetryNotice,
    ainvoke_with_retry,
    astream_with_retry,
    is_retryable_error,
    retry_after_seconds,
    retry_delay,
)


class ApiError(Exception):
    def __init__(self, status: int | None = None, message: str = "boom") -> None:
        super().__init__(message)
        if status is not None:
            self.status_code = status


class FlakyLLM:
    """前 ``failures`` 次调用抛错，之后正常吐 chunks。"""

    def __init__(self, failures: int, error: BaseException, chunks=("ok",)) -> None:
        self.failures = failures
        self.error = error
        self.chunks = chunks
        self.calls = 0

    async def astream(self, messages):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        for chunk in self.chunks:
            yield chunk

    async def ainvoke(self, messages):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        return "answer"


def collect_stream(llm, **kwargs):
    """跑完一次可重试流，返回 (事件列表, 记录的退避秒数)。"""
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    async def run():
        events = []
        async for kind, payload in astream_with_retry(llm, [], sleep=fake_sleep, **kwargs):
            events.append((kind, payload))
        return events

    return asyncio.run(run()), delays


# ── 错误分类 ──────────────────────────────────────────────────


def test_transient_failures_are_retryable():
    assert is_retryable_error(ApiError(429)) is True
    assert is_retryable_error(ApiError(500)) is True
    assert is_retryable_error(ApiError(503)) is True
    assert is_retryable_error(ApiError(529)) is True
    assert is_retryable_error(ApiError(599)) is True
    assert is_retryable_error(asyncio.TimeoutError()) is True
    assert is_retryable_error(ConnectionResetError("peer reset")) is True


def test_request_and_credential_failures_are_not_retryable():
    for status in (400, 401, 402, 403, 404, 422):
        assert is_retryable_error(ApiError(status)) is False, status
    assert is_retryable_error(ValueError("bad argument")) is False


def test_upstream_capacity_marker_is_retryable_even_without_status():
    exc = ApiError(None, "Upstream request failed: [ttft_admission_refused] the cell is at capacity")
    assert is_retryable_error(exc) is True


def test_cancellation_is_never_retried():
    assert is_retryable_error(asyncio.CancelledError()) is False


def test_interactive_stalled_sdk_is_closed_and_does_not_hide_minutes_of_retries(monkeypatch):
    monkeypatch.setattr(retry_module, "INTERACTIVE_CHUNK_TIMEOUT", .01)
    calls, closed, notices = [], [], []
    class HangingSDK:
        async def astream(self, messages):
            calls.append(1)
            try:
                await asyncio.Event().wait()  # SDK internal retries/first frame never return.
                yield "unreachable"
            finally:
                closed.append(1)
    async def exercise():
        with retry_module.interactive_stream():
            with pytest.raises(TimeoutError):
                async for kind, payload in astream_with_retry(HangingSDK(), [], base_delay=0):
                    if kind == "retry":
                        notices.append(payload)
    asyncio.run(exercise())
    assert len(calls) == len(closed) == 2
    assert len(notices) == 1 and notices[0].max_attempts == 2
    assert notices[0].error == "TimeoutError"


def test_interactive_idle_timeout_after_a_chunk_never_replays_partial_answer(monkeypatch):
    monkeypatch.setattr(retry_module, "INTERACTIVE_CHUNK_TIMEOUT", .01)
    calls, chunks, closed = [], [], []
    class Partial:
        async def astream(self, messages):
            calls.append(1)
            try:
                yield "first"
                await asyncio.Event().wait()
            finally:
                closed.append(1)
    async def exercise():
        with retry_module.interactive_stream():
            with pytest.raises(TimeoutError):
                async for kind, payload in astream_with_retry(Partial(), []):
                    assert kind == "chunk"
                    chunks.append(payload)
    asyncio.run(exercise())
    assert calls == closed == [1] and chunks == ["first"]


def test_wrapped_error_is_classified_by_its_cause():
    try:
        try:
            raise ApiError(503, "upstream unavailable")
        except Exception as inner:  # noqa: BLE001
            raise RuntimeError("failed to call model") from inner
    except RuntimeError as wrapped:
        assert is_retryable_error(wrapped) is True


# ── 退避与 retry-after ────────────────────────────────────────


def test_delay_grows_exponentially_and_respects_cap():
    assert retry_delay(1, base_delay=1.0, max_delay=20.0, jitter=0.0) == 1.0
    assert retry_delay(2, base_delay=1.0, max_delay=20.0, jitter=0.0) == 2.0
    assert retry_delay(3, base_delay=1.0, max_delay=20.0, jitter=0.0) == 4.0
    assert retry_delay(9, base_delay=1.0, max_delay=20.0, jitter=0.0) == 20.0


def test_retry_after_overrides_exponential_backoff():
    assert retry_delay(1, base_delay=1.0, max_delay=20.0, retry_after=19.0, jitter=0.0) == 19.0
    # 上游要的等待超过上限时仍按上限来，别把一轮对话挂太久。
    assert retry_delay(1, base_delay=1.0, max_delay=20.0, retry_after=600.0, jitter=0.0) == 20.0


def test_retry_after_is_read_from_text_headers_and_attribute():
    text = (
        "Error code: 429 - {'error': {'message': 'Upstream request failed: "
        "[ttft_admission_refused] the cell is at capacity; retry shortly (after 19 s)'}}"
    )
    assert retry_after_seconds(ApiError(429, text)) == 19.0

    class WithHeaders(Exception):
        def __init__(self) -> None:
            super().__init__("slow down")
            self.response = type("R", (), {"headers": {"retry-after": "7"}})()

    assert retry_after_seconds(WithHeaders()) == 7.0

    class WithAttr(Exception):
        retry_after = 3.5

    assert retry_after_seconds(WithAttr()) == 3.5
    assert retry_after_seconds(ApiError(500, "no hint here")) is None


# ── 流式重试 ──────────────────────────────────────────────────


def test_retries_before_first_chunk_then_succeeds():
    llm = FlakyLLM(2, ApiError(429, "rate limit exceeded"), chunks=("a", "b"))
    events, delays = collect_stream(llm, max_attempts=3, base_delay=1.0, max_delay=20.0)

    notices = [payload for kind, payload in events if kind == "retry"]
    chunks = [payload for kind, payload in events if kind == "chunk"]
    assert chunks == ["a", "b"]
    assert [notice.attempt for notice in notices] == [2, 3]
    assert all(isinstance(notice, RetryNotice) for notice in notices)
    assert notices[0].max_attempts == 3
    assert notices[0].status == 429
    assert llm.calls == 3
    # 退避是 1s、2s（jitter 随机，下限不高于 base*1.25）
    assert delays[0] == pytest.approx(1.0, abs=0.25)
    assert delays[1] == pytest.approx(2.0, abs=0.5)


def test_does_not_replay_after_content_was_emitted():
    class PartialLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def astream(self, messages):
            self.calls += 1
            yield "half"
            raise ApiError(503, "upstream reset")

    llm = PartialLLM()
    with pytest.raises(ApiError):
        collect_stream(llm, max_attempts=3)
    # 已经吐过内容，宁可报错也不重放（否则用户会看到重复段落）
    assert llm.calls == 1


def test_exhausted_attempts_raise_original_error():
    llm = FlakyLLM(5, ApiError(429, "still throttled"))
    with pytest.raises(ApiError) as excinfo:
        collect_stream(llm, max_attempts=3)
    assert getattr(excinfo.value, "status_code", None) == 429
    assert llm.calls == 3


def test_non_retryable_error_fails_fast():
    llm = FlakyLLM(5, ApiError(401, "invalid api key"))
    with pytest.raises(ApiError):
        collect_stream(llm, max_attempts=3)
    assert llm.calls == 1


def test_zero_delay_sleep_is_skipped(monkeypatch):
    llm = FlakyLLM(1, ApiError(429, "rate limit"), chunks=("only",))
    events, delays = collect_stream(llm, max_attempts=2, base_delay=0.0)
    assert [payload for kind, payload in events if kind == "chunk"] == ["only"]
    assert delays == []


# ── 非流式重试 ────────────────────────────────────────────────


def test_ainvoke_retries_and_reports_each_attempt():
    llm = FlakyLLM(2, ApiError(500, "server error"))
    notices: list[RetryNotice] = []

    async def run():
        async def fake_sleep(_delay: float) -> None:
            return None

        return await ainvoke_with_retry(
            llm, [], max_attempts=3, sleep=fake_sleep, on_retry=notices.append
        )

    assert asyncio.run(run()) == "answer"
    assert [notice.attempt for notice in notices] == [2, 3]
    assert llm.calls == 3


def test_ainvoke_does_not_retry_auth_errors():
    llm = FlakyLLM(3, ApiError(403, "forbidden"))

    async def run():
        async def fake_sleep(_delay: float) -> None:
            return None

        return await ainvoke_with_retry(llm, [], max_attempts=3, sleep=fake_sleep)

    with pytest.raises(ApiError):
        asyncio.run(run())
    assert llm.calls == 1


def test_notice_text_names_the_attempt_and_reason():
    notice = RetryNotice(attempt=2, max_attempts=4, delay=3.0, error="rate limit\nstack", status=429)
    text = notice.describe()
    assert "3 秒后重试" in text
    assert "第 2/4 次" in text
    assert "rate limit" in text
    # 多行错误只取第一行，避免把堆栈糊到对话里
    assert "stack" not in text
