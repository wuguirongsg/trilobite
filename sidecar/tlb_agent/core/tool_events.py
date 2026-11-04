"""工具事件与执行轨迹的配对工具。

同一轮并发执行多个同名工具（例如两个 ``read_file``）时，事件里只有工具名
无法区分是哪一个调用。后端在 ``tool_start`` / ``tool_end`` 上携带
``call_id``（LangChain tool_call id），这里按 ``call_id`` 优先回填轨迹，
旧事件缺少 ``call_id`` 时退回「最后一个仍在运行」的条目，保证兼容。
"""

from __future__ import annotations

from typing import Any


def record_tool_start(tool_trace: list[dict[str, Any]], event: dict[str, Any]) -> dict[str, Any]:
    """追加一条运行中的工具轨迹，并保留 ``call_id`` 供结束时配对。"""
    entry: dict[str, Any] = {
        "name": event.get("name") or event.get("tool") or "",
        "input": event.get("input") or {},
        "status": "running",
    }
    call_id = event.get("call_id")
    if call_id:
        entry["call_id"] = call_id
    tool_trace.append(entry)
    return entry


def record_tool_end(
    tool_trace: list[dict[str, Any]], event: dict[str, Any]
) -> dict[str, Any] | None:
    """把结束事件回填到对应轨迹：优先按 ``call_id``，否则退回最后一条运行中条目。"""
    call_id = event.get("call_id")
    target: dict[str, Any] | None = None
    if call_id:
        target = next(
            (item for item in reversed(tool_trace) if item.get("call_id") == call_id),
            None,
        )
    if target is None:
        target = next(
            (item for item in reversed(tool_trace) if item.get("status") == "running"),
            None,
        )
    if target is None:
        return None
    target["status"] = event.get("status") or "done"
    target["output"] = str(event.get("output") or "")[:600]
    return target
