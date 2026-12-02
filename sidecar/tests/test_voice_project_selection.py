"""Voice project selection: real files/shell plus Host, turn and approval boundaries."""
import asyncio
import json
import os
import threading

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core import approval, host_client, trusted_roots
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import read_tools, react
from tlb_agent.voice.models import DialogueRequest, VoiceError
from tlb_agent.voice.service import VoiceService


def setup(tmp_path, monkeypatch):
    projects = {}
    for pid in ("a", "b"):
        root = tmp_path / pid
        root.mkdir()
        (root / "same.txt").write_text(f"project-{pid}")
        (root / "AGENTS.md").write_text(f"RULE-{pid}: use the {pid} project conventions.")
        projects[pid] = {"projectId": pid, "rootPath": str(root), "title": f"Project {pid}"}
    calls = []

    def scope(pid, **kwargs):
        calls.append(pid)
        return dict(projects[pid])

    monkeypatch.setattr(host_client, "get_voice_project_scope", scope)
    monkeypatch.setattr(trusted_roots, "active_roots", lambda: [])
    monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("ui", (str(tmp_path),)))
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path / "data")))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(session_id="session", window_id="companion-control", request_id="turn",
                          turn_revision=1, messages=[{"role": "user", "content": "切换项目并读取文件"}])
    return service, req, read_tools.VoiceReadTools(req, service), projects, calls


async def completed(tools, name, args, call_id):
    result = await tools.invoke(name, args, call_id)
    if result.get("status") in {"queued", "running"}:
        job = tools.manager._job(tools.current(), result["tool_task_id"])
        await asyncio.wait([job.worker])
        return await tools.invoke("query_status", {"tool_task_id": job.task_id}, f"done-{call_id}")
    return result


@pytest.mark.skipif(os.name != "posix", reason="descriptor-scoped file worker requires POSIX")
def test_cross_project_files_shell_write_and_semantic_index_use_selected_scope(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        try:
            first = await tools.invoke("switch_project", {"project_id": "project:a"}, "switch-a")
            assert first["ok"] and first["project_id"] == "a"
            assert first["instruction_sources"] == ["AGENTS.md"]
            a = await completed(tools, "read_file", {"path": "same.txt"}, "read-a")
            assert a["project_id"] == "a" and "project-a" in a["result"]
            assert "RULE-a" in tools.current().project_context
            await tools.invoke("switch_project", {"project_id": "b"}, "switch-b")
            b = await completed(tools, "read_file", {"path": "same.txt"}, "read-b")
            assert b["project_id"] == "b" and "project-b" in b["result"]
            assert "RULE-b" in tools.current().project_context and "RULE-a" not in tools.current().project_context
            assert (await tools.invoke("query_status", {"tool_task_id": a["tool_task_id"]}, "old"))["error"] == "scope_changed"
            assert (await tools.invoke("read_file", {"path": str(tmp_path / "a/same.txt")}, "escape"))["error"] == "path_outside_scope"
            shell = await tools.invoke("shell_exec", {"command": "printf 'B-write' > created.txt"}, "write")
            assert shell["ok"] and shell["cwd"] == projects["b"]["rootPath"]
            assert (tmp_path / "b/created.txt").read_text() == "B-write"
            assert not (tmp_path / "a/created.txt").exists()
            seen = []

            async def worker(name, args, root, settings, *, project_id=None):
                seen.append((root, project_id))
                return json.dumps({"ok": True, "data": {"hits": []}})

            monkeypatch.setattr(read_tools, "run_worker", worker)
            assert (await completed(tools, "search_workspace_semantic", {"query": "code"}, "semantic"))["status"] == "succeeded"
            assert seen == [(projects["b"]["rootPath"], "b")]
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_selection_survives_turn_and_ui_change_but_is_not_shared_with_other_sessions(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        try:
            await tools.invoke("switch_project", {"project_id": "a"}, "switch")
            monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("ui-b", (projects["b"]["rootPath"],)))
            service.tool_tasks.begin_turn("session", "companion-control", "turn-2", 2)
            req2 = req.model_copy(update={"request_id": "turn-2", "turn_revision": 2})
            tools2 = read_tools.VoiceReadTools(req2, service)
            assert (await tools2.file_scope()).project_id == "a"
            service.tool_tasks.open("other", "companion-control")
            service.tool_tasks.begin_turn("other", "companion-control", "other-turn", 1)
            other = read_tools.VoiceReadTools(req.model_copy(update={"session_id": "other", "request_id": "other-turn"}), service)
            assert (await other.file_scope()).project_id == "ui-b"
            assert not other.current().project_selected
        finally:
            await service.shutdown()
    asyncio.run(run())


@pytest.mark.parametrize("bad", ["missing", "relative", "unavailable", "mismatch", "wide", "empty"])
def test_failed_switch_keeps_original_selection_and_rules(tmp_path, monkeypatch, bad):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        try:
            await tools.invoke("switch_project", {"project_id": "a"}, "good")
            before, context = tools.current().scope, tools.current().project_context
            projects["relative"] = {"projectId": "relative", "rootPath": "relative", "title": "bad"}
            projects["unavailable"] = {"projectId": "unavailable", "rootPath": str(tmp_path / "nope")}
            projects["mismatch"] = {"projectId": "other", "rootPath": str(tmp_path)}
            projects["wide"] = {"projectId": "wide", "rootPath": "/"}
            projects["empty"] = {"projectId": "empty", "rootPath": ""}
            with pytest.raises(VoiceError, match="未切换项目"):
                await tools.invoke("switch_project", {"project_id": bad}, "bad")
            assert tools.current().scope == before and tools.current().project_context == context
            assert (await tools.file_scope()).project_id == "a"
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_selected_project_move_or_deletion_never_redirects_shell(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        try:
            await tools.invoke("switch_project", {"project_id": "a"}, "switch")
            projects["a"]["rootPath"] = projects["b"]["rootPath"]
            with pytest.raises(VoiceError) as moved:
                await tools.invoke("shell_exec", {"command": "touch WRONG"}, "write")
            assert moved.value.code == "project_workspace_changed"
            assert not (tmp_path / "b/WRONG").exists()
            await tools.invoke("switch_project", {"project_id": "a"}, "reselect")
            assert (await tools.file_scope()).roots[0] == projects["b"]["rootPath"]
            del projects["a"]
            with pytest.raises(VoiceError) as deleted:
                await tools.file_scope()
            assert deleted.value.code == "workspace_unavailable"
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_switch_cancels_old_file_queries_but_preserves_global_receipts_and_same_project_retry(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        try:
            await tools.invoke("switch_project", {"project_id": "a"}, "a")
            clock = await completed(tools, "current_time", {}, "clock")
            started, cleaned = asyncio.Event(), asyncio.Event()

            async def worker(*args, **kwargs):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cleaned.set()

            monkeypatch.setattr(read_tools, "run_worker", worker)
            pending = await tools.invoke("read_file", {"path": "same.txt"}, "pending")
            await started.wait()
            original = tools.current().scope
            await tools.invoke("switch_project", {"project_id": "a"}, "a-retry")
            assert tools.current().scope == original and not cleaned.is_set()
            await tools.invoke("switch_project", {"project_id": "b"}, "b")
            await asyncio.wait_for(cleaned.wait(), 1)
            job = tools.manager._job(tools.current(), pending["tool_task_id"])
            await asyncio.wait([job.worker])
            assert job.status == "cancelled" and job.result is None and job.scope.project_id == "a"
            clock_status = await tools.invoke("query_status", {"tool_task_id": clock["tool_task_id"]}, "clock-status")
            assert clock_status["result_available"]
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_interruption_during_host_lookup_cannot_install_late_project(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        started, finish = threading.Event(), threading.Event()

        def delayed(pid, **kwargs):
            started.set()
            assert finish.wait(3)
            return projects[pid]

        monkeypatch.setattr(host_client, "get_voice_project_scope", delayed)
        try:
            task = asyncio.create_task(tools.invoke("switch_project", {"project_id": "a"}, "late"))
            assert await asyncio.to_thread(started.wait, 1)
            service.tool_tasks.interrupt("session", "companion-control", 2)
            finish.set()
            with pytest.raises(VoiceError) as stale:
                await task
            assert stale.value.code == "stale_turn"
            session = service.tool_tasks.session("session", "companion-control")
            assert not session.project_selected and not session.project_context
        finally:
            finish.set()
            await service.shutdown()
    asyncio.run(run())


class ScriptedModel:
    def __init__(self, rounds):
        self.rounds, self.inputs = iter(rounds), []

    def bind_tools(self, schemas, **kwargs):
        assert "load_tool_pack" in {s["function"]["name"] for s in schemas}
        return self

    async def astream(self, messages):
        self.inputs.append(list(messages))
        yield next(self.rounds)


def call(name, args, identity):
    return {"name": name, "args": args, "id": identity, "type": "tool_call"}


@pytest.mark.skipif(os.name != "posix", reason="descriptor-scoped file worker requires POSIX")
def test_real_react_switch_installs_rules_before_read_and_keeps_context_next_turn(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(react, "_history_block", lambda: "")
        try:
            model = ScriptedModel([
                AIMessageChunk(content="", tool_calls=[call("load_tool_pack", {"pack": "files"}, "pack")]),
                AIMessageChunk(content="", tool_calls=[call("switch_project", {"project_id": "a"}, "switch")]),
                AIMessageChunk(content="", tool_calls=[call("read_file", {"path": "same.txt"}, "read")]),
                AIMessageChunk(content="读取完成。"),
            ])
            messages = [SystemMessage(content=""), HumanMessage(content="查看项目a")]
            text = "".join([f.text async for f in react.react_text(req, service, model, messages)])
            assert "读取完成" in text
            assert "RULE-a" in model.inputs[2][0].content
            results = [json.loads(m.content) for m in model.inputs[-1] if isinstance(m, ToolMessage)]
            assert any("project-a" in str(r) for r in results)
            service.tool_tasks.begin_turn("session", "companion-control", "turn2", 2)
            req2 = req.model_copy(update={"request_id": "turn2", "turn_revision": 2})
            next_model = ScriptedModel([AIMessageChunk(content="仍在项目a。")])
            _ = [f async for f in react.react_text(req2, service, next_model,
                                                  [SystemMessage(content=""), HumanMessage(content="继续")])]
            assert "RULE-a" in next_model.inputs[0][0].content
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_mixed_switch_batch_executes_nothing_and_reports_paired_failures(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, calls = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(react, "_history_block", lambda: "")
        try:
            model = ScriptedModel([
                AIMessageChunk(content="", tool_calls=[call("switch_project", {"project_id": "a"}, "s"),
                                                       call("shell_exec", {"command": "touch WRONG"}, "w")]),
                AIMessageChunk(content="需要先选择项目。"),
            ])
            messages = [SystemMessage(content=""), HumanMessage(content="切换并写入")]
            _ = [f async for f in react.react_text(req, service, model, messages)]
            results = [json.loads(m.content) for m in model.inputs[-1] if isinstance(m, ToolMessage)]
            assert len(results) == 2 and all(r["error"] == "project_switch_requires_separate_call" for r in results)
            assert not calls and not tools.current().project_selected
            assert not (tmp_path / "WRONG").exists()
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_approval_cannot_move_a_shell_write_to_new_ui_scope(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(react, "_history_block", lambda: "")
        seen = []

        async def authorize(service, req, name, args, *rest):
            seen.append(args["cwd"])
            monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("b", (projects["b"]["rootPath"],)))
            return None

        monkeypatch.setattr(react, "_authorize", authorize)
        try:
            model = ScriptedModel([
                AIMessageChunk(content="", tool_calls=[call("load_tool_pack", {"pack": "execution"}, "pack")]),
                AIMessageChunk(content="", tool_calls=[call("shell_exec", {"command": "touch WRONG"}, "w")]),
                AIMessageChunk(content="项目变化，没有执行。"),
            ])
            messages = [SystemMessage(content=""), HumanMessage(content="写文件")]
            _ = [f async for f in react.react_text(req, service, model, messages)]
            assert seen == [str(tmp_path)]
            assert json.loads(next(m.content for m in model.inputs[-1]
                                   if isinstance(m, ToolMessage) and m.name == "shell_exec"))["error"] == "scope_changed"
            assert not (tmp_path / "WRONG").exists() and not (tmp_path / "b/WRONG").exists()
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_selected_shell_write_uses_existing_full_approval_mode(tmp_path, monkeypatch):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(react, "_history_block", lambda: "")

        async def full(_req):
            return "full"

        monkeypatch.setattr(approval, "prepare_run_mode", full)
        try:
            model = ScriptedModel([
                AIMessageChunk(content="", tool_calls=[call("load_tool_pack", {"pack": "files"}, "files"),
                                                      call("load_tool_pack", {"pack": "execution"}, "execution")]),
                AIMessageChunk(content="", tool_calls=[call("switch_project", {"project_id": "b"}, "s")]),
                AIMessageChunk(content="", tool_calls=[call("shell_exec", {"command": "echo approved > approved.txt"}, "w")]),
                AIMessageChunk(content="已写入项目b。"),
            ])
            messages = [SystemMessage(content=""), HumanMessage(content="在项目b创建approved.txt")]
            _ = [f async for f in react.react_text(req, service, model, messages)]
            assert (tmp_path / "b/approved.txt").read_text().strip() == "approved"
            assert not (tmp_path / "a/approved.txt").exists()
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_host_client_encodes_project_id_and_uses_authenticated_get(monkeypatch):
    seen = []
    monkeypatch.setattr(host_client, "_get", lambda path, **kwargs: seen.append((path, kwargs)) or {"projectId": "a/b"})
    assert host_client.get_voice_project_scope("a/b")["projectId"] == "a/b"
    assert seen == [("/voice/projects/a%2Fb/scope", {"timeout": 2})]


@pytest.mark.skipif(os.name != "posix", reason="descriptor-scoped file worker requires POSIX")
@pytest.mark.parametrize("text", ["在Trilobite项目里", "Trilobite", "打开那个项目的PPT", "in the Trilobite project"])
def test_registered_project_selection_has_no_extra_phrase_gate_and_reads_selected_output(tmp_path, monkeypatch, text):
    async def run():
        service, req, tools, projects, _ = setup(tmp_path, monkeypatch)
        projects["a"]["title"] = "Trilobite"
        output = tmp_path / "a" / "output"
        output.mkdir()
        (output / "launch.pptx").write_text("deck in selected project")
        req.messages = [{"role": "user", "content": text}]
        try:
            chosen = await tools.invoke("switch_project", {"project_id": "a"}, "select")
            assert chosen["ok"] and chosen["workspace_root"] == projects["a"]["rootPath"]
            listing = await completed(tools, "list_dir", {"path": "output"}, "list")
            payload = json.loads(listing["result"])
            assert listing["project_id"] == "a" and payload["ok"]
            assert payload["data"]["path"] == str(output)
            assert payload["data"]["entries"] == [{"name": "launch.pptx", "kind": "file"}]
        finally:
            await service.shutdown()
    asyncio.run(run())


def test_reading_and_project_navigation_skip_extra_review_but_critical_code_keeps_existing_review(tmp_path, monkeypatch):
    from types import SimpleNamespace

    async def run():
        service, req, _tools, _projects, _ = setup(tmp_path, monkeypatch)
        reviewed = []
        async def mode(*args, **kwargs): return "auto_review"
        async def decide(name, args, **kwargs):
            reviewed.append(name)
            return SimpleNamespace(kind="deny", reason="existing review rejected this action")
        monkeypatch.setattr(approval, "prepare_run_mode", mode)
        monkeypatch.setattr(approval, "decide", decide)
        try:
            for name in ("switch_project", "list_projects", "list_dir", "search_files", "read_file", "read_pptx",
                         "get_app_state", "open_workspace_file"):
                assert await react._authorize(service, req, name, {}, None, "在Trilobite项目里") is None
            assert reviewed == []
            for name, args in [("shell_exec", {"command": "rm -rf disposable"}),
                               ("python_repl", {"code": "import subprocess; subprocess.run(['example'])"})]:
                result = await react._authorize(service, req, name, args, None, "执行任务")
                assert result["error"] == "auth_denied"
            assert reviewed == ["shell_exec", "python_repl"]
        finally:
            await service.shutdown()
    asyncio.run(run())
