"""主动开口占位不进入上下文（REQ-292 修正）。

为什么单独一层判据：用户侧占位「……」一旦落进账本，会沿着三条路回到模型眼前——
历史消息、交接摘要、主动开口素材。线上真实出现过一次：模型读到一串
「用户：……」，于是在回答里问「我每条消息前都会出现省略号，你是不是在测试什么」。

所以判据只写一份（threads.is_prompt_leak），写账本、读账本、交接摘要、开口素材
四个下游共用；这里同时钉住判据本身和「占位不落账本」这条写入侧行为。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import tlb_agent.memory.event_capture as capture
from tlb_agent.voice import react, routes, threads
from tlb_agent.voice.threads import ThreadTurn, is_prompt_leak


@pytest.mark.parametrize("text", ["……", "...", "。。", "… .", "  ……  ", "·"])
def test_placeholder_counts_as_leak(text):
    assert is_prompt_leak("user", text) is True


@pytest.mark.parametrize("text", ["你好", "？", "好的。", "……然后呢", "帮我把这个删掉"])
def test_real_speech_is_not_leak(text):
    # 判据刻意保守：只有「纯省略号/纯分隔符」才算占位。用户真发一个问号、
    # 或一句话里带省略号，都不能被吞掉。
    assert is_prompt_leak("user", text) is False


def test_assistant_ellipsis_is_not_leak():
    # 助手真的可能说「……」作为沉默的表示，那是有意义的内容。
    assert is_prompt_leak("assistant", "……") is False


def test_placeholder_never_written_to_ledger(monkeypatch, tmp_path):
    """写入侧：占位轮不进 voice-turns 账本，真实发言照写。"""
    written: list[dict] = []
    monkeypatch.setattr("tlb_agent.core.paths.data_root", lambda: tmp_path)
    monkeypatch.setattr(capture, "record_voice_turn",
                        lambda *args, **kwargs: written.append(kwargs))

    req = SimpleNamespace(request_id="req-ledger")
    routes.record_dialogue_turn(req, "user", "……", thread_id="thread-ledger")
    assert written == []

    routes.record_dialogue_turn(req, "user", "帮我把这个删掉", thread_id="thread-ledger")
    assert len(written) == 1
    assert written[0]["text"] == "帮我把这个删掉"


def test_proactive_material_skips_placeholder(monkeypatch):
    """读侧：主动开口的素材里不能出现占位轮。"""

    class FakeStore:
        def __init__(self, *_args, **_kwargs):
            pass

        def turns(self, _thread_id):
            return [
                ThreadTurn(role="user", content="……"),
                ThreadTurn(role="user", content="帮我看下磁盘还剩多少"),
                ThreadTurn(role="assistant", content="还剩 42G。"),
            ]

        def list_threads(self, limit=6):  # noqa: ARG002 - 与真实签名一致
            return []

    monkeypatch.setattr(threads, "VoiceThreadStore", FakeStore)

    note = react._proactive_system_note("thread-proactive", 0)
    assert "……" not in note
    assert "帮我看下磁盘还剩多少" in note
    assert "还剩 42G。" in note
