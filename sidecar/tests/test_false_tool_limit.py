"""反虚假自述：模型零工具调用却自称"到达工具调用上限"时应被识破。"""

from __future__ import annotations

from tlb_agent.agents.research_agent import (
    _MAX_FALSE_LIMIT_RETRIES,
    _claims_tool_limit,
    _previous_turn_truncated,
)


class _Msg:
    def __init__(self, role: str, content: str) -> None:
        self.role = role
        self.content = content


def test_detects_self_reported_limit() -> None:
    samples = [
        "本轮再次到达工具调用上限。条目 3–8 仍未完成。",
        "本轮已到工具调用上限，我停下来说明进展。",
        "本轮我无法调用工具（到上限），所以只能用文字回答。",
        "我已经到达了工具调用上限。",
        "工具调用次数已达上限，无法继续。",
    ]
    for s in samples:
        assert _claims_tool_limit(s), s


def test_does_not_flag_normal_answers() -> None:
    samples = [
        "",  # 空正文
        "工具调用上限默认是 100，范围 5–100。",  # 讨论设置，不是自称受限
        "你想把工具调用上限调高吗？",
        "已完成条目 1 与条目 2，下一步做条目 3。",
        "磁盘已用到 373 GB，接近上限。",
    ]
    for s in samples:
        assert not _claims_tool_limit(s), s


def test_retry_budget_is_bounded() -> None:
    assert _MAX_FALSE_LIMIT_RETRIES >= 1


def test_previous_turn_truncated_detects_last_assistant() -> None:
    history = [
        _Msg("user", "继续"),
        _Msg("assistant", "本轮再次到达工具调用上限。条目 3–8 仍未完成。"),
    ]
    assert _previous_turn_truncated(history) is True


def test_previous_turn_truncated_ignores_trailing_user_message() -> None:
    # 只看最后一条 assistant，不受其后 user 消息影响
    history = [
        _Msg("assistant", "已完成条目 1、2。"),
        _Msg("user", "继续"),
    ]
    assert _previous_turn_truncated(history) is False


def test_previous_turn_truncated_false_for_normal_answer() -> None:
    history = [
        _Msg("user", "上限是多少"),
        _Msg("assistant", "工具调用上限默认是 100。"),
    ]
    assert _previous_turn_truncated(history) is False


def test_previous_turn_truncated_handles_empty() -> None:
    assert _previous_turn_truncated([]) is False
