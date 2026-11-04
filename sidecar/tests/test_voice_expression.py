import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import tlb_agent.voice.expression as module
from tlb_agent.core.settings import AgentSettings


@pytest.mark.parametrize("tone", ["自然", "疑问", "惊喜", "轻松", "认真"])
def test_validated_script_has_only_short_speech_and_named_tone(tone):
    payload = json.dumps({"text": " 哦，找到这几项了，我再看看具体内容。 ", "tone": tone}, ensure_ascii=False)
    for content in (payload, "```json\n" + payload + "\n```"):
        script = module.parse_expression(content)
        assert script.text == "哦，找到这几项了，我再看看具体内容。"
        assert script.tone == tone


@pytest.mark.parametrize("content", [
    "好的，我看看。", "not JSON", [{"type": "text", "text": "好的，我看看。"}],
    '{"text":"好的，我看看。","tone":"开心"}',
    '{"text":12,"tone":"自然"}',
    '{"text":"好的，我看看。","tone":"自然","reasoning":"秘密"}',
] + [json.dumps({"text": text, "tone": "自然"}, ensure_ascii=False) for text in (
    "嗯", "长" * 121, "查看 /private/data.txt", "查看 `secret` 代码", "第一行\n第二行",
    "[语气:自然]好的，我看看。", "[ 语气 :自然]好的，我看看。", "我看看[语气:疑问]内容。",
)])
def test_invalid_output_never_becomes_speech(content):
    assert module.parse_expression(content) is None


def test_invocation_uses_run_model_and_small_tool_free_context(monkeypatch):
    async def exercise():
        bound, reset, calls = [], [], []
        monkeypatch.setattr(module, "bind_llm_override", lambda value: bound.append(value) or "binding")
        monkeypatch.setattr(module, "reset_llm_override", reset.append)
        llm = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
            content='{"text":"好的，我看看这些任务。","tone":"自然"}')))
        def get_llm(settings, options, **kwargs):
            calls.append((settings, options, kwargs))
            return llm
        monkeypatch.setattr(module, "get_llm", get_llm)
        settings = AgentSettings()
        override = {"provider": "deepseek", "model": "run-model"}
        result = await module.generate_expression(settings=settings, override=override, conversation_id="c1",
            task="用户问题", progress="准备读取任务", previous="哦，找到这些项目了。")
        assert result.text == "好的，我看看这些任务。"
        assert bound == [override] and reset == ["binding"]
        assert calls[0][1].reasoning_effort == "none" and calls[0][1].max_output_tokens == 256
        assert calls[0][2] == {"session_id": "c1"}
        messages = llm.ainvoke.call_args.args[0]
        assert [message.type for message in messages] == ["system", "human"]
        data = json.loads(messages[1].content)
        assert data["当前公开进展"] == "准备读取任务"
        assert data["上一条口语稿"] == "哦，找到这些项目了。" and not data["第一条进展"]
        assert llm.ainvoke.call_args.kwargs == {}
    asyncio.run(exercise())


@pytest.mark.parametrize("failure", ["timeout", "exception", "cancel"])
def test_failures_release_binding_and_cancellation_propagates(monkeypatch, failure):
    async def exercise():
        started = asyncio.Event()
        async def invoke(_messages):
            started.set()
            if failure == "exception":
                raise RuntimeError("upstream unavailable")
            await asyncio.Event().wait()
        reset = []
        monkeypatch.setattr(module, "bind_llm_override", lambda _: "binding")
        monkeypatch.setattr(module, "reset_llm_override", reset.append)
        monkeypatch.setattr(module, "get_llm", lambda *_args, **_kwargs: SimpleNamespace(ainvoke=invoke))
        pending = asyncio.create_task(module.generate_expression(settings=AgentSettings(), override=None,
            conversation_id="c1", task="task", progress="准备检查内容", timeout=0.02 if failure == "timeout" else 4))
        await started.wait()
        if failure == "cancel":
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        else:
            assert await pending is None
        assert reset == ["binding"]
    asyncio.run(exercise())



def test_english_tone_alias_is_accepted_for_english_replies():
    from tlb_agent.voice.expression import parse_expression

    script = parse_expression('{"text":"The details are in the text.","tone":"natural"}')
    assert script is not None
    assert script.tone == "自然"
    assert parse_expression('{"text":"hi","tone":"cheerful"}') is None
