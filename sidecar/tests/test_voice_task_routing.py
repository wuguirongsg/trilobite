from __future__ import annotations

import asyncio
import json

import pytest
from langchain_core.messages import AIMessageChunk, ToolMessage

from tlb_agent.core import host_client
from tlb_agent.core.companion_messages import CompanionMessageStore
from tlb_agent.voice import read_tools, react
from tlb_agent.voice.b_bridge import VoiceBBridge
from tlb_agent.voice.models import DialogueMessage, VoiceError
from tlb_agent.voice.task_routing import QUICK_WORK_STEPS, VoiceTaskRouting, build_handoff
from tlb_agent.voice.tool_context import VoiceToolContext
from test_voice_react import Model, call, messages, setup


async def collect(*args):
    return "".join([fragment.text async for fragment in react.react_text(*args)])


def task(tmp_path, text):
    service, req = setup(tmp_path)
    req.messages = [DialogueMessage(role="user", content=text)]
    return service, req


def install_bridge(tmp_path, service, monkeypatch):
    store = CompanionMessageStore(tmp_path / "b.db")
    bridge = VoiceBBridge(tmp_path / "voice-b.db", store)
    service._b_bridge = bridge
    posts = []
    def post(_path, body, **_kwargs):
        posts.append(body)
        return {"message": store.append_user(conversation_id=body["conversation_id"], content=body["content"],
            idempotency_key=body["request_id"], project_id=body["project_id"], binding_version=1 if body["project_id"] else None)}
    monkeypatch.setattr(host_client, "_post", post)
    return bridge, posts


@pytest.mark.parametrize("status", ["accepted", "already_submitted", "unknown"])
def test_handoff_ownership_blocks_execution_redelegation_and_mode_reset(status):
    routing = VoiceTaskRouting()
    routing.observe("b_delegate", {"status": "succeeded", "tool_task_id": "q1", "result": json.dumps({"status": status, "handle": "b1"})})
    for name in ("web_search", "shell_exec", "browser_act", "present_markdown", "select_voice_task_route", "b_delegate"):
        assert routing.guard(name)["skipped"]
    assert routing.guard("b_task_status") is None and routing.guard("query_status") is None
    assert routing.select("interactive", "继续讲解")["ok"] is False


def test_failed_project_precheck_can_be_corrected_without_unknown_submission():
    routing = VoiceTaskRouting()
    routing.observe("b_delegate", {"status": "running", "tool_task_id": "q1"})
    routing.observe("b_delegate", {"status": "failed", "error_code": "b_project_required"})
    assert routing.guard("list_projects") is None and routing.guard("b_delegate") is None


def test_complex_request_can_delegate_first_and_precomputed_extra_work_never_runs(tmp_path, monkeypatch):
    async def run():
        text = "调查三种方案，写一份有来源的比较报告，保存到指定产物位置，先不要修改项目。"
        service, req = task(tmp_path, text)
        bridge, posts = install_bridge(tmp_path, service, monkeypatch)
        async def worker(*args, **kwargs):
            pytest.fail("foreground must not independently execute the delegated research")
        monkeypatch.setattr(read_tools, "run_worker", worker)
        async def planner(history):
            receipts = [m for m in history if isinstance(m, ToolMessage)]
            if not receipts:
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "b_delegate", "args": {"objective": text}, "id": "delegate"},
                    {"name": "web_search", "args": {"query": "重复调研"}, "id": "unsafe"}])
            else:
                results = {m.tool_call_id: json.loads(m.content) for m in receipts}
                assert results["unsafe"]["error"] == "b_owns_execution"
                assert json.loads(results["delegate"]["result"])["receipt"]["handoff_recorded"]
                yield AIMessageChunk(content="已交给B整理，结果出来告诉你。")
        model = Model(planner)
        spoken = await collect(req, service, model, messages(text))
        assert "已交给B" in spoken and len(posts) == 1
        assert {"b_delegate", "b_task_status", "list_projects"} <= {s["function"]["name"] for s in model.schemas}
        assert len(bridge.status()["delegations"]) == 1
        assert text in posts[0]["content"] and "voice_task_handoff" in posts[0]["content"]
        await service.shutdown()
    asyncio.run(run())


def test_expanding_query_rechecks_before_more_execution_and_can_handoff_evidence(tmp_path, monkeypatch):
    async def run():
        text = "先查几个资料，再整理成比较报告。"
        service, req = task(tmp_path, text)
        _, posts = install_bridge(tmp_path, service, monkeypatch)
        executed = []
        async def worker(name, args, *_args, **_kwargs):
            executed.append(args["query"])
            return json.dumps({"ok": True, "data": {"results": [{"title": args["query"], "url": "https://example.invalid/source"}]}})
        monkeypatch.setattr(read_tools, "run_worker", worker)
        async def planner(history):
            receipts = [m for m in history if isinstance(m, ToolMessage)]
            if len(receipts) <= QUICK_WORK_STEPS:
                yield call("web_search", {"query": f"source-{len(receipts)}"}, f"search-{len(receipts)}")
            elif len(receipts) == QUICK_WORK_STEPS + 1:
                assert json.loads(receipts[-1].content)["error"] == "routing_review_required"
                yield call("b_delegate", {"objective": "根据已查资料继续核对来源，完成比较报告，保留用户约束。"}, "handoff")
            else:
                yield AIMessageChunk(content="后续报告交给B整理。")
        spoken = await collect(req, service, Model(planner), messages(text))
        assert len(executed) == QUICK_WORK_STEPS and len(posts) == 1
        assert "https://example.invalid/source" in posts[0]["content"]
        assert "后续报告" in spoken
        await service.shutdown()
    asyncio.run(run())


def test_interactive_presentations_keep_long_execution_and_route_is_not_inherited(tmp_path, monkeypatch):
    async def run():
        text = "连续讲PPT，边翻页边解释，我随时插话。"
        service, req = task(tmp_path, text)
        operations = []
        original = read_tools.VoiceReadTools.invoke
        async def invoke(self, name, args, call_id, **kwargs):
            if name == "open_view":
                operations.append(call_id)
                return {"ok": True, "receipt": {"status": "completed", "id": call_id}}
            return await original(self, name, args, call_id, **kwargs)
        monkeypatch.setattr(read_tools.VoiceReadTools, "invoke", invoke)
        monkeypatch.setattr(react, "_authorize", lambda *a, **k: asyncio.sleep(0, result=None))
        async def planner(history):
            receipts = [m for m in history if isinstance(m, ToolMessage)]
            if not receipts:
                yield call("select_voice_task_route", {"mode": "interactive", "reason": "用户要边操作边解释和实时纠正"}, "route")
            elif len(operations) < QUICK_WORK_STEPS + 5:
                assert "mode=interactive" in history[0].content
                yield call("open_view", {"view": "workspace"}, f"page-{len(operations)}")
            else:
                yield AIMessageChunk(content="这一段讲完了。")
        spoken = await collect(req, service, Model(planner), messages(text))
        assert len(operations) == QUICK_WORK_STEPS + 5 and "讲完了" in spoken
        # New intent gets a fresh policy; an old lesson cannot exempt a new batch job.
        service.tool_tasks.begin_turn("session", "companion-control", "new", 2)
        req = req.model_copy(update={"request_id": "new", "turn_revision": 2})
        async def new_planner(history):
            assert "mode=quick" in history[0].content
            yield AIMessageChunk(content="你好。")
        assert "你好" in await collect(req, service, Model(new_planner), messages("你好"))
        await service.shutdown()
    asyncio.run(run())


def test_interruption_before_route_prevents_delegate_and_old_generation_work(tmp_path, monkeypatch):
    async def run():
        service, req = task(tmp_path, "制作报告")
        _, posts = install_bridge(tmp_path, service, monkeypatch)
        async def planner(_history):
            service.tool_tasks.interrupt("session", "companion-control", 2)
            yield call("b_delegate", {"objective": "制作报告"}, "late")
        with pytest.raises(VoiceError):
            _ = [f async for f in react.react_text(req, service, Model(planner), messages("制作报告"))]
        assert not posts
        await service.shutdown()
    asyncio.run(run())


def append(context, name, result, call_id, *, turn="turn"):
    context.append([{"name": name, "args": {"command": "SECRET ARGS"}, "id": call_id}], [result], turn_id=turn)


def test_handoff_uses_only_bounded_current_scoped_evidence_and_no_program_secrets(tmp_path):
    service, req = task(tmp_path, "继续完成报告，不能修改原文件")
    session = service.tool_tasks.session("session", "companion-control")
    session.tool_context = context = VoiceToolContext({"read_file"})
    append(context, "web_search", {"ok": True, "result": '{"title":"旧话题秘密"}'}, "old", turn="old")
    append(context, "read_file", {"ok": True, "scope_revision": 0, "content": "旧项目秘密"}, "stale")
    append(context, "shell_exec", {"ok": True, "result": "SECRET OUTPUT", "cwd": "/secret/root"}, "shell")
    append(context, "web_search", {"ok": True, "data": {"results": [{"url": "https://example.invalid", "api_key": "SECRET KEY"}]}}, "search")
    body = build_handoff(req, session, {"shell_exec"})
    raw = json.dumps(body, ensure_ascii=False)
    assert "不能修改原文件" in raw and "https://example.invalid" in raw
    assert all(secret not in raw for secret in ("SECRET", "旧话题秘密", "旧项目秘密", "/secret/root"))
    assert body["evidence_partial"]


def test_unsettled_action_blocks_handoff_until_refreshed_receipt(tmp_path, monkeypatch):
    async def run():
        service, req = task(tmp_path, "把后续报告交接处理")
        _, posts = install_bridge(tmp_path, service, monkeypatch)
        session = service.tool_tasks.session("session", "companion-control")
        session.tool_context = context = VoiceToolContext(set())
        append(context, "open_view", {"tool_task_id": "nav", "status": "succeeded", "result": json.dumps({"submission_status": "unknown", "receipt": {"id": "action"}})}, "nav-call")
        tools = read_tools.VoiceReadTools(req, service)
        denied = await tools.invoke("b_delegate", {"objective": "制作比较报告"}, "blocked")
        assert denied["error"] == "b_handoff_needs_reconciliation" and denied["submission_status"] == "not_sent"
        assert not posts
        append(context, "query_status", {"tool_name": "open_view", "tool_task_id": "nav", "status": "succeeded", "result": json.dumps({"receipt": {"id": "action", "status": "completed"}})}, "fresh")
        assert not build_handoff(req, session, {"open_view"})["unsettled_actions"]
        accepted = await tools.invoke("b_delegate", {"objective": "制作比较报告"}, "fixed")
        assert accepted["status"] == "succeeded" and len(posts) == 1
        assert posts[0]["content"].count('"tool_task_id": "nav"') == 1
        await service.shutdown()
    asyncio.run(run())


def test_ignored_routing_guard_cannot_create_an_endless_tool_loop(tmp_path, monkeypatch):
    async def run():
        service, req = task(tmp_path, "不断查询")
        steps = []
        async def worker(*args, **kwargs):
            steps.append(1)
            return json.dumps({"ok": True, "data": {"text": f"证据{len(steps)}"}})
        monkeypatch.setattr(read_tools, "run_worker", worker)
        count = 0
        async def planner(_history):
            nonlocal count
            count += 1
            yield call("web_search", {"query": f"query-{count}"}, f"step-{count}")
        spoken = await collect(req, service, Model(planner), messages("不断查询"))
        assert len(steps) == QUICK_WORK_STEPS and count == QUICK_WORK_STEPS + 3
        assert "停止前台重复执行" in spoken
        await service.shutdown()
    asyncio.run(run())


def test_slow_query_completion_counts_once_and_plain_queries_need_no_classifier(tmp_path, monkeypatch):
    async def run():
        service, req = task(tmp_path, "查一条资料")
        async def worker(*_args, **_kwargs):
            await asyncio.sleep(.45)
            return '{"ok":true,"data":{"text":"已核实"}}'
        monkeypatch.setattr(read_tools, "run_worker", worker)
        async def planner(history):
            receipts = [m for m in history if isinstance(m, ToolMessage)]
            if not receipts:
                yield call("web_search", {"query": "简单事实"}, "single")
            else:
                assert "已进行普通工作步骤=1" in history[0].content
                yield AIMessageChunk(content="查到了。")
        model = Model(planner)
        assert "查到了" in await collect(req, service, model, messages("查一条资料"))
        assert len(model.inputs) == 2
        await service.shutdown()
    asyncio.run(run())
