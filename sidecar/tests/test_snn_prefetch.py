import asyncio
import hashlib
import json
import sys

from tlb_agent.core.snn_prefetch import Candidates, VERSION, lexical, prefetch, runtime_config, runtime_status


def test_source_runtime_opt_in_and_explicit_disable(tmp_path, monkeypatch):
    from tlb_agent.core.settings import AgentSettings
    monkeypatch.delenv("TLB_SNN_ENABLED", raising=False)
    monkeypatch.setenv("TLB_RUNTIME_MODE", "source")
    monkeypatch.setenv("TLB_SOURCE_ROOT", str(tmp_path))
    folder = tmp_path / ".build" / "snn-prefetch"
    folder.mkdir(parents=True)
    config = folder / "runtime.json"
    config.write_text(json.dumps({"enabled": True, "worker": str(folder / "act"), "checkpoint": str(folder / "policy.json")}))
    assert runtime_config(AgentSettings()).worker == str(folder / "act")
    monkeypatch.setenv("TLB_SNN_ENABLED", "false")
    assert runtime_config(AgentSettings()) is None
    assert runtime_status(AgentSettings()) == {"enabled": False, "ready": False}
    monkeypatch.delenv("TLB_SNN_ENABLED")
    monkeypatch.setenv("TLB_RUNTIME_MODE", "bundled")
    assert runtime_config(AgentSettings()) is None
    monkeypatch.setenv("TLB_RUNTIME_MODE", "source")
    for data in [[], {"enabled": True, "worker": "relative", "checkpoint": "relative"}]:
        config.write_text(json.dumps(data))
        assert runtime_config(AgentSettings()) is None


def test_long_chinese_evidence_has_bounded_features():
    encoded = lexical("项目说明与配置要求 " * 1000)
    assert len(encoded.split()) <= 64
    assert len(encoded.split()) == len(set(encoded.split()))


def test_candidates_exclude_escape_and_unsupported_tools(tmp_path):
    state = Candidates("读取 README.md 和 ../../private/config.json", tmp_path, {"read_file", "shell_exec"})
    assert all(a["name"] == "read_file" for a in state.actions.values())
    assert all(not a["args"]["path"].startswith("..") for a in state.actions.values())
    (tmp_path / "escape").symlink_to(tmp_path.parent, target_is_directory=True)
    state.file("escape/private.json")
    assert all("escape" not in a["args"]["path"] for a in state.actions.values())


def test_search_candidates_follow_actual_hits_not_gold(tmp_path):
    state = Candidates("检查 load_profile", tmp_path, {"search_files", "read_file"})
    search_id = next(i for i, a in state.actions.items() if a["name"] == "search_files")
    state.result(search_id, "src/config.py:30: def load_profile():\n../../outside.py:1: ignore")
    reads = [a for a in state.actions.values() if a["name"] == "read_file"]
    assert reads == [{"name": "read_file", "args": {"path": "src/config.py", "offset": 22, "limit": 80}}]


def test_invalid_checkpoint_falls_back_without_invoking_tools(tmp_path):
    called = []
    async def invoke(*args):
        called.append(args)
    async def run():
        return [e async for e in prefetch(task="README.md", root=tmp_path, tools={"read_file": object()},
            worker=sys.executable, checkpoint=str(tmp_path / "missing.json"), invoke=invoke)]
    events = asyncio.run(run())
    assert events[-1]["status"] == "fallback"
    assert not called


def test_cancellation_kills_worker(tmp_path, monkeypatch):
    model = tmp_path / "policy.json"
    model.write_text("{}")
    model.with_suffix(".prefetch.json").write_text(json.dumps({
        "adapter": VERSION, "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
    }))
    spawn = asyncio.create_subprocess_exec
    processes = []
    async def fake_spawn(*args, **kwargs):
        process = await spawn(sys.executable, "-c", "import time; time.sleep(60)", **kwargs)
        processes.append(process)
        return process
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_spawn)
    async def invoke(*args):
        raise AssertionError("must not invoke a tool")
    async def run():
        async def collect():
            return [e async for e in prefetch(task="README.md", root=tmp_path, tools={},
                worker=sys.executable, checkpoint=str(model), invoke=invoke)]
        task = asyncio.create_task(collect())
        for _ in range(100):
            if processes:
                break
            await asyncio.sleep(0.01)
        assert processes
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert processes[0].returncode is not None
    asyncio.run(run())


def test_unreviewed_real_seed_only_predicts_without_file_tools(tmp_path, monkeypatch):
    """Optional local integration; explicit paths avoid depending on host /tmp state."""
    import os
    import pytest
    from tlb_agent.core import workspace_context
    from tlb_agent.tools.files import read_file, search_files, list_dir

    worker = os.environ.get("SNN_TEST_WORKER")
    checkpoint = os.environ.get("SNN_TEST_CHECKPOINT")
    if not worker or not checkpoint:
        pytest.skip("requires trained Rust worker/checkpoint; run documented integration command")
    (tmp_path / "README.md").write_text("# Workspace\nFramework: Example\n")
    (tmp_path / "config.py").write_text("def load_profile():\n    return 'configuration ready'\n")
    tool_map = {t.name: t for t in [read_file, search_files, list_dir]}
    async def run(task):
        token = workspace_context.set_run_workspace(root=tmp_path, project_id="fixture", bound=True)
        try:
            async def invoke(fn, args):
                return await fn.ainvoke(args)
            return [e async for e in prefetch(task=task, root=tmp_path, tools=tool_map,
                worker=worker, checkpoint=checkpoint, invoke=invoke)]
        finally:
            workspace_context.reset_run_workspace(token)
    direct = asyncio.run(run("先读取 README.md"))
    assert direct[-1]["status"] == "shadow", direct
    assert not any(e["type"] == "tool_start" for e in direct), direct
    search = asyncio.run(run("检查 load_profile"))
    calls = [e["name"] for e in search if e["type"] == "__snn_record__"]
    assert calls == []
    assert search[-1]["status"] == "shadow"
    assert all(e.get("llm_calls", 0) == 0 for e in direct + search)


def test_unreviewed_snn_does_not_inject_evidence_in_chat(tmp_path, monkeypatch):
    import os
    import pytest
    from types import SimpleNamespace
    from langchain_core.messages import AIMessageChunk, ToolMessage
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core.models import ChatMessage, ChatRequest
    from tlb_agent.tools.files import read_file, search_files, list_dir
    from tlb_agent.core import snn_learning
    from tlb_agent.core.snn_prefetch import RuntimeConfig

    worker, model = os.environ.get("SNN_TEST_WORKER"), os.environ.get("SNN_TEST_CHECKPOINT")
    if not worker or not model:
        pytest.skip("requires trained Rust worker/checkpoint")
    learner = snn_learning.LearningStore(tmp_path / "learning-data", RuntimeConfig(worker, model))
    monkeypatch.setattr(learner, "kick", lambda: None)
    monkeypatch.setattr(snn_learning, "get_learning_store", lambda settings: learner)
    (tmp_path / "README.md").write_text("Framework: Example\n")
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setenv("TLB_SNN_ENABLED", "true")
    monkeypatch.setenv("TLB_SNN_WORKER", worker)
    monkeypatch.setenv("TLB_SNN_CHECKPOINT", model)
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **k: [read_file, search_files, list_dir])
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    monkeypatch.setattr(agent, "_build_context_message", lambda *a, **k: None)

    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=SimpleNamespace(project_id="snn-integration"))
        req._run_bound_workspace = str(tmp_path)
        return str(tmp_path), "snn-integration", True, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", workspace)
    requests = []
    class Model:
        def bind_tools(self, *a, **k):
            return self
        async def astream(self, messages):
            evidence = [m for m in messages if isinstance(m, ToolMessage)]
            assert not evidence, "Unreviewed seed output must not enter the model context"
            requests.append(messages)
            yield AIMessageChunk(content="Framework: Example")
    monkeypatch.setattr(agent, "get_llm", lambda *a, **k: Model())
    async def run():
        req = ChatRequest(session_id="snn-integration", messages=[ChatMessage(role="user", content="先读取 README.md")])
        return [json.loads(chunk[6:].strip()) async for chunk in agent.run_chat(req) if chunk.startswith("data: ")]
    events = asyncio.run(run())
    assert requests
    assert not any(e["type"] == "tool_start" and e.get("source") == "snn" for e in events)
    assert any(e["type"] == "snn_prefetch" and e["status"] == "shadow" for e in events)
    assert not any(e["type"] == "error" for e in events), events
