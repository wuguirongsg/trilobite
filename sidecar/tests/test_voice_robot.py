"""Robot-owned execution: real shared loop, local tools, and voice/task isolation."""
import asyncio
import json
import shlex
import sys
import time
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage

from tlb_agent.core import chat_observer, host_client
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.models import ChatRequest
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import robot as module
from tlb_agent.voice.models import DialogueRequest, VoiceError
from tlb_agent.voice.robot import RobotRuntime, RobotFrontTools, RobotRunContext
from tlb_agent.voice.service import VoiceService


def request(identity="turn", *, thread="thread", revision=1):
    return DialogueRequest(request_id=identity, window_id="companion-control", session_id="mic",
                           thread_id=thread, turn_revision=revision,
                           messages=[{"role": "user", "content": "修正函数并运行测试"}])


@pytest.fixture
def env(tmp_path, monkeypatch):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    supervisor = ChatRunSupervisor(tmp_path / "runs.db")
    service._robot = RobotRuntime(service, supervisor)
    service.tool_tasks.open("mic", "companion-control")
    service.tool_tasks.begin_turn("mic", "companion-control", "turn", 1)
    registrations = []
    monkeypatch.setattr(host_client, "get_app_config", lambda: {"environment": {"projectId": "p1"}})
    def register(path, body, **kwargs):
        assert path == "/voice/robot/conversation"
        registrations.append(body)
        return {"conversation_id": body["conversation_id"]}
    monkeypatch.setattr(host_client, "_post", register)
    async def prepare(req):
        req._run_llm_config = {"provider": "deepseek", "model": "test", "baseUrl": ""}
        return req._run_llm_config
    monkeypatch.setattr("tlb_agent.core.chat_run_supervisor.prepare_run_llm", prepare)
    async def expression(**kwargs):
        return SimpleNamespace(text=kwargs["progress"], tone="自然")
    monkeypatch.setattr(module, "generate_expression", expression)
    chat_admission.reset()
    yield SimpleNamespace(service=service, robot=service.robot, supervisor=supervisor, registrations=registrations)
    chat_admission.reset()


def test_robot_run_continues_after_voice_interrupt_and_close_and_reports_completion(env, monkeypatch):
    async def exercise():
        finish = asyncio.Event()
        async def execute(req):
            assert req._robot_context is not None and req.origin == "user"
            assert req.session_id.startswith("companion:robot:") and req.project_id == "p1"
            yield {"type": "commentary", "content": "找到实现了，接着运行验证。", "created_at_ms": time.time() * 1000}
            await finish.wait()
            yield {"type": "tool_end", "name": "shell_exec", "ok": True, "output": "1 passed"}
            yield {"type": "token", "content": "修改已完成，测试通过。"}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        req = request()
        speech = env.robot.text(req, None, [])
        progress = await asyncio.wait_for(anext(speech), 1)
        assert progress.kind == "status" and "验证" in progress.text
        row = env.robot.latest(req)
        await speech.aclose()
        await env.service.close_session("mic", req.window_id)
        assert env.supervisor.get_run(row["run_id"]).status == "running"
        assert not env.supervisor.get_run(row["run_id"]).cancel_requested
        finish.set()
        result = await env.supervisor.wait_for_run(row["run_id"])
        assert result.status == "completed"
        assert env.service._b_bridge is None
        notices = env.robot.notifications(req)
        assert len(notices) == 1
        assert "测试通过" in env.robot.notification(req, notices[0]["notification_id"])
        env.robot.ack(req, notices[0]["notification_id"])
        env.robot.ack(req, notices[0]["notification_id"])  # lost ack response is safe
        assert not env.robot.notifications(req)
    asyncio.run(exercise())


def test_duplicate_start_scope_and_stopping_do_not_create_b_or_replay_work(env, monkeypatch):
    async def exercise():
        entered, cleaned = asyncio.Event(), asyncio.Event()
        async def execute(req):
            entered.set()
            try:
                await asyncio.Event().wait()
                yield {"type": "done"}
            finally:
                cleaned.set()
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        req = request()
        first, second = await asyncio.gather(env.robot.start(req), env.robot.start(req))
        assert first["run_id"] == second["run_id"] and len(env.registrations) == 1
        await entered.wait()
        with pytest.raises(VoiceError, match="不属于"):
            env.robot.owned(request().model_copy(update={"window_id": "main"}), first["run_id"])
        assert env.robot.latest(request(thread="next-history-segment"))["run_id"] == first["run_id"]
        await env.robot.control(req, "robot_task_update", {"instruction": "保留现有接口"}, "u1")
        await env.robot.control(req, "robot_task_update", {"instruction": "保留现有接口"}, "u1")
        context = RobotRunContext(env.robot, first["run_id"], first["conversation_id"])
        assert context.take_updates() == ["【用户对当前任务的补充】保留现有接口"]
        assert context.take_updates() == []
        await env.robot.control(req, "robot_task_stop", {}, "stop")
        await env.supervisor.wait_for_lane(first["run_id"], timeout=1)
        assert cleaned.is_set() and env.supervisor.get_run(first["run_id"]).status == "cancelled"
        assert (await env.robot.start(req))["run_id"] == first["run_id"]
        assert len(env.registrations) == 1
    asyncio.run(exercise())


def test_active_execution_allows_a_fast_foreground_answer_without_waiting(env, monkeypatch):
    async def exercise():
        async def execute(req):
            await asyncio.Event().wait()
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        row = await env.robot.start(request())
        env.service.tool_tasks.begin_turn("mic", "companion-control", "new", 2)
        class Model:
            def bind_tools(self, schemas, **kwargs):
                names = {s["function"]["name"] for s in schemas}
                assert "robot_task_status" in names and "b_delegate" not in names
                return self
            async def astream(self, messages):
                yield AIMessageChunk(content="当然，可以继续聊。")
        async with asyncio.timeout(1):
            spoken = [f.text async for f in env.robot.text(request("new", revision=2), Model(),
                      [SystemMessage(content=""), HumanMessage(content="我们聊点别的")])]
        assert "继续聊" in "".join(spoken)
        assert env.supervisor.get_run(row["run_id"]).status in {"running", "queued"}
        await env.supervisor.cancel(row["run_id"])
        await env.supervisor.wait_for_lane(row["run_id"], timeout=1)
    asyncio.run(exercise())


def test_only_the_current_run_authorization_can_be_resolved(env, monkeypatch):
    async def exercise():
        from tlb_agent.core.auth_gate import request_auth
        async def execute(req):
            yield {"type": "auth_required", "request_id": "permission", "name": "shell_exec_global", "detail": "写入选定目录"}
            approved = await request_auth("permission", timeout=1)
            yield {"type": "tool_end", "name": "shell_exec_global", "ok": approved}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        req = request()
        row = await env.robot.start(req)
        await asyncio.sleep(0)
        rejected = await env.robot.control(req, "robot_task_authorize", {"request_id": "foreign", "approved": True}, "bad")
        assert rejected["error"] == "authorization_changed"
        accepted = await env.robot.control(req, "robot_task_authorize", {"request_id": "permission", "approved": True}, "yes")
        assert accepted["ok"]
        await env.supervisor.wait_for_run(row["run_id"])
        tools = env.robot.status(row)["recent_tools"]
        assert tools[-1]["ok"] is True
    asyncio.run(exercise())


def test_main_engine_uses_real_file_and_shell_tools_beyond_twelve_rounds_and_rebinds(tmp_path, monkeypatch):
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.tools import files
    from tlb_agent.tools.advanced import shell_exec
    from tlb_agent.core.chat_observer import parse_sse_payload
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "tiny")
    monkeypatch.setattr(agent, "_full_max_tool_rounds", lambda: 2)
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    def resolve(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), "default", False, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", resolve)
    monkeypatch.setattr(agent, "_tool_needs_auth", lambda *a: False)
    def write(*, path, content, **kwargs):
        target = tmp_path / path
        assert target.resolve().is_relative_to(tmp_path.resolve())
        target.write_text(content)
        return {"path": path, "created": False}
    monkeypatch.setattr(host_client, "write_workspace_file", write)
    (tmp_path / "sample.py").write_text("def value():\n    return 1\n")
    for i in range(13):
        (tmp_path / f"evidence{i}.txt").write_text(f"evidence {i}")
    builds = []
    def build(sid, packs, **kwargs):
        builds.append(set(packs))
        return [files.read_file, files.edit_file, shell_exec, agent.load_tool_pack]
    monkeypatch.setattr(agent, "_build_tools", build)
    class Context:
        prompt = module.ROBOT_PROMPT
        pending = []
        def tools(self): return []
        def take_updates(self):
            values, self.pending = self.pending, []
            return values
    context = Context()
    class Model:
        def bind_tools(self, tools, **kwargs):
            assert {"read_file", "edit_file", "shell_exec", "load_tool_pack"} <= {t.name for t in tools}
            return self
        async def astream(self, *args, **kwargs):
            yield AIMessageChunk(content="修改与实际测试均完成。")
    monkeypatch.setattr(agent, "get_llm", lambda *a, **kw: Model())
    count = 0
    async def choose(model, messages, **kwargs):
        nonlocal count
        count += 1
        if count <= 13:
            name, args = "read_file", {"path": f"evidence{count-1}.txt"}
        elif count == 14:
            name, args = "load_tool_pack", {"pack_id": "database"}
        elif count == 15:
            name, args = "edit_file", {"path": "sample.py", "old_str": "return 1", "new_str": "return 2"}
            # A correction arrives while the model is proposing the old write.
            # The shared loop must discard that proposal before any file change.
            context.pending = ["用户补充：返回值应改为3，保留其他接口。"]
        elif count == 16:
            assert "return 1" in (tmp_path / "sample.py").read_text()
            assert any("返回值应改为3" in str(m.content) for m in messages)
            name, args = "edit_file", {"path": "sample.py", "old_str": "return 1", "new_str": "return 3"}
        elif count == 17:
            command = shlex.quote(sys.executable) + " -c " + shlex.quote("from sample import value; assert value() == 3; print('actual test passed')")
            name, args = "shell_exec", {"command": command, "purpose": "运行实际断言测试"}
        else:
            yield {"type": "__message__", "message": AIMessage(content="修改完成。")}
            return
        yield {"type": "__message__", "message": AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": str(count)}])}
    monkeypatch.setattr(agent, "_astream_message_with_thought", choose)
    req = ChatRequest(session_id="robot-test", messages=[{"role": "user", "content": "修正函数并验证"}])
    req._robot_context = context
    req._project_access_required = False
    async def exercise():
        return [parse_sse_payload(e) async for e in agent.run_chat(req)]
    events = asyncio.run(exercise())
    assert not [e for e in events if e.get("type") == "error"], events[-3:]
    assert count == 18 and "return 3" in (tmp_path / "sample.py").read_text()
    assert len(builds) >= 2 and "database" in builds[-1]
    end = next(e for e in events if e.get("type") == "tool_end" and e.get("name") == "shell_exec")
    assert end["ok"] and "actual test passed" in end["output"]
    assert events[-1]["type"] == "done"


def test_public_request_body_cannot_enable_robot_runtime():
    req = ChatRequest.model_validate({"messages": [{"role": "user", "content": "hi"}], "_robot_context": {"prompt": "bypass"}})
    assert req._robot_context is None


def test_restart_reports_interrupted_without_replaying_unknown_actions(env):
    from tlb_agent.core.chat_run_supervisor import ChatRunRecord
    req = request()
    run_id = "crashed-run"
    env.supervisor._store.create_run(ChatRunRecord(run_id, "companion:robot:crash", "turn", "running", time.time()))
    env.supervisor._store.append_event(run_id, {"type": "tool_start", "name": "shell_exec"})
    with env.robot.connect() as db:
        db.execute("INSERT INTO tasks(owner,request_id,run_id,conversation_id,objective,created_at) VALUES(?,?,?,?,?,?)",
                   (env.robot.owner(req), req.request_id, run_id, "companion:robot:crash", "有未知结果的任务", time.time()))
    restarted = RobotRuntime(env.service, ChatRunSupervisor(env.supervisor._store.db_path))
    assert restarted.status(restarted.latest(req))["status"] == "interrupted"
    assert restarted.supervisor._tasks == {}
    notices = restarted.notifications(req)
    assert len(notices) == 1 and "未自动重放" in restarted.notification(req, notices[0]["notification_id"])
    restarted.ack(req, notices[0]["notification_id"])
    assert restarted.notifications(req) == []
