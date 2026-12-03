"""前台长程工具循环不再因固定预算自动转交 B。"""
import asyncio
import json

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import react
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.tool_context import ARCHIVE_CHARS, ARCHIVE_RECORDS, INDEX_CHARS, RECENT_CHARS, VoiceToolContext
from tlb_agent.voice.read_tools import VOICE_CORE_TOOLS, VOICE_TOOL_PACKS

QUESTION = "帮我查全项目里所有语音工具的调用点"


class FakeTools:
    """Only the surface react_text touches; no real query worker is involved."""
    presentation_loaded = False

    referenced: set[str] = set()

    def __init__(self):
        self.invoked: list[str] = []
        self.manager = type("Manager", (), {"_job": staticmethod(lambda *a, **k: None)})()

    def current(self):
        return None

    async def receipts(self):
        return []

    async def invoke(self, name, args, call_id):
        self.invoked.append(name)
        return {"ok": True, "status": "succeeded", "tool_task_id": call_id}


def calls(count: int) -> list[dict]:
    return [{"name": "calculator", "args": {"expression": "1+1"}, "id": f"call-{i}", "type": "tool_call"}
            for i in range(count)]


class FakeLLM:
    def __init__(self, rounds: list):
        self.rounds = rounds
        self.seen: list[list] = []

    def bind_tools(self, *args, **kwargs):
        return self

    async def astream(self, messages):
        self.seen.append(list(messages))
        payload = self.rounds.pop(0)
        if isinstance(payload, str):
            yield AIMessageChunk(content=payload)
        else:
            yield AIMessageChunk(content="", tool_calls=payload)


def setup(tmp_path, monkeypatch, rounds: list, *, revision: int = 1):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", revision)
    req = DialogueRequest(request_id="turn", window_id="companion-control", session_id="session",
                          turn_revision=revision, messages=[{"role": "user", "content": QUESTION}])
    tools = FakeTools()
    monkeypatch.setattr(react, "VoiceReadTools", lambda *_: tools)
    messages = [SystemMessage(content=""), HumanMessage(content=QUESTION)]
    return service, req, FakeLLM(rounds), messages, tools


async def collect(stream) -> list[str]:
    return [fragment.text async for fragment in stream]


def test_many_calls_and_rounds_finish_without_budget_handoff(tmp_path, monkeypatch):
    async def run():
        service, req, llm, messages, tools = setup(
            tmp_path, monkeypatch, [calls(13), *[calls(1) for _ in range(15)], "检查完成。"])
        texts = await collect(react.react_text(req, service, llm, messages))
        assert "".join(texts) == "检查完成。"
        assert len(tools.invoked) == 28
        assert len(llm.seen) == 17
        assert "b_delegate" not in tools.invoked
        await service.shutdown()
    asyncio.run(run())


def test_explicit_pack_replaces_older_tools_at_capacity_and_keeps_context_reader(tmp_path, monkeypatch):
    async def run():
        monkeypatch.setattr(react, "_MAX_LOADED_TOOLS", 28)  # Exercise eviction even with the larger production cap.
        rounds = [[{"name": "load_tool_pack", "args": {"pack": pack}, "id": pack}]
                  for pack in ("files", "results", "execution", "app")]
        rounds += [[{"name": "open_workspace_file", "args": {"path": "output/deck.pptx"}, "id": "open"}], "打开了。"]
        service, req, _, history, tools = setup(tmp_path, monkeypatch, rounds)

        class PackModel(FakeLLM):
            def bind_tools(self, schemas, **kwargs):
                self.names = [s["function"]["name"] for s in schemas]
                assert len(self.names) <= react._MAX_LOADED_TOOLS
                assert VOICE_CORE_TOOLS <= set(self.names)
                return self

            async def astream(self, messages):
                if self.rounds[0] == rounds[-2]:
                    assert VOICE_TOOL_PACKS["app"][1] <= set(self.names)
                    assert "read_voice_tool_context" in self.names
                async for chunk in super().astream(messages):
                    yield chunk

        async def allow(*args, **kwargs): return None
        monkeypatch.setattr(react, "_authorize", allow)
        model = PackModel(list(rounds))
        assert "".join(await collect(react.react_text(req, service, model, history))) == "打开了。"
        assert tools.invoked == ["open_workspace_file"]
        app_receipt = next(json.loads(m.content) for m in model.seen[4]
                           if isinstance(m, ToolMessage) and m.tool_call_id == "app")
        assert set(app_receipt["tools"]) == VOICE_TOOL_PACKS["app"][1]
        assert app_receipt["unloaded_tools"] and not app_receipt.get("skipped_tools")
        await service.shutdown()
    asyncio.run(run())


def test_repeated_same_file_result_stops_but_changed_results_keep_progressing(tmp_path, monkeypatch):
    async def run(changing):
        planned = [[{"name": "load_tool_pack", "args": {"pack": "files"}, "id": "load"}]]
        planned += [[{"name": "list_dir", "args": {"path": "output"}, "id": f"dir-{i}"}] for i in range(5)]
        planned += ["完成了。"]
        service, req, model, history, tools = setup(tmp_path, monkeypatch, planned)

        async def invoke(name, args, identity):
            tools.invoked.append(name)
            return {"status": "succeeded", "tool_task_id": identity, "tool_name": name,
                    "result": json.dumps({"ok": True, "data": {"entries": [identity if changing else "deck.pptx"]},
                                          "observed_at": identity})}
        monkeypatch.setattr(tools, "invoke", invoke)
        text = "".join(await collect(react.react_text(req, service, model, history)))
        assert len(tools.invoked) == (5 if changing else 3)
        assert ("完成了。" in text) if changing else ("停止重复执行" in text)
        await service.shutdown()
    asyncio.run(run(False))
    asyncio.run(run(True))


def test_invalid_arguments_never_offer_handoff(tmp_path, monkeypatch):
    async def run():
        service, req, llm, messages, tools = setup(tmp_path, monkeypatch, [["bad"]])
        monkeypatch.setattr(react, "VoiceReadTools", lambda *_: tools)

        class BrokenLLM(FakeLLM):
            async def astream(self, messages):
                self.seen.append(list(messages))
                yield BrokenChunk()

        llm = BrokenLLM([])
        texts = await collect(react.react_text(req, service, llm, messages))
        assert "参数没有完整生成" in texts[-1]
        assert tools.invoked == []
        await service.shutdown()

    asyncio.run(run())


class BrokenChunk(AIMessageChunk):
    """Streams a call whose id is empty, as a truncated generation would."""

    def __init__(self):
        super().__init__(content="", tool_calls=[
            {"name": "calculator", "args": {"expression": "1+1"}, "id": "", "type": "tool_call"}])


def test_invalid_calls_detector():
    assert react._invalid_calls([{"id": "", "args": {}}])
    assert react._invalid_calls([{"id": "x", "args": None}])
    # 无名调用无法判定 schema，先放行到 invoke 再按 unknown tool 拒绝。
    assert not react._invalid_calls([{"id": "x", "args": {}, "name": "current_time"}])
    # 已知工具的空参数按 schema 判定：read_file 必填 path，应判无效。
    assert react._invalid_calls([{"id": "x", "name": "read_file", "args": {}}])


def test_large_draft_is_folded_with_receipt_and_readable_by_page(tmp_path, monkeypatch, caplog):
    async def run():
        service, req, _, messages, tools = setup(tmp_path, monkeypatch, [])
        source = "MATH-SOURCE-" * 5000
        draft_args = {"action": "draft", "args": {"files": {"index.html": source}}}

        async def invoke(name, args, call_id):
            tools.invoked.append(name)
            if name == "load_presentation":
                tools.presentation_loaded = True
                return {"ok": True, "guidance": "验证再保存"}
            if name == "presentation":
                assert args == draft_args
                return {"ok": True, "draft_id": "geometry-1"}
            raise AssertionError(name)

        monkeypatch.setattr(tools, "invoke", invoke)

        class DraftModel:
            def bind_tools(self, schemas, **kwargs):
                self.names = {schema["function"]["name"] for schema in schemas}
                return self

            async def astream(self, model_input):
                results = [m for m in model_input if isinstance(m, ToolMessage)]
                assert not any(source in str(m) for m in model_input)
                assert sum(len(str(m.content)) + len(str(getattr(m, "tool_calls", [])))
                           for m in model_input[2:]) <= RECENT_CHARS + INDEX_CHARS + 1000
                if not results:
                    assert "presentation" not in self.names
                    call = ("load_presentation", {}, "load")
                elif "read_voice_tool_context" not in self.names:
                    assert "presentation" in self.names
                    call = ("presentation", draft_args, "draft")
                elif results[-1].name != "read_voice_tool_context":
                    entries = [line for m in model_input for line in m.content.splitlines()
                               if line.startswith("{") and '"draft_id": "geometry-1"' in line]
                    record_id = json.loads(entries[0])["record_id"]
                    call = ("read_voice_tool_context", {"record_id": record_id, "field": "arguments"}, "read")
                else:
                    page = json.loads(results[-1].content)
                    assert page["ok"] and page["next_offset"] == 4000 and "MATH-SOURCE-" in page["text"]
                    paired = {call["id"] for m in model_input for call in getattr(m, "tool_calls", [])}
                    assert paired == {result.tool_call_id for result in results}
                    yield AIMessageChunk(content="图形草稿已准备。", usage_metadata={
                        "input_tokens": 123, "output_tokens": 5, "total_tokens": 128,
                        "input_token_details": {"cache_read": 70}})
                    return
                name, args, identity = call
                yield AIMessageChunk(content="", tool_calls=[{"name": name, "args": args, "id": identity}])

        assert await collect(react.react_text(req, service, DraftModel(), messages)) == ["图形草稿已准备。"]
        assert tools.invoked == ["load_presentation", "presentation"]
        assert "input_tokens=123 output_tokens=5 cache_read_tokens=70" in caplog.text
        assert "MATH-SOURCE" not in caplog.text
        await service.shutdown()

    caplog.set_level("INFO", logger=react.__name__)
    asyncio.run(run())


def test_loading_pack_enables_next_model_round_and_survives_next_user_turn(tmp_path, monkeypatch):
    async def run():
        service, req, _, messages, tools = setup(tmp_path, monkeypatch, [])
        load = {"name": "load_tool_pack", "args": {"pack": "tasks"}, "id": "pack"}
        task = {"name": "b_task_status", "args": {}, "id": "task"}
        llm = FakeLLM([[load, task], [task | {"id": "task-after-load"}], "查好了。"])
        await collect(react.react_text(req, service, llm, messages))
        refused = next(m for m in llm.seen[1] if isinstance(m, ToolMessage) and m.tool_call_id == "task")
        assert json.loads(refused.content)["error"] == "tool_not_loaded"
        assert tools.invoked == ["b_task_status"]
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "new-turn", 2)
        next_req = req.model_copy(update={"request_id": "new-turn", "turn_revision": 2})
        llm = FakeLLM([[task], "继续查好了。"])
        await collect(react.react_text(next_req, service, llm, messages))
        receipt = next(m for m in llm.seen[1] if isinstance(m, ToolMessage))
        assert json.loads(receipt.content)["ok"]
        assert tools.invoked == ["b_task_status", "b_task_status"]
        await service.shutdown()

    asyncio.run(run())


def test_context_keeps_receipt_but_requires_scope_recheck_and_drops_expired_records():
    context = VoiceToolContext({"read_file"})
    scoped = {"name": "query_status", "id": "file", "args": {"tool_task_id": "job-file"}}
    context.append([scoped], [{"tool_name": "read_file", "tool_task_id": "job-file",
                               "status": "succeeded", "result": "private-file" * 2000}])
    record_id = context.records[0].record_id
    model_messages, indexed, _ = context.model_messages()
    assert indexed and "job-file" in model_messages[0].content
    assert "private-file" not in model_messages[0].content
    assert context.read(record_id, "result", 0)["error"] == "scope_recheck_required"
    context.clear_project()
    assert context.read(record_id, "result", 0)["error"] == "context_record_unavailable"
    first_public = {"name": "inspect_screen", "id": "first", "args": {}}
    context.append([first_public], [{"result": "first image"}])
    public_id = context.records[0].record_id
    for i in range(ARCHIVE_RECORDS):
        context.append([first_public | {"id": str(i)}], [{"result": "evidence" * 4000}])
    assert len(context.records) <= ARCHIVE_RECORDS and context.size <= ARCHIVE_CHARS
    assert context.read(public_id, "result", 0)["error"] == "context_record_unavailable"
    assert VoiceToolContext(set()).read(context.records[-1].record_id, "result", 0)["error"] == "context_record_unavailable"
