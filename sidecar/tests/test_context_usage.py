from langchain_core.messages import AIMessage, HumanMessage

from tlb_agent.core.context_usage import ContextUsageTracker, estimate_prompt_tokens, resolve_context_window


def test_estimate_includes_message_framing_and_text():
    assert estimate_prompt_tokens([HumanMessage(content="hello")]) >= 10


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


def test_manual_override_wins_then_uses_official_qwen_catalog_entry():
    assert resolve_context_window("aliyun", "qwen3.8-flash") == 1_000_000
    assert resolve_context_window("aliyun", "qwen3.8-flash", 128_000) == 128_000
    assert resolve_context_window("custom", "qwen3.8-flash") is None


def test_catalog_resolves_gateway_aliases_and_refuses_to_guess_fallbacks():
    # 聚合网关会把官方模型名换个别名暴露，目录的通配匹配要能命中。
    assert resolve_context_window("opencode", "deepseek-v4.1-flash") == 1_048_576
    assert resolve_context_window("deepseek", "deepseek-flash") == 1_048_576
    # 目录兜底条目本身没有窗口数据：未知就是未知，不能编一个数。
    assert resolve_context_window("opencode", "totally-new-model-2030") is None
