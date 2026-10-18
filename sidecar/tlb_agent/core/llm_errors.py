"""把上游 LLM 客户端异常翻译成可执行的用户提示。

OpenAI/Anthropic SDK 抛出的异常 ``str()`` 往往只有一行状态码（如
``Error code: 500 -``），前端看到的就止于此。OpenCode 网关把无效或过期的
API Key 也映射成聊天接口的无正文 500（只有 ``/models`` 才会回
``api_key_expired``），于是「Key 过期」看起来像不透明的服务端故障。

本模块保留原始错误文本，只在状态码可识别时追加一句简短提示，不改变任何
认证或重试行为。
"""

from __future__ import annotations

_OPENCODE_CONSOLE_URL = "https://opencode.ai/console"


def _status_code(exc: Exception) -> int | None:
    for attr in ("status_code", "http_status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int):
        return value
    return None


def _is_opencode(provider: str, base_url: str) -> bool:
    if (provider or "").strip().lower() == "opencode":
        return True
    return "opencode.ai" in (base_url or "").lower()


def _hint(status: int | None, opencode: bool) -> str | None:
    if status == 401:
        base = "认证失败：API Key 无效、已过期或被吊销，请在设置中更新该 provider 的密钥后重试。"
        if opencode:
            return base + (
                f"（可在 {_OPENCODE_CONSOLE_URL} 新建 Key；重新登录不会续期已有 Key）"
            )
        return base
    if status == 402:
        return "账户余额或额度不足，请充值或等待额度恢复后重试。"
    if status == 403:
        return "无权访问该模型或工作区，请确认密钥所属工作区与该模型是否匹配。"
    if status == 404:
        return "模型不存在或接口地址不正确，请检查模型名与 base URL。"
    if status == 429:
        return "请求过于频繁，已触发上游限流，请稍后重试。"
    if status is not None and status >= 500:
        if opencode:
            return (
                "上游返回 5xx（通常无响应正文）。OpenCode 网关会把无效或过期的 API Key "
                f"也映射为该错误，请先确认 OpenCode 的 API Key 未过期（可在 {_OPENCODE_CONSOLE_URL} "
                "新建）；若刚更新密钥仍失败，再考虑上游服务异常。"
            )
        return "上游服务返回 5xx，通常是临时故障，请稍后重试。"
    return None


def describe_llm_error(exc: Exception, *, provider: str = "", base_url: str = "") -> str:
    """返回 ``str(exc)``；状态码可识别时追加一行可执行提示。"""
    raw = str(exc).strip() or exc.__class__.__name__
    hint = _hint(_status_code(exc), _is_opencode(provider, base_url))
    if not hint:
        return raw
    return f"{raw}\n{hint}"
