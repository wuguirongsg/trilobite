"""Proactive conversation uses fresh angles and never re-enters old tool work."""
import asyncio

import pytest
from langchain_core.messages import AIMessageChunk

from test_voice_dialogue_emotion import _service
from tlb_agent.voice import affect, dialogue, react, threads
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.threads import ThreadTurn


@pytest.fixture
def conversation(monkeypatch, tmp_path):
    turns = [ThreadTurn(role="user", content="深圳今天天气怎么样？"),
             ThreadTurn(role="assistant", content="深圳今天二十度，天气面板已打开。"),
             ThreadTurn(role="user", content="先不用了。")]
    class Store:
        def __init__(self, _root):
            pass
        def turns(self, _thread):
            return list(turns)
        def list_threads(self, **_kwargs):
            return []
    monkeypatch.setattr(threads, "VoiceThreadStore", Store)
    monkeypatch.setattr("tlb_agent.core.paths.data_root", lambda: tmp_path)
    return turns


def test_topic_angle_changes_across_conversations_without_changing_the_ledger(conversation):
    angles = []
    for index in range(5):
        before = list(conversation)
        note = react._proactive_system_note("thread", 0)
        angles.append(note.split("【这次的切入角度】", 1)[1].split("\n", 1)[0])
        assert conversation == before
        assert "先不用了。" in note
        conversation.append(ThreadTurn(role="assistant", content=f"之前说过的话题{index}"))
    assert len(set(angles)) == 5


def test_closing_attempt_does_not_open_another_topic_or_supply_a_fixed_goodbye(conversation):
    note = react._proactive_system_note("thread", 1)
    assert "【这次的切入角度】" not in note
    assert "不提出问题" in note and "说完就彻底安静" in note
    assert "那我先不打扰，需要就叫我" not in note


@pytest.mark.parametrize("session_id", [None, "scoped-session"])
@pytest.mark.parametrize("attempt", [0, 1])
def test_proactive_stream_uses_one_plain_model_without_tools_or_fake_user_activity(
        monkeypatch, tmp_path, conversation, session_id, attempt):
    async def exercise():
        seen, sentiments, stimuli = [], [], []
        class Model:
            def bind_tools(self, *_args, **_kwargs):
                raise AssertionError("proactive chat must not bind the tool catalogue")
            async def astream(self, messages):
                seen.append(messages)
                yield AIMessageChunk(content="我有个歪主意。")
        options = []
        def model(_settings, inference, **_kwargs):
            options.append(inference)
            return Model()
        monkeypatch.setattr(dialogue, "get_llm", model)
        def no_global_history():
            raise AssertionError("a new topic does not need another global-memory read")
        monkeypatch.setattr(dialogue, "_history_block", no_global_history)
        async def audio(_service, _text, **_kwargs):
            return b"\0\0"
        monkeypatch.setattr(dialogue, "_local_pcm", audio)
        async def sentiment(**kwargs):
            sentiments.append(kwargs)
        monkeypatch.setattr(dialogue, "judge_sentiment", sentiment)
        original = affect.stimulate
        def stimulate(state, event, *args, **kwargs):
            stimuli.append(event)
            return original(state, event, *args, **kwargs)
        monkeypatch.setattr(affect, "stimulate", stimulate)
        req = DialogueRequest(request_id="proactive", window_id="companion-control", thread_id="thread",
            session_id=session_id, turn_revision=1 if session_id else None,
            proactive=True, proactive_attempt=attempt, language="zh",
            messages=[{"role": "assistant", "content": "天气面板已打开。"},
                      {"role": "user", "content": "先不用了。"},
                      {"role": "user", "content": "……"}])
        service = _service(tmp_path)  # Intentionally has no tool manager.
        events = [event async for event in dialogue.reply_events(req, service)]
        await asyncio.sleep(0)
        assert len(seen) == len(options) == 1
        assert options[0].max_output_tokens == 512
        system = seen[0][0].content
        assert "不是待续任务" in system
        assert ("【这次的切入角度】" in system) == (attempt == 0)
        assert seen[0][-1].content == "（主动开口）"
        assert "……" not in str(seen[0])
        assert not sentiments and "user_spoke" not in stimuli
        assert not service.speech_replies and not service.user_response_waits
        assert not [event for event in events if event["type"] == "tool_progress"]
        assert events[-1]["type"] == "done"
        sentence = next(event for event in events if event["type"] == "sentence")
        assert sentence["text"] == "我有个歪主意。"
        assert sentence["model_first_token_ms"] is not None
    asyncio.run(exercise())
