"""describe_llm_error：上游状态码 → 可执行提示（不改变原始错误文本）。"""

from __future__ import annotations

from tlb_agent.core.llm_errors import describe_llm_error


class _SDKError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class _Response:
    def __init__(self, status_code: int):
        self.status_code = status_code


class _WithResponse(Exception):
    def __init__(self, status_code: int):
        super().__init__("Error code: 401")
        self.response = _Response(status_code)


def test_opencode_500_points_at_key_expiry_and_console():
    raw = "Error code: 500"
    out = describe_llm_error(
        _SDKError(raw, 500),
        provider="opencode",
        base_url="https://opencode.ai/inference/go/openai/v1",
    )
    assert out.startswith(raw)
    assert "API Key" in out
    assert "https://opencode.ai/console" in out
    # 不能断言唯一根因：仍保留“上游服务异常”这一可能
    assert "上游服务异常" in out


def test_401_without_opencode_has_no_console_link():
    out = describe_llm_error(_SDKError("Error code: 401", 401), provider="deepseek")
    assert "认证失败" in out
    assert "opencode.ai/console" not in out


def test_401_opencode_includes_console_and_renewal_note():
    out = describe_llm_error(
        _SDKError("Error code: 401", 401), provider="opencode"
    )
    assert "opencode.ai/console" in out
    assert "重新登录" in out


def test_custom_provider_on_opencode_host_is_treated_as_opencode():
    out = describe_llm_error(
        _SDKError("Error code: 500", 500),
        provider="custom",
        base_url="https://opencode.ai/zen/go/v1",
    )
    assert "opencode.ai/console" in out


def test_status_can_come_from_response_object():
    out = describe_llm_error(_WithResponse(401), provider="openai")
    assert "认证失败" in out


def test_402_reports_insufficient_funds():
    out = describe_llm_error(_SDKError("Error code: 402", 402), provider="opencode")
    assert "余额" in out


def test_429_reports_rate_limit():
    out = describe_llm_error(_SDKError("Error code: 429", 429), provider="openai")
    assert "限流" in out


def test_404_reports_bad_model_or_url():
    out = describe_llm_error(_SDKError("Error code: 404", 404), provider="openai")
    assert "模型" in out and "地址" in out


def test_unknown_error_is_returned_unchanged():
    raw = "对话绑定的模型 opencode/deepseek-v4.1-flash 缺少 API Key"
    out = describe_llm_error(ValueError(raw), provider="opencode")
    assert out == raw
    assert "\n" not in out


def test_non_opencode_500_stays_generic():
    out = describe_llm_error(_SDKError("Error code: 500", 500), provider="deepseek")
    assert "上游服务" in out
    assert "opencode.ai/console" not in out
