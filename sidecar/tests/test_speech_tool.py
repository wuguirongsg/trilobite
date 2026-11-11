import asyncio
import json
from types import SimpleNamespace

import pytest

from tlb_agent.core.models import ChatRequest
from tlb_agent.tools import speech


@pytest.fixture
def speech_env(monkeypatch):
    req = ChatRequest(session_id="main-conversation", run_id="main-run",
                      messages=[{"role": "user", "content": "逐页演示并讲解整个界面"}])
    run = SimpleNamespace(conversation_id=req.session_id, status="running", cancel_requested=False)
    monkeypatch.setattr(speech, "get_chat_supervisor", lambda: SimpleNamespace(get_run=lambda _: run))
    return req, run


def test_tool_waits_for_player_receipt_and_reuses_segment_identity(speech_env, monkeypatch):
    req, _ = speech_env
    submitted = []
    finished = False
    def submit(action, **kw):
        submitted.append(action)
        return {"status": "accepted", "actionId": action["id"]}
    def receipt(identity, **kw):
        return {"status": "completed" if finished else "accepted", "result": {"playback_completed": finished}}
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    monkeypatch.setattr(speech.host_client, "get_app_action", receipt)
    async def exercise():
        nonlocal finished
        tool = speech.build_speech_tools(req)[0]
        arguments = {"text": "这里是工作区，用于查看和编辑文件。", "segment_id": "workspace"}
        waiting = asyncio.create_task(tool.ainvoke(arguments))
        await asyncio.sleep(.03)
        assert not waiting.done()  # Synthesized/accepted is not played.
        finished = True
        result = json.loads(await asyncio.wait_for(waiting, 1))
        again = json.loads(await tool.ainvoke(arguments))
        assert result["ok"] and result["playback_completed"] and again["playback_completed"]
        assert submitted[0]["id"] == submitted[1]["id"]
        assert submitted[0]["idempotencyKey"] == submitted[1]["idempotencyKey"]
        assert submitted[0]["runId"] == req.run_id and submitted[0]["sessionId"] == req.session_id
    asyncio.run(exercise())


def test_lost_submit_response_reads_receipt_without_resending(speech_env, monkeypatch):
    req, _ = speech_env
    posts = []
    def submit(action, **kw):
        posts.append(action)
        raise ConnectionError("lost response")
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    monkeypatch.setattr(speech.host_client, "get_app_action", lambda *a, **kw: {
        "status": "completed", "result": {"playback_completed": True}})
    result = json.loads(asyncio.run(speech.build_speech_tools(req)[0].ainvoke({"text": "开始演示。", "segment_id": "intro"})))
    assert len(posts) == 1 and result["playback_completed"]


@pytest.mark.parametrize("receipt", [
    {"status": "completed"},  # A synthesis-only/old receipt cannot prove playback.
    {"status": "needs_user", "result": {"playback_completed": False}},
    {"status": "failed"},
])
def test_non_playback_receipts_are_not_success(speech_env, monkeypatch, receipt):
    req, _ = speech_env
    monkeypatch.setattr(speech.host_client, "submit_app_action", lambda *a, **kw: receipt)
    result = json.loads(asyncio.run(speech.build_speech_tools(req)[0].ainvoke({"text": "讲解。", "segment_id": "part"})))
    assert not result["ok"] and not result["playback_completed"]


@pytest.mark.parametrize("text", ["中文。" * 150, "👋" * 241, "word " * 110, "长" * 2000])
def test_long_speech_is_sequential_complete_and_idempotent(speech_env, monkeypatch, text):
    req, _ = speech_env
    submitted, pending, played_ids = [], set(), set()
    def submit(action, **kw):
        assert not pending, "Cannot submit another part before playback ended"
        submitted.append(action)
        if action["id"] in played_ids:
            return {"status": "completed", "result": {"playback_completed": True}}
        pending.add(action["id"])
        return {"status": "accepted"}
    def receipt(identity, **kw):
        pending.remove(identity)
        played_ids.add(identity)
        return {"status": "completed", "result": {"playback_completed": True}}
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    monkeypatch.setattr(speech.host_client, "get_app_action", receipt)
    async def exercise():
        tool = speech.build_speech_tools(req)[0]
        args = {"text": text, "segment_id": "long"}
        result = json.loads(await tool.ainvoke(args))
        first = submitted.copy()
        assert "".join(a["args"]["text"] for a in first) == text
        assert all(0 < len(a["args"]["text"]) <= 120 for a in first)
        assert len({a["args"]["utteranceHash"] for a in first}) == 1
        assert result["playback_completed"] and result["completed_parts"] == len(first)
        again = json.loads(await tool.ainvoke(args))
        assert again["ok"] and len(played_ids) == len(first)
        assert [a["id"] for a in first] == [a["id"] for a in submitted[len(first):]]
        # Same prefix, changed suffix still changes the first action's commitment.
        submitted.clear()
        await tool.ainvoke({"text": text[:-1] + "换", "segment_id": "long"})
        assert submitted[0]["id"] != first[0]["id"]
        assert submitted[0]["idempotencyKey"] == first[0]["idempotencyKey"]
        assert submitted[0]["args"]["utteranceHash"] != first[0]["args"]["utteranceHash"]
    asyncio.run(exercise())


@pytest.mark.parametrize("lost_response", [False, True])
def test_changed_suffix_cannot_borrow_original_receipt_or_play_new_parts(speech_env, monkeypatch, lost_response):
    req, _ = speech_env
    ledger, submitted = {}, []
    def submit(action, **kw):
        submitted.append(action)
        key = action["idempotencyKey"]
        if key in ledger and ledger[key]["args"] != action["args"]:
            if lost_response:
                raise ConnectionError("lost rejection")
            return {"status": "rejected"}
        ledger[key] = action
        return {"status": "completed", "result": {"playback_completed": True}}
    def receipt(identity, **kw):
        if any(a["id"] == identity for a in ledger.values()):
            return {"status": "completed", "result": {"playback_completed": True}}
        raise LookupError("unknown action")
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    monkeypatch.setattr(speech.host_client, "get_app_action", receipt)
    async def exercise():
        args = {"text": "字" * 240, "segment_id": "same"}
        assert json.loads(await speech.build_speech_tools(req)[0].ainvoke(args))["ok"]
        submitted.clear()
        result = json.loads(await speech.build_speech_tools(req)[0].ainvoke({**args, "text": args["text"] + "增加结尾"}))
        assert not result["playback_completed"] and result["completed_parts"] == 0
        assert len(submitted) == 1 and len(ledger) == 2
    asyncio.run(exercise())


@pytest.mark.parametrize("failure", ["interrupted", "unknown", "cancelled"])
def test_long_speech_stops_remaining_parts(speech_env, monkeypatch, failure):
    req, run = speech_env
    submitted = []
    def submit(action, **kw):
        submitted.append(action)
        if len(submitted) == 2:
            if failure == "unknown":
                raise ConnectionError()
            if failure == "cancelled":
                run.cancel_requested = True
            return {"status": "failed", "result": {"interrupted": True}}
        return {"status": "completed", "result": {"playback_completed": True}}
    def receipt(*a, **kw):
        raise ConnectionError()
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    monkeypatch.setattr(speech.host_client, "get_app_action", receipt)
    result = json.loads(asyncio.run(speech.build_speech_tools(req)[0].ainvoke({
        "text": "字" * 400, "segment_id": "long"})))
    assert not result["playback_completed"] and result["completed_parts"] == 1
    assert len(submitted) == 2
    assert result["do_not_resubmit"] is (failure == "unknown")


def test_cancellation_between_parts_never_submits_next(speech_env, monkeypatch):
    req, run = speech_env
    submitted = []
    def submit(action, **kw):
        submitted.append(action)
        run.cancel_requested = True
        return {"status": "completed", "result": {"playback_completed": True}}
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(speech.build_speech_tools(req)[0].ainvoke({"text": "字" * 250, "segment_id": "cancel"}))
    assert len(submitted) == 1


@pytest.mark.parametrize("text", [" " * 4, "字" * 2001])
def test_invalid_utterance_never_reaches_host(speech_env, monkeypatch, text):
    from pydantic import ValidationError
    req, _ = speech_env
    def submit(*a, **kw):
        pytest.fail("invalid speech reached Host")
    monkeypatch.setattr(speech.host_client, "submit_app_action", submit)
    with pytest.raises(ValidationError):
        asyncio.run(speech.build_speech_tools(req)[0].ainvoke({"text": text, "segment_id": "invalid"}))


def test_only_live_main_user_run_gets_speech_and_request_allowlist_still_applies(speech_env):
    from tlb_agent.agents.research_agent import _request_tools
    req, run = speech_env
    assert [t.name for t in _request_tools(req, [])] == ["speak_text"]
    for origin in ["inner_a", "inner_b", "companion_loop"]:
        assert speech.build_speech_tools(req.model_copy(update={"origin": origin})) == []
    assert speech.build_speech_tools(req.model_copy(update={"session_id": "companion:voice"})) == []
    assert _request_tools(req.model_copy(update={"tool_allowlist": []}), []) == []
    assert _request_tools(req.model_copy(update={"browser_readonly": True}), []) == []
    run.cancel_requested = True
    async def exercise():
        with pytest.raises(asyncio.CancelledError):
            await speech.build_speech_tools(req)[0].ainvoke({"text": "不应播放。", "segment_id": "late"})
    asyncio.run(exercise())


@pytest.mark.parametrize("played,authorize_next", [(True, False), (False, False), (False, True)])
def test_main_react_serializes_ui_and_speech_in_model_order(tmp_path, monkeypatch, played, authorize_next):
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.tools import StructuredTool
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core.chat_observer import parse_sse_payload
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    monkeypatch.setattr(agent, "_tool_needs_auth", lambda name, args, *_: authorize_next and name == "open_view" and args.get("view") == "gallery")
    def resolve(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), "default", False, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", resolve)
    order = []
    async def navigate(view: str): order.append(view); return "opened " + view
    async def speak():
        order.append("speech started")
        await asyncio.sleep(.03)
        order.append("speech ended")
        return json.dumps({"ok": played, "playback_completed": played})
    tools = [StructuredTool.from_function(name="open_view", description="test", coroutine=navigate),
             StructuredTool.from_function(name="speak_text", description="test", coroutine=speak)]
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **kw: tools)
    class Model:
        def bind_tools(self, *a, **kw): return self
    monkeypatch.setattr(agent, "get_llm", lambda *a, **kw: Model())
    async def choose(model, messages, **kw):
        if any(isinstance(m, ToolMessage) for m in messages):
            result = AIMessage(content="已讲解并进入下一页。")
        else:
            result = AIMessage(content="", tool_calls=[
                {"name": "open_view", "args": {"view": "workspace"}, "id": "one"},
                {"name": "speak_text", "args": {}, "id": "two"},
                {"name": "open_view", "args": {"view": "gallery"}, "id": "three"},
            ])
        yield {"type": "__message__", "message": result}
    monkeypatch.setattr(agent, "_astream_message_with_thought", choose)
    async def exercise():
        req = ChatRequest(session_id="order-test", messages=[{"role": "user", "content": "演示两个页面"}])
        return [parse_sse_payload(e) async for e in agent.run_chat(req)]
    events = asyncio.run(exercise())
    assert not [e for e in events if e.get("type") == "error"]
    assert order == ["workspace", "speech started", "speech ended"] + (["gallery"] if played else [])
    if not played:
        ends = [e for e in events if e.get("type") == "tool_end"]
        assert next(e for e in ends if e["call_id"] == "two")["ok"] is False
        assert json.loads(next(e for e in ends if e["call_id"] == "three")["output"])["skipped"] is True


@pytest.mark.parametrize("speech_first,desktop_fails,other_service", [(False, False, False), (True, False, False), (False, True, False), (False, True, True)])
def test_mcp_and_speech_follow_model_order(tmp_path, monkeypatch, speech_first, desktop_fails, other_service):
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.tools import StructuredTool, ToolException
    from tlb_agent.agents import research_agent as agent
    from tlb_agent.core.chat_observer import parse_sse_payload
    from tlb_agent.mcp import adapter, gate

    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_REFLECTION_BEFORE_SAVE", "false")
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "full")
    monkeypatch.setattr(agent, "_memory_prompt_blocks", lambda *a: "")
    monkeypatch.setattr(agent, "_tool_needs_auth", lambda name, args, *_: name in {"mcp_desktop", "mcp_other"})
    monkeypatch.setattr(gate, "is_mcp_tool", lambda name: name in {"mcp_desktop", "mcp_other"})
    monkeypatch.setattr(adapter, "lookup_tool", lambda name: {"mcp_desktop": ("desktop", "action"), "mcp_other": ("other", "read")}.get(name))
    monkeypatch.setattr(gate, "precheck", lambda *a, **kw: {"kind": "allow"})
    def resolve(req):
        req._run_scope_resolved = SimpleNamespace(binding=None)
        req._run_bound_workspace = None
        return str(tmp_path), "default", False, ""
    monkeypatch.setattr(agent, "_resolve_run_workspace", resolve)
    order = []
    async def desktop():
        order.append("desktop")
        if desktop_fails:
            raise ToolException("result unknown")
        return "done"
    async def speak():
        order.append("speech")
        return json.dumps({"ok": True, "playback_completed": True})
    async def other():
        order.append("other")
        return "independent result"
    tools = [StructuredTool.from_function(name="mcp_desktop", description="test", coroutine=desktop),
             StructuredTool.from_function(name="speak_text", description="test", coroutine=speak),
             StructuredTool.from_function(name="mcp_other", description="test", coroutine=other)]
    monkeypatch.setattr(agent, "_build_tools", lambda *a, **kw: tools)
    class Model:
        def bind_tools(self, *a, **kw): return self
    monkeypatch.setattr(agent, "get_llm", lambda *a, **kw: Model())
    calls = [{"name": "mcp_desktop", "args": {}, "id": "d"},
             {"name": "speak_text", "args": {}, "id": "s"}]
    if other_service:
        calls.insert(1, {"name": "mcp_other", "args": {}, "id": "o"})
    if speech_first:
        calls.reverse()
    async def choose(model, messages, **kw):
        result = (AIMessage(content="finished") if any(isinstance(m, ToolMessage) for m in messages)
                  else AIMessage(content="", tool_calls=calls))
        yield {"type": "__message__", "message": result}
    monkeypatch.setattr(agent, "_astream_message_with_thought", choose)
    async def exercise():
        req = ChatRequest(session_id="order-test", messages=[{"role": "user", "content": "演示"}])
        return [parse_sse_payload(e) async for e in agent.run_chat(req)]
    events = asyncio.run(exercise())
    assert not [e for e in events if e.get("type") == "error"]
    assert order == (["speech", "desktop"] if speech_first else ["desktop", "other"] if other_service else ["desktop"] if desktop_fails else ["desktop", "speech"])
    if desktop_fails:
        speech_end = next(e for e in events if e.get("type") == "tool_end" and e.get("call_id") == "s")
        assert json.loads(speech_end["output"])["skipped"] is True
