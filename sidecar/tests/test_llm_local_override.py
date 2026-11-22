"""本地模型的会话绑定地址修正。

本地运行时（llama.cpp / Ollama 等）每次重启都会换端口，会话绑定里存下的
baseUrl 随之失效——用户切回该对话只会看到 Connection error。这里锁定修复口径。
"""

from __future__ import annotations

import asyncio

from tlb_agent.core import host_client, llm
from tlb_agent.core.models import ChatRequest


def _request(provider: str, model: str, base_url: str) -> ChatRequest:
    return ChatRequest(
        messages=[],
        llm_override={"provider": provider, "model": model, "baseUrl": base_url},
    )


def test_local_provider_uses_latest_host_endpoint(monkeypatch):
    seen: list[tuple[str, str]] = []

    def fake_latest(provider: str, model: str) -> str:
        seen.append((provider, model))
        return "http://127.0.0.1:63046/v1"

    monkeypatch.setattr(llm, "latest_local_base_url", fake_latest)

    cfg = asyncio.run(
        llm.prepare_run_llm(
            _request("llamacpp", "tlb-qwen3-5-4b-q4km", "http://127.0.0.1:61431/v1")
        )
    )

    assert cfg["baseUrl"] == "http://127.0.0.1:63046/v1"
    assert seen == [("llamacpp", "tlb-qwen3-5-4b-q4km")]


def test_cloud_provider_keeps_binding_endpoint(monkeypatch):
    seen: list[tuple[str, str]] = []

    def fake_latest(provider: str, model: str) -> str:  # pragma: no cover - 不应被调用
        seen.append((provider, model))
        return "http://127.0.0.1:1/v1"

    monkeypatch.setattr(llm, "latest_local_base_url", fake_latest)

    cfg = asyncio.run(
        llm.prepare_run_llm(
            _request("custom", "gw-model", "https://gw.example.com/v1")
        )
    )

    assert cfg["baseUrl"] == "https://gw.example.com/v1"
    assert seen == []


def test_latest_local_base_url_matches_provider_and_model(monkeypatch):
    monkeypatch.setattr(
        host_client,
        "get_app_config",
        lambda timeout=5: {
            "llm": {
                "profiles": {
                    "llamacpp": {
                        "model": "tlb-qwen3-5-4b-q4km",
                        "baseUrl": "http://127.0.0.1:63046/v1",
                    }
                }
            }
        },
    )

    assert (
        llm.latest_local_base_url("llamacpp", "tlb-qwen3-5-4b-q4km")
        == "http://127.0.0.1:63046/v1"
    )
    # 模型对不上时不要拿别的模型的地址顶替
    assert llm.latest_local_base_url("llamacpp", "another-model") is None
    # 未登记的 provider 也不返回地址
    assert llm.latest_local_base_url("ollama", "tlb-qwen3-5-4b-q4km") is None


def test_latest_local_base_url_survives_host_failure(monkeypatch):
    def boom(timeout=5):
        raise RuntimeError("host unreachable")

    monkeypatch.setattr(host_client, "get_app_config", boom)

    # 取不到新地址时返回 None，调用方保留原值，而不是把地址抹成空串
    assert llm.latest_local_base_url("llamacpp", "tlb-qwen3-5-4b-q4km") is None
