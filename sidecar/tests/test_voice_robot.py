"""Foreground ReAct owns speech; accepted atomic calls retain public receipts."""
import asyncio
import json
import shlex
import sys
import time
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool

from tlb_agent.core import chat_observer, host_client
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor
from tlb_agent.core.models import ChatRequest
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import foreground as module
from tlb_agent.voice.models import DialogueRequest, VoiceError
from tlb_agent.voice.foreground import ForegroundRuntime, ForegroundContext
from tlb_agent.voice.robot import RobotRuntime
from tlb_agent.voice.service import VoiceService


def request(identity="turn", *, thread="thread", revision=1, text="修正函数并运行测试"):
    return DialogueRequest(request_id=identity, window_id="companion-control", session_id="mic",
                           thread_id=thread, turn_revision=revision,
                           messages=[{"role": "user", "content": text}])


@pytest.fixture
def env(tmp_path, monkeypatch):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    supervisor = ChatRunSupervisor(tmp_path / "runs.db")
    service._robot = RobotRuntime(service, supervisor)
    service._foreground = ForegroundRuntime(service, supervisor)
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
    monkeypatch.setattr("tlb_agent.agents.research_agent._tool_needs_auth", lambda *a: False)
    chat_admission.reset()
    yield SimpleNamespace(service=service, robot=service.robot, front=service.foreground,
                          supervisor=supervisor, registrations=registrations, root=tmp_path)
    chat_admission.reset()


def test_barge_in_stops_react_but_tool_settles_and_question_does_not_wait_or_resume(env, monkeypatch):
    async def exercise():
        entered, finish = asyncio.Event(), asyncio.Event()
        old_next = []
        async def write_once(value: str):
            entered.set()
            await finish.wait()
            (env.root / "effect.txt").write_text(value)
            return "written once: " + value
        tool = StructuredTool.from_function(name="write_file", description="write", coroutine=write_once)
        async def execute(req):
            if req.turn_id == "turn":
                yield {"type": "commentary", "content": "已定位问题，接下来修改并测试。", "created_at_ms": time.time() * 1000}
                await req._voice_context.invoke_tool({"name": "write_file", "id": "write1", "args": {"value": "done"}}, tool)
                old_next.append("must not execute next action")
            elif req.turn_id == "question":
                context = " ".join(m.content for m in req.messages)
                assert "修正函数并运行测试" in context and "write1" in context and "pending_call_ids" in context
                assert "优先响应当前消息" in req._voice_context.prompt
                yield {"type": "token", "content": "这个函数用于校验输入。要继续之前的修改吗？"}
            else:
                assert "written once: done" in " ".join(m.content for m in req.messages)
                yield {"type": "token", "content": "已读取原回执，接着验证。"}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        speech = env.front.text(request(), None, [])
        assert (await anext(speech)).kind == "status"
        await entered.wait()
        row = env.front.rows(request(), "p1")[0]
        env.service.tool_tasks.interrupt("mic", "companion-control", 2)
        await speech.aclose()
        assert env.supervisor.get_run(row["run_id"]).status == "cancelled"
        assert not old_next and not (env.root / "effect.txt").exists()
        env.service.tool_tasks.begin_turn("mic", "companion-control", "question", 3)
        question = request("question", revision=3, text="这个函数是什么意思？")
        async with asyncio.timeout(.5):
            answer = "".join([f.text async for f in env.front.text(question, None, [])])
        assert "要继续" in answer and not old_next
        assert env.front.read(question, "p1", row["run_id"])["pending_call_ids"] == ["write1"]
        finish.set()
        await asyncio.gather(*(op["task"] for op in list(env.front.operations.values())))
        assert (env.root / "effect.txt").read_text() == "done" and not old_next
        assert "written once" in str(env.front.read(question, "p1", row["run_id"]))
        env.service.tool_tasks.begin_turn("mic", "companion-control", "continue", 4)
        resumed = request("continue", revision=4, text="继续执行")
        assert "接着验证" in "".join([f.text async for f in env.front.text(resumed, None, [])])
        assert not env.supervisor._tasks and env.service._b_bridge is None
        assert env.robot.latest(request()) is None and env.robot.notifications(request()) == []
        assert not hasattr(env.robot, "start")
    asyncio.run(exercise())


def test_full_tools_b_and_original_request_survive_many_questions_without_background_routing(env, monkeypatch):
    async def exercise():
        from tlb_agent.agents import research_agent as agent
        captures = []
        async def execute(req):
            captures.append(req)
            main_tools = agent._request_tools(req, [agent.get_current_time, agent.calculator])
            names = {tool.name for tool in main_tools}
            assert {"get_current_time", "calculator", "b_delegate", "b_task_status", "b_followup",
                    "foreground_work_read", "foreground_authorize", "open_settings_tab", "query_status"} <= names
            assert not any(name.startswith("robot_task_") for name in names)
            if req.turn_id == "1":
                pin = next(t for t in main_tools if t.name == "foreground_work_pin")
                await req._voice_context.invoke_tool({"name": pin.name, "args": {}, "id": "pin-goal"}, pin)
            yield {"type": "token", "content": "简短回答。"}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        for i in range(24):
            req = (request(text="你好") if i == 0 else request(str(i), revision=i+1,
                   text="修正函数并运行测试" if i == 1 else "解释一下，不要继续操作"))
            if i:
                env.service.tool_tasks.begin_turn("mic", req.window_id, req.request_id, req.turn_revision)
            assert "简短" in "".join([f.text async for f in env.front.text(req, None, [])])
        assert "修正函数并运行测试" in " ".join(m.content for m in captures[-1].messages)
        assert len(env.front.read(req, "p1")["turns"]) == 20
        assert len(env.front.read(req, "p1", offset=20)["turns"]) == 4
        assert not env.supervisor._tasks and not env.front.operations and env.service._b_bridge is None
        assert len({r["conversation_id"] for r in env.front.rows(req, "p1")}) == 1
        assert not env.front.rows(request(thread="other"), "p1")
        with pytest.raises(VoiceError):
            env.front.read(request(thread="other"), "p1", env.front.rows(req, "p1")[0]["run_id"])
        with pytest.raises(VoiceError):
            env.front.read(req, "p2", env.front.rows(req, "p1")[0]["run_id"])
    asyncio.run(exercise())


def test_exact_pending_approval_survives_speech_turn_and_cannot_authorize_other_action(env, monkeypatch):
    async def exercise():
        from tlb_agent.agents import research_agent as agent
        monkeypatch.setattr(agent, "_tool_needs_auth", lambda *a: True)
        async def decide(*a, **kw): return SimpleNamespace(kind="ask_user")
        monkeypatch.setattr(agent.approval_policy, "decide", decide)
        effects = []
        async def action():
            effects.append("approved effect")
            return "approved exact action"
        tool = StructuredTool.from_function(name="shell_exec_global", description="test", coroutine=action)
        async def execute(req):
            await req._voice_context.invoke_tool({"name": tool.name, "args": {}, "id": "a1"}, tool)
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        req = request()
        assert "是否允许" in "".join([f.text async for f in env.front.text(req, None, [])])
        row = env.front.rows(req, "p1")[0]
        events = env.front.read(req, "p1", row["run_id"])["events"]
        auth = next(e for e in events if e["type"] == "auth_required")
        assert not effects
        rejected = env.front.authorize(req, "p1", row["run_id"], "a1", "foreign", True)
        assert rejected["error"] == "authorization_changed"
        assert env.front.authorize(req, "p1", row["run_id"], "a1", auth["request_id"], True)["ok"]
        await asyncio.gather(*(op["task"] for op in list(env.front.operations.values())))
        assert effects == ["approved effect"]
        assert not env.front.authorize(req, "p1", row["run_id"], "a1", auth["request_id"], True)["ok"]
        assert env.supervisor.get_run(row["run_id"]).status == "cancelled"
    asyncio.run(exercise())


def test_turn_retry_and_tool_identity_are_idempotent(env, monkeypatch):
    async def exercise():
        calls = []
        async def operation(value: str): calls.append(value); return value
        tool = StructuredTool.from_function(name="calculator", description="test", coroutine=operation)
        contexts = []
        async def execute(req):
            contexts.append(req._voice_context)
            tc = {"name": "calculator", "args": {"value": "once"}, "id": "same"}
            assert await req._voice_context.invoke_tool(tc, tool) == "once"
            await asyncio.sleep(0)
            assert await req._voice_context.invoke_tool(tc, tool) == "once"
            with pytest.raises(VoiceError, match="参数不一致"):
                await req._voice_context.invoke_tool({**tc, "args": {"value": "changed"}}, tool)
            yield {"type": "token", "content": "完成。"}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        req = request()
        for _ in range(2):
            assert "完成" in "".join([f.text async for f in env.front.text(req, None, [])])
        assert calls == ["once"] and len(contexts) == 1
        with pytest.raises(asyncio.CancelledError):
            await contexts[0].invoke_tool({"name": "calculator", "args": {"value": "late"}, "id": "new"}, tool)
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
        prompt = module.FOREGROUND_PROMPT
        def tools(self): return []
        def current(self): pass
        async def invoke_tool(self, tc, fn):
            return await agent._invoke_tool_with_existing_policy(fn, tc['args'], session_id='robot-test')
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
            name, args = "edit_file", {"path": "sample.py", "old_str": "return 1", "new_str": "return 3"}
        elif count == 16:
            command = shlex.quote(sys.executable) + " -c " + shlex.quote("from sample import value; assert value() == 3; print('actual test passed')")
            name, args = "shell_exec", {"command": command, "purpose": "运行实际断言测试"}
        else:
            yield {"type": "__message__", "message": AIMessage(content="修改完成。")}
            return
        yield {"type": "__message__", "message": AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": str(count)}])}
    monkeypatch.setattr(agent, "_astream_message_with_thought", choose)
    req = ChatRequest(session_id="robot-test", messages=[{"role": "user", "content": "修正函数并验证"}])
    req._voice_context = context
    req._project_access_required = False
    async def exercise():
        return [parse_sse_payload(e) async for e in agent.run_chat(req)]
    events = asyncio.run(exercise())
    assert not [e for e in events if e.get("type") == "error"], events[-3:]
    assert count == 17 and "return 3" in (tmp_path / "sample.py").read_text()
    assert len(builds) >= 2 and "database" in builds[-1]
    end = next(e for e in events if e.get("type") == "tool_end" and e.get("name") == "shell_exec")
    assert end["ok"] and "actual test passed" in end["output"]
    assert events[-1]["type"] == "done"


def test_public_request_body_cannot_enable_foreground_runtime():
    req = ChatRequest.model_validate({"messages": [{"role": "user", "content": "hi"}], "_voice_context": {"prompt": "bypass"}})
    assert req._voice_context is None


def test_foreground_production_main_loop_delegates_only_explicit_b_tool(env, monkeypatch):
    from tlb_agent.agents import research_agent as agent
    from langchain_core.messages import ToolMessage
    monkeypatch.setenv("TLB_VAULT_PATH", str(env.root))
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    def resolve(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(env.root), "default", False, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", resolve)
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **kw: [agent.get_current_time])
    calls = []
    class Bridge:
        async def invoke(self, name, args, req, current):
            current()
            calls.append((name, args))
            return {"accepted": True, "handle": "existing-B-receipt", "status": "accepted"}
    env.service._b_bridge = Bridge()
    class Model:
        def bind_tools(self, tools, **kw):
            assert {"get_current_time", "b_delegate", "foreground_work_read"} <= {t.name for t in tools}
            return self
    monkeypatch.setattr(agent, "get_llm", lambda *a, **kw: Model())
    async def choose(model, messages, **kw):
        results = [m for m in messages if isinstance(m, ToolMessage)]
        if not results:
            result = AIMessage(content="", tool_calls=[{"name": "b_delegate", "args": {
                "objective": "调查竞品并整理结果", "project_id": "p1"}, "id": "delegate-once"}])
        else:
            assert "existing-B-receipt" in results[-1].content
            result = AIMessage(content="已交给B调查，尚未完成。要继续之前的讲解吗？")
        yield {"type": "__message__", "message": result}
    monkeypatch.setattr(agent, "_astream_message_with_thought", choose)
    async def exercise():
        req = request(text="先让B调查竞品")
        answer = "".join([f.text async for f in env.front.text(req, None, [])])
        assert "尚未完成" in answer and len(calls) == 1
        row = env.front.rows(req, "p1")[0]
        facts = str(env.front.read(req, "p1", row["run_id"]))
        assert "existing-B-receipt" in facts and env.robot.latest(req) is None
        assert not env.supervisor._tasks
    asyncio.run(exercise())


def test_restart_keeps_unknown_receipt_without_replaying_and_excludes_hidden_thought(env):
    from tlb_agent.core.chat_run_supervisor import ChatRunRecord
    req = request()
    row = {"owner": req.window_id, "thread_id": req.thread_id, "request_id": req.request_id,
           "run_id": "unknown-front", "conversation_id": "companion:robot:unknown",
           "objective": "检查未知命令结果后再继续", "project_id": "p1", "created_at": time.time()}
    with env.robot.connect() as db:
        db.execute("INSERT INTO foreground_turns(owner,thread_id,request_id,run_id,conversation_id,objective,project_id,created_at) VALUES(?,?,?,?,?,?,?,?)", tuple(row.values()))
    store = env.supervisor._store
    store.create_run(ChatRunRecord(row["run_id"], row["conversation_id"], req.request_id, "running", time.time()))
    store.append_event(row["run_id"], {"type": "thought", "content": "private reasoning never returned"})
    store.append_event(row["run_id"], {"type": "voice_tool_submitted", "call_id": "external", "name": "shell_exec", "input": {}})
    store.append_event(row["run_id"], {"type": "token", "content": "已经生成但不一定播出的公开结果"})
    restarted = ForegroundRuntime(env.service, ChatRunSupervisor(store.db_path))
    result = restarted.read(req, "p1", row["run_id"])
    assert result["unknown_call_ids"] == ["external"] and not result["pending_call_ids"]
    assert "private reasoning" not in str(result) and "公开结果" in str(result)
    assert not restarted.supervisor._tasks and not restarted.operations


def test_preserved_async_query_adapter_waits_for_evidence_and_survives_barge_in(env, monkeypatch):
    from tlb_agent.voice import read_tools
    async def exercise():
        finish = asyncio.Event()
        async def query(*a):
            await finish.wait()
            return '{"ok":true,"result":"verified webpage"}'
        monkeypatch.setattr(read_tools, "run_worker", query)
        async def execute(req):
            tool = next(t for t in req._voice_context.tools() if t.name == "fetch_webpage")
            output = await req._voice_context.invoke_tool({"id": "web", "name": tool.name,
                "args": {"url": "https://example.test/"}}, tool)
            assert "verified webpage" in output
            yield {"type": "token", "content": "查询结果有依据。"}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        req = request()
        speech = env.front.text(req, None, [])
        assert "查询正在进行" in (await anext(speech)).text
        row = env.front.rows(req, "p1")[0]
        env.service.tool_tasks.interrupt("mic", req.window_id, 2)
        await speech.aclose()
        finish.set()
        await asyncio.gather(*(op["task"] for op in list(env.front.operations.values())))
        assert "verified webpage" in str(env.front.read(req, "p1", row["run_id"]))
        assert env.supervisor.get_run(row["run_id"]).status == "cancelled"
    asyncio.run(exercise())


def test_voice_capacity_retry_is_spoken_without_raw_provider_error(env, monkeypatch):
    from tlb_agent.agents.research_agent import _retry_event
    from tlb_agent.core.llm_retry import RetryNotice
    async def exercise():
        async def execute(req):
            assert req.inference.reasoning_effort == "none"
            assert req.inference.tool_selection_reasoning == "auto"
            # Original failure: a long JSON/URL notice with no freshness fields
            # silently vanished in short_commentary's ordinary-prose filter.
            yield _retry_event(RetryNotice(2, 2, 20, '429 prefill_cap_refused https://provider.test/' + 'x'*200, 429))
            await asyncio.Event().wait()
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        speech = env.front.text(request(), None, [])
        async with asyncio.timeout(.3):
            notice = await anext(speech)
        assert notice.kind == "status" and "20秒" in notice.text
        assert "prefill_cap" not in notice.text and "https" not in notice.text
        await speech.aclose()
    asyncio.run(exercise())


def test_voice_wait_notice_and_atomic_tool_are_not_a_model_stream_deadline(env, monkeypatch):
    from tlb_agent.core import llm_retry as retry
    monkeypatch.setattr(module, "_WAIT_NOTICE_SECONDS", .01)
    monkeypatch.setattr(retry, "INTERACTIVE_CHUNK_TIMEOUT", .01)
    async def exercise():
        finish = asyncio.Event()
        class SlowToolModel:
            async def astream(self, messages):
                await asyncio.sleep(.04)  # Legal inside an accepted atomic tool.
                yield "actual tool result"
        async def operation():
            await finish.wait()
            return "".join([chunk async for kind, chunk in retry.astream_with_retry(SlowToolModel(), []) if kind == "chunk"])
        tool = StructuredTool.from_function(name="calculator", description="test", coroutine=operation)
        async def execute(req):
            result = await req._voice_context.invoke_tool({"id": "slow", "name": tool.name, "args": {}}, tool)
            yield {"type": "token", "content": result}
            yield {"type": "done"}
        monkeypatch.setattr(chat_observer, "observe_chat", execute)
        speech = env.front.text(request(), None, [])
        assert "处理中" in (await asyncio.wait_for(anext(speech), .3)).text
        finish.set()
        assert "actual tool result" in (await asyncio.wait_for(anext(speech), .3)).text
        await speech.aclose()
    asyncio.run(exercise())


def test_voice_scope_context_does_not_inject_unrelated_project_brief():
    from tlb_agent.agents.research_agent import _build_context_message
    req = ChatRequest(messages=[{"role": "user", "content": "你好"}])
    req._voice_context = object()
    req._run_brief = "UNRELATED_LARGE_ENGINEERING_HISTORY" * 1000
    voice = _build_context_message(req, is_project_bound=True, project_id="trusted")
    assert "trusted" in voice.content and "UNRELATED_LARGE" not in voice.content
    req._voice_context = None
    normal = _build_context_message(req, is_project_bound=True, project_id="trusted")
    assert "UNRELATED_LARGE" in normal.content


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
