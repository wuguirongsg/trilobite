"""单 run 内工具输出预算（P3-a / REQ-316）的行为约束。"""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.run_tool_budget import EVIDENCE_PREFIX, condense_tool_outputs


def _call(call_id: str, name: str, args: dict, output: str) -> list:
    return [
        AIMessage(content="", tool_calls=[{"id": call_id, "name": name, "args": args}]),
        ToolMessage(content=output, tool_call_id=call_id),
    ]


def _history(count: int, size: int, name: str = "read_file") -> list:
    messages: list = [SystemMessage(content="系统"), HumanMessage(content="读几个文件")]
    for n in range(count):
        messages.extend(_call(
            f"call_{n}", name, {"path": f"docs/{n}.md"},
            f"path_meta: unit=line lines=1-100/100\n" + ("内容" * (size // 2)),
        ))
    return messages


def _tool_outputs(messages: list) -> list[str]:
    return [m.content for m in messages if isinstance(m, ToolMessage)]


def test_under_budget_is_untouched():
    messages = _history(count=3, size=2_000)
    before = _tool_outputs(messages)
    result, stats = condense_tool_outputs(messages, budget_chars=30_000)

    assert result is messages
    assert stats.replaced == 0
    assert not stats.changed
    assert _tool_outputs(result) == before


def test_oldest_outputs_become_evidence_and_shrink_to_target():
    messages = _history(count=20, size=4_000)  # 约 80K 字符
    result, stats = condense_tool_outputs(messages, budget_chars=30_000, keep_recent=6)

    assert stats.changed
    assert stats.replaced > 0
    assert stats.saved_chars > 0
    # 折叠后候选总体积降到目标线（budget // 2）以内
    assert stats.remaining_chars <= 15_000

    outputs = _tool_outputs(result)
    # 最旧的先折叠，最近 6 条原样保留
    assert outputs[0].startswith(EVIDENCE_PREFIX)
    assert all(o.startswith(EVIDENCE_PREFIX) for o in outputs[: stats.replaced])
    assert all(not o.startswith(EVIDENCE_PREFIX) for o in outputs[-6:])


def test_recent_results_are_kept_verbatim():
    messages = _history(count=12, size=5_000)
    recent_before = _tool_outputs(messages)[-6:]
    result, _ = condense_tool_outputs(messages, budget_chars=20_000, keep_recent=6)

    assert _tool_outputs(result)[-6:] == recent_before


def test_folding_is_idempotent():
    messages = _history(count=20, size=4_000)
    once, first = condense_tool_outputs(messages, budget_chars=30_000)
    twice, second = condense_tool_outputs(once, budget_chars=30_000)

    assert first.changed
    assert second.replaced == 0
    assert _tool_outputs(twice) == _tool_outputs(once)


def test_short_outputs_are_kept():
    messages: list = [SystemMessage(content="系统"), HumanMessage(content="写文件")]
    messages.extend(_call("call_short", "write_file", {"path": "a.md"}, "已更新：a.md updated=true"))
    messages.extend(_history(count=16, size=4_000)[1:])

    result, _ = condense_tool_outputs(messages, budget_chars=20_000, keep_recent=2)
    short = next(
        m for m in result
        if isinstance(m, ToolMessage) and m.tool_call_id == "call_short"
    )
    assert short.content == "已更新：a.md updated=true"


def test_non_string_content_is_skipped():
    messages: list = [SystemMessage(content="系统"), HumanMessage(content="看图")]
    messages.append(AIMessage(content="", tool_calls=[
        {"id": "call_img", "name": "read_image", "args": {"path": "a.png"}},
    ]))
    messages.append(ToolMessage(
        content=[{"type": "text", "text": "图" * 5_000}], tool_call_id="call_img",
    ))
    messages.extend(_history(count=16, size=4_000)[2:])

    result, _ = condense_tool_outputs(messages, budget_chars=20_000, keep_recent=2)
    image_message = next(
        m for m in result
        if isinstance(m, ToolMessage) and m.tool_call_id == "call_img"
    )
    assert isinstance(image_message.content, list)


def test_structure_and_pairing_are_preserved():
    messages = _history(count=18, size=4_000)
    before_ids = [getattr(m, "tool_call_id", None) for m in messages]
    before_roles = [type(m).__name__ for m in messages]

    result, _ = condense_tool_outputs(messages, budget_chars=25_000)

    assert len(result) == len(messages)
    assert [getattr(m, "tool_call_id", None) for m in result] == before_ids
    assert [type(m).__name__ for m in result] == before_roles


def test_shell_evidence_keeps_exit_code():
    messages: list = [SystemMessage(content="系统"), HumanMessage(content="跑个命令")]
    messages.extend(_call(
        "call_shell", "shell_exec",
        {"command": "cat missing.txt"},
        "shell=/bin/sh exit_code=1 timeout_seconds=120\ncat: missing.txt: No such file or directory\n"
        + ("（后续堆栈行）\n" * 200),
    ))
    messages.extend(_history(count=16, size=4_000)[2:])

    result, _ = condense_tool_outputs(messages, budget_chars=20_000, keep_recent=2)
    folded = next(
        m.content for m in result
        if isinstance(m, ToolMessage) and m.tool_call_id == "call_shell"
    )
    assert folded.startswith(EVIDENCE_PREFIX)
    assert "exit=1" in folded
    assert "No such file or directory" in folded


def test_failure_reason_is_kept():
    messages: list = [SystemMessage(content="系统"), HumanMessage(content="读文件")]
    messages.extend(_call(
        "call_err", "read_file", {"path": "nope.md"},
        "工具执行错误: 文件不存在：" + "nope.md" * 1,
    ))
    # 短输出不会被折叠，这里补足长度以进入候选
    messages[-1] = ToolMessage(
        content="工具执行错误: 文件不存在，请检查路径是否正确。" + "详情" * 400,
        tool_call_id="call_err",
    )
    messages.extend(_history(count=16, size=4_000)[2:])

    result, _ = condense_tool_outputs(messages, budget_chars=20_000, keep_recent=2)
    folded = next(
        m.content for m in result
        if isinstance(m, ToolMessage) and m.tool_call_id == "call_err"
    )
    assert folded.startswith(EVIDENCE_PREFIX)
    assert "工具执行错误" in folded
