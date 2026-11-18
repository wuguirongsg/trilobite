"""语音侧授权桥（REQ-204）：允许、拒绝、超时、取消四条路径。

这里刻意只测"能不能把决策可靠地传回等待方"，不测具体工具怎么执行——
那些属于各自工具的需求，混在一起会让这条通道的边界看不清。
"""

import asyncio

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.auth_bridge import VoiceAuthBridge
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.react import react_text
from tlb_agent.voice.service import VoiceService


def run(coro):
    return asyncio.run(coro)


def test_approval_wakes_waiter_and_reports_true():
    async def exercise():
        bridge = VoiceAuthBridge()
        events = []

        async def emit(event):
            events.append(event)
            # 模拟用户看到卡片后立刻点按"允许"。
            asyncio.get_running_loop().call_soon(
                lambda: bridge.resolve(event["auth_id"], True)
            )

        approved = await bridge.request(
            session_id="s1",
            payload={"tool": "shell_exec", "summary": "ls -la", "reason": "安装依赖"},
            emit=emit,
        )
        return approved, events, bridge.pending_count("s1")

    approved, events, pending = run(exercise())
    assert approved is True
    assert pending == 0
    assert events[0]["type"] == "auth_required"
    assert events[0]["tool"] == "shell_exec"
    assert events[0]["summary"] == "ls -la"
    assert events[0]["reason"] == "安装依赖"
    assert events[0]["expires_in_ms"] > 0


def test_denial_reports_false_and_leaves_no_pending():
    async def exercise():
        bridge = VoiceAuthBridge()

        async def emit(event):
            asyncio.get_running_loop().call_soon(
                lambda: bridge.resolve(event["auth_id"], False)
            )

        approved = await bridge.request(session_id="s1", payload={"tool": "python_repl"}, emit=emit)
        return approved, bridge.pending_count("s1")

    approved, pending = run(exercise())
    assert approved is False
    assert pending == 0


def test_timeout_counts_as_denial():
    async def exercise():
        bridge = VoiceAuthBridge()

        async def emit(event):
            return None  # 用户一直没点。

        approved = await bridge.request(
            session_id="s1", payload={"tool": "capture_screen"}, emit=emit, timeout=0.02
        )
        return approved, bridge.pending_count("s1")

    approved, pending = run(exercise())
    assert approved is False
    assert pending == 0


def test_session_close_wakes_waiter_as_denial():
    async def exercise():
        bridge = VoiceAuthBridge()

        async def emit(event):
            # 等待期间会话被关闭：不能等到超时才收尾。
            bridge.cancel_session("s1")

        approved = await bridge.request(session_id="s1", payload={"tool": "shell_exec"}, emit=emit)
        return approved, bridge.pending_count("s1")

    approved, pending = run(exercise())
    assert approved is False
    assert pending == 0


def test_late_decision_is_rejected():
    bridge = VoiceAuthBridge()
    assert bridge.resolve("vauth-not-there", True) is False


class _OneCallModel:
    """第一轮发一个工具调用，第二轮收尾。"""

    def __init__(self):
        self.rounds = 0
        self.inputs = []

    def bind_tools(self, schemas, **kwargs):
        return self

    def astream(self, messages):
        return self._gen(messages)

    async def _gen(self, messages):
        self.inputs.append(messages)
        self.rounds += 1
        if self.rounds == 1:
            yield AIMessageChunk(
                content="",
                tool_calls=[{"name": "current_time", "args": {}, "id": "call-1", "type": "tool_call"}],
            )
        else:
            yield AIMessageChunk(content="好的")


def _service_and_req(tmp_path):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(
        request_id="turn",
        window_id="companion-control",
        session_id="session",
        turn_revision=1,
        messages=[{"role": "user", "content": "现在几点"}],
    )
    return service, req


def test_denied_call_does_not_execute_and_reports_auth_denied(tmp_path, monkeypatch):
    from tlb_agent.core import approval_rules

    # 把只读工具临时标成需审批，验证的是门本身而不是某个工具。
    monkeypatch.setattr(approval_rules, "assess", lambda name, args: (True, "测试用审批"))

    async def exercise():
        service, req = _service_and_req(tmp_path)
        events = []

        async def emit_event(event):
            if event["type"] != "auth_required":
                return
            events.append(event)
            asyncio.get_running_loop().call_soon(
                lambda: service.auth_bridge.resolve(event["auth_id"], False)
            )

        messages = [SystemMessage(content=""), HumanMessage(content="现在几点")]
        model = _OneCallModel()
        async for _ in react_text(req, service, model, messages, emit_event=emit_event):
            pass
        return events, model.inputs[-1]

    events, messages = run(exercise())
    assert events and events[0]["type"] == "auth_required"
    tool_messages = [m for m in messages if isinstance(m, ToolMessage)]
    assert tool_messages, "被拒绝的调用也要把结果回给模型"
    payload = tool_messages[0].content
    assert "auth_denied" in payload


def test_approved_call_executes(tmp_path, monkeypatch):
    from tlb_agent.core import approval_rules

    monkeypatch.setattr(approval_rules, "assess", lambda name, args: (True, "测试用审批"))

    async def exercise():
        service, req = _service_and_req(tmp_path)
        events = []

        async def emit_event(event):
            if event["type"] != "auth_required":
                return
            events.append(event)
            asyncio.get_running_loop().call_soon(
                lambda: service.auth_bridge.resolve(event["auth_id"], True)
            )

        messages = [SystemMessage(content=""), HumanMessage(content="现在几点")]
        model = _OneCallModel()
        async for _ in react_text(req, service, model, messages, emit_event=emit_event):
            pass
        return events, model.inputs[-1]

    events, messages = run(exercise())
    assert events and events[0]["type"] == "auth_required"
    payload = [m for m in messages if isinstance(m, ToolMessage)][0].content
    assert "auth_denied" not in payload
