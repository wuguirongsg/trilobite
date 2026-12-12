"""browser_tabs 的参数校验与接线（不接触真实浏览器）。

这层只负责把模型的意图变成一个有界的 op；门禁（未打开 / 用户接管 / 隐私）
由宿主与探针负责，所以这里的用例只断言"发出去的是什么"和"拒绝时有没有说清"。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tlb_agent.tools import browser_cef
from tlb_agent.tools.registry import ALWAYS_ON_EXTRA


def _capture(monkeypatch: pytest.MonkeyPatch, state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Replace the host bridge and record exactly what the probe would receive.

    默认窗口已打开且控制权在 Agent：多数用例只测 op 形状，不该走开窗那条路。
    """
    seen: list[dict[str, Any]] = []
    window = state if state is not None else {"attached": True, "agent_may_operate": True}

    def fake(op: dict[str, Any]) -> dict[str, Any]:
        seen.append(op)
        return {"ok": True, "data": {"note": "ok"}}

    monkeypatch.setattr(browser_cef.host_client, "browser_op", fake)
    monkeypatch.setattr(browser_cef.host_client, "browser_state", lambda: dict(window))
    return seen


def _call(**kwargs: Any) -> dict[str, Any]:
    return json.loads(browser_cef.browser_tabs.invoke(kwargs))


def test_browser_tabs_lives_in_the_browser_pack():
    from tlb_agent.tools.tool_packs import PACK_CATALOG

    names = {getattr(tool, "name", "") for tool in PACK_CATALOG["browser"].tools}
    assert {"browser_observe", "browser_act", "browser_tabs"} <= names


def test_window_is_opened_when_nothing_is_running(monkeypatch):
    """没打开时自动开窗再操作——主 Agent、语音、定时任务共用这一条路。"""
    opened: list[int] = []
    state: dict[str, Any] = {"attached": False, "agent_may_operate": False}
    seen = _capture(monkeypatch, state)
    monkeypatch.setattr(browser_cef, "OPEN_POLL_SECONDS", 0)

    def fake_open(**_kwargs: Any) -> dict[str, Any]:
        opened.append(1)
        state["attached"] = True
        state["agent_may_operate"] = True
        return {"ok": True, "backend": "cef", "running": True, "attached": True}

    monkeypatch.setattr(browser_cef.host_client, "browser_open", fake_open)

    assert _call(action="list")["ok"] is True
    assert opened == [1], "窗口没打开时必须先开窗，再发 op"
    assert seen == [{"kind": "tabs", "action": {"type": "list"}}]


def test_handover_is_never_taken_back(monkeypatch):
    """用户接管后不得开窗、不得操作——交还必须是人自己按回去。"""
    opened: list[int] = []
    seen = _capture(monkeypatch, {"attached": True, "agent_may_operate": False})
    monkeypatch.setattr(browser_cef.host_client, "browser_open", lambda **_k: opened.append(1))

    refused = _call(action="list")
    assert refused["ok"] is False
    assert "交给你操作" in refused["message"]
    assert opened == [] and seen == []


def test_list_sends_a_bare_tabs_op(monkeypatch):
    seen = _capture(monkeypatch)
    assert _call(action="list")["ok"] is True
    assert seen == [{"kind": "tabs", "action": {"type": "list"}}]


def test_open_requires_http_url_and_is_trimmed(monkeypatch):
    seen = _capture(monkeypatch)
    for bad in ("", "   ", "file:///etc/passwd", "javascript:alert(1)", "about:blank", "www.1688.com"):
        assert _call(action="open", url=bad)["ok"] is False, bad
    assert seen == [], "拒绝必须发生在本地，不能把坏地址发给探针"

    assert _call(action="open", url="  https://www.1688.com/  ")["ok"] is True
    assert seen == [{"kind": "tabs", "action": {"type": "open", "url": "https://www.1688.com/"}}]


def test_activate_and_close_need_a_positive_integer_tab_id(monkeypatch):
    seen = _capture(monkeypatch)
    for action in ("activate", "close"):
        assert _call(action=action)["ok"] is False, action
        assert _call(action=action, tab_id=0)["ok"] is False, action
        assert _call(action=action, tab_id=-3)["ok"] is False, action
        assert _call(action=action, tab_id=7)["ok"] is True
    assert seen == [
        {"kind": "tabs", "action": {"type": "activate", "id": 7}},
        {"kind": "tabs", "action": {"type": "close", "id": 7}},
    ]


def test_host_refusal_is_reported_not_hidden(monkeypatch):
    _capture(monkeypatch)

    def refuse(_op: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("已交给你操作，Agent 不再操作页面。")

    monkeypatch.setattr(browser_cef.host_client, "browser_op", refuse)
    refused = _call(action="list")
    assert refused["ok"] is False
    assert "交给你操作" in refused["message"]
