"""REQ-163：语音工具额度耗尽时向用户提出转交 B 智能体兜底。"""
import asyncio

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import react
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService

QUESTION = "帮我查全项目里所有语音工具的调用点"


class FakeTools:
    """Only the surface react_text touches; no real query worker is involved."""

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


def test_budget_exhaustion_offers_b_handoff(tmp_path, monkeypatch):
    async def run():
        service, req, llm, messages, tools = setup(tmp_path, monkeypatch, [calls(13)])
        texts = await collect(react.react_text(req, service, llm, messages))
        assert "要不要我让 B 接着查" in texts[-1]
        offer = service.tool_tasks.sessions["session"].pending_offer
        assert offer["reason"] == "budget"
        assert offer["objective"] == QUESTION
        assert tools.invoked == [], "额度不够时不该先跑一半工具再问"
        await service.shutdown()

    asyncio.run(run())


def test_handoff_turn_grants_one_extra_call(tmp_path, monkeypatch):
    """用户确认那一轮豁免 1 次：13 个调用不再被判超额，b_delegate 才发得出去。"""

    async def run():
        service, req, llm, messages, tools = setup(tmp_path, monkeypatch, [calls(13), "已经交给 B 了。"])
        service.tool_tasks.set_offer("session", "companion-control", {"reason": "budget"})
        texts = await collect(react.react_text(req, service, llm, messages))
        joined = "".join(texts)
        assert "已经交给 B 了" in joined
        assert "步骤太多" not in joined
        assert len(tools.invoked) == 13
        assert any(isinstance(m, SystemMessage) and "额度用尽" in str(m.content) for m in llm.seen[0])
        await service.shutdown()

    asyncio.run(run())


def test_offer_is_consumed_once(tmp_path):
    async def run():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        service.tool_tasks.open("session", "companion-control")
        service.tool_tasks.set_offer("session", "companion-control", {"reason": "budget"})
        assert service.tool_tasks.take_offer("session", "companion-control") == {"reason": "budget"}
        assert service.tool_tasks.take_offer("session", "companion-control") is None
        await service.shutdown()

    asyncio.run(run())


def test_offer_survives_barge_in_and_rounds_reason_is_recorded(tmp_path):
    async def run():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        service.tool_tasks.open("session", "companion-control")
        service.tool_tasks.begin_turn("session", "companion-control", "turn-1", 1)
        assert react._offer_handoff(service, DialogueRequest(
            request_id="t", window_id="companion-control", session_id="session", turn_revision=1,
            messages=[{"role": "user", "content": QUESTION}]),
            [HumanMessage(content=QUESTION)], "rounds", 6)
        # 插话会开新 turn，session 不变，提议必须还在。
        service.tool_tasks.begin_turn("session", "companion-control", "turn-2", 2)
        offer = service.tool_tasks.take_offer("session", "companion-control")
        assert offer == {"reason": "rounds", "objective": QUESTION, "used": 6}
        await service.shutdown()

    asyncio.run(run())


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
        assert service.tool_tasks.sessions["session"].pending_offer is None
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
