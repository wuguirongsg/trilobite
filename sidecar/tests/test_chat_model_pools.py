import asyncio
from types import SimpleNamespace

from tlb_agent.agents import research_agent as agent
from tlb_agent.core import host_client, llm
from tlb_agent.core.chat_admission import chat_admission, provider_pool_key, provider_limit
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.models import ChatRequest


def test_pool_identity_and_local_provider_semantics(monkeypatch):
    monkeypatch.delenv("TLB_CHAT_MAX_CONCURRENCY", raising=False)
    assert provider_pool_key(" DeepSeek ", "") == provider_pool_key(
        "deepseek", "https://API.DEEPSEEK.COM:443/",
    )
    assert provider_pool_key("openai", "") == provider_pool_key(
        "openai", "https://api.openai.com/v1/",
    )
    assert provider_pool_key("custom", "https://proxy/v1?a=1") != provider_pool_key(
        "custom", "https://proxy/v1?a=2",
    )
    assert provider_pool_key("custom", "https://proxy/a") != provider_pool_key(
        "custom", "https://proxy/b",
    )
    for provider in llm.LOCAL_PROVIDERS:
        assert provider_limit(provider, "https://inference.example/v1") == 1


def test_override_pool_matches_inference_and_stays_frozen(monkeypatch, tmp_path):
    monkeypatch.setenv("TLB_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("TLB_LLM_MODEL", "local-model")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("TLB_LLM_KEYS", '{"openai":"test-key"}')
    monkeypatch.delenv("TLB_CHAT_MAX_CONCURRENCY", raising=False)
    captured = {}

    def build(provider, model, api_key, base_url, *args, **kwargs):
        return provider, model, base_url

    monkeypatch.setattr(llm, "_build_chat_model", build)

    async def exercise():
        chat_admission.reset()
        gate = asyncio.Event()

        async def body(req):
            captured[req.run_id] = llm.get_llm()
            await gate.wait()
            yield 'data: {"type":"done"}\n\n'

        monkeypatch.setattr(agent, "_run_chat_stream_body", body)

        async def runner(req):
            async for _ in agent._run_chat_stream(req):
                yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        requests = []
        try:
            for i in range(4):
                req = ChatRequest(messages=[], run_id=f"a{i}", session_id=f"a{i}",
                    llm_override={"provider": "openai", "model": f"cloud-{i}",
                                  "baseUrl": "https://cloud-a.example/v1"})
                requests.append(req)
                # All server entrypoints previously supplied global defaults.
                result = await supervisor.start(req, provider="ollama", base_url="http://localhost:11434/v1")
                assert result.run.status == ("running" if i < 3 else "queued")
            other = ChatRequest(messages=[], run_id="b", session_id="b", llm_override={
                "provider": "openai", "model": "other", "baseUrl": "https://cloud-b.example/v1",
            })
            assert (await supervisor.start(other, provider="ollama")).run.status == "running"
            requests[-1].llm_override["model"] = "changed-after-enqueue"
            requests[-1].llm_override["baseUrl"] = "https://different.example/v1"
            gate.set()
            await asyncio.wait_for(asyncio.gather(*list(supervisor._tasks.values())), 3)
            assert captured["a3"] == ("openai", "cloud-3", "https://cloud-a.example/v1")
            assert captured["b"] == ("openai", "other", "https://cloud-b.example/v1")
            assert chat_admission.snapshot() == []
        finally:
            gate.set()
            for task in list(supervisor._tasks.values()):
                task.cancel()
            await asyncio.gather(*list(supervisor._tasks.values()), return_exceptions=True)
            chat_admission.reset()

    asyncio.run(exercise())


def test_no_binding_is_resolved_once_and_private_cache_is_not_client_input(monkeypatch):
    calls = []
    monkeypatch.setenv("TLB_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("TLB_LLM_MODEL", "initial")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "http://localhost:11434/v1")

    def lookup(session):
        calls.append(session)
        return None

    monkeypatch.setattr(host_client, "get_conversation_llm_override", lookup)
    req = ChatRequest.model_validate({
        "messages": [], "session_id": "s", "_run_llm_config": {"provider": "forged"},
    })
    assert req._run_llm_config is None

    async def exercise():
        first = await llm.prepare_run_llm(req)
        monkeypatch.setenv("TLB_LLM_MODEL", "changed")
        second = await llm.prepare_run_llm(req)
        assert first == second
        assert second["model"] == "initial"
        first["model"] = "mutation"
        assert (await llm.prepare_run_llm(req))["model"] == "initial"
        assert calls == ["s"]

    asyncio.run(exercise())


def test_bound_target_controls_tier_and_native_ollama_routing(monkeypatch):
    monkeypatch.setenv("TLB_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("TLB_LLM_MODEL", "qwen3:4b")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "http://localhost:11434/v1")
    resolved = SimpleNamespace(capabilities=SimpleNamespace(supported=True), effective_effort="high")
    token = llm.bind_llm_override({
        "provider": "openai", "model": "cloud-model", "baseUrl": "https://cloud.example/v1",
    })
    try:
        assert agent._get_model_tier() == "full"
        assert not agent._should_use_ollama_thinking(resolved)
        assert agent._tool_binding_kwargs("full", llm.effective_llm_settings().tlb_llm_provider) == {}
    finally:
        llm.reset_llm_override(token)
    assert agent._get_model_tier() == "tiny"
    assert agent._should_use_ollama_thinking(resolved)


def test_native_ollama_request_uses_bound_model_and_endpoint(monkeypatch):
    monkeypatch.setenv("TLB_LLM_PROVIDER", "openai")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "https://cloud.example/v1")
    captured = {}

    class Response:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        async def aiter_lines(self):
            yield '{"message":{"content":"ready"}}'

    class Client(Response):
        def __init__(self, **kwargs):
            pass

        def stream(self, method, url, **kwargs):
            captured.update(url=url, payload=kwargs["json"])
            return Response()

    monkeypatch.setattr("httpx.AsyncClient", Client)

    async def exercise():
        from tlb_agent.core.inference import InferenceOptions

        token = llm.bind_llm_override({
            "provider": "ollama", "model": "qwen3:8b", "baseUrl": "http://localhost:12345/v1",
        })
        try:
            resolved = SimpleNamespace(effective_effort="high")
            assert [event async for event in agent._astream_ollama_thinking_events(
                [], InferenceOptions(), resolved,
            )] == [{"type": "token", "content": "ready"}]
            assert captured["url"] == "http://localhost:12345/api/chat"
            assert captured["payload"]["model"] == "qwen3:8b"
        finally:
            llm.reset_llm_override(token)

    asyncio.run(exercise())
