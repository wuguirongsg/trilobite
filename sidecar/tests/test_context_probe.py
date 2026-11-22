from tlb_agent.core import context_probe


def test_models_url_normalizes_transport_roots():
    assert context_probe.models_url("https://gw.example/v1") == "https://gw.example/v1/models"
    assert context_probe.models_url("https://gw.example/v1/") == "https://gw.example/v1/models"
    assert (
        context_probe.models_url("https://gw.example/v1/chat/completions")
        == "https://gw.example/v1/models"
    )
    assert context_probe.models_url("") is None
    assert context_probe.models_url("gw.example/v1") is None


def test_pick_window_accepts_common_gateway_field_names():
    assert context_probe.pick_window({"context_length": 200000}) == 200000
    assert context_probe.pick_window({"max_context_length": 128000}) == 128000
    assert context_probe.pick_window({"top_provider": {"context_length": 65536}}) == 65536
    # 0 和布尔值都不是有效窗口：宁可返回 None 也不要把它当 1。
    assert context_probe.pick_window({"context_length": 0}) is None
    assert context_probe.pick_window({"context_length": True}) is None
    assert context_probe.pick_window({"id": "x"}) is None
    assert context_probe.pick_window(None) is None


def test_match_entry_requires_exact_or_tail_match():
    payload = {
        "data": [
            {"id": "openai/gpt-4o", "context_length": 128000},
            {"id": "gpt-4o-mini", "context_length": 128000},
        ]
    }
    assert context_probe.match_entry(payload, "gpt-4o") == 128000
    assert context_probe.match_entry(payload, "openai/gpt-4o") == 128000
    # 不做包含匹配：gpt-4 不该被匹配到 gpt-4o，否则会显示一个看似合理的错窗口。
    assert context_probe.match_entry(payload, "gpt-4") is None


def test_match_entry_tolerates_unknown_payload_shapes():
    assert context_probe.match_entry(None, "x") is None
    assert context_probe.match_entry({"data": "nope"}, "x") is None
    assert context_probe.match_entry({"models": [{"name": "x", "context_window": 32000}]}, "x") == 32000


def test_negative_cache_prevents_repeat_probe():
    context_probe.reset_cache()
    try:
        # 不可达地址：失败也要落缓存，避免每轮对话都等一次超时。
        assert context_probe.fetch("opencode", "some-model", "http://127.0.0.1:1/v1") is None
        assert context_probe.cached("opencode", "some-model", "http://127.0.0.1:1/v1") is None
    finally:
        context_probe.reset_cache()


def test_remember_populates_cache():
    context_probe.reset_cache()
    try:
        context_probe.remember("opencode", "m1", "https://gw.example/v1", 65536)
        assert context_probe.cached("opencode", "m1", "https://gw.example/v1") == 65536
        # 没有 base_url 就没有可缓存的键，读回来必须是 None。
        assert context_probe.cached("opencode", "m1", None) is None
    finally:
        context_probe.reset_cache()



def test_capabilities_uses_bound_endpoint_and_manual_window(monkeypatch):
    """/llm/capabilities 必须用「这个模型自己的」地址探测，并让手动窗口优先。

    回归：以前它拿全局 base_url 去问本地运行时的 /props（常常指着别的网关），
    探测必然失败，界面只剩 128K 默认值——用户填的窗口等于没填。
    """
    import asyncio

    from tlb_agent import server

    class _Settings:
        tlb_llm_provider = "opencode"
        tlb_llm_model = "deepseek-v4.1-flash"
        tlb_llm_base_url = "https://elsewhere.example/v1"

    monkeypatch.setattr(server, "AgentSettings", lambda: _Settings())
    seen: dict[str, str] = {}

    async def fake_probe(base_url: str) -> int:
        seen["url"] = base_url
        return 8_192

    monkeypatch.setattr(
        "tlb_agent.core.context_probe.probe_local_async", fake_probe
    )

    payload = asyncio.run(server.llm_capabilities(
        provider="llamacpp", model="tlb-qwen3-5-4b-q4km",
        base_url="http://127.0.0.1:17648/v1",
    ))
    assert seen["url"] == "http://127.0.0.1:17648/v1"
    assert payload["context_window_tokens"] == 8_192
    assert payload["context_window_source"] == "local"

    payload = asyncio.run(server.llm_capabilities(
        provider="llamacpp", model="tlb-qwen3-5-4b-q4km",
        context_window_tokens=32_000,
        base_url="http://127.0.0.1:17648/v1",
    ))
    assert payload["context_window_tokens"] == 32_000
    assert payload["context_window_source"] == "manual"
