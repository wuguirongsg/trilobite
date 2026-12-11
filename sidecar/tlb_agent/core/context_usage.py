"""Best-effort context usage accounting for foreground chat runs.

Providers expose usage metadata inconsistently.  We always show the provider's
reported counts when available, and otherwise estimate the complete prompt
(messages plus the bound tool schemas) without claiming that estimate is exact.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any


# Built-in entries are intentionally limited to official, model-ID-specific
# limits.  Do not infer a limit from a family prefix: provider aliases and
# regional deployments can expose different windows.
_BUILTIN_CONTEXT_WINDOWS: dict[tuple[str, str], int] = {
    ("aliyun", "qwen3.8-flash"): 1_000_000,
}

# 最后一层兜底：手动、网关探测、模型目录都给不出窗口时用它。
# 128k 是当下主流模型的常见窗口，仍可能偏离真实值，所以来源会以
# "default" 传给 UI——界面必须标出来，不能冒充实测。
DEFAULT_CONTEXT_WINDOW_TOKENS = 128_000

# Provider-neutral allowance, not an exact vision tokenizer or a hard upper
# bound. Image cost depends on the model/resolution, not on PNG compression or
# base64 length. Keep the event approximate until the provider reports usage.
_ESTIMATED_TOKENS_PER_IMAGE = 4_096


def catalog_context_window(provider: str, model: str) -> int | None:
    """模型目录里已核实的上下文窗口（按 provider + 模型名通配匹配）。

    聚合网关会把同一模型换一个名字暴露（``deepseek-flash`` →
    ``deepseek-v4.1-flash``），所以这里走 :func:`resolve_model_spec` 的通配匹配，
    而不是要求精确的 provider/model 组合。兜底条目本身没有窗口数据，返回 None——
    宁可不显示，也不编一个数。
    """
    # 延迟导入：context_usage 被 agents 早期导入，避免目录模块初始化顺序影响启动。
    from tlb_agent.core.model_catalog import resolve_model_spec

    try:
        resolved = resolve_model_spec(provider or "", model or "")
    except Exception:  # 目录异常不得阻断用量统计
        return None
    if resolved.is_fallback:
        return None
    return resolved.spec.context_window_tokens


def resolve_context_window(
    provider: str,
    model: str,
    manual_override: int | None = None,
    local_runtime_window: int | None = None,
    *,
    base_url: str | None = None,
) -> tuple[int, str]:
    """解析上下文窗口，返回 ``(tokens, source)``。

    优先级：手动设置 > 本地运行时 > 网关探测 > 模型目录 > 内置精确表 > 默认值。
    最后一档保证永远有数可显示——对聚合平台的用户来说"未知"没有信息量，
    但默认值必须把来源一起交出去，界面才能如实标注。

    ``source`` 取值：``manual`` / ``local`` / ``probe`` / ``catalog`` /
    ``builtin`` / ``default``。
    """
    if manual_override:
        return int(manual_override), "manual"
    if local_runtime_window:
        return int(local_runtime_window), "local"
    # 延迟导入：context_usage 被 agents 早期导入，避免目录模块初始化顺序影响启动。
    from tlb_agent.core import context_probe

    # 本地运行时的窗口只有服务自己的 /props 说得准：llama-server 的
    # /v1/models 不带窗口，回落默认值会显示成 128K，而服务可能只开了 8K。
    if base_url and context_probe.is_local_provider(provider):
        local_window = context_probe.cached_local_window(base_url)
        if local_window:
            return local_window, "local"
    probed = context_probe.cached(provider, model, base_url)
    if probed:
        return probed, "probe"
    catalog = catalog_context_window(provider, model)
    if catalog:
        return catalog, "catalog"
    builtin = _BUILTIN_CONTEXT_WINDOWS.get((provider.strip().lower(), model.strip().lower()))
    if builtin:
        return builtin, "builtin"
    return DEFAULT_CONTEXT_WINDOW_TOKENS, "default"


async def resolve_context_window_async(
    provider: str,
    model: str,
    manual_override: int | None = None,
    local_runtime_window: int | None = None,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
) -> tuple[int, str]:
    """同 :func:`resolve_context_window`，但在需要时先探测一次网关。

    手动值或本地运行时已经给出窗口时完全跳过网络；探测受缓存与超时约束，
    失败也只是回落到目录或默认值，不会让整轮对话卡住。
    """
    if manual_override or local_runtime_window:
        return resolve_context_window(provider, model, manual_override, local_runtime_window)
    from tlb_agent.core import context_probe

    if base_url and context_probe.is_local_provider(provider):
        # 本地运行时先问 /props 要真实 n_ctx；拿不到再走网关探测与回落。
        local_window = await context_probe.probe_local_async(base_url)
        if local_window:
            return local_window, "local"
    if base_url:
        await context_probe.probe_async(provider, model, base_url, api_key)
    return resolve_context_window(provider, model, None, None, base_url=base_url)


def _token_estimate(value: Any) -> int:
    """A deliberately conservative, dependency-free token estimate."""
    if value is None:
        return 0
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str, separators=(",", ":")
    )
    ascii_chars = sum(1 for char in text if ord(char) < 128)
    non_ascii_chars = len(text) - ascii_chars
    # English/code is roughly four chars/token; CJK and symbols need a safer
    # one-char/token estimate.  Add a small envelope for message framing.
    return max(1, math.ceil(ascii_chars / 4) + non_ascii_chars)


def _content_token_estimate(content: Any) -> int:
    """Count message image blocks separately; never stringify their payloads.

    Only message content gets this treatment. Tool arguments and schemas must
    still be counted as text even if they contain keys named ``image_url``.
    """
    if not isinstance(content, list):
        return _token_estimate(content)
    total = 0
    for block in content:
        if isinstance(block, dict) and block.get("type") in {"image", "image_url", "input_image"}:
            total += _ESTIMATED_TOKENS_PER_IMAGE
        else:
            total += _token_estimate(block)
    return total


_PROMPT_OVERHEAD = 8
# 台账注入块的起始标记（session_ledger._LEDGER_HEAD 同源）。用标记识别而不是
# 位置识别，因为台账拼在最后一条用户消息之前，位置上和普通消息无法区分。
_LEDGER_BLOCK_HEADER = "【会话状态｜"

# 注入块与用户原话之间的分隔行（与 research_agent._inject_session_ledger 同源）。
_LEDGER_SEPARATOR = "\n———\n"


def _tool_schema_tokens(tools: list[Any] | None) -> int:
    from langchain_core.utils.function_calling import convert_to_openai_tool

    total = 0
    for tool in tools or []:
        try:
            raw_tool = convert_to_openai_tool(tool)
        except Exception:  # a third-party tool schema must not break chat
            schema = getattr(tool, "args_schema", None)
            try:
                raw_schema = schema.model_json_schema() if schema is not None else {}
            except Exception:
                raw_schema = str(schema or "")
            raw_tool = {
                "name": getattr(tool, "name", ""),
                "description": getattr(tool, "description", ""),
                "parameters": raw_schema,
            }
        total += _token_estimate(raw_tool)
    return total


def _message_tokens(message: Any) -> int:
    total = _content_token_estimate(getattr(message, "content", message)) + 4
    extra = dict(getattr(message, "additional_kwargs", None) or {})
    calls = getattr(message, "tool_calls", None)
    if calls:
        extra["tool_calls"] = calls
    if extra:
        total += _token_estimate(extra)
    return total


def prompt_breakdown(messages: list[Any], tools: list[Any] | None = None) -> dict[str, int]:
    """把 prompt 拆成可核对的几块，各块之和等于 :func:`estimate_prompt_tokens`。

    口径刻意按「这条消息是什么」而不是「它写了什么」来分：system 指系统提示，
    ledger 指会话台账注入块，current 指最后一条用户消息（本轮请求），其余归
    history。工具 schema 单独一块——它和对话无关，却常常是最大的一块。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    last_human = None
    for message in messages:
        if isinstance(message, HumanMessage):
            last_human = message

    parts = {"system": 0, "tools": 0, "ledger": 0, "current": 0, "history": 0}
    for message in messages:
        cost = _message_tokens(message)
        content = getattr(message, "content", "")
        text = content if isinstance(content, str) else ""
        if isinstance(message, SystemMessage):
            parts["system"] += cost
        elif text.startswith(_LEDGER_BLOCK_HEADER):
            parts["ledger"] += cost
        elif message is last_human:
            parts["current"] += cost
        else:
            parts["history"] += cost
    # 台账拼在最后一条用户消息前部，同一条消息里既有台账也有本轮请求。
    # 按注入分隔行拆开计量，否则 current 恒为 0（全被算成 ledger）。
    if last_human is not None:
        raw = getattr(last_human, "content", "")
        raw_text = raw if isinstance(raw, str) else ""
        if raw_text.startswith(_LEDGER_BLOCK_HEADER):
            _, sep, tail = raw_text.partition(_LEDGER_SEPARATOR)
            if sep and tail:
                moved = _content_token_estimate(tail)
                parts["ledger"] = max(0, parts["ledger"] - moved)
                parts["current"] += moved

    parts["tools"] = _tool_schema_tokens(tools)
    parts["system"] += _PROMPT_OVERHEAD
    return parts


def estimate_prompt_tokens(messages: list[Any], tools: list[Any] | None = None) -> int:
    return sum(prompt_breakdown(messages, tools).values())


def usage_metadata(message: Any) -> tuple[int | None, int | None, int | None]:
    raw = getattr(message, "usage_metadata", None) or {}
    if not isinstance(raw, dict):
        return None, None, None
    input_tokens = raw.get("input_tokens")
    output_tokens = raw.get("output_tokens")
    total_tokens = raw.get("total_tokens")
    return (
        int(input_tokens) if isinstance(input_tokens, (int, float)) else None,
        int(output_tokens) if isinstance(output_tokens, (int, float)) else None,
        int(total_tokens) if isinstance(total_tokens, (int, float)) else None,
    )


def cache_usage_metadata(message: Any) -> tuple[int | None, int | None]:
    raw = getattr(message, "usage_metadata", None) or {}
    if not isinstance(raw, dict):
        return None, None
    details = raw.get("input_token_details") or {}
    if not isinstance(details, dict):
        return None, None

    def count(keys: tuple[str, ...]) -> int | None:
        values = [details[key] for key in keys if isinstance(details.get(key), int) and details[key] >= 0]
        return sum(values) if values else None

    read = count(("cache_read", "priority_cache_read", "flex_cache_read"))
    # Recent langchain-anthropic replaces cache_creation with the TTL buckets.
    write = count(("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"))
    if write is None:
        write = count(("cache_creation",))
    return read, write


@dataclass
class ContextUsageTracker:
    window_tokens: int | None
    # 窗口来源（manual/local/probe/catalog/builtin/default），前端据此标注可信度。
    window_source: str = "default"
    run_input_tokens: int = 0
    run_output_tokens: int = 0
    _current_input: int = 0
    _current_output: int = 0
    _has_current: bool = False
    _current_source: str = "estimate"
    _current_cache_read: int | None = None
    _current_cache_write: int | None = None
    _run_cache_read: int | None = 0
    _run_cache_write: int | None = 0
    # 最近一次 begin() 的构成拆解。provider 回报精确总量后不清空——它描述的是
    # 这一轮实际发出去的 prompt，比精确总量多一层可核对的信息。
    _current_breakdown: dict[str, int] | None = None

    @staticmethod
    def _cache_total(previous: int | None, current: int | None) -> int | None:
        return previous + current if previous is not None and current is not None else None

    def _cache_fields(self, target: dict, read: int | None, write: int | None) -> None:
        if read is not None:
            target["cache_read_tokens"] = read
        if write is not None:
            target["cache_write_tokens"] = write

    def _event(self, *, phase: str, source: str, input_tokens: int, output_tokens: int | None) -> dict:
        total = input_tokens + (output_tokens or 0)
        current: dict[str, Any] = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total if output_tokens is not None else None,
            "source": source,
        }
        if self.window_tokens:
            current["percent"] = min(100, round(input_tokens / self.window_tokens * 100, 1))
        self._cache_fields(current, self._current_cache_read, self._current_cache_write)
        event = {
            "type": "context_usage",
            "phase": phase,
            "window_tokens": self.window_tokens,
            "window_source": self.window_source,
            "current": current,
            "run_total": {
                "input_tokens": self.run_input_tokens,
                "output_tokens": self.run_output_tokens,
                "total_tokens": self.run_input_tokens + self.run_output_tokens,
            },
        }
        if self._current_breakdown is not None:
            # 放在事件顶层：拆解描述的是整份 prompt 的构成，不是 current 的字段。
            event["breakdown"] = dict(self._current_breakdown)
        return event

    def begin(self, phase: str, messages: list[Any], tools: list[Any] | None = None) -> dict:
        if self._has_current:
            self.run_input_tokens += self._current_input
            self.run_output_tokens += self._current_output
            self._run_cache_read = self._cache_total(self._run_cache_read, self._current_cache_read)
            self._run_cache_write = self._cache_total(self._run_cache_write, self._current_cache_write)
        # 一次拆解同时给出总量与构成，避免对 68 个工具 schema 序列化两遍。
        self._current_breakdown = prompt_breakdown(messages, tools)
        self._current_input = sum(self._current_breakdown.values())
        self._current_output = 0
        self._current_cache_read = self._current_cache_write = None
        self._has_current = True
        self._current_source = "estimate"
        return self._event(phase=phase, source="estimate", input_tokens=self._current_input, output_tokens=None)

    def finish(self, phase: str, message: Any) -> dict:
        self._current_cache_read, self._current_cache_write = cache_usage_metadata(message)
        exact_input, exact_output, exact_total = usage_metadata(message)
        if exact_input is not None:
            self._current_input = exact_input
        if exact_output is not None:
            self._current_output = exact_output
        elif exact_total is not None and exact_input is not None:
            self._current_output = max(0, exact_total - exact_input)
        source = "exact" if exact_input is not None else "estimate"
        self._current_source = source
        return self._event(
            phase=phase,
            source=source,
            input_tokens=self._current_input,
            output_tokens=self._current_output if source == "exact" else None,
        )

    def final(self, phase: str = "complete") -> dict:
        run_input = self.run_input_tokens + (self._current_input if self._has_current else 0)
        run_output = self.run_output_tokens + (self._current_output if self._has_current else 0)
        event = self._event(
            phase=phase,
            source=self._current_source,
            input_tokens=self._current_input,
            output_tokens=self._current_output if self._current_source == "exact" else None,
        )
        event["run_total"] = {
            "input_tokens": run_input,
            "output_tokens": run_output,
            "total_tokens": run_input + run_output,
        }
        if self._has_current:
            self._cache_fields(
                event["run_total"],
                self._cache_total(self._run_cache_read, self._current_cache_read),
                self._cache_total(self._run_cache_write, self._current_cache_write),
            )
        return event
