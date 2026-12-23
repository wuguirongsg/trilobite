"""前台长程工具循环不再因固定预算自动转交 B。"""
import asyncio
import json

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import react
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.tool_context import VoiceToolContext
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
        # Keep room for the now-permanent routing/B tools plus the requested
        # pack; still force older packs to be evicted rather than grow forever.
        cap = len(VOICE_CORE_TOOLS | VOICE_TOOL_PACKS["app"][1] | {"read_voice_tool_context"})
        monkeypatch.setattr(react, "_MAX_LOADED_TOOLS", cap)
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


def test_large_draft_stays_complete_in_model_context(tmp_path, monkeypatch, caplog):
    async def run():
        service, req, _, messages, tools = setup(tmp_path, monkeypatch, [])
        source = "MATH-SOURCE-" * 5000
        draft_args = {"action": "draft", "args": {"files": {"index.html": source}}}

        async def invoke(name, args, call_id):
            tools.invoked.append(name)
            if name == "load_presentation":
                tools.presentation_loaded = True
                return {"ok": True, "guidance": "验证再保存"}
            assert name == "presentation" and args == draft_args
            return {"ok": True, "draft_id": "geometry-1"}

        monkeypatch.setattr(tools, "invoke", invoke)
        llm = FakeLLM([[{"name": "load_presentation", "args": {}, "id": "load"}],
                       [{"name": "presentation", "args": draft_args, "id": "draft"}], "草稿已准备。"])
        assert await collect(react.react_text(req, service, llm, messages)) == ["草稿已准备。"]
        calls_seen = [c for m in llm.seen[-1] for c in getattr(m, "tool_calls", [])]
        assert next(c for c in calls_seen if c["id"] == "draft")["args"] == draft_args
        assert "MATH-SOURCE" not in caplog.text
        await service.shutdown()
    asyncio.run(run())


def test_loading_pack_enables_next_model_round_and_survives_next_user_turn(tmp_path, monkeypatch):
    async def run():
        service, req, _, messages, tools = setup(tmp_path, monkeypatch, [])
        load = {"name": "load_tool_pack", "args": {"pack": "tasks"}, "id": "pack"}
        task = {"name": "b_followup", "args": {"handle": "b1", "instruction": "保留原约束"}, "id": "task"}
        llm = FakeLLM([[load, task], [task | {"id": "task-after-load"}], "查好了。"])
        await collect(react.react_text(req, service, llm, messages))
        refused = next(m for m in llm.seen[1] if isinstance(m, ToolMessage) and m.tool_call_id == "task")
        assert json.loads(refused.content)["error"] == "tool_not_loaded"
        assert tools.invoked == ["b_followup"]
        service.tool_tasks.begin_turn(req.session_id, req.window_id, "new-turn", 2)
        next_req = req.model_copy(update={"request_id": "new-turn", "turn_revision": 2})
        llm = FakeLLM([[task], "继续查好了。"])
        await collect(react.react_text(next_req, service, llm, messages))
        receipt = next(m for m in llm.seen[1] if isinstance(m, ToolMessage))
        assert json.loads(receipt.content)["ok"]
        assert tools.invoked == ["b_followup", "b_followup"]
        await service.shutdown()

    asyncio.run(run())


def test_context_keeps_full_receipt_until_scope_invalidation():
    context = VoiceToolContext({"read_file"})
    context.append([{"name": "query_status", "id": "file", "args": {"tool_task_id": "job-file"}}],
                   [{"tool_name": "read_file", "tool_task_id": "job-file", "status": "succeeded",
                     "result": "private-file" * 2000}])
    record_id = context.records[0].record_id
    messages, compressed, _ = context.model_messages()
    assert not compressed and "private-file" in str(messages)
    assert context.read(record_id, "result", 0)["ok"]
    context.clear_project()
    assert context.read(record_id, "result", 0)["error"] == "context_record_unavailable"
    for i in range(110):
        context.append([{"name": "inspect_screen", "id": str(i), "args": {}}], [{"result": "evidence" * 1000}])
    assert len(context.records) == 110
    assert context.read(context.records[0].record_id, "result", 0)["ok"]


def test_screen_stall_survives_shell_success_and_skips_preplanned_send(tmp_path, monkeypatch):
    from PIL import Image
    from unittest.mock import AsyncMock, MagicMock
    from tlb_agent.tools import device_capture as cap
    from tlb_agent.voice.read_tools import VoiceReadTools

    async def run():
        image = tmp_path / "screen.png"
        Image.new("RGB", (160, 100), (40, 90, 160)).save(image)
        monkeypatch.setattr(cap, "_do_screen_capture", AsyncMock(return_value=image))
        vision = MagicMock(ainvoke=AsyncMock(return_value="工作台遮挡微信"))
        monkeypatch.setattr(cap, "read_image", vision)
        rounds = [[{"name": "load_tool_pack", "args": {"pack": "execution"}, "id": "pack"}]]
        for index in range(3):
            rounds.append([{"name": "inspect_screen", "args": {"prompt": f"再看看{index}"}, "id": f"screen-{index}"},
                           {"name": "shell_exec_global", "args": {"command": "read-window-state", "cwd": str(tmp_path)}, "id": f"shell-{index}"}])
        rounds.append("已经发送。")
        service, req, model, history, tools = setup(tmp_path, monkeypatch, rounds)
        capture_tools = VoiceReadTools(req, service)
        scope = service.tool_tasks.sessions["session"].scope
        tools.file_scope = AsyncMock(return_value=scope)
        monkeypatch.setattr(react, "_authorize", AsyncMock(return_value=None))
        async def invoke(name, args, identity, **kwargs):
            tools.invoked.append(name)
            if name == "inspect_screen":
                return await capture_tools.capture(name, args)
            return {"ok": True, "result": "query succeeded"}
        tools.invoke = invoke
        spoken = "".join(await collect(react.react_text(req, service, model, history)))
        assert "停止重复执行" in spoken and "已经发送" not in spoken
        assert tools.invoked.count("inspect_screen") == 3
        assert tools.invoked.count("shell_exec_global") == 2
        assert vision.ainvoke.await_count == 2
        trace = service.trace_dialogue(req.request_id)
        assert trace[-2]["error"] == "screen_no_progress"
        assert trace[-1]["error"] == "no_progress"
        await service.shutdown()
    asyncio.run(run())
