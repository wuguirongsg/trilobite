"""会话台账（P2 回合对版）的抽取、渲染与落盘约束。"""

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core import session_ledger


def _assistant_with_call(name: str, call_id: str, args: dict) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"id": call_id, "name": name, "args": args}],
    )


def test_task_keeps_whole_first_message_not_just_first_line():
    messages = [
        SystemMessage(content="系统"),
        HumanMessage(content="帮我把上下文机制理顺\n顺手看看工具轨迹\n再核对用量"),
        HumanMessage(content="开始前先把代码都提交一下"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["task"] == "帮我把上下文机制理顺 顺手看看工具轨迹 再核对用量"


def test_turns_pair_user_request_with_what_was_done():
    messages = [
        HumanMessage(content="接下来是做 p2, p3 了吧？"),
        _assistant_with_call("shell_exec", "c1", {"command": "sqlite3 runs.db select"}),
        ToolMessage(tool_call_id="c1", content="shell=/bin/sh exit_code=0\n0731|141861"),
        AIMessage(content="发现 run 内工具输出累积没人管，建议 P3-a 提前。"),
    ]
    ledger = session_ledger.build_ledger(messages)
    turn = ledger["turns"][0]
    assert turn["user"] == "接下来是做 p2, p3 了吧？"
    assert any("exit=0" in item for item in turn["did"])
    assert "P3-a" in turn["final"]


def test_reply_like_request_has_visible_cause():
    """「可以，按你的建议来吧」单独看没有信息量，回合对里有做了什么才可读。"""
    messages = [
        HumanMessage(content="那你建议先做 P2 还是 P3-b？"),
        AIMessage(content="建议 P2 先做。"),
        HumanMessage(content="可以，按照你的建议来吧"),
        _assistant_with_call("write_file", "c2", {"path": "sidecar/a.py"}),
        ToolMessage(tool_call_id="c2", content="已写入：sidecar/a.py created=true"),
        AIMessage(content="P2 已改完并落盘。"),
    ]
    ledger = session_ledger.build_ledger(messages)
    second = ledger["turns"][1]
    assert second["user"] == "可以，按照你的建议来吧"
    assert any("write_file" in item for item in second["did"])


def test_did_keeps_first_and_last_when_turn_has_many_calls():
    messages = [HumanMessage(content="扫一遍")]
    for i in range(6):
        messages.append(_assistant_with_call("shell_exec", f"c{i}", {"command": f"cmd{i}"}))
        messages.append(ToolMessage(tool_call_id=f"c{i}", content=f"exit_code=0\nresult-{i}"))
    ledger = session_ledger.build_ledger(messages)
    did = ledger["turns"][0]["did"]
    assert len(did) == session_ledger.MAX_TURN_DID
    assert "result-0" in did[0]
    assert "result-5" in did[-1]


def test_thin_exit_only_evidence_yields_to_substantive_one():
    messages = [
        HumanMessage(content="跑一下"),
        _assistant_with_call("shell_exec", "c1", {"command": "true"}),
        ToolMessage(tool_call_id="c1", content="exit_code=0\n"),
        _assistant_with_call("shell_exec", "c2", {"command": "pytest -q"}),
        ToolMessage(tool_call_id="c2", content="exit_code=0\n123 passed in 2.30s"),
    ]
    ledger = session_ledger.build_ledger(messages)
    did = ledger["turns"][0]["did"]
    assert any("123 passed" in item for item in did)


def test_rules_keep_user_original_sentences():
    messages = [
        HumanMessage(content="改一下历史压缩。不要一次改多层，先看效果再提交。"),
        HumanMessage(content="另外，只列主题不铺正文。"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert any("不要一次改多层" in item for item in ledger["rules"])
    assert any("只列主题" in item for item in ledger["rules"])


def test_plain_turn_contributes_no_rule():
    ledger = session_ledger.build_ledger([HumanMessage(content="今天天气怎么样")])
    assert ledger["rules"] == []


def test_progress_bar_lines_do_not_become_evidence():
    messages = [
        HumanMessage(content="跑测试"),
        _assistant_with_call("shell_exec", "c9", {"command": "pytest -q"}),
        ToolMessage(
            tool_call_id="c9",
            content="shell=/bin/sh exit_code=0\n.......F.                                        [100%]",
        ),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["turns"][0]["did"] == ['shell_exec(command="pytest -q"): exit=0']


def test_folded_output_keeps_only_evidence():
    folded = "【已省略8000字符原始输出；需要细节请重新调用该工具】已更新：docs/x.md updated=true"
    messages = [
        HumanMessage(content="写文件"),
        _assistant_with_call("write_file", "c2", {"path": "docs/x.md"}),
        ToolMessage(tool_call_id="c2", content=folded),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["turns"][0]["did"] == [
        "write_file(path=docs/x.md): 已更新：docs/x.md updated=true"
    ]


def test_open_questions_come_from_latest_assistant_text():
    messages = [
        AIMessage(content="先做 P0 吗？还是先看设计稿？"),
        HumanMessage(content="先做 P0"),
        AIMessage(content="已经改完，要现在重启试一下吗？"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert any("重启" in item for item in ledger["open"])


def test_multimodal_content_does_not_crash():
    messages = [
        HumanMessage(
            content=[
                {"type": "text", "text": "看图，不要改样式"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}},
            ]
        )
    ]
    ledger = session_ledger.build_ledger(messages)
    assert "看图" in ledger["task"]
    assert any("不要改样式" in item for item in ledger["rules"])


def test_empty_history_is_empty_ledger():
    ledger = session_ledger.build_ledger([SystemMessage(content="只有系统提示")])
    assert session_ledger.is_empty(ledger)


def test_render_uses_fixed_skeleton():
    text = session_ledger.render_ledger({
        "task": "理顺上下文",
        "rules": ["不要一次改多层"],
        "turns": [{"n": 1, "user": "先做 P0", "did": ["shell_exec(...): exit=0"], "final": "已改完"}],
        "open": ["要重启吗"],
    })
    assert "任务：理顺上下文" in text
    assert "[1] 用户：先做 P0" in text
    assert "→ shell_exec(...): exit=0" in text
    assert "→ 结论：已改完" in text
    assert "待决：\n- 要重启吗" in text


def test_render_skips_absent_sections():
    text = session_ledger.render_ledger({"task": "理顺上下文"})
    assert "任务：理顺上下文" in text
    assert "进展" not in text
    assert "待决" not in text


def test_write_ledger_persists_json(tmp_path, monkeypatch):
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    ledger = session_ledger.write_ledger("sess-1", [HumanMessage(content="不要提交。")])
    assert ledger is not None
    path = tmp_path / "trilobite-chat" / "ledgers" / "sess-1.json"
    assert path.exists()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["rules"] == ["不要提交"]


def test_write_ledger_skips_empty_and_missing_session(tmp_path, monkeypatch):
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    assert session_ledger.write_ledger("", [HumanMessage(content="不要提交。")]) is None
    assert session_ledger.write_ledger("sess-2", []) is None
    assert not (tmp_path / "trilobite-chat" / "ledgers" / "sess-2.json").exists()


def test_write_ledger_merges_turns_lost_by_compression(tmp_path, monkeypatch):
    """历史被压缩后早期回合会缺席，既已落盘的要补回来，否则长会话脉络断在这里。"""
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    session_ledger.write_ledger("sess-3", [
        HumanMessage(content="起点：优化上下文"),
        AIMessage(content="收到，先诊断。"),
    ])
    ledger = session_ledger.write_ledger("sess-3", [
        HumanMessage(content="后来：先做 P2"),
        _assistant_with_call("write_file", "c1", {"path": "a.py"}),
        ToolMessage(tool_call_id="c1", content="已写入：a.py created=true"),
    ])
    assert [turn["user"] for turn in ledger["turns"]] == [
        "起点：优化上下文",
        "后来：先做 P2",
    ]
    assert [turn["n"] for turn in ledger["turns"]] == [1, 2]


# ---- 注入 ----


def _inject(messages, session_id, monkeypatch, ledger=None):
    from tlb_agent.agents.research_agent import _inject_session_ledger

    monkeypatch.setattr(session_ledger, "read_ledger", lambda _sid: ledger)
    _inject_session_ledger(messages, session_id)
    return messages


def test_injection_prepends_block_to_last_user_message(monkeypatch):
    messages = [
        SystemMessage(content="系统提示"),
        HumanMessage(content="上一轮问题"),
        AIMessage(content="上一轮回答"),
        HumanMessage(content="这一轮问题"),
    ]
    ledger = {"task": "理顺上下文", "turns": [{"n": 1, "user": "起手", "did": [], "final": ""}]}
    out = _inject(messages, "sess-x", monkeypatch, ledger)
    assert out[0].content == "系统提示"
    assert out[1].content == "上一轮问题"
    assert "【会话状态" in out[3].content
    assert out[3].content.endswith("这一轮问题")
    # system 前缀不动，长前缀缓存才能继续命中。
    assert all("【会话状态" not in str(m.content) for m in out[:3])


def test_injection_skips_without_session_or_ledger(monkeypatch):
    base = [SystemMessage(content="系统提示"), HumanMessage(content="问题")]
    assert _inject(list(base), "", monkeypatch, {"task": "x"})[1].content == "问题"
    assert _inject(list(base), "sess-y", monkeypatch, None)[1].content == "问题"
    assert _inject(list(base), "sess-y", monkeypatch, {})[1].content == "问题"


def test_injection_failure_never_blocks_chat(monkeypatch):
    def boom(_sid):
        raise RuntimeError("disk gone")

    from tlb_agent.agents.research_agent import _inject_session_ledger

    monkeypatch.setattr(session_ledger, "read_ledger", boom)
    messages = [SystemMessage(content="系统提示"), HumanMessage(content="问题")]
    _inject_session_ledger(messages, "sess-z")
    assert messages[1].content == "问题"
