import asyncio
import json
import os
import pytest

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.react import react_text as fragments
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice import read_tools
from tlb_agent.voice import react


async def react_text(*args, **kwargs):
    async for fragment in fragments(*args, **kwargs):
        yield fragment.text


def setup(tmp_path):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(request_id="turn", window_id="companion-control", session_id="session", turn_revision=1,
                          messages=[{"role": "user", "content": "现在几点"}])
    return service, req


class Model:
    def __init__(self, planner):
        self.planner, self.inputs, self.schemas = planner, [], []

    def bind_tools(self, schemas, **kwargs):
        self.schemas = schemas
        return self

    def astream(self, messages):
        self.inputs.append(list(messages))
        return self.planner(messages)


def messages(text="现在几点"):
    return [SystemMessage(content=""), HumanMessage(content=text)]


def call(name, args, identity):
    return AIMessageChunk(content="", tool_calls=[{"name": name, "args": args, "id": identity, "type": "tool_call"}])


def test_unsolicited_wait_is_skipped_during_continuous_voice_execution(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)

        async def planner(history):
            receipts = [m for m in history if isinstance(m, ToolMessage)]
            if not receipts:
                yield call("wait_for_user_response", {"question": "可以继续吗？"}, "ask")
            else:
                result = json.loads(receipts[-1].content)
                assert result["skipped"] and result["error"] == "wait_not_requested"
                yield AIMessageChunk(content="继续讲解。")

        model = Model(planner)
        history = [*messages("我确认后你再讲下一步"), HumanMessage(content="不用每步都问，我想听你连续讲完。")]
        spoken = "".join([text async for text in react_text(req, service, model, history)])
        assert spoken == "继续讲解。"
        assert "wait_for_user_response" not in {s["function"]["name"] for s in model.schemas}
        await service.shutdown()

    asyncio.run(exercise())


def test_fragmented_structured_calls_are_validated_then_executed_without_speaking_arguments(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        async def planner(history):
            if not any(isinstance(m, ToolMessage) for m in history):
                yield AIMessageChunk(content="", tool_call_chunks=[{"name": "current_time", "args": '{"time', "id": "clock", "index": 0}])
                yield AIMessageChunk(content="", tool_call_chunks=[{"name": None, "args": 'zone":"Asia/Shanghai"}', "id": None, "index": 0}])
            else:
                result = json.loads(next(m.content for m in reversed(history) if isinstance(m, ToolMessage)))
                assert result["status"] == "succeeded" and "+08:00" in result["result"]
                yield AIMessageChunk(content="已经查到当前时间。", additional_kwargs={"reasoning_content": "PRIVATE THINKING"})
        model = Model(planner)
        spoken = "".join([text async for text in react_text(req, service, model, messages())])
        assert spoken == "已经查到当前时间。" and "timezone" not in spoken and "PRIVATE" not in spoken
        assert {s["function"]["name"] for s in model.schemas} == read_tools.VOICE_CORE_TOOLS | {"read_voice_tool_context"}
        assert len(service.tool_tasks.sessions["session"].jobs) == 1
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.skipif(os.name != "posix", reason="real descriptor-scoped file queries require POSIX")
def test_multi_step_list_then_read_uses_results_and_preserves_call_result_pairs(tmp_path, monkeypatch):
    async def exercise():
        service, req = setup(tmp_path)
        monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("project", (str(tmp_path),)))
        (tmp_path / "README.md").write_text("项目是语音助手。")
        async def planner(history):
            tools = [m for m in history if isinstance(m, ToolMessage)]
            if not tools:
                yield call("list_dir", {}, "list")
                return
            result = json.loads(tools[-1].content)
            if result.get("status") in {"queued", "running"}:
                yield AIMessageChunk(content="我在查一下。")
            elif result.get("tool_name") == "list_dir":
                assert "README.md" in result["result"]
                yield call("read_file", {"path": "README.md"}, "read")
            else:
                assert "项目是语音助手" in result["result"]
                yield AIMessageChunk(content="这是一个语音助手项目。")
        model = Model(planner)
        spoken = "".join([text async for text in react_text(req, service, model, messages("先列目录再读说明"))])
        assert "这是一个语音助手项目。" in spoken
        assert "README.md" not in spoken and '"path"' not in spoken
        for history in model.inputs:
            pending = set()
            for message in history:
                if getattr(message, "tool_calls", None):
                    pending.update(c["id"] for c in message.tool_calls)
                if isinstance(message, ToolMessage):
                    assert message.tool_call_id in pending
                    pending.remove(message.tool_call_id)
            assert not pending
        await service.shutdown()
    asyncio.run(exercise())


def test_slow_query_finishing_during_status_speech_still_produces_final_answer(tmp_path, monkeypatch):
    async def exercise():
        service, req = setup(tmp_path)
        finish = asyncio.Event()
        async def worker(*_args):
            await finish.wait()
            return json.dumps({"ok": True, "results": ["真实检索结果"]}, ensure_ascii=False)
        monkeypatch.setattr(read_tools, "run_worker", worker)
        async def planner(history):
            tools = [m for m in history if isinstance(m, ToolMessage)]
            if not tools:
                yield call("web_search", {"query": "资料"}, "search")
            else:
                data = json.loads(tools[-1].content)
                if data["status"] in {"queued", "running"}:
                    finish.set()
                    await asyncio.sleep(0)
                    yield AIMessageChunk(content="我在查询资料。")
                else:
                    assert "真实检索结果" in data["result"]
                    yield AIMessageChunk(content="检索结果已经出来了。")
        stream = react_text(req, service, Model(planner), messages("查资料"))
        status = await anext(stream)
        assert "查询" in status
        finish.set()
        spoken = "".join([text async for text in stream])
        assert spoken == "检索结果已经出来了。"
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("name,args", [("search_files", {"query": "slow"}),
                                      ("fetch_webpage", {"url": "https://example.com"}),
                                      ("playwright_browse", {"url": "https://example.com"}),
                                      ("fetch_json", {"url": "https://example.com/data"}),
                                      # search_conversation_history 已改在主进程执行（索引单例），
                                      # 不再是 worker 工具，故不在此列。
                                      ("read_pdf", {"file_path": "plan.pdf"})])
def test_barge_in_leaves_slow_worker_running_and_new_time_question_does_not_wait_for_it(tmp_path, monkeypatch, name, args):
    async def exercise():
        service, req = setup(tmp_path)
        finish, status_spoken = asyncio.Event(), asyncio.Event()
        scope_calls = []
        def scope():
            scope_calls.append(1)
            return "project", (str(tmp_path),)
        monkeypatch.setattr(read_tools, "resolve_scope", scope)
        async def worker(*_args, **_kwargs):
            await finish.wait()
            return '{"ok":true,"result":"evidence"}'
        monkeypatch.setattr(read_tools, "run_worker", worker)
        async def old_planner(history):
            if not any(isinstance(m, ToolMessage) for m in history):
                pack = "files" if name in read_tools.FILE_TOOLS else "web"
                yield call("load_tool_pack", {"pack": pack}, "pack")
            elif not any(isinstance(m, ToolMessage) and m.name == name for m in history):
                yield call(name, args, "slow")
            else:
                status_spoken.set()
                yield AIMessageChunk(content="我在查询资料。")
        async def drain():
            output = []
            async for text in react_text(req, service, Model(old_planner), messages("查资料")):
                output.append(text)
                status_spoken.set()
            return output
        old = asyncio.create_task(drain())
        await status_spoken.wait()
        old.cancel()
        await asyncio.gather(old, return_exceptions=True)
        manager = service.tool_tasks
        job = next(iter(manager.sessions["session"].jobs.values()))
        assert job.status == "running"
        manager.interrupt("session", "companion-control", 2)
        manager.begin_turn("session", "companion-control", "new", 3)
        new_req = req.model_copy(update={"request_id": "new", "turn_revision": 3})
        before = len(scope_calls)
        async def new_planner(history):
            clock = [m for m in history if isinstance(m, ToolMessage) and '"tool_name": "current_time"' in m.content]
            if not clock:
                yield call("current_time", {}, "clock")
            else:
                yield AIMessageChunk(content="现在的时间已经查到了。")
        async with asyncio.timeout(.3):
            spoken = [text async for text in react_text(new_req, service, Model(new_planner), messages())]
        assert "时间" in "".join(spoken) and not finish.is_set()
        assert len(scope_calls) == before  # No Host lookup for an unrelated time question.
        finish.set()
        assert (await manager.wait("session", "companion-control", job.task_id))["result_available"]
        await service.shutdown()
    asyncio.run(exercise())


def test_long_tool_loop_and_incomplete_or_textual_protocol_never_execute_unvalidated_arguments(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        counter = []
        async def planner(_history):
            counter.append(1)
            if len(counter) <= 16:
                yield call("current_time", {}, f"clock-{len(counter)}")
            else:
                yield AIMessageChunk(content="查询完成。")
        spoken = [text async for text in react_text(req, service, Model(planner), messages())]
        assert len(service.tool_tasks.sessions["session"].jobs) == 16
        assert "查询完成。" == "".join(spoken)
        await service.shutdown()
        service, req = setup(tmp_path)
        async def invalid(_history):
            yield AIMessageChunk(content="", tool_call_chunks=[{"name": "read_file", "args": '{"path":', "id": "invalid", "index": 0}])
        assert "参数" in "".join([text async for text in react_text(req, service, Model(invalid), messages())])
        assert not service.tool_tasks.sessions["session"].jobs
        async def textual(_history):
            yield AIMessageChunk(content='{"tool_calls":[{"name":"read_file","path":"secret"}]}')
        spoken = "".join([text async for text in react_text(req, service, Model(textual), messages())])
        assert "secret" not in spoken and not service.tool_tasks.sessions["session"].jobs
        await service.shutdown()
    asyncio.run(exercise())


def test_plain_public_speech_streams_before_model_completion(tmp_path):
    async def exercise():
        service, req = setup(tmp_path)
        finish = asyncio.Event()
        async def planner(_history):
            yield AIMessageChunk(content="你好呀。")
            await finish.wait()
            yield AIMessageChunk(content="有什么想聊的？")
        stream = react_text(req, service, Model(planner), messages("你好"))
        assert await anext(stream) == "你好呀。" and not finish.is_set()
        finish.set()
        assert "想聊" in "".join([t async for t in stream])
        await service.shutdown()
    asyncio.run(exercise())


def test_slow_repeated_file_results_stop_and_update_original_trace(tmp_path, monkeypatch):
    async def exercise():
        service, req = setup(tmp_path)
        monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("project", (str(tmp_path),)))
        invoked = []
        async def worker(*args, **kwargs):
            invoked.append(1)
            await asyncio.sleep(.45)
            return '{"ok": true, "data": {"entries": ["deck.pptx"]}}'
        monkeypatch.setattr(read_tools, "run_worker", worker)
        async def planner(history):
            yield call("list_dir", {"path": "output"}, f"dir-{len(invoked)}")
        spoken = "".join([text async for text in react_text(req, service, Model(planner), messages("列目录 output"))])
        assert "停止重复执行" in spoken and len(invoked) == 3
        trace = service.trace_dialogue(req.request_id)
        assert [item["status"] for item in trace] == ["succeeded", "succeeded", "failed"]
        assert all("deck.pptx" in item["output"] for item in trace)
        assert trace[-1]["error"] == "no_progress"
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("result,status,error", [
    ({"status": "running", "tool_task_id": "job"}, "running", ""),
    ({"status": "failed", "error_code": "file_too_large"}, "failed", "file_too_large"),
    ({"status": "succeeded", "result": '{"ok":false,"error":"read_failed"}'}, "failed", "read_failed"),
    ({"status": "succeeded", "result": '{"ok":false,"receipt":{"status":"rejected","code":"unsupported"}}'}, "failed", "unsupported"),
    ({"status": "succeeded", "result": '{"ok":false,"receipt":{"status":"accepted"}}'}, "running", ""),
    ({"status": "succeeded", "result": '{"ok":true,"data":{"pages":11}}'}, "succeeded", ""),
])
def test_tool_trace_uses_operation_outcome_instead_of_worker_completion(result, status, error):
    result.setdefault("tool_task_id", "job")
    trace = react.tool_trace_entry({"name": "document_control", "args": {}}, result, 0)
    assert trace["status"] == status and trace["ok"] == (status == "succeeded")
    assert trace["error"] == error


def test_search_then_page_failure_browser_render_and_json_evidence_reach_spoken_answer(tmp_path, monkeypatch):
    async def exercise():
        from tlb_agent.voice.models import VoiceError
        service, req = setup(tmp_path)
        calls = []
        async def worker(name, args, root, settings):
            calls.append((name, args))
            if name == "fetch_webpage":
                raise VoiceError("webpage_fetch_failed", "网页读取失败")
            values = {
                "web_search": {"results": [{"url": "https://example.com/forecast", "title": "上海天气"}]},
                "playwright_browse": {"content": "上海，2026-10-29，公开数据接口 https://example.com/data"},
                "fetch_json": {"source": {"host": "example.com"}, "fetched_at": "2026-10-29T08:00:00+08:00",
                               "cached": False, "data": {"city": "上海", "date": "2026-10-29", "temp": 20}},
            }
            return json.dumps({"ok": True, "data": values[name]}, ensure_ascii=False)
        monkeypatch.setattr(read_tools, "run_worker", worker)
        def unavailable():
            raise AssertionError("Public web reading must not request project scope")
        monkeypatch.setattr(read_tools, "resolve_scope", unavailable)
        async def planner(history):
            receipts = [json.loads(m.content) for m in history if isinstance(m, ToolMessage)]
            if not receipts:
                yield call("web_search", {"query": "上海今天的天气"}, "search")
                return
            result = receipts[-1]
            if result["tool_name"] == "web_search":
                assert "https://example.com/forecast" in result["result"]
                yield call("fetch_webpage", {"url": "https://example.com/forecast"}, "page")
            elif result["tool_name"] == "fetch_webpage":
                assert result["status"] == "failed" and result["error_code"] == "webpage_fetch_failed"
                yield call("playwright_browse", {"url": "https://example.com/forecast", "wait_for_selector": "#weather"}, "render")
            elif result["tool_name"] == "playwright_browse":
                assert "https://example.com/data" in result["result"]
                yield call("fetch_json", {"url": "https://example.com/data", "ttl_seconds": 0}, "json")
            else:
                evidence = json.loads(result["result"])["data"]
                assert evidence["data"]["temp"] == 20 and evidence["source"]["host"] == "example.com"
                yield AIMessageChunk(content="查到上海今天是二十度。")
        spoken = "".join([t async for t in react_text(req, service, Model(planner), messages("查一下上海今天的天气"))])
        assert spoken == "查到上海今天是二十度。" and "https://" not in spoken
        assert [name for name, _ in calls] == ["web_search", "fetch_webpage", "playwright_browse", "fetch_json"]
        await service.shutdown()
    asyncio.run(exercise())


def test_explicit_cancel_uses_existing_query_receipt_and_does_not_start_replacement_search(tmp_path, monkeypatch):
    async def exercise():
        service, req = setup(tmp_path)
        started, closed = asyncio.Event(), asyncio.Event()
        async def worker(*_args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()
        monkeypatch.setattr(read_tools, "run_worker", worker)
        adapter = read_tools.VoiceReadTools(req, service)
        receipt = await adapter.invoke("web_search", {"query": "资料"}, "old")
        await started.wait()
        service.tool_tasks.interrupt("session", "companion-control", 2)
        service.tool_tasks.begin_turn("session", "companion-control", "cancel", 3)
        next_req = req.model_copy(update={"request_id": "cancel", "turn_revision": 3})
        async def planner(history):
            if any(isinstance(m, ToolMessage) and m.name == "cancel_query" for m in history):
                yield AIMessageChunk(content="好的，查询已经停止。")
            else:
                yield call("cancel_query", {"tool_task_id": receipt["tool_task_id"]}, "cancel-call")
        spoken = "".join([t async for t in react_text(next_req, service, Model(planner), messages("别查了"))])
        assert closed.is_set() and "已经停止" in spoken
        assert len(service.tool_tasks.sessions["session"].jobs) == 1
        await service.shutdown()
    asyncio.run(exercise())



def test_transient_failure_before_first_chunk_is_retried(tmp_path):
    """工具轮也要能扛住一次瞬时断连（REQ-311）：未产出任何 chunk 时重发，
    已经开始的工具调用则不重放。"""
    async def exercise():
        service, req = setup(tmp_path)
        attempts = []

        class Transient(Exception):
            """类名命中 llm_retry 的瞬时白名单（现场是真 APIConnectionError）。"""

        Transient.__name__ = "APIConnectionError"

        async def planner(history):
            attempts.append(1)
            if len(attempts) == 1:
                raise Transient("connection reset by peer")
            yield AIMessageChunk(content="现在十点。")

        spoken = "".join([text async for text in react_text(req, service, Model(planner), messages())])
        assert len(attempts) == 2, "一次瞬时断连应当自动重发"
        assert "十点" in spoken
        await service.shutdown()

    asyncio.run(exercise())
