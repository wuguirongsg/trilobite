"""Exercise the voice MCP entry point against settings and an actual stdio service."""
from __future__ import annotations

import asyncio
import json
import shlex
import sys
from pathlib import Path

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

pytest.importorskip("mcp")

from tlb_agent.core.settings import AgentSettings
from tlb_agent.mcp import adapter, client, policy, store
from tlb_agent.voice.mcp_tools import VoiceMcpTools
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.react import react_text
from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.tool_tasks import QueryScope


@pytest.fixture
def setup_voice(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    req = DialogueRequest(request_id="turn", session_id="session", turn_revision=1, window_id="companion-control",
                          messages=[{"role": "user", "content": "请用外部服务查询"}])
    service.tool_tasks.open(req.session_id, req.window_id)
    service.tool_tasks.begin_turn(req.session_id, req.window_id, req.request_id, req.turn_revision)
    yield service, req
    client.shutdown_all()


def create_service(*, server_id="fixture", scope="global", project_id="", tier="read"):
    script = Path(__file__).with_name("mcp_fixture_server.py")
    server = store.create_server(name=server_id, server_id=server_id, scope=scope, project_id=project_id,
                                 default_tier=tier, transport="stdio", command=shlex.join([sys.executable, str(script)]))
    adapter.connect_verified(server.id)
    return adapter.confirm_fingerprint(server.id)


def tool_call(name, args, identity):
    return {"name": name, "args": args, "id": identity, "type": "tool_call"}


@pytest.mark.parametrize("user_messages, preloaded", [
    (["请用外部服务查询"], False),
    (["用 WPS 打开 PPT，一边讲解一边翻页"], True),
    (["用 WPS 打开 PPT，一边讲解一边翻页", "开始。"], True),
    (["用 WPS 打开 PPT，一边讲解一边翻页", "可以，你不用一直问我，你直接操作，自己讲就行了。"], True),
])
def test_voice_prompt_loads_pack_and_calls_confirmed_stdio_service(setup_voice, user_messages, preloaded):
    service, req = setup_voice
    server = create_service(tier="write")
    decisions = []

    async def emit(event):
        if event["type"] == "auth_required":
            decisions.append(event)
            assert service.auth_bridge.resolve(event["auth_id"], True)

    class Lesson:
        def bind_tools(self, schemas, **kwargs):
            self.names = {schema["function"]["name"] for schema in schemas}
            return self

        async def astream(self, messages):
            receipts = {m.tool_call_id: json.loads(m.content) for m in messages if isinstance(m, ToolMessage)}
            assert "wait_for_user_response" not in self.names
            if not receipts and not preloaded:
                assert not self.names & {"list_mcp_tools", "call_mcp_tool", "readonly_shell"}
                operation = tool_call("load_tool_pack", {"pack": "mcp"}, "load")
            elif "echo" in receipts:
                assert receipts["echo"]["result"] == "private-echo"
                yield AIMessageChunk(content="外部服务已返回结果。")
                return
            elif "describe" in receipts:
                assert receipts["describe"]["input_schema"]["required"] == ["text"]
                ref = receipts["describe"]["tool_ref"]
                operation = tool_call("call_mcp_tool", {"tool_ref": ref, "arguments": {"text": "private-echo"}}, "echo")
            elif "list" in receipts:
                assert any(r["tool"] == "echo" and r["server_id"] == server.id for r in receipts["list"]["tools"])
                operation = tool_call("list_mcp_tools", {"server_id": server.id, "tool": "echo"}, "describe")
            else:
                assert {"list_mcp_tools", "call_mcp_tool"} <= self.names
                operation = tool_call("list_mcp_tools", {}, "list")
            yield AIMessageChunk(content="", tool_calls=[operation])

    async def exercise():
        messages = [SystemMessage(content=""), *[HumanMessage(content=text) for text in user_messages]]
        async with asyncio.timeout(5):
            spoken = "".join([fragment.text async for fragment in react_text(req, service, Lesson(), messages, emit_event=emit)])
        assert spoken == "外部服务已返回结果。"
        assert len(decisions) == 1 and decisions[0]["tool"] == "MCP · fixture"
        audit = policy.read_audit(server.id)
        assert audit[-1]["outcome"] == "ok" and audit[-1]["decision"] == "voice_user_once"
        assert audit[-1]["arg_names"] == ["text"]
        assert "private-echo" not in json.dumps(audit) + json.dumps(service.trace_dialogue(req.request_id))
        await service.shutdown()

    asyncio.run(exercise())


def test_voice_mcp_scope_arguments_and_service_change_after_approval(setup_voice, monkeypatch):
    service, req = setup_voice
    server = create_service(scope="project", project_id="a")
    tools = VoiceReadTools(req, service)
    session = tools.current()

    async def resolve_scope():
        return session.scope

    monkeypatch.setattr(tools, "file_scope", resolve_scope)
    sent = []
    monkeypatch.setattr(client, "call_tool", lambda *a, **kw: sent.append(a))

    async def emit(event):
        store.set_status(server.id, "disabled")
        assert service.auth_bridge.resolve(event["auth_id"], True)

    async def exercise():
        mcp = VoiceMcpTools(tools, emit)
        query = {"query": "", "server_id": server.id, "tool": "echo", "offset": 0}
        assert (await mcp.list_tools(**query))["error"] == "mcp_tool_unavailable"
        session.project_selected = True
        session.scope = QueryScope(project_id="a")
        ref = (await mcp.list_tools(**query))["tool_ref"]
        assert (await mcp.call(tool_ref=ref, arguments={"text": 10}))["error"] == "invalid_mcp_arguments"
        assert ref in VoiceMcpTools(tools, emit).selected
        session.scope = QueryScope(revision=2, project_id="b")
        assert (await mcp.call(tool_ref=ref, arguments={"text": "wrong-project"}))["error"] == "mcp_scope_changed"
        session.scope = QueryScope(revision=3, project_id="a")
        result = await mcp.call(tool_ref=ref, arguments={"text": "stale-config"})
        assert result["error"] == "mcp_service_changed"
        assert not sent
        await service.shutdown()

    asyncio.run(exercise())


def test_voice_mcp_auto_review_never_emits_auth_card(setup_voice, monkeypatch):
    """帮我批准档：语音 MCP 调用不弹授权卡片，审查器直接给放行或拒绝。"""
    from tlb_agent.core import approval, approval_reviewer
    from tlb_agent.core.approval import ApprovalDecision

    service, req = setup_voice
    server = create_service(tier="write")
    sent = []
    monkeypatch.setattr(client, "call_tool", lambda *a, **kw: sent.append(a))

    async def fake_mode(_req):
        return approval.MODE_AUTO_REVIEW

    verdict = ["allow"]

    async def fake_review(tool_name, args, *, session_id="", user_intent=""):
        return ApprovalDecision(verdict[0], "审查结论", "reviewer")

    monkeypatch.setattr(approval, "prepare_run_mode", fake_mode)
    monkeypatch.setattr(approval_reviewer, "review_request", fake_review)
    prompts = []

    async def emit(event):
        prompts.append(event)

    async def exercise():
        mcp = VoiceMcpTools(VoiceReadTools(req, service), emit)
        query = {"query": "", "server_id": server.id, "tool": "echo", "offset": 0}
        ref = (await mcp.list_tools(**query))["tool_ref"]
        ok = await mcp.call(tool_ref=ref, arguments={"text": "auto-review"})
        assert ok["ok"] is True and len(sent) == 1

        verdict[:] = ["deny"]
        refused = await mcp.call(tool_ref=ref, arguments={"text": "auto-review-deny"})
        assert refused["error"] == "auth_denied"
        assert len(sent) == 1
        assert not prompts, "帮我批准档不应发出 auth_required 授权卡片"
        await service.shutdown()

    asyncio.run(exercise())


def test_unknown_mcp_receipt_does_not_repeat_across_voice_turns(setup_voice, monkeypatch):
    service, req = setup_voice
    server = create_service()
    sends = []

    async def emit(event):
        assert service.auth_bridge.resolve(event["auth_id"], True)

    def lost(server, tool, arguments, *, before_send):
        before_send(client.connection(server.id))
        sends.append(tool)
        raise client.McpClientError("outcome unknown")

    monkeypatch.setattr(client, "call_tool", lost)

    async def exercise():
        query = {"query": "", "server_id": server.id, "tool": "echo", "offset": 0}
        mcp = VoiceMcpTools(VoiceReadTools(req, service), emit)
        ref = (await mcp.list_tools(**query))["tool_ref"]
        result = await mcp.call(tool_ref=ref, arguments={"text": "may-have-run"})
        assert result["submission_status"] == "unknown"
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "next", 2)
        next_req = req.model_copy(update={"request_id": "next", "turn_revision": 2})
        new_mcp = VoiceMcpTools(VoiceReadTools(next_req, service), emit)
        ref = (await new_mcp.list_tools(**query))["tool_ref"]
        result = await new_mcp.call(tool_ref=ref, arguments={"text": "may-have-run"})
        assert result["error"] == "mcp_outcome_unknown"
        assert sends == ["echo"]
        await service.shutdown()

    asyncio.run(exercise())


def test_interrupt_while_waiting_for_voice_mcp_approval_prevents_send(setup_voice, monkeypatch):
    service, req = setup_voice
    server = create_service()
    sent = []
    monkeypatch.setattr(client, "call_tool", lambda *a, **kw: sent.append(a))

    async def exercise():
        pending = asyncio.Queue()
        mcp = VoiceMcpTools(VoiceReadTools(req, service), pending.put)
        selected = await mcp.list_tools(query="", server_id=server.id, tool="echo", offset=0)
        operation = asyncio.create_task(mcp.call(tool_ref=selected["tool_ref"], arguments={"text": "abandoned"}))
        event = await asyncio.wait_for(pending.get(), 2)
        service.tool_tasks.interrupt(req.session_id, req.window_id, 2)
        operation.cancel()
        with pytest.raises(asyncio.CancelledError):
            await operation
        assert not service.auth_bridge.resolve(event["auth_id"], True)
        assert not sent
        await service.shutdown()

    asyncio.run(exercise())


def test_interrupt_after_dispatch_keeps_duplicate_blocked_in_followup(setup_voice, monkeypatch):
    service, req = setup_voice
    server = create_service(tier="write")
    sends = []
    import threading
    release = threading.Event()

    async def emit(event):
        assert service.auth_bridge.resolve(event["auth_id"], True)

    async def exercise():
        loop = asyncio.get_running_loop()
        dispatched = asyncio.Event()

        def slow(server, tool, arguments, *, before_send):
            before_send(client.connection(server.id))
            sends.append(tool)
            loop.call_soon_threadsafe(dispatched.set)
            assert release.wait(3)
            return None

        monkeypatch.setattr(client, "call_tool", slow)
        query = {"query": "", "server_id": server.id, "tool": "echo", "offset": 0}
        mcp = VoiceMcpTools(VoiceReadTools(req, service), emit)
        ref = (await mcp.list_tools(**query))["tool_ref"]
        args = {"text": "already dispatched"}
        task = asyncio.create_task(mcp.call(tool_ref=ref, arguments=args))
        await asyncio.wait_for(dispatched.wait(), 2)
        service.tool_tasks.interrupt(req.session_id, req.window_id, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        async with asyncio.timeout(2):
            while not any(record["outcome"] == "ok" for record in policy.read_audit(server.id)):
                await asyncio.sleep(.01)
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "next", 3)
        next_req = req.model_copy(update={"request_id": "next", "turn_revision": 3})
        followup = VoiceMcpTools(VoiceReadTools(next_req, service), emit)
        ref = (await followup.list_tools(**query))["tool_ref"]
        assert (await followup.call(tool_ref=ref, arguments=args))["submission_status"] == "unknown"
        assert sends == ["echo"]
        await service.shutdown()

    try:
        asyncio.run(exercise())
    finally:
        release.set()


def test_native_mcp_schema_and_evidence_survive_rounds_and_next_utterance(setup_voice):
    service, req = setup_voice
    server = create_service(tier="write")
    decisions = []

    async def emit(event):
        if event["type"] == "auth_required":
            decisions.append(event)
            assert service.auth_bridge.resolve(event["auth_id"], True)

    class NativeModel:
        def __init__(self, continuation=False):
            self.stage = 0
            self.continuation = continuation
            self.seen = []

        def bind_tools(self, schemas, **kwargs):
            self.schemas = {s["function"]["name"]: s["function"] for s in schemas}
            return self

        async def astream(self, messages):
            self.seen.append(list(messages))
            results = {m.tool_call_id: json.loads(m.content) for m in messages if isinstance(m, ToolMessage)}
            if self.continuation:
                native = next(name for name in self.schemas if name.endswith("__echo"))
                assert self.schemas[native]["parameters"]["required"] == ["text"]
                assert results["native"]["result"] == "first-private-result"
                if self.stage == 0:
                    self.stage += 1
                    yield AIMessageChunk(content="", tool_calls=[tool_call(native, {"text": "second-private-result"}, "native-next")])
                    return
                assert results["native-next"]["result"] == "second-private-result"
                yield AIMessageChunk(content="继续完成。")
                return
            if self.stage == 0:
                op = tool_call("load_tool_pack", {"pack": "mcp"}, "load")
            elif self.stage == 1:
                op = tool_call("list_mcp_tools", {"server_id": server.id, "tool": "echo"}, "describe")
            elif self.stage < 8:
                op = tool_call("calculator", {"expression": str(self.stage)}, f"calc-{self.stage}")
            elif self.stage == 8:
                definition = results["describe"]
                native = definition["call_name"]
                assert native in self.schemas and definition["input_schema"]["required"] == ["text"]
                op = tool_call(native, {"text": "first-private-result"}, "native")
            else:
                assert results["native"]["result"] == "first-private-result"
                yield AIMessageChunk(content="完成。")
                return
            self.stage += 1
            yield AIMessageChunk(content="", tool_calls=[op])

    async def exercise():
        history = [SystemMessage(content=""), HumanMessage(content="请用外部服务查询")]
        model = NativeModel()
        assert "".join([f.text async for f in react_text(req, service, model, history, emit_event=emit)]).endswith("完成。")
        first_context = service.tool_tasks.session(req.session_id, req.window_id).tool_context
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "next-utterance", 2)
        next_req = req.model_copy(update={"request_id": "next-utterance", "turn_revision": 2})
        model = NativeModel(continuation=True)
        text = "".join([f.text async for f in react_text(next_req, service, model,
                          [SystemMessage(content=""), HumanMessage(content="继续")], emit_event=emit)])
        assert text == "继续完成。"
        assert service.tool_tasks.session(req.session_id, req.window_id).tool_context is first_context
        assert len(decisions) == 2  # Native calls retain the write approval boundary.
        assert "private-result" not in json.dumps(service.trace_dialogue(req.request_id))
        await service.shutdown()
    asyncio.run(exercise())


def test_desktop_preflight_and_argument_error_are_actionable_without_dispatch():
    from tlb_agent.voice.mcp_tools import VoiceMcpTools
    schema = {"type": "object", "properties": {
        "pid": {"type": "number", "description": "REQUIRED. PID of the target application."},
        "element": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"}}, "required": ["pid"]}
    for args in ({"pid": 0, "element": "New chat"}, {"pid": -1, "x": 2, "y": 3},
                 {"pid": 1.5, "element": "button"}, {"pid": float("inf"), "element": "button"}):
        with pytest.raises(ValueError, match="真实的正整数"):
            VoiceMcpTools._validate(schema, args)
    with pytest.raises(ValueError, match="点击缺少目标"):
        VoiceMcpTools._validate(schema, {"pid": 42})
    with pytest.raises(ValueError, match="缺少必填字段：pid"):
        VoiceMcpTools._validate(schema, {"element": "New chat"})
    VoiceMcpTools._validate(schema, {"pid": 42, "element": "New chat"})
    VoiceMcpTools._validate(schema, {"pid": 42, "x": 0, "y": 0})


def test_repeat_detection_uses_real_tool_identity_and_empty_catalog_progress(setup_voice):
    from tlb_agent.voice.react import _repeat_signature
    service, req = setup_voice
    server = create_service()

    async def exercise():
        mcp = VoiceMcpTools(VoiceReadTools(req, service), None)
        query = {"query": "", "server_id": server.id, "tool": "echo", "offset": 0}
        first = await mcp.list_tools(**query)
        second = await mcp.list_tools(**query)
        assert first["tool_ref"] == second["tool_ref"]
        alias = tool_call("call_mcp_tool", {"tool_ref": first["tool_ref"], "arguments": {"text": "same"}}, "one")
        native = tool_call(first["call_name"], {"text": "same"}, "two")
        failure = {"ok": False, "error": "mcp_tool_error"}
        assert _repeat_signature(mcp.repeat_call(alias), failure, 1) == _repeat_signature(mcp.repeat_call(native), failure, 1)
        empty = {"ok": True, "tools": []}
        a = _repeat_signature(tool_call("list_mcp_tools", {"query": "Codex"}, "a"), empty, 1)
        b = _repeat_signature(tool_call("list_mcp_tools", {"query": "mouse"}, "b"), empty, 1)
        assert a is not None and a == b
        await service.shutdown()
    asyncio.run(exercise())


def test_repeated_browser_probes_are_stalled_even_when_scripts_are_rewritten():
    """页面没变时换脚本重问会拿到同一段内容：那是停滞，不是进展。"""
    from tlb_agent.voice.react import _repeat_signature

    def act(args, text="5 "):
        data = {"chars": len(text), "text": text, "note": f"eval 返回 {len(text)} 字：{text}", "truncated": False}
        return _repeat_signature({"name": "browser_act", "args": args},
                                 {"status": "succeeded", "tool_name": "browser_act",
                                  "result": json.dumps({"ok": True, "data": data}, ensure_ascii=False)}, 1)

    first = act({"action": "eval", "script": "var a=document.title; a"})
    rewritten = act({"action": "eval", "script": "return document.title.length"})
    assert first is not None and first == rewritten
    # 页面真的变了（返回不同内容）就算进展
    assert act({"action": "eval", "script": "var a=document.title; a"}, text="草稿箱 => /cgi-bin/appmsg") != first
    # 改变页面状态的动作仍按参数区分：点不同的元素不是同一件事
    clicks = [act({"action": "click", "ref": ref}, text="已点击") for ref in (3, 36)]
    assert all(clicks) and clicks[0] != clicks[1]


def test_late_mcp_receipt_is_retained_after_barge_in_without_replaying_action(setup_voice, monkeypatch):
    import threading
    from mcp.types import CallToolResult, TextContent
    from tlb_agent.voice.tool_context import VoiceToolContext

    service, req = setup_voice
    server = create_service()
    release = threading.Event()
    sends = []

    async def exercise():
        session = service.tool_tasks.session(req.session_id, req.window_id)
        session.tool_context = VoiceToolContext(set())
        loop = asyncio.get_running_loop()
        dispatched = asyncio.Event()
        def slow(server, name, arguments, *, before_send):
            before_send(client.connection(server.id))
            sends.append(name)
            loop.call_soon_threadsafe(dispatched.set)
            assert release.wait(3)
            return CallToolResult(content=[TextContent(type="text", text="late-finished")])
        monkeypatch.setattr(client, "call_tool", slow)
        async def emit(event):
            if event["type"] == "auth_required":
                assert service.auth_bridge.resolve(event["auth_id"], True)
        mcp = VoiceMcpTools(VoiceReadTools(req, service), emit)
        selected = await mcp.list_tools(query="", server_id=server.id, tool="echo", offset=0)
        task = asyncio.create_task(mcp.call(tool_ref=selected["tool_ref"], arguments={"text": "once"}, call_id="action"))
        await asyncio.wait_for(dispatched.wait(), 2)
        service.tool_tasks.interrupt(req.session_id, req.window_id, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "next", 3)
        session.tool_context.begin_turn("next", "查明天深圳天气")
        release.set()
        async with asyncio.timeout(2):
            while not session.tool_context.records:
                await asyncio.sleep(.01)
        assert "late-finished" in session.tool_context.records[0].result
        assert session.tool_context.records[0].turn_id == req.request_id
        assembled, _, _ = session.tool_context.assemble(
            [SystemMessage(content=""), HumanMessage(content="查明天深圳天气")], turn_id="next", scope_revision=session.scope.revision)
        assert isinstance(assembled[-1], HumanMessage)
        next_req = req.model_copy(update={"request_id": "next", "turn_revision": 3})
        followup = VoiceMcpTools(VoiceReadTools(next_req, service), None)
        result = await followup.call(tool_ref=selected["tool_ref"], arguments={"text": "once"})
        assert result["submission_status"] == "unknown" and len(sends) == 1
        await service.shutdown()
    try:
        asyncio.run(exercise())
    finally:
        release.set()
