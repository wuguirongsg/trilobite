"""文件编辑展示数据的请求内旁路通道（ContextVar）。

为什么用旁路而不是改返回值：
- `write_file` / `edit_file` 的返回值会作为 ToolMessage.content 回灌 LLM。
  若把 diff 混进返回值，会直接推高模型上下文长度（REQ-10 明确禁止）。
- 这里用 ContextVar 收集展示数据，由 research_agent 在发 tool_end 时取出，
  只放进 SSE 的 display 字段（仅前端可见），与 LLM 上下文彻底隔离。

用法：
    token = file_diff_channel.begin()
    ... 执行工具（内部调用 emit）...
    diff_data = file_diff_channel.collect()
    file_diff_channel.reset(token)
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any

_file_diff_sink: ContextVar[dict[str, Any] | None] = ContextVar(
    "tlb_file_diff_sink", default=None
)


def begin() -> Token:
    """开启本轮收集。返回 token 供 reset 还原。"""
    return _file_diff_sink.set({})


def emit(*, path: str, display: dict[str, Any] | None) -> None:
    """工具内部上报一次展示数据（无 sink 时静默忽略，保证在单测/直调下安全）。"""
    sink = _file_diff_sink.get()
    if sink is None or display is None:
        return
    sink.setdefault("files", []).append({"path": path, **display})


def collect() -> dict[str, Any] | None:
    """取出本轮收集的展示数据（无则返回 None）。"""
    sink = _file_diff_sink.get()
    if not sink or not sink.get("files"):
        return None
    return sink


def reset(token: Token) -> None:
    try:
        _file_diff_sink.reset(token)
    except ValueError:
        # token 已被其他上下文重置，忽略
        pass
