"""Real chat preparation must yield while a different session is doing I/O."""

import asyncio
import threading
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessageChunk

from tlb_agent.agents import research_agent as agent
from tlb_agent.core import host_client, workspace_context
from tlb_agent.core.async_io import run_sync_write
from tlb_agent.core.llm import current_llm_override
from tlb_agent.core.models import ChatRequest
from tlb_agent.context.repo_probe import RepoProbe


def request(session):
    return ChatRequest(messages=[], session_id=session, llm_override={
        "provider": "ollama", "model": session, "baseUrl": "http://localhost:11434/v1",
    })


def test_slow_host_does_not_block_other_session_or_cancel(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    returned = threading.Event()
    outputs = []
    monkeypatch.setattr(host_client, "_host_port", lambda: 1)
    monkeypatch.setattr(host_client, "_host_headers", lambda: {})

    def get(url, **kwargs):
        if "/slow/" in url:
            entered.set()
            assert release.wait(5), "test failed to release the mock Host"
            returned.set()
        return SimpleNamespace(status_code=200, json=lambda: {"binding": None})

    monkeypatch.setattr(host_client.requests, "get", get)

    async def body(req):
        assert workspace_context.current().bound is False
        assert current_llm_override()["model"] == req.session_id
        outputs.append(req.session_id)
        yield "done"

    monkeypatch.setattr(agent, "_run_chat_stream_body", body)

    async def exercise():
        slow_req = request("slow")

        async def collect(req):
            return [chunk async for chunk in agent.run_chat(req)]

        slow = asyncio.create_task(collect(slow_req))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            assert await asyncio.wait_for(collect(request("fast")), 2) == ["done"]
            assert outputs == ["fast"]
            assert not release.is_set()
            slow.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(slow, 2)
            # The detached worker may finish reading, but must not apply its
            # workspace or resume the cancelled run after stop was reported.
            release.set()
            assert await asyncio.to_thread(returned.wait, 2)
            await asyncio.sleep(0)
            assert not hasattr(slow_req, "_run_scope_resolved")
            assert outputs == ["fast"]
            assert current_llm_override() is None
            assert workspace_context.current() is None
        finally:
            release.set()
            if not slow.done():
                slow.cancel()
            await asyncio.gather(slow, return_exceptions=True)

    asyncio.run(exercise())


def test_chat_generator_close_restores_workspace_and_model(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "_resolve_run_workspace", lambda req: (
        str(tmp_path / req.session_id), req.session_id, True, "",
    ))

    async def body(req):
        assert workspace_context.workspace_root() == tmp_path / req.session_id
        assert current_llm_override()["model"] == req.session_id
        yield "token"
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "_run_chat_stream_body", body)

    async def collect(session):
        stream = agent.run_chat(request(session))
        assert await anext(stream) == "token"
        await asyncio.sleep(0)
        assert workspace_context.workspace_project_id() == session
        await stream.aclose()
        assert workspace_context.current() is None
        assert current_llm_override() is None

    async def exercise():
        await asyncio.gather(collect("left"), collect("right"))

    asyncio.run(exercise())


def test_slow_git_probe_allows_other_chat_to_stream(monkeypatch, tmp_path):
    entered = threading.Event()
    release = threading.Event()
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **kw: [])
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")

    def workspace(req):
        root = tmp_path / req.session_id
        root.mkdir(exist_ok=True)
        req._run_scope_resolved = SimpleNamespace(
            binding=SimpleNamespace(project_id=req.session_id), session_id=req.session_id,
        )
        req._run_bound_workspace = str(root)
        return str(root), req.session_id, True, ""

    def probe(root):
        assert workspace_context.workspace_root() == tmp_path / "slow-git"
        entered.set()
        assert release.wait(5)
        return RepoProbe(repo_root=root)

    monkeypatch.setattr(agent, "_resolve_run_workspace", workspace)
    monkeypatch.setattr(agent, "probe_repo", probe)

    class Model:
        def bind_tools(self, *args, **kwargs):
            return self

        async def astream(self, messages):
            yield AIMessageChunk(content="ready")

    monkeypatch.setattr(agent, "get_llm", lambda *a, **kw: Model())

    async def exercise():
        # Fast chat is unbound and skips repository discovery, but executes the
        # real full Agent preparation and LLM stream rather than a stub body.
        def resolve(req):
            if req.session_id == "slow-git":
                return workspace(req)
            req._run_scope_resolved = SimpleNamespace(binding=None)
            req._run_bound_workspace = None
            return str(tmp_path), "default", False, ""

        monkeypatch.setattr(agent, "_resolve_run_workspace", resolve)

        async def collect(session):
            return [chunk async for chunk in agent.run_chat(request(session))]

        slow = asyncio.create_task(collect("slow-git"))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            events = await asyncio.wait_for(collect("fast"), 3)
            assert any('"content": "ready"' in event for event in events)
            assert not release.is_set()
            slow.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(slow, 2)
        finally:
            release.set()
            await asyncio.gather(slow, return_exceptions=True)

    asyncio.run(exercise())


def test_sync_write_is_drained_on_repeated_cancellation():
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def write():
        entered.set()
        assert release.wait(5)
        finished.set()

    async def exercise():
        task = asyncio.create_task(run_sync_write(write))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
            # Other coroutines are runnable while the write is being drained.
            assert not finished.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
            assert finished.is_set()
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(exercise())
