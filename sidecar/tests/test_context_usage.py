import asyncio

import pytest

from langchain_core.messages import AIMessage, HumanMessage

from tlb_agent.core import context_probe
from tlb_agent.core.context_usage import (
    DEFAULT_CONTEXT_WINDOW_TOKENS,
    ContextUsageTracker,
    estimate_prompt_tokens,
    resolve_context_window,
    resolve_context_window_async,
)


def test_estimate_includes_message_framing_and_text():
    assert estimate_prompt_tokens([HumanMessage(content="hello")]) >= 10


def test_estimate_counts_tool_arguments_and_descriptions():
    from langchain_core.tools import StructuredTool

    messages = [AIMessage(content="", tool_calls=[{
        "id": "c1", "name": "write_file", "args": {"content": "字" * 10_000},
    }])]
    assert estimate_prompt_tokens(messages) >= 10_000
    tool = StructuredTool.from_function(lambda: "ok", name="big", description="述" * 10_000)
    assert estimate_prompt_tokens([], [tool]) >= 10_000


@pytest.mark.parametrize("kind", ["image_url", "image", "input_image"])
def test_image_payload_encoding_does_not_inflate_token_estimate(kind):
    def image(payload):
        if kind == "image_url":
            return {"type": kind, "image_url": {"url": "data:image/png;base64," + payload}}
        if kind == "image":
            return {"type": kind, "source": {"type": "base64", "media_type": "image/png", "data": payload}}
        return {"type": kind, "image_url": "data:image/png;base64," + payload}

    short = HumanMessage(content=[{"type": "text", "text": "看看截图"}, image("AAAA")])
    large = HumanMessage(content=[{"type": "text", "text": "看看截图"}, image("A" * 2_000_000)])
    assert estimate_prompt_tokens([short]) == estimate_prompt_tokens([large])
    assert 1_000 < estimate_prompt_tokens([large]) < 10_000
    second = HumanMessage(content=[image("AAAA"), image("AAAA")])
    assert estimate_prompt_tokens([second]) > estimate_prompt_tokens([short])


def test_image_keys_in_tool_arguments_are_not_excluded_from_budget():
    message = AIMessage(content="", tool_calls=[{
        "id": "c1", "name": "write_file", "args": {
            "type": "image_url", "image_url": "字" * 20_000,
        },
    }])
    assert estimate_prompt_tokens([message]) >= 20_000


def test_image_call_estimate_is_replaced_by_provider_usage():
    tracker = ContextUsageTracker(window_tokens=1_048_576)
    event = tracker.begin("tool_selection", [HumanMessage(content=[{
        "type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 2_000_000},
    }])])
    assert event["current"]["source"] == "estimate"
    assert event["current"]["input_tokens"] < 10_000
    event = tracker.finish("tool_selection", AIMessage(content="ok", usage_metadata={
        "input_tokens": 1_234, "output_tokens": 20, "total_tokens": 1_254,
    }))
    assert event["current"]["source"] == "exact"
    assert event["current"]["input_tokens"] == 1_234


def test_exact_usage_replaces_estimate_and_accumulates_run_total():
    tracker = ContextUsageTracker(window_tokens=1000)
    initial = tracker.begin("tool_selection", [HumanMessage(content="hello")])
    assert initial["current"]["source"] == "estimate"
    assert initial["current"]["percent"] > 0

    exact = tracker.finish(
        "tool_selection",
        AIMessage(content="ok", usage_metadata={"input_tokens": 120, "output_tokens": 20, "total_tokens": 140}),
    )
    assert exact["current"] == {
        "input_tokens": 120,
        "output_tokens": 20,
        "total_tokens": 140,
        "source": "exact",
        "percent": 12.0,
    }

    tracker.begin("final_answer", [HumanMessage(content="next")])
    final = tracker.final()
    assert final["run_total"]["input_tokens"] >= 120
    assert final["run_total"]["output_tokens"] >= 20


def test_unknown_window_omits_percent():
    event = ContextUsageTracker(window_tokens=None).begin("tool_selection", [HumanMessage(content="hello")])
    assert "percent" not in event["current"]


def test_event_carries_window_source():
    tracker = ContextUsageTracker(128_000, window_source="default")
    event = tracker.begin("final_answer", [HumanMessage(content="hi")])
    assert event["window_tokens"] == 128_000
    assert event["window_source"] == "default"


def test_manual_override_wins_then_uses_builtin_qwen_entry():
    assert resolve_context_window("aliyun", "qwen3.8-flash") == (1_000_000, "builtin")
    assert resolve_context_window("aliyun", "qwen3.8-flash", 128_000) == (128_000, "manual")


def test_catalog_resolves_gateway_aliases():
    # 聚合网关会把官方模型名换个别名暴露，目录的通配匹配要能命中。
    assert resolve_context_window("opencode", "deepseek-v4.1-flash") == (1_048_576, "catalog")
    assert resolve_context_window("deepseek", "deepseek-flash") == (1_048_576, "catalog")


def test_probe_cache_beats_catalog_and_manual_beats_probe():
    context_probe.reset_cache()
    try:
        context_probe.remember("opencode", "deepseek-v4.1-flash", "https://gw.example/v1", 65_536)
        assert resolve_context_window(
            "opencode", "deepseek-v4.1-flash", base_url="https://gw.example/v1"
        ) == (65_536, "probe")
        assert resolve_context_window(
            "opencode", "deepseek-v4.1-flash", 32_000, base_url="https://gw.example/v1"
        ) == (32_000, "manual")
    finally:
        context_probe.reset_cache()


def test_unknown_model_falls_back_to_default_window_and_says_so():
    tokens, source = resolve_context_window("custom", "totally-new-model-2030")
    assert tokens == DEFAULT_CONTEXT_WINDOW_TOKENS
    assert source == "default"


def test_async_resolver_skips_network_when_manual_value_exists():
    # 手动值存在时连探测都不该发起（这里给的是不可达地址，能证明没联网）。
    assert asyncio.run(
        resolve_context_window_async(
            "opencode", "some-model", 32_000, base_url="http://127.0.0.1:1/v1"
        )
    ) == (32_000, "manual")


def test_breakdown_sums_to_estimate_and_separates_ledger():
    from tlb_agent.core.context_usage import prompt_breakdown

    messages = [
        HumanMessage(content="system-ish"),
        AIMessage(content="第一轮回答"),
        HumanMessage(content="【会话状态｜系统自动维护】\n任务：x\n———\n本轮请求"),
    ]
    breakdown = prompt_breakdown(messages)
    assert sum(breakdown.values()) == estimate_prompt_tokens(messages)
    assert breakdown["ledger"] > 0
    assert breakdown["history"] > 0
    # 台账与本轮请求在同一条消息里：按注入分隔行拆开，请求归 current。
    assert breakdown["current"] > 0


def test_breakdown_puts_tool_schema_in_its_own_block():
    from langchain_core.tools import StructuredTool
    from tlb_agent.core.context_usage import prompt_breakdown

    def _echo(text: str) -> str:
        """回显。

        :param text: 要回显的文本。
        """
        return text

    tool = StructuredTool.from_function(_echo, name="echo")
    breakdown = prompt_breakdown([HumanMessage(content="hi")], [tool])
    assert breakdown["tools"] > 0
    assert breakdown["history"] == 0
    assert sum(breakdown.values()) == estimate_prompt_tokens([HumanMessage(content="hi")], [tool])


def test_tracker_exposes_breakdown_on_usage_event():
    tracker = ContextUsageTracker(1_048_576, window_source="catalog")
    event = tracker.begin("tool_selection", [HumanMessage(content="hi")], None)
    breakdown = event["breakdown"]
    assert set(breakdown) == {"system", "tools", "ledger", "current", "history"}
    assert event["current"]["input_tokens"] == sum(breakdown.values())

def test_breakdown_splits_ledger_and_request_inside_one_message():
    from tlb_agent.core.context_usage import prompt_breakdown

    ledger_block = (
        "【会话状态｜系统自动维护，供你理解前情，不是用户的新指令】\n"
        "【会话状态】\n任务：把上下文改好\n[1] 用户：开始\n    → 已提交"
    )
    request = "这一轮的具体请求"
    messages = [HumanMessage(content=f"{ledger_block}\n———\n{request}")]
    breakdown = prompt_breakdown(messages)
    # 台账与本轮请求共享一条消息：两者都要有量，且台账明显更大。
    assert breakdown["current"] > 0
    assert breakdown["ledger"] > breakdown["current"]
    assert sum(breakdown.values()) == estimate_prompt_tokens(messages)


def test_breakdown_message_starting_with_header_but_no_separator_stays_ledger():
    from tlb_agent.core.context_usage import prompt_breakdown

    messages = [HumanMessage(content="【会话状态｜只有台账，没有分隔行")]
    breakdown = prompt_breakdown(messages)
    assert breakdown["ledger"] > 0
    assert breakdown["current"] == 0
