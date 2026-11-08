"""语音侧 python_repl（REQ-207）：执行结果，以及"按会话档位分流"这条链路。

第二组测试比第一组更重要：它证明语音侧的审批走的是主 Agent 同一套三档，
而不是自己另立一套——user 档问人、auto_review 档交独立审查器、full 档放行。
"""

import asyncio
from types import SimpleNamespace

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.voice.react import _authorize
from tlb_agent.voice.service import VoiceService


def _async_return(value):
    async def inner(*args, **kwargs):
        return value

    return inner


def _stub_rules(monkeypatch, needs: bool | None = True, reason: str = "执行代码"):
    from tlb_agent.core import approval_rules

    monkeypatch.setattr(approval_rules, "assess", lambda name, args: (needs, reason))


def _stub_mode(monkeypatch, mode: str):
    from tlb_agent.core import approval

    monkeypatch.setattr(approval, "prepare_run_mode", _async_return(mode))


def _stub_reviewer(monkeypatch, kind: str, reason: str = "审查结论"):
    from tlb_agent.core import approval

    async def review(tool_name, args, *, session_id="", user_intent=""):
        return approval.ApprovalDecision(kind, reason, "reviewer")

    monkeypatch.setattr("tlb_agent.core.approval_reviewer.review_request", review)


def _exercise(tmp_path, monkeypatch, *, approve_click: bool = False):
    """跑一次 _authorize，返回（前端收到的事件, 返回值）。"""

    async def run():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        req = SimpleNamespace(session_id="session")
        events = []

        async def emit(event):
            events.append(event)
            if approve_click:
                asyncio.get_running_loop().call_soon(
                    lambda: service.auth_bridge.resolve(event["auth_id"], True)
                )
            else:
                asyncio.get_running_loop().call_soon(
                    lambda: service.auth_bridge.resolve(event["auth_id"], False)
                )

        result = await _authorize(
            service, req, "python_repl", {"code": "print(1)"}, emit, "帮我算一下"
        )
        return events, result

    return asyncio.run(run())


def test_runs_python_and_captures_print_output():
    tools = VoiceReadTools.__new__(VoiceReadTools)
    result = asyncio.run(tools.run_python({"code": "print(6 * 7)"}))
    assert result["ok"] is True
    assert "42" in result["result"]


def test_reports_python_error_instead_of_empty_output():
    tools = VoiceReadTools.__new__(VoiceReadTools)
    result = asyncio.run(tools.run_python({"code": "raise ValueError('boom')"}))
    assert result["ok"] is False
    assert result["error"] == "python_error"
    assert "boom" in result["message"]


def test_user_mode_routes_python_to_the_click_bridge(tmp_path, monkeypatch):
    _stub_rules(monkeypatch)
    _stub_mode(monkeypatch, "user")

    events, result = _exercise(tmp_path, monkeypatch, approve_click=False)

    assert events and events[0]["type"] == "auth_required"
    assert events[0]["tool"] == "python_repl"
    assert result is not None and result["error"] == "auth_denied"


def test_user_mode_executes_once_user_approves(tmp_path, monkeypatch):
    _stub_rules(monkeypatch)
    _stub_mode(monkeypatch, "user")

    events, result = _exercise(tmp_path, monkeypatch, approve_click=True)

    assert events and events[0]["type"] == "auth_required"
    assert result is None  # 放行


def test_auto_review_mode_lets_the_reviewer_allow_without_asking(tmp_path, monkeypatch):
    _stub_rules(monkeypatch)
    _stub_mode(monkeypatch, "auto_review")
    _stub_reviewer(monkeypatch, "allow", "与用户这次要算的东西直接相关")

    events, result = _exercise(tmp_path, monkeypatch)

    assert result is None  # 放行
    assert events == []  # 没有打扰用户


def test_auto_review_mode_denies_on_reviewer_deny(tmp_path, monkeypatch):
    _stub_rules(monkeypatch)
    _stub_mode(monkeypatch, "auto_review")
    _stub_reviewer(monkeypatch, "deny", "与用户要求无关")

    events, result = _exercise(tmp_path, monkeypatch)

    assert events == []
    assert result is not None and result["error"] == "auth_denied"
    assert "无关" in result["message"]


def test_full_mode_executes_without_asking(tmp_path, monkeypatch):
    _stub_rules(monkeypatch)
    _stub_mode(monkeypatch, "full")

    events, result = _exercise(tmp_path, monkeypatch)

    assert result is None
    assert events == []


def test_tools_outside_the_rules_are_not_asked(tmp_path, monkeypatch):
    # 语音现有那批只读工具大多不在审批表里：不能被一起堵死。
    _stub_rules(monkeypatch, needs=None, reason="")
    _stub_mode(monkeypatch, "user")

    async def run():
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
        req = SimpleNamespace(session_id="session")
        events = []

        async def emit(event):
            events.append(event)

        result = await _authorize(
            service, req, "list_dir", {"path": ""}, emit, "看看目录"
        )
        return events, result

    events, result = asyncio.run(run())
    assert result is None
    assert events == []
