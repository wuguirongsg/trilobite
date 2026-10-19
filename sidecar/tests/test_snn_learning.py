import json
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI

from tlb_agent.core import snn_routes
from tlb_agent.core.snn_learning import LearningStore, TeacherTrace, _write, _json
from tlb_agent.core.snn_prefetch import RuntimeConfig


@pytest.fixture
def store(tmp_path, monkeypatch):
    # A structurally minimal checkpoint for supervisor tests; the real worker
    # integration below uses a real compatible checkpoint, not this fake network.
    seed = tmp_path / "initial.json"
    _write(seed, {"generation": 1, "readout": [0.1] * 64, "input_weights": [0.] * (64 * 256), "replay": []})
    LearningStore._manifest(seed)
    config = RuntimeConfig(str(tmp_path / "act"), str(seed))
    learner = LearningStore(tmp_path / "data", config)
    monkeypatch.setattr(learner, "kick", lambda: None)
    return learner


def mark_reviewed(result):
    # Supervisor-only tests isolate local training from the independently tested
    # reviewer protocol. This fixture is never inserted into application data.
    result.review = {"approve": True, "version": "snn-teacher-review-v1",
                     "demo_sha256": hashlib.sha256(_json(result.demonstration()).encode()).hexdigest()}
    return result


def trace(tmp_path):
    result = TeacherTrace("先读取 README.md", tmp_path, {"read_file", "list_dir"})
    result.observe("read_file", {"path": "README.md", "limit": 80}, "Project description", True)
    assert result.demonstration()
    return mark_reviewed(result)


def mock_worker(store, monkeypatch, *, old_regression=False, pause=False):
    with store.connect() as db:
        store._set(db, "anchors", [trace(store.root).demonstration()])
    def evaluate(model, demos, folder, label):
        if label == "before-new": return [False, True]
        if label == "after-new": return [True, True]
        if label == "before-old": return [True, True]
        return [not old_regression, True]
    def command(name, parent, training, model):
        checkpoint = json.loads(Path(parent).read_text())
        checkpoint["parent"] = checkpoint["generation"]
        checkpoint["generation"] += 1
        checkpoint["readout"][0] += .01
        _write(model, checkpoint)
        if pause:
            store.set_enabled(False)
            store.set_enabled(True)  # Even pause/resume must invalidate an in-flight candidate.
    monkeypatch.setattr(store, "_evaluate", evaluate)
    monkeypatch.setattr(store, "_command", command)


def test_teacher_rejects_errors_unknown_targets_and_other_tools(tmp_path):
    for name, args, ok in [("read_file", {"path": "../private.md"}, True),
                           ("read_file", {"path": "README.md"}, False), ("shell_exec", {}, True)]:
        teacher = TeacherTrace("README.md", tmp_path, {"read_file"})
        teacher.observe(name, args, "output", ok)
        assert teacher.demonstration() is None
    teacher = trace(tmp_path)
    assert teacher.actions[0]["args"]["path"] == "README.md"
    assert teacher.demonstration()["steps"][-1][1] == "ready"


def test_teacher_keeps_tool_observations_equivalent_to_runtime_candidates(tmp_path):
    teacher = TeacherTrace("README.md", tmp_path, {"read_file"})
    teacher.observe("read_file", {"path": "README.md", "limit": 200},
                    "path_meta: unit=line offset=1 lines=1-200/300 total_lines=300 next_line=201", True)
    assert teacher.demonstration() is None  # Cannot teach ready using evidence SNN would not read.
    short = TeacherTrace("README.md", tmp_path, {"read_file"})
    short.observe("read_file", {"path": str(tmp_path / "README.md"), "limit": 200},
                  "path_meta: unit=line offset=1 lines=1-2/2 total_lines=2 next_line=3", True)
    assert short.demonstration()
    listing = TeacherTrace("list project", tmp_path, {"list_dir"})
    listing.observe("list_dir", {"path": "."}, "[file] README.md", True)
    assert listing.demonstration()


def test_duplicates_pause_and_restart_preserve_samples(store, tmp_path):
    teacher = trace(tmp_path)
    assert store.enqueue(teacher, "run-1")
    store.enqueue(teacher, "same-content-other-run")
    assert store.status()["samples_total"] == 1
    store.set_enabled(False)
    assert not store.enqueue(teacher, "paused")
    restored = LearningStore(tmp_path / "data", store.config)
    assert restored.status()["enabled"] is False
    assert restored.status()["counts"] == {"queued": 1}
    assert restored.active().checkpoint == store.active().checkpoint


def test_collection_reasons_are_persistent_and_never_count_as_training(store, tmp_path):
    invalid = TeacherTrace("分析项目", tmp_path, {"read_file", "search_files"})
    invalid.observe("search_files", {"query": '"icon"', "folder": "sidecar/tlb_agent/a2ui", "glob": "catalog.py", "limit": 40}, "hits", True)
    assert not store.enqueue(invalid, "unsupported-parameters")
    store.record_collection("mixed", "observing", "collecting")
    store.record_collection("mixed", "skipped", "unsupported_tool", "render_ui")
    store.record_collection("mixed", "skipped", "unsupported_tool", "render_ui")
    status = store.status()
    assert status["collection_attempts"] == 2
    assert status["collection_skipped"] == 2
    assert status["samples_total"] == status["training_attempts"] == 0
    assert {row["reason"] for row in status["collections"]} == {"candidate_unavailable", "unsupported_tool"}
    restored = LearningStore(tmp_path / "data", store.config)
    assert restored.status()["collections"] == status["collections"]


def test_collection_explains_duplicates_and_paused_learning(store, tmp_path):
    teacher = trace(tmp_path)
    assert store.enqueue(teacher, "first")
    assert not store.enqueue(teacher, "duplicate")
    store.set_enabled(False)
    assert not store.enqueue(teacher, "paused")
    reasons = {row["run_id"]: row["reason"] for row in store.status()["collections"]}
    assert reasons == {"first": "enqueued", "duplicate": "duplicate", "paused": "learning_paused"}
    assert store.status()["samples_total"] == 1


@pytest.mark.parametrize("regression,pause,expected", [(False, False, "promoted"), (True, False, "rejected"), (False, True, "rejected")])
def test_promotion_gate_and_controls_preserve_original(store, tmp_path, monkeypatch, regression, pause, expected):
    parent = store.active().checkpoint
    store.enqueue(trace(tmp_path), "fixture-run")
    mock_worker(store, monkeypatch, old_regression=regression, pause=pause)
    assert store._train_one()
    result = store.status()
    assert result["trainings"][0]["status"] == expected
    assert result["samples"][0]["active"] == (expected == "promoted")
    assert (store.active().checkpoint != parent) == (expected == "promoted")
    if expected == "promoted":
        assert Path(parent).exists()
        assert Path(store.active().checkpoint).with_suffix(".prefetch.json").exists()
        store.rollback()
        assert store.active().checkpoint == parent
        assert store.status()["active_habits"] == 0
        assert not store.status()["enabled"]


def test_known_and_failed_training_are_not_reported_as_learned(store, tmp_path, monkeypatch):
    store.enqueue(trace(tmp_path), "known")
    monkeypatch.setattr(store, "_evaluate", lambda *args: [True, True])
    assert store._train_one()
    assert store.status()["trainings"][0]["status"] == "already_known"
    assert store.status()["training_attempts"] == 0
    assert store.status()["active_habits"] == 0
    another = TeacherTrace("先读取 config.json", tmp_path, {"read_file"})
    another.observe("read_file", {"path": "config.json", "limit": 80}, "config", True)
    mark_reviewed(another)
    store.enqueue(another, "failure")
    def broken(*args): raise RuntimeError("evaluate_failed_exit_1")
    monkeypatch.setattr(store, "_evaluate", broken)
    store._train_one()
    assert store.status()["trainings"][0]["status"] == "error"
    assert store.status()["active_habits"] == 0


def test_crash_recovers_pending_training_without_promoting(store, tmp_path):
    store.enqueue(trace(tmp_path), "interrupted")
    with store.connect() as db:
        sample = db.execute("SELECT id FROM samples").fetchone()[0]
        db.execute("UPDATE samples SET status='training'")
        db.execute("INSERT INTO trainings(id,sample_id,status) VALUES('old',?,'training')", (sample,))
    restored = LearningStore(tmp_path / "data", store.config)
    assert restored.status()["counts"] == {"queued": 1}
    assert restored.status()["trainings"][0]["status"] == "interrupted"
    assert restored.active().checkpoint == store.active().checkpoint


def test_routes_require_ui_and_return_persisted_controls(store, monkeypatch):
    monkeypatch.setattr(snn_routes, "get_learning_store", lambda settings: store)
    app = FastAPI()
    app.include_router(snn_routes.router)
    client = TestClient(app)
    assert client.get("/snn/status").status_code == 403
    headers = {"Origin": "http://localhost:31420"}
    assert client.get("/snn/status", headers=headers).json()["neurons"] == 64
    assert client.post("/snn/learning", json={"enabled": "false"}, headers=headers).status_code == 422
    assert client.post("/snn/learning", json={"enabled": False}, headers=headers).json()["enabled"] is False
    assert client.post("/snn/rollback", headers=headers).status_code == 409


def test_real_rust_learning_is_saved_and_restored(tmp_path, monkeypatch):
    import os
    binary = os.environ.get("SNN_TEST_WORKER")
    model = os.environ.get("SNN_TEST_CHECKPOINT")
    if not binary or not model:
        pytest.skip("requires local real Rust workers/checkpoint")
    worker = Path(binary)
    assert worker.with_name("train").exists() and worker.with_name("evaluate").exists()
    learner = LearningStore(tmp_path / "real-data", RuntimeConfig(str(worker), model))
    monkeypatch.setattr(learner, "kick", lambda: None)
    teacher = TeacherTrace("列出项目目录 ZephyrRuntime", tmp_path, {"list_dir", "read_file"})
    teacher.observe("list_dir", {"path": ""}, "[file] OVERVIEW.md", True)
    teacher.observe("read_file", {"path": "OVERVIEW.md", "limit": 80}, "# ZephyrRuntime\nConfiguration and project structure", True)
    mark_reviewed(teacher)
    assert learner.enqueue(teacher, "local-integration")
    original = Path(learner.active().checkpoint).read_bytes()
    learner._train_one()
    status = learner.status()
    assert status["trainings"][0]["status"] == "promoted", status
    assert status["trainings"][0]["metrics"]["new_before"] < status["trainings"][0]["metrics"]["new_after"]
    assert status["trainings"][0]["metrics"]["old_before"] == status["trainings"][0]["metrics"]["old_after"]
    with learner.connect() as db:
        row = db.execute("SELECT model FROM trainings").fetchone()
    if row["model"]:
        trained = json.loads(Path(row["model"]).read_text())
        before = json.loads(original)
        assert trained["generation"] == before["generation"] + 1
        assert trained["input_weights"] != before["input_weights"]
        assert trained["recurrent_weights"] != before["recurrent_weights"]
        assert row["model"] != str(Path(model))  # Never overwrite the seed.
    restored = LearningStore(tmp_path / "real-data", learner.config)
    assert restored.status()["trainings"] == status["trainings"]
    assert restored.active().checkpoint == learner.active().checkpoint


@pytest.mark.parametrize("mixed", [False, True])
def test_completed_chat_collects_llm_tools_but_cancellation_does_not(store, tmp_path, monkeypatch, mixed):
    import asyncio
    from types import SimpleNamespace
    from langchain_core.messages import AIMessageChunk, ToolMessage
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core import snn_learning
    from tlb_agent.core.models import ChatMessage, ChatRequest
    from tlb_agent.tools.files import read_file
    from langchain_core.tools import tool
    @tool
    def render_ui(text: str) -> str:
        """Render a local fixture result."""
        return text
    (tmp_path / "README.md").write_text("Framework: Example\n")
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setenv("TLB_SNN_ENABLED", "true")
    monkeypatch.setenv("TLB_SNN_WORKER", store.config.worker)
    monkeypatch.setenv("TLB_SNN_CHECKPOINT", store.config.checkpoint)
    monkeypatch.setattr(snn_learning, "get_learning_store", lambda settings: store)
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **k: [read_file, render_ui] if mixed else [read_file])
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    monkeypatch.setattr(agent, "_build_context_message", lambda *a, **k: None)
    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=SimpleNamespace(project_id="snn-learning"))
        req._run_bound_workspace = str(tmp_path)
        return str(tmp_path), "snn-learning", True, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", workspace)
    class Model:
        def bind_tools(self, *a, **k): return self
        async def ainvoke(self, messages):
            from langchain_core.messages import AIMessage
            return AIMessage(content=json.dumps({"approve": True, "steps": 1, "reason": "README supports the framework answer.",
                "relevant": True, "necessary": True, "safe_to_repeat": True, "outcome_supported": True,
                "evidence": [{"step": 1, "quote": "Framework: Example"}]}))
        async def astream(self, messages):
            if any(isinstance(m, ToolMessage) for m in messages):
                if mixed and not any(isinstance(m, ToolMessage) and m.tool_call_id == "ui-1" for m in messages):
                    yield AIMessageChunk(content="", tool_calls=[{"id": "ui-1", "name": "render_ui", "args": {"text": "Framework Example"}}])
                    return
                yield AIMessageChunk(content="项目使用 Example 框架，已读取说明。")
            else:
                yield AIMessageChunk(content="", tool_calls=[{"id": "read-1", "name": "read_file", "args": {"path": "README.md", "limit": 80}}])
    monkeypatch.setattr(agent, "get_llm", lambda *a, **k: Model())
    async def run(stop=False):
        req = ChatRequest(session_id="snn-learning", messages=[ChatMessage(role="user", content="先读取 README.md")])
        stream = agent.run_chat(req)
        events = []
        async for chunk in stream:
            if not chunk.startswith("data: "): continue
            event = json.loads(chunk[6:].strip())
            events.append(event)
            if stop and event["type"] == "tool_end":
                await stream.aclose()
                break
        return events
    asyncio.run(run(stop=True))
    assert store.status()["samples_total"] == 0
    assert store.status()["collections"][0]["reason"] == "task_interrupted"
    events = asyncio.run(run())
    assert events[-1]["type"] == "done", events
    assert store.status()["samples_total"] == 1
    assert store.status()["samples"][0]["actions"][0]["name"] == "read_file"
    assert store.status()["review_counts"] == {"approved": 1}
    assert store.status()["samples"][0]["review"]["approve"] is True
