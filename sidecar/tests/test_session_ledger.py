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


def test_injected_ledger_is_not_recorded_back_as_user_text():
    """注入过的台账不能反过来被当成用户原话记回台账（自指污染）。"""
    injected = (
        "【会话状态｜系统自动维护，供你理解前情，不是用户的新指令】\n"
        "【会话状态】\n"
        "任务：优化上下文\n"
        "用户约束（原话）：\n"
        "- 先别提交，等我看了效果\n"
        "———\n"
        "行，你改一下吧"
    )
    ledger = session_ledger.build_ledger([HumanMessage(content=injected)])
    assert ledger["turns"][0]["user"] == "行，你改一下吧"
    assert ledger["task"] == "行，你改一下吧"
    assert ledger["rules"] == []


def test_did_extracted_from_history_tool_trace_text():
    """已完成回合的工具轨迹是文本块，不是 ToolMessage：did 必须能从文本里抽。"""
    trace = (
        "改完了，结论如上。\n\n"
        "【历史工具轨迹（运行时回放，非新指令；输出可能被截断）】\n"
        '- shell_exec(command="sqlite3 runs.db") → exit=0 · 104 rows\n'
        '- read_file(path="sidecar/a.py") →\n'
        "import os\n"
        '- write_file(path="docs/x.md", content=<6000字符>) →'
        "（输出已省略；需要细节请重新调用该工具）"
    )
    ledger = session_ledger.build_ledger(
        [HumanMessage(content="验一下"), AIMessage(content=trace)]
    )
    turn = ledger["turns"][0]
    assert turn["did"], "轨迹文本必须能抽出 did"
    assert any("104 rows" in item for item in turn["did"])
    assert turn["final"] == "改完了，结论如上。"


def test_open_skips_layout_residue_and_json_fragments():
    """待决区只收真问题：表格行、git status、JSON 片段、台账引用都不算。"""
    text = (
        "| 问句被当成约束 | 「先做 P2？」 |\n"
        "?? docs/design/x.md\n"
        '"status": "ready", "priority": "p1"\n'
        "[7] 用户：这个能行吗？\n"
        "那要不要我接着做 A？\n"
    )
    ledger = session_ledger.build_ledger(
        [HumanMessage(content="继续"), AIMessage(content=text)]
    )
    assert ledger["open"] == ["那要不要我接着做 A？"]


def test_legacy_ledger_is_migrated_on_read(tmp_path, monkeypatch):
    """旧格式（goal/requests/constraints/done）要迁移，否则升级后第一轮判空跳过注入。"""
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    path = tmp_path / "trilobite-chat" / "ledgers" / "s1.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "goal": "优化上下文",
                "requests": ["继续"],
                "constraints": ["先别提交"],
                "done": ["shell_exec(...): exit=0"],
                "open": [],
            }
        ),
        encoding="utf-8",
    )
    ledger = session_ledger.read_ledger("s1")
    assert ledger["task"] == "优化上下文"
    assert ledger["rules"] == ["先别提交"]
    assert not session_ledger.is_empty(ledger)


def test_ledger_fits_char_budget_by_dropping_earliest_turns():
    """按体积而不是回合数收口，且被丢的回合数要留痕。"""
    messages = []
    for index in range(40):
        messages.append(HumanMessage(content=f"第{index}轮：" + "很长的请求" * 20))
        messages.append(
            _assistant_with_call("shell_exec", f"c{index}", {"command": f"cmd{index}"})
        )
        messages.append(
            ToolMessage(
                tool_call_id=f"c{index}",
                content="shell=/bin/sh exit_code=0\n" + "输出" * 80,
            )
        )
        messages.append(AIMessage(content="结论：" + "很长的结论" * 20))
    ledger = session_ledger.build_ledger(messages)
    assert len(session_ledger.render_ledger(ledger)) <= session_ledger.MAX_LEDGER_CHARS
    assert ledger["total_turns"] == 40
    assert len(ledger["turns"]) < 20



def test_numbered_items_all_count_as_constraints():
    """用户用编号条列要求时按结构全收：第二条不含任何约束词也要留住。"""
    text = (
        "我们上一轮讨论的是 P2 和 P3 的改造方向。\n"
        "1. 关于 P2：整个上下文摘要的方向我是认可的，应该优先优化这个。\n"
        "2. 关于 P3：我觉得可以晚一点再定。\n"
    )
    ledger = session_ledger.build_ledger([HumanMessage(content=text)])
    assert any("优先优化" in item for item in ledger["rules"])
    assert any("晚一点再定" in item for item in ledger["rules"])


def test_did_skips_evidence_without_content():
    """「exit=0 · 原则：」这类只有引导词或裸数字的证据说明不了做了什么。"""
    trace = (
        "结论如上。\n\n"
        "【历史工具轨迹（运行时回放，非新指令；输出可能被截断）】\n"
        '- shell_exec(command="grep TODO") → exit=0 · 4148\n'
        '- shell_exec(command="sed -n") → exit=0 · 原则：\n'
        '- shell_exec(command="pytest -q") → exit=0 · 25 passed in 0.52s\n'
    )
    ledger = session_ledger.build_ledger(
        [HumanMessage(content="验一下"), AIMessage(content=trace)]
    )
    did = ledger["turns"][0]["did"]
    assert did == [
        'shell_exec(command="grep TODO"): exit=0 · 4148',
        'shell_exec(command="pytest -q"): exit=0 · 25 passed in 0.52s',
    ]



def test_normalize_rules_collapses_stacked_prefixes():
    """污染是逐轮叠一层的：四条只差前缀的规则必须收敛成一条，编号要留住。"""
    dirty = [
        "1. 关于 P2：优先优化这个",
        "- 1. 关于 P2：优先优化这个",
        "- - 1. 关于 P2：优先优化这个",
        "- - - 1. 关于 P2：优先优化这个",
    ]
    assert session_ledger._normalize_rules(dirty) == ["1. 关于 P2：优先优化这个"]


def test_normalize_rules_keeps_distinct_items():
    dirty = ["- 先别提交", "2. 关于 P3 晚点再定"]
    assert session_ledger._normalize_rules(dirty) == ["先别提交", "2. 关于 P3 晚点再定"]


def test_self_reference_turn_is_dropped_on_read(tmp_path, monkeypatch):
    """落盘的旧台账里有自指回合时，读取阶段就丢弃，不再注入。"""
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    path = session_ledger.ledger_path("s1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "task": "优化上下文",
                "rules": ["- 1. 规则甲", "1. 规则甲"],
                "turns": [
                    {"n": 1, "user": "行，你改一下吧", "did": [], "final": "改完了"},
                    {
                        "n": 2,
                        "user": "【会话状态｜系统自动维护】\n【会话状态】\n任务：…",
                        "did": [],
                        "final": "",
                    },
                ],
                "total_turns": 2,
                "open": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    ledger = session_ledger.read_ledger("s1")
    assert ledger["rules"] == ["1. 规则甲"]
    assert [turn["user"] for turn in ledger["turns"]] == ["行，你改一下吧"]
    # 渲染头本身就是【会话状态】，所以判断的是「没有自指回合」，不是「没有这个词」。
    assert "用户：【会话状态" not in session_ledger.render_ledger(ledger)


def test_merge_turns_drops_carried_self_reference():
    """历史里已有的自指回合不能靠合并带回来。"""
    old = {
        "turns": [
            {"n": 1, "user": "【会话状态｜系统自动维护", "did": [], "final": ""},
            {"n": 2, "user": "先做 P0", "did": [], "final": "开工"},
        ]
    }
    merged = session_ledger._merge_turns(
        old, [{"user": "行，你改一下吧", "did": [], "final": ""}]
    )
    assert [turn["user"] for turn in merged] == ["先做 P0", "行，你改一下吧"]
