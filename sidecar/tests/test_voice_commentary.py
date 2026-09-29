import asyncio
import json
import time

from langchain_core.messages import AIMessageChunk
import pytest

from tlb_agent.agents.research_agent import _astream_message_with_thought
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.commentary import CommentaryRound, commentary_enabled


def test_streamed_public_prose_becomes_commentary_only_with_tools():
    class Llm:
        async def astream(self, _messages):
            yield AIMessageChunk(content="", additional_kwargs={"reasoning_content": "不要播报的内部推理"})
            yield AIMessageChunk(content="我先检查配置，")
            yield AIMessageChunk(content="再核对启动流程。", tool_call_chunks=[
                {"name": "read_file", "args": '{"path":"config.json"}', "id": "call1", "index": 0}])

    async def exercise():
        candidate = CommentaryRound()
        async for event in _astream_message_with_thought(Llm(), []):
            candidate.observe(event)
            if event["type"] == "__message__":
                response = event["message"]
        value = candidate.finish(2, has_tools=bool(response.tool_calls))
        assert value["content"] == "我先检查配置，再核对启动流程。"
        assert value["tone"] == "自然"
        assert value["round_id"] == 2 and value["created_at_ms"] <= time.time() * 1000
        assert candidate.finish(2, has_tools=False) is None
        assert candidate.finish(2, has_tools=True, rejected=True) is None
    asyncio.run(exercise())


@pytest.mark.parametrize("prefix,tone", [
    ("[语气:自然]", "自然"), ("[语气:疑问]", "疑问"),
    ("[语气:惊喜]", "惊喜"), ("[语气:轻松]", "轻松"), ("[语气:认真]", "认真"),
    ("[语气： 疑问 ]", "疑问"), ("[语气:狂喜]", "自然"),
    ("[语气:]", "自然"), ("[语气:疑问][语气:惊喜]", "自然"),
])
def test_split_streamed_tone_is_metadata_and_never_reasoning(prefix, tone):
    class Llm:
        async def astream(self, _messages):
            yield AIMessageChunk(content="", additional_kwargs={"reasoning_content": "[语气:认真]不要播报的推理"})
            text = prefix + "这里好像对不上，我再核对一下。"
            for start in range(0, len(text), 2):
                yield AIMessageChunk(content=text[start:start + 2])
            yield AIMessageChunk(content="", tool_call_chunks=[
                {"name": "read_file", "args": '{"path":"config.json"}', "id": "call1", "index": 0}])

    async def exercise():
        candidate = CommentaryRound()
        async for event in _astream_message_with_thought(Llm(), []):
            candidate.observe(event)
        result = candidate.finish(1, has_tools=True)
        assert result["content"] == "这里好像对不上，我再核对一下。"
        assert result["tone"] == tone
        assert candidate.finish(1, has_tools=False) is None
        assert candidate.finish(1, has_tools=True, rejected=True) is None
    asyncio.run(exercise())


@pytest.mark.parametrize("text", [
    "[语气:疑问这里还要确认。", "这里[语气:疑问]还要确认。", "[语气:惊喜]",
    "[语气:疑问]第一步\n第二步", "[语气:惊喜]我来修改 `settings.py`。",
    "[语气:认真]先读取 /Users/me/project/config.json。",
])
def test_invalid_metadata_and_unsuitable_tagged_prose_are_not_spoken(text):
    candidate = CommentaryRound()
    candidate.observe({"type": "thought", "source": "agent_narration", "content": text})
    assert candidate.finish(1, has_tools=True) is None


def test_tone_prefix_does_not_reduce_prose_limit_or_allow_overlong_prose():
    for length in (120, 121, 1000):
        candidate = CommentaryRound()
        candidate.observe({"type": "thought", "source": "agent_narration", "content": "[语气:疑问]" + "字" * length})
        result = candidate.finish(1, has_tools=True)
        if length == 120:
            assert result["content"] == "字" * 120 and result["tone"] == "疑问"
        else:
            assert result is None


@pytest.mark.parametrize("text", ["完整答复" * 100, "我来修改 `settings.py`。", "先读取 /Users/me/project/config.json。", "第一步\n第二步"])
def test_long_answer_code_and_paths_are_skipped_without_truncation(text):
    candidate = CommentaryRound()
    for start in range(0, len(text), 3):
        candidate.observe({"type": "thought", "source": "agent_narration", "content": text[start:start + 3]})
    assert candidate.finish(1, has_tools=True) is None


def test_commentary_prompt_is_opt_in_and_disabled_in_candidates():
    assert not commentary_enabled(AgentSettings(tlb_voice_config="{}"))
    assert not commentary_enabled(AgentSettings(tlb_voice_config="broken"))
    config = json.dumps({"enabled": True, "narration_enabled": True})
    assert commentary_enabled(AgentSettings(tlb_voice_config=config, tlb_voice_allowed=True))
    assert not commentary_enabled(AgentSettings(tlb_voice_config=config, tlb_voice_allowed=False))
