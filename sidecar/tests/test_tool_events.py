"""并发同名工具的执行轨迹配对（REQ-180）。

后端同一轮会并发执行多个非授权工具，事件里只有 name 无法区分。``tool_start`` /
``tool_end`` 携带 ``call_id`` 后，轨迹回填必须按 id 精确配对；旧事件缺 id 时退回
「最后一个仍在运行」的条目。
"""

from __future__ import annotations

from tlb_agent.core.tool_events import record_tool_end, record_tool_start


def test_tool_end_pairs_by_call_id_even_when_out_of_order() -> None:
    trace: list[dict] = []
    record_tool_start(trace, {"name": "read_file", "call_id": "call-a", "input": {"path": "a.md"}})
    record_tool_start(trace, {"name": "read_file", "call_id": "call-b", "input": {"path": "b.md"}})

    record_tool_end(trace, {"name": "read_file", "call_id": "call-b", "output": "B 的内容"})
    record_tool_end(trace, {"name": "read_file", "call_id": "call-a", "output": "A 的内容"})

    assert trace[0]["status"] == "done"
    assert trace[0]["output"] == "A 的内容"
    assert trace[1]["output"] == "B 的内容"


def test_tool_end_without_call_id_falls_back_to_last_running() -> None:
    trace: list[dict] = []
    record_tool_start(trace, {"name": "read_file", "input": {"path": "a.md"}})
    record_tool_start(trace, {"name": "read_file", "input": {"path": "b.md"}})

    record_tool_end(trace, {"name": "read_file", "output": "第一个结果"})
    record_tool_end(trace, {"name": "read_file", "output": "第二个结果"})

    assert trace[1]["output"] == "第一个结果"
    assert trace[0]["output"] == "第二个结果"


def test_tool_end_without_matching_start_is_ignored() -> None:
    trace: list[dict] = []
    assert record_tool_end(trace, {"name": "shell_exec", "call_id": "call-x", "output": "x"}) is None
