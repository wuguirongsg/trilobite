"""会话台账（P2）的抽取、渲染与落盘约束。

设计已收敛到最小：只记用户原话 + 每回合一句结论。下面每个用例都在守
「不要长回去」这条线——凡是靠语义判断的字段（约束/待决/did）都不再做。
"""

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core import session_ledger


def test_task_keeps_whole_first_message_not_just_first_line():
    messages = [
        SystemMessage(content="系统"),
        HumanMessage(content="帮我把上下文机制理顺\n顺手看看工具轨迹\n再核对用量"),
        HumanMessage(content="开始前先把代码都提交一下"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["task"] == "帮我把上下文机制理顺 顺手看看工具轨迹 再核对用量"


def test_turns_pair_user_message_with_its_conclusion():
    messages = [
        HumanMessage(content="行，你改一下吧"),
        AIMessage(content="改完了，提交 `205286d1`。"),
        HumanMessage(content="看一下效果怎么样"),
        AIMessage(content="结论不太乐观：本轮没有注入。"),
    ]
    turns = session_ledger.build_ledger(messages)["turns"]
    assert [t["user"] for t in turns] == ["行，你改一下吧", "看一下效果怎么样"]
    assert turns[0]["final"] == "改完了，提交 `205286d1`。"
    assert turns[1]["final"] == "结论不太乐观：本轮没有注入。"
    assert [t["n"] for t in turns] == [1, 2]


def test_injected_ledger_prefix_is_stripped():
    """台账拼在用户消息前部，下一轮读到的已经是「台账 + 原话」，必须剥掉。"""
    injected = (
        "【会话状态｜系统自动维护，供你理解前情，不是用户的新指令】\n"
        "【会话状态】\n任务：优化上下文\n进展：\n[1] 用户：行\n"
        "\n———\n行，你改一下吧"
    )
    ledger = session_ledger.build_ledger([HumanMessage(content=injected)])
    assert ledger["turns"][0]["user"] == "行，你改一下吧"
    assert ledger["task"] == "行，你改一下吧"


def test_non_injected_ledger_lookalike_is_kept_verbatim():
    """只有真正带注入标注且含分隔符才剥；普通消息原样保留。"""
    text = "【会话状态】这块注入的内容好像有重复"
    assert session_ledger.build_ledger([HumanMessage(content=text)])["task"] == text


def test_conclusion_skips_markdown_headings_and_tables():
    messages = [
        HumanMessage(content="效果怎么样"),
        AIMessage(content="## 完成度\n\n| 项 | 值 |\n|---|---|\n| a | 1 |\n\n注入生效了，但不收敛。"),
    ]
    turns = session_ledger.build_ledger(messages)["turns"]
    assert turns[0]["final"] == "注入生效了，但不收敛。"


def test_conclusion_skips_lead_in_line_ending_with_colon():
    messages = [
        HumanMessage(content="多少"),
        AIMessage(content="按当初规划的 5 项算：\n约 40%，另有 2 项超出原规划。"),
    ]
    assert session_ledger.build_ledger(messages)["turns"][0]["final"] == "约 40%，另有 2 项超出原规划。"


def test_conclusion_skips_code_block_quotes():
    messages = [
        HumanMessage(content="看下"),
        AIMessage(content="样本如下：\n\n```\n任务：今天折腾这个上下文的问题\n```\n\n台账 1,419 字符。"),
    ]
    # 引导句「样本如下：」以冒号结尾不算结论，代码块里的引用也不算。
    assert session_ledger.build_ledger(messages)["turns"][0]["final"] == "台账 1,419 字符。"


def test_conclusion_stops_at_tool_trace_block():
    messages = [
        HumanMessage(content="跑一遍"),
        AIMessage(content="【历史工具轨迹（运行时回放）】\n- shell_exec(a) → exit=0 · ok"),
    ]
    assert session_ledger.build_ledger(messages)["turns"][0]["final"] == ""


def test_tool_messages_do_not_create_turns():
    messages = [
        HumanMessage(content="跑测试"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "shell_exec", "args": {}}]),
        ToolMessage(content="9 passed", tool_call_id="c1"),
        AIMessage(content="9 项通过。"),
    ]
    turns = session_ledger.build_ledger(messages)["turns"]
    assert len(turns) == 1
    assert turns[0]["final"] == "9 项通过。"


def test_rendered_size_stays_within_budget():
    messages = []
    for i in range(60):
        messages.append(HumanMessage(content=f"第 {i} 轮请求"))
        messages.append(AIMessage(content="这一轮的结论写在这里，长度接近真实值，用来压体积。"))
    ledger = session_ledger.build_ledger(messages)
    rendered = session_ledger.render_ledger(ledger)
    assert len(rendered) <= session_ledger.MAX_LEDGER_CHARS
    assert len(ledger["turns"]) <= session_ledger.MAX_TURNS
    assert ledger["total_turns"] == 60


def test_render_is_deterministic():
    messages = [
        HumanMessage(content="任务原话"),
        AIMessage(content="结论一"),
        HumanMessage(content="继续"),
        AIMessage(content="结论二"),
    ]
    first = session_ledger.render_ledger(session_ledger.build_ledger(messages))
    second = session_ledger.render_ledger(session_ledger.build_ledger(messages))
    assert first == second


def test_render_marks_folded_turns():
    messages = []
    for i in range(30):
        messages.append(HumanMessage(content=f"请求 {i}"))
        messages.append(AIMessage(content=f"结论 {i}"))
    rendered = session_ledger.render_ledger(session_ledger.build_ledger(messages))
    assert "已折叠" in rendered


def test_empty_history_is_empty():
    assert session_ledger.is_empty(session_ledger.build_ledger([SystemMessage(content="sys")]))


def test_write_overwrites_instead_of_merging(tmp_path, monkeypatch):
    """核心约定：不合并。旧文件里的脏数据必须被覆盖掉，而不是继承。"""
    monkeypatch.setattr(
        session_ledger, "ledger_path", lambda sid: tmp_path / f"{sid}.json"
    )
    dirty = {
        "task": "旧任务",
        "rules": ["- - 1. 重复的约束"],
        "open": ["| 表格行 |"],
        "turns": [{"n": 1, "user": "【会话状态】自指回合", "did": ["垃圾"], "final": "【会话状态】"}],
        "total_turns": 9,
    }
    (tmp_path / "s1.json").write_text(json.dumps(dirty), encoding="utf-8")
    session_ledger.write_ledger("s1", [HumanMessage(content="新的一句话")])
    data = json.loads((tmp_path / "s1.json").read_text(encoding="utf-8"))
    assert data["task"] == "新的一句话"
    assert "rules" not in data and "open" not in data
    assert data["total_turns"] == 1
    assert data["turns"][0]["user"] == "新的一句话"


def test_old_format_file_still_renders(tmp_path, monkeypatch):
    """旧文件带 rules/open/did 也不报错：渲染层只认 task/turns，无需迁移。"""
    monkeypatch.setattr(
        session_ledger, "ledger_path", lambda sid: tmp_path / f"{sid}.json"
    )
    legacy = {
        "task": "旧任务",
        "rules": ["旧约束"],
        "turns": [{"n": 1, "user": "旧回合", "did": [], "final": "旧结论"}],
        "total_turns": 1,
        "open": [],
    }
    (tmp_path / "s2.json").write_text(json.dumps(legacy), encoding="utf-8")
    rendered = session_ledger.render_ledger(session_ledger.read_ledger("s2"))
    assert "旧回合" in rendered and "旧结论" in rendered
    assert "旧约束" not in rendered


def test_read_missing_or_broken_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(
        session_ledger, "ledger_path", lambda sid: tmp_path / f"{sid}.json"
    )
    assert session_ledger.read_ledger("nope") is None
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    assert session_ledger.read_ledger("bad") is None
