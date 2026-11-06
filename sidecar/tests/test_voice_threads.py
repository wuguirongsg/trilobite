"""语音会话段（REQ-196）：切分只看空闲间隔与容量，不看日历。"""
import json
from datetime import datetime, timezone

from tlb_agent.memory.event_capture import record_voice_turn
from tlb_agent.voice import threads
from tlb_agent.voice.threads import ThreadTurn, VoiceThreadStore, carry_over_text

BASE = 1_700_000_000.0


def say(root, thread_id, role, text, moment):
    """一轮真实的落盘：正文进 voice-turns.jsonl，边界进索引。"""
    record_voice_turn(root, turn_id=f"{thread_id}-{role}-{moment}", role=role, text=text,
                      created_at=moment, thread_id=thread_id)
    VoiceThreadStore(root).record(thread_id, role, text, now=moment)


def test_idle_within_threshold_continues_same_thread(tmp_path):
    store = VoiceThreadStore(tmp_path)
    view = store.resolve(now=BASE)
    say(tmp_path, view.thread_id, "user", "今天有点累", BASE)
    say(tmp_path, view.thread_id, "assistant", "那就早点休息", BASE + 1)

    again = store.resolve(now=BASE + 29 * 60)

    assert again.thread_id == view.thread_id
    assert again.resumed is True
    assert [turn.content for turn in again.recent] == ["今天有点累", "那就早点休息"]
    assert again.carry_over == ""


def test_cross_midnight_stays_same_thread(tmp_path):
    """23:50 与 00:10 只隔 20 分钟——日界不是切分依据。"""
    before = datetime(2026, 11, 5, 23, 50, tzinfo=timezone.utc).timestamp()
    after = datetime(2026, 11, 6, 0, 10, tzinfo=timezone.utc).timestamp()
    store = VoiceThreadStore(tmp_path)
    view = store.resolve(now=before)
    say(tmp_path, view.thread_id, "user", "我接着说昨天那件事", before)

    again = store.resolve(now=after)

    assert again.thread_id == view.thread_id
    assert again.resumed is True
    assert [turn.content for turn in again.recent] == ["我接着说昨天那件事"]


def test_idle_over_threshold_starts_new_thread_with_carry_over(tmp_path):
    store = VoiceThreadStore(tmp_path)
    first = store.resolve(now=BASE)
    say(tmp_path, first.thread_id, "user", "我在写一个语音记忆的方案", BASE)
    say(tmp_path, first.thread_id, "assistant", "说到方案的第二部分了", BASE + 1)

    second = store.resolve(now=BASE + 31 * 60)

    assert second.thread_id != first.thread_id
    assert second.resumed is False
    assert second.recent == []
    assert "语音记忆" in second.carry_over
    assert "说到方案的第二部分了" in second.carry_over
    # 交接存进索引，等 /dialogue 那一轮来取；而且只能取一次。
    assert "语音记忆" in store.pending_carry_over(second.thread_id)
    assert store.pending_carry_over(second.thread_id) == ""


def test_capacity_forces_new_thread_even_without_idle_gap(tmp_path):
    store = VoiceThreadStore(tmp_path)
    view = store.resolve(now=BASE)
    for index in range(threads.MAX_TURNS):
        store.record(view.thread_id, "user", f"第{index}句", now=BASE + index)

    again = store.resolve(now=BASE + threads.MAX_TURNS + 1)

    assert again.thread_id != view.thread_id
    assert again.resumed is False


def test_clock_rollback_continues_thread(tmp_path):
    """休眠唤醒后系统时间可能倒退：不知道隔了多久时，继续比凭空失忆更保守。"""
    store = VoiceThreadStore(tmp_path)
    view = store.resolve(now=BASE)
    say(tmp_path, view.thread_id, "user", "在说一件事", BASE)

    again = store.resolve(now=BASE - 600)

    assert again.thread_id == view.thread_id


def test_previous_switches_back_to_earlier_thread(tmp_path):
    store = VoiceThreadStore(tmp_path)
    first = store.resolve(now=BASE)
    say(tmp_path, first.thread_id, "user", "第一段的话", BASE)
    second = store.resolve(now=BASE + 3600)
    say(tmp_path, second.thread_id, "user", "第二段的话", BASE + 3600)

    back = store.previous(now=BASE + 3700)

    assert back is not None
    assert back.thread_id == first.thread_id
    assert [turn.content for turn in back.recent] == ["第一段的话"]
    # 切回去之后，后续轮次应该落到这一段
    assert store.resolve(now=BASE + 3800).thread_id == first.thread_id


def test_previous_is_none_when_only_one_thread(tmp_path):
    store = VoiceThreadStore(tmp_path)
    store.resolve(now=BASE)

    assert store.previous(now=BASE + 60) is None


def test_carry_over_keeps_opening_and_tail_within_budget():
    turns = [ThreadTurn("user", "开头这句交代了主题：" + "很长的描述" * 40)]
    turns += [ThreadTurn("assistant", f"中间第{index}句") for index in range(5)]
    turns += [ThreadTurn("user", "最后一句"), ThreadTurn("assistant", "最后回一句")]

    text = carry_over_text(turns)

    assert len(text) <= threads.CARRY_OVER_CHARS
    assert text.startswith("这段开头是：")
    assert text.endswith("最后回一句")


def test_carry_over_empty_without_turns():
    assert carry_over_text([]) == ""
    assert carry_over_text([ThreadTurn("user", "   ")]) == ""


def test_turns_skips_legacy_rows_without_thread_id(tmp_path):
    path = tmp_path / "memory" / "events-v1" / "voice-turns.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"turn_id": "old:user", "role": "user", "text": "旧的一行"}, ensure_ascii=False) + "\n"
        + "{ 坏行\n",
        encoding="utf-8",
    )
    store = VoiceThreadStore(tmp_path)

    assert store.turns("whatever") == []


def test_resolve_prunes_empty_threads(tmp_path):
    store = VoiceThreadStore(tmp_path)
    store.resolve(now=BASE)  # 打开就关：没有任何轮次

    store.resolve(now=BASE + 3600)

    index = json.loads((tmp_path / "voice" / "threads.json").read_text(encoding="utf-8"))
    assert len(index["threads"]) == 1
    assert index["threads"][0]["turns"] == 0


def test_corrupted_index_degrades_to_fresh_thread(tmp_path):
    path = tmp_path / "voice" / "threads.json"
    path.parent.mkdir(parents=True)
    path.write_text("不是 json", encoding="utf-8")

    view = VoiceThreadStore(tmp_path).resolve(now=BASE)

    assert view.thread_id
    assert view.resumed is False



# ── REQ-197：历史列表与工具链 ───────────────────────────────────────────────

def test_list_threads_orders_by_recent_activity_and_skips_empty(tmp_path):
    store = VoiceThreadStore(tmp_path)
    first = store.resolve(now=BASE)
    say(tmp_path, first.thread_id, "user", "第一段聊的是部署流程", BASE)
    later = store.resolve(now=BASE + 3600)
    say(tmp_path, later.thread_id, "user", "第二段问的是测试情况", BASE + 3600)

    items = store.list_threads()

    assert [item.thread_id for item in items] == [later.thread_id, first.thread_id]
    assert items[0].preview.startswith("第二段")
    assert items[0].turns == 1
    # 打开就关、没有轮次的段不进历史
    assert all(item.turns > 0 for item in items)


def test_tools_round_trip_with_turn(tmp_path):
    store = VoiceThreadStore(tmp_path)
    view = store.resolve(now=BASE)
    record_voice_turn(tmp_path, turn_id="t1:assistant", role="assistant", text="现在三点",
                      created_at=BASE, thread_id=view.thread_id,
                      tools=[{"name": "get_current_time", "args": "{}", "ok": True, "error": "", "ms": 3},
                             {"name": "read_file", "args": "{\"path\":\"a.md\"}", "ok": False,
                              "error": "not_found", "ms": 7}])
    store.record(view.thread_id, "assistant", "现在三点", now=BASE)

    turn = store.turns(view.thread_id)[0]

    assert [tool["name"] for tool in turn.tools] == ["get_current_time", "read_file"]
    assert turn.tools[1]["ok"] is False
    assert store.list_threads()[0].has_tools is True


def test_legacy_turn_without_tools_reads_as_empty(tmp_path):
    """REQ-196 之前写入的行没有 tools 字段，回看时必须照常显示。"""
    store = VoiceThreadStore(tmp_path)
    view = store.resolve(now=BASE)
    say(tmp_path, view.thread_id, "user", "旧的一轮", BASE)

    turn = store.turns(view.thread_id)[0]

    assert turn.content == "旧的一轮"
    assert turn.tools == ()
    assert store.list_threads()[0].has_tools is False


def test_tools_field_ignores_non_dict_items(tmp_path):
    """坏数据不该让整段历史读不出来。"""
    path = tmp_path / "memory" / "events-v1" / "voice-turns.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"turn_id": "x:assistant", "role": "assistant", "text": "好",
                                "thread_id": "t", "tools": ["坏东西", {"name": "ok"}]},
                               ensure_ascii=False) + "\n", encoding="utf-8")
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "threads.json").write_text(
        json.dumps({"threads": [{"id": "t", "started_at": BASE, "last_at": BASE, "turns": 1}],
                    "active": "t"}), encoding="utf-8")

    turns = VoiceThreadStore(tmp_path).turns("t")

    assert [tool["name"] for tool in turns[0].tools] == ["ok"]
