"""Signed credit uses real Rust weights; teacher responses below are simulated."""
import asyncio
import json
import os
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from tlb_agent.core.snn_feedback import FEEDBACK_PROMPT, review_autonomous
from tlb_agent.core.snn_learning import LearningStore
from tlb_agent.core.snn_prefetch import Candidates, RuntimeConfig, workspace_key, task_key
from test_snn_learning import store, trace, mock_worker


TASK = "先读取 README.md"
ANSWER = "项目使用 Example 框架。"


def records(store, root):
    (root / "README.md").write_text("Framework Example")
    state = Candidates(TASK, root, {"read_file", "list_dir"})
    selected = next(i for i, a in state.actions.items() if a["name"] == "read_file")
    return [{"id": "snn-1", **state.actions[selected], "output": "Framework Example",
             "ok": True, "observation": state.observe(6), "selected": selected,
             "checkpoint": store.active().checkpoint}]


def payload(reward):
    return {"assessments": [{"id": "snn-1", "reward": reward, "reason": "具体结果支持本轮任务" if reward > 0 else "任务并不需要这个动作",
                             "quote": "Example" if reward else "", "outcome_quote": "Example" if reward else ""}]}


class Model:
    def __init__(self, value): self.value, self.calls = value, 0
    async def ainvoke(self, messages):
        self.calls += 1
        assert messages[0].content == FEEDBACK_PROMPT
        return AIMessage(content=json.dumps(self.value))


@pytest.mark.parametrize("reward", [-1, 0, 1])
def test_review_queues_only_grounded_credit_once_and_persists_hold(store, tmp_path, reward):
    rs = records(store, tmp_path)
    model = Model(payload(reward))
    async def run(): return await review_autonomous(TASK, tmp_path, rs, ANSWER, [], model, store, "r1")
    result = asyncio.run(run())
    assert result["status"] == ("neutral" if reward == 0 else "queued")
    assert store.status()["feedback"][0]["decisions"][0]["reward"] == reward
    assert store.execution_held(TASK, tmp_path) == (reward == -1)
    assert not store.execution_held(TASK + "不要读", tmp_path)
    assert asyncio.run(run()) is None
    assert model.calls == 1
    restored = LearningStore(tmp_path / "data", store.config)
    assert restored.execution_held(TASK, tmp_path) == (reward == -1)
    assert restored.status()["feedback_counts"] == store.status()["feedback_counts"]
    assert restored.status()["training_attempts"] == 0


@pytest.mark.parametrize("mutation", ["quote", "outcome", "id", "bool", "duplicate", "missing", "failed"])
def test_malformed_or_unsupported_feedback_never_punishes(store, tmp_path, mutation):
    rs = records(store, tmp_path)
    value = payload(-1)
    d = value["assessments"][0]
    if mutation == "quote": d["quote"] = "invented"
    if mutation == "outcome": d["outcome_quote"] = "invented"
    if mutation == "id": d["id"] = "invented"
    if mutation == "bool": d["reward"] = True
    if mutation == "duplicate": value["assessments"] *= 2
    if mutation == "missing": value["assessments"] = []
    if mutation == "failed": d["reward"] = 1; rs[0]["ok"] = False
    result = asyncio.run(review_autonomous(TASK, tmp_path, rs, ANSWER, [], Model(value), store, "invalid"))
    assert result["status"] == "invalid"
    assert not store.execution_held(TASK, tmp_path)
    assert store.status()["training_attempts"] == 0


@pytest.mark.parametrize("control", ["pause", "off", "off-on", "rollback-revision"])
def test_changed_control_drops_inflight_review(store, tmp_path, control):
    class Changing(Model):
        async def ainvoke(self, messages):
            if control == "pause": store.set_enabled(False)
            elif control == "off": store.set_snn_enabled(False)
            elif control == "off-on": store.set_snn_enabled(False); store.set_snn_enabled(True)
            else: store.set_enabled(False); store.set_enabled(True)
            return await super().ainvoke(messages)
    result = asyncio.run(review_autonomous(TASK, tmp_path, records(store, tmp_path), ANSWER, [], Changing(payload(-1)), store, "changed"))
    assert result["status"] == "stale"
    assert not store.execution_held(TASK, tmp_path)


def test_timeout_and_cancellation_are_not_negative_rewards(store, tmp_path, monkeypatch):
    from tlb_agent.core import snn_feedback
    monkeypatch.setattr(snn_feedback, "FEEDBACK_TIMEOUT", .01)
    class Slow:
        async def ainvoke(self, messages): await asyncio.sleep(10)
    rs = records(store, tmp_path)
    result = asyncio.run(review_autonomous(TASK, tmp_path, rs, ANSWER, [], Slow(), store, "timeout"))
    assert result["status"] == "timeout"
    async def cancel():
        task = asyncio.create_task(review_autonomous(TASK, tmp_path, rs, ANSWER, [], Slow(), store, "cancel"))
        while not any(r["run_id"] == "cancel" for r in store.status()["feedback"]): await asyncio.sleep(.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
    asyncio.run(cancel())
    assert not store.execution_held(TASK, tmp_path)
    assert store.status()["training_attempts"] == 0


def test_corrected_online_label_is_superseded_without_changing_seed_baseline(store, tmp_path, monkeypatch):
    teacher = trace(tmp_path)
    teacher.review["scope"] = workspace_key(tmp_path)
    mock_worker(store, monkeypatch)
    assert store.enqueue(teacher, "independent-first")
    assert store._train_one()
    with store.connect() as db:
        seed_anchors = store._get(db, "anchors")
        old_sample = db.execute("SELECT id FROM samples").fetchone()[0]
    asyncio.run(review_autonomous(TASK, tmp_path, records(store, tmp_path), ANSWER, [], Model(payload(-1)), store, "correction"))
    assert store.status()["active_habits"] == 0
    with store.connect() as db:
        assert store._get(db, "anchors") == seed_anchors
        assert db.execute("SELECT sample_id FROM feedback_superseded").fetchone()[0] == old_sample
    # A fresh independent teacher can revalidate the scenario; the old content
    # fingerprint must not prevent recovery after a correction.
    assert store.enqueue(teacher, "independent-second")
    assert store._train_one()
    assert not store.execution_held(TASK, tmp_path)
    assert store.status()["active_habits"] == 1


@pytest.mark.parametrize("reward", [-1, 1])
def test_real_rust_signed_update_and_restart_rollback(tmp_path, monkeypatch, reward):
    worker, model = os.environ.get("SNN_TEST_WORKER"), os.environ.get("SNN_TEST_CHECKPOINT")
    if not worker or not model: pytest.skip("requires real Rust workers")
    store = LearningStore(tmp_path / "data", RuntimeConfig(worker, model))
    monkeypatch.setattr(store, "kick", lambda: None)
    assert store.feedback_ready()
    rs = records(store, tmp_path)
    old = store.active().checkpoint
    base = json.loads(Path(old).read_text())
    permit = {"scope": workspace_key(tmp_path), "task": task_key(TASK),
              "actions": [{"name": rs[0]["name"], "args": rs[0]["args"]}], "review_version": "snn-teacher-review-v1"}
    base["execution_prefixes"] = [permit]
    from tlb_agent.core.snn_learning import _write
    _write(Path(old), base)
    store._manifest(Path(old))
    asyncio.run(review_autonomous(TASK, tmp_path, rs, ANSWER, [], Model(payload(reward)), store, "real"))
    assert store._feedback_one()
    result = store.status()
    training = result["trainings"][0]
    assert training["status"] == "promoted", training
    metrics = training["metrics"]
    assert (metrics["credit_after"][0] - metrics["credit_before"][0]) * reward > 0
    assert metrics["old_after"] >= metrics["old_before"]
    trained = json.loads(Path(store.active().checkpoint).read_text())
    assert trained["readout"] != base["readout"]
    assert trained["input_weights"] == base["input_weights"]
    assert trained["execution_prefixes"] == ([] if reward < 0 else [permit])
    assert result["samples_total"] == result["active_habits"] == 0
    restored = LearningStore(tmp_path / "data", store.config)
    assert restored.active().checkpoint == store.active().checkpoint
    assert restored.status()["can_rollback"]
    restored.rollback()
    assert restored.active().checkpoint == old
    assert not restored.status()["enabled"]
    assert not restored.status()["feedback"][0]["active"]


@pytest.mark.parametrize("failure", ["regression", "pause", "unchanged", "stale"])
def test_credit_cannot_bypass_gates(store, tmp_path, monkeypatch, failure):
    from tlb_agent.core.snn_learning import _write
    rs = records(store, tmp_path)
    parent = store.active().checkpoint
    asyncio.run(review_autonomous(TASK, tmp_path, rs, ANSWER, [], Model(payload(-1)), store, "gate"))
    monkeypatch.setattr(store, "feedback_ready", lambda: True)
    if failure == "stale":
        with store.connect() as db: store._set(db, "active", "other")
        assert store._feedback_one()
        with store.connect() as db: assert db.execute("SELECT status FROM feedback").fetchone()[0] == "stale"
        return
    monkeypatch.setattr(store, "_evaluate", lambda model, demos, folder, label: [False] if failure == "regression" and label.startswith("after") else [True])
    def command(name, model, credit, output=None):
        if output:
            base = json.loads(Path(model).read_text()); base["parent"] = base["generation"]; base["generation"] += 1
            if failure != "unchanged": base["readout"][0] += .01
            _write(output, base)
            if failure == "pause": store.set_enabled(False); store.set_enabled(True)
        return {"before": [.4 if output is None and str(model) != parent else .5]}
    monkeypatch.setattr(store, "_command", command)
    assert store._feedback_one()
    assert store.active().checkpoint == parent
    assert store.status()["feedback"][0]["status"] == "rejected"
    assert store.execution_held(TASK, tmp_path)  # Failed promotion never releases the hold.


@pytest.mark.parametrize("reward,cancel", [(1, False), (-1, False), (1, True)])
def test_completed_agent_runs_outcome_teacher_after_answer_and_hold_blocks_next_execution(store, tmp_path, monkeypatch, reward, cancel):
    from types import SimpleNamespace
    from langchain_core.messages import AIMessageChunk, ToolMessage
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core import snn_learning, snn_prefetch
    from tlb_agent.core.snn_evidence import SCREEN_PROMPT
    from tlb_agent.core.models import ChatMessage, ChatRequest
    from tlb_agent.tools.files import read_file
    rs = records(store, tmp_path)
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path)); monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setenv("TLB_SNN_ENABLED", "true"); monkeypatch.setenv("TLB_SNN_WORKER", store.config.worker)
    monkeypatch.setenv("TLB_SNN_CHECKPOINT", store.config.checkpoint)
    monkeypatch.setattr(snn_learning, "get_learning_store", lambda settings: store)
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **k: [read_file])
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    monkeypatch.setattr(agent, "_build_context_message", lambda *a, **k: None)
    def workspace(req):
        req._run_scope_resolved = SimpleNamespace(binding=SimpleNamespace(project_id="snn-credit"))
        req._run_bound_workspace = str(tmp_path)
        return str(tmp_path), "snn-credit", True, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", workspace)
    autonomous_calls, phases = [], []
    async def prefetch(**kwargs):
        if not await kwargs["enabled_check"](): return
        autonomous_calls.append(True)
        for record in rs:
            yield {"type": "tool_start", "name": record["name"], "input": record["args"], "source": "snn"}
            yield {"type": "tool_end", "name": record["name"], "output": record["output"], "ok": True, "source": "snn"}
            yield {"type": "__snn_record__", **record}
    monkeypatch.setattr(snn_prefetch, "prefetch", prefetch)
    class ChatModel:
        def bind_tools(self, *a, **k): return self
        async def ainvoke(self, messages):
            if messages[0].content == SCREEN_PROMPT:
                phases.append("screen")
                return AIMessage(content=json.dumps({"assessments": [{"id": "snn-1", "useful": reward == 1, "reason": "筛选判断"}]}))
            assert messages[0].content == FEEDBACK_PROMPT
            phases.append("credit")
            assert "answer" in messages[1].content
            if reward < 0:
                assert json.loads(messages[1].content)["later_tools"]
            return AIMessage(content=json.dumps(payload(reward)))
        async def astream(self, messages):
            if not any(isinstance(m, ToolMessage) for m in messages):
                yield AIMessageChunk(content="", tool_calls=[{"id": "read-1", "name": "read_file", "args": {"path": "README.md", "limit": 80}}])
            else:
                phases.append("answer")
                yield AIMessageChunk(content=ANSWER)
    monkeypatch.setattr(agent, "get_llm", lambda *a, **k: ChatModel())
    async def run():
        req = ChatRequest(session_id="snn-credit", messages=[ChatMessage(role="user", content=TASK)])
        stream = agent.run_chat(req)
        events = []
        async for chunk in stream:
            if not chunk.startswith("data: "): continue
            e = json.loads(chunk[6:].strip()); events.append(e)
            if cancel and e["type"] == "token": await stream.aclose(); break
        return events
    events = asyncio.run(run())
    if cancel:
        assert not store.status()["feedback"]
    else:
        assert events[-1]["type"] == "done"
        assert phases.index("answer") < phases.index("credit")
        assert store.status()["feedback"][0]["decisions"][0]["reward"] == reward
        assert any(e.get("kind") == "snn_feedback" for e in events)
        if reward < 0:
            asyncio.run(run())
            assert len(autonomous_calls) == 1
