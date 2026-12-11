"""机器人必须读得到自己与用户的语音对话，且不能把它和主智能体的历史混说。

线上表现：用户问「我们昨天聊过啥」，机器人返回的全是主智能体（协作工作台）的
对话内容——语音轮次落在 voice-turns.jsonl，而历史检索只查 conversations/ 索引，
两条账本从来没接上。这里钉住三件事：语音账本进检索、两类来源分开标注、回读窗口。
"""

import json
import time
from types import SimpleNamespace

import pytest

from tlb_agent.voice import voice_history
from tlb_agent.voice.context_queries import read_context


def prepare(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(data))

    # 主智能体账本：内容故意和语音话题不同，方便断言"没有串台"。
    conv = data / "conversations"
    conv.mkdir()
    (conv / "_index.json").write_text(json.dumps(
        [{"id": "main-1", "title": "长对话列表懒加载", "owner": "main_agent"}]
    ), encoding="utf-8")
    (conv / "main-1.json").write_text(json.dumps(
        [{"role": "user", "messageId": "m1", "content": "主智能体那边讨论的分页方案"},
         {"role": "assistant", "messageId": "m2", "content": "先按每窗十条加载"}]
    ), encoding="utf-8")

    # 语音账本：昨天一段（问天气），今天一段（数学题）。
    now = time.time()
    yesterday = voice_history._day_start(voice_history._local(now), 1).timestamp()
    rows = [
        {"turn_id": "y:user", "thread_id": "th-yesterday", "role": "user",
         "text": "你帮我看下深圳的天气怎么样", "created_at": yesterday + 3600},
        {"turn_id": "y:assistant", "thread_id": "th-yesterday", "role": "assistant",
         "text": "深圳今天多云，最高二十六度", "created_at": yesterday + 3660},
        {"turn_id": "t:user", "thread_id": "th-today", "role": "user",
         "text": "屏幕上那道数学题你帮我讲讲", "created_at": now - 900},
        {"turn_id": "t:assistant", "thread_id": "th-today", "role": "assistant",
         "text": "先看题目给的约束条件", "created_at": now - 840},
    ]
    ledger = data / "memory" / "events-v1"
    ledger.mkdir(parents=True)
    (ledger / "voice-turns.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8"
    )
    (data / "memory/conversations-v1/lancedb").mkdir(parents=True)
    return data


def search_args(**values):
    base = {"query": "x", "k": 3}
    base.update(values)
    return base


def test_yesterday_question_lands_on_own_voice_thread(tmp_path, monkeypatch):
    data = prepare(tmp_path, monkeypatch)
    from tlb_agent.rag.conversation_index import ConversationSemanticIndex

    monkeypatch.setattr(
        ConversationSemanticIndex, "get",
        lambda *_: SimpleNamespace(search=lambda *a, **k: []),
    )
    result = read_context("search_conversation_history", search_args(query="我们昨天聊过啥"), None, None)

    first = result["hits"][0]
    assert first["channel"] == "robot_voice"
    assert first["conversation_id"] == "th-yesterday"
    assert first["start_message_id"] == "y:user"
    assert "天气" in first["text"]
    assert result["channels"]["robot_voice"]["hits"] == 1
    assert result["channels"]["main_agent"]["hits"] == 0


def test_main_agent_hits_are_labelled_and_never_masquerade_as_voice(tmp_path, monkeypatch):
    data = prepare(tmp_path, monkeypatch)
    from tlb_agent.rag.conversation_index import ConversationSemanticIndex

    monkeypatch.setattr(
        ConversationSemanticIndex, "get",
        lambda *_: SimpleNamespace(search=lambda *a, **k: [{
            "conversation_id": "main-1", "project_id": "", "start_message_id": "m2",
            "speaker": "assistant", "text": "分页方案", "created_at": 1,
        }]),
    )
    result = read_context("search_conversation_history", search_args(query="分页方案"), None, None)

    channels = {hit["channel"] for hit in result["hits"]}
    assert "main_agent" in channels
    main = next(hit for hit in result["hits"] if hit["channel"] == "main_agent")
    assert main["conversation_id"] == "main-1"
    assert "主智能体" in main["channel_label"]
    assert result["channels"]["main_agent"]["hits"] == 1


def test_voice_history_is_readable_with_window_and_anchor_fallback(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    window = read_context("read_conversation_history", {
        "conversation_id": "th-yesterday", "anchor_message_id": "y:assistant",
        "before": 1, "after": 1,
    }, None, None)
    assert window["scope"] == "voice_session" and window["channel"] == "robot_voice"
    assert [m["role"] for m in window["messages"]] == ["user", "assistant"]
    assert window["anchor_missing"] is False
    assert window["total_visible"] == 2

    fallback = read_context("read_conversation_history", {
        "conversation_id": "th-yesterday", "anchor_message_id": "absent",
        "before": 1, "after": 1,
    }, None, None)
    assert fallback["anchor_missing"] is True
    assert fallback["messages"], "锚点对不上时也要给出该段末尾内容，而不是报错"


def test_search_without_any_source_reports_unavailable_instead_of_empty(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(data))
    with pytest.raises(ValueError, match="index_unavailable"):
        read_context("search_conversation_history", search_args(query="以前聊过什么"), None, None)


def test_time_window_understands_yesterday_and_recent_days():
    now = time.time()
    start, end = voice_history.time_window("昨天聊过什么", now)
    assert end - start == pytest.approx(86400.0)
    assert start < now
    start, end = voice_history.time_window("最近三天的对话", now)
    assert end == pytest.approx(now)
    assert start == pytest.approx(now - 3 * 86400.0)
    assert voice_history.time_window("还记得那个方案吗", now) is None


def test_unknown_thread_is_not_mistaken_for_a_conversation(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="history_scope_mismatch"):
        read_context("read_conversation_history", {
            "conversation_id": "not-a-thread", "anchor_message_id": "x",
        }, None, None)
    assert voice_history.read_thread(tmp_path / "data", "not-a-thread") is None
