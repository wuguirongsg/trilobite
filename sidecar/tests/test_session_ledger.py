"""会话状态台账（P2 影子阶段）的抽取与落盘约束。"""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core import session_ledger


def _assistant_with_call(name: str, call_id: str, args: dict) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"id": call_id, "name": name, "args": args}],
    )


def test_goal_is_first_user_line():
    messages = [
        SystemMessage(content="系统"),
        HumanMessage(content="帮我把上下文机制理顺\n顺手看看工具轨迹"),
        HumanMessage(content="另外别忘了提交"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["goal"] == "帮我把上下文机制理顺"


def test_constraints_are_collected_from_user_turns():
    messages = [
        HumanMessage(content="改一下历史压缩。不要一次改多层，先看效果再提交。"),
        HumanMessage(content="另外，只列主题不铺正文。"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert any("不要一次改多层" in item for item in ledger["constraints"])
    assert any("只列主题" in item for item in ledger["constraints"])


def test_plain_turn_contributes_no_constraint():
    ledger = session_ledger.build_ledger([HumanMessage(content="今天天气怎么样")])
    assert ledger["constraints"] == []


def test_constraints_are_deduped_and_capped():
    repeated = "不要提交。" * 1
    messages = [HumanMessage(content=repeated) for _ in range(20)]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["constraints"] == ["不要提交"]
    assert len(ledger["constraints"]) <= session_ledger.MAX_CONSTRAINTS


def test_done_uses_tool_evidence():
    messages = [
        _assistant_with_call("shell_exec", "c1", {"command": "pytest -q"}),
        ToolMessage(
            tool_call_id="c1",
            content="shell=/bin/sh exit_code=0\n75 passed in 1.69s",
        ),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["done"]
    assert "shell_exec" in ledger["done"][0]
    assert "exit=0" in ledger["done"][0]


def test_folded_output_keeps_only_evidence():
    folded = "【已省略8000字符原始输出；需要细节请重新调用该工具】已更新：docs/x.md updated=true"
    messages = [
        _assistant_with_call("write_file", "c2", {"path": "docs/x.md"}),
        ToolMessage(tool_call_id="c2", content=folded),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["done"] == ["write_file(path=docs/x.md): 已更新：docs/x.md updated=true"]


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
    assert "看图" in ledger["goal"]
    assert any("不要改样式" in item for item in ledger["constraints"])


def test_empty_history_is_empty_ledger():
    ledger = session_ledger.build_ledger([SystemMessage(content="只有系统提示")])
    assert session_ledger.is_empty(ledger)


def test_render_lists_only_present_sections():
    text = session_ledger.render_ledger(
        {"goal": "理顺上下文", "constraints": ["不要一次改多层"], "done": [], "open": []}
    )
    assert "目标：理顺上下文" in text
    assert "不要一次改多层" in text
    assert "已完成" not in text


def test_write_ledger_persists_json(tmp_path, monkeypatch):
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    ledger = session_ledger.write_ledger("sess-1", [HumanMessage(content="不要提交。")])
    assert ledger is not None
    path = tmp_path / "trilobite-chat" / "ledgers" / "sess-1.json"
    assert path.exists()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["constraints"] == ["不要提交"]


def test_write_ledger_skips_empty_and_missing_session(tmp_path, monkeypatch):
    monkeypatch.setattr(session_ledger, "data_root", lambda: tmp_path)
    assert session_ledger.write_ledger("", [HumanMessage(content="不要提交。")]) is None
    assert session_ledger.write_ledger("sess-2", []) is None
    assert not (tmp_path / "trilobite-chat" / "ledgers" / "sess-2.json").exists()



def test_recent_requests_keep_user_intent_without_keyword():
    """真实会话里用户常写「先看效果再提交」，没有「不要/必须」这类词。"""
    messages = [
        HumanMessage(content="P0 和 P1 还比较好理解，P2 和 P3 具体是什么意思？"),
        HumanMessage(content="那就先从 P0 开始吧。开始前先把代码都提交一下"),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["requests"] == [
        "P0 和 P1 还比较好理解，P2 和 P3 具体是什么意思？",
        "那就先从 P0 开始吧。开始前先把代码都提交一下",
    ]


def test_progress_bar_lines_do_not_become_evidence():
    messages = [
        _assistant_with_call("shell_exec", "c9", {"command": "pytest -q"}),
        ToolMessage(
            tool_call_id="c9",
            content="shell=/bin/sh exit_code=0\n.......F.                                        [100%]",
        ),
    ]
    ledger = session_ledger.build_ledger(messages)
    assert ledger["done"] == ['shell_exec(command="pytest -q"): exit=0']
