"""条目 4：chat_observer 的运行纪律钩子测试。

验证：
- 运行开始会注入 brief（setattr req._run_brief）
- 运行结束后确定性兜底写 run_summary（含异常路径）
- 非项目对话（无 project_id）不触发任何 dev_log 调用
"""

from __future__ import annotations

import asyncio
import json

import tlb_agent.core.chat_observer as co


def _collect(agen):
    async def _run():
        out = []
        async for item in agen:
            out.append(item)
        return out

    return asyncio.run(_run())


def _make_req(project_id: str | None):
    from tlb_agent.core.models import ChatRequest

    req = ChatRequest(messages=[], session_id="s1", run_id="run-1")
    if project_id:
        req.project_id = project_id
    return req


def test_observer_injects_brief_and_writes_summary(monkeypatch):
    req = _make_req("p1")
    monkeypatch.setattr(co, "build_run_context", lambda p, s: ("【brief】state", "development"))
    writes = []
    monkeypatch.setattr(
        co, "write_run_summary", lambda *a, **k: writes.append((a, k)) or True
    )
    monkeypatch.setattr(co, "record_autonomy_event", lambda **k: None)

    async def fake_chat(req):
        yield co.format_sse_event({"type": "done"})

    monkeypatch.setattr(co, "run_chat", fake_chat)

    _collect(co.observe_chat(req))
    assert getattr(req, "_run_brief", None) == "【brief】state"
    assert len(writes) == 1
    a, k = writes[0]
    assert a[0] == "p1" and a[1] == "s1" and a[2] == "run-1"
    assert k["status"] == "completed"


def test_observer_writes_summary_on_runner_failure(monkeypatch):
    req = _make_req("p1")
    monkeypatch.setattr(co, "build_run_context", lambda p, s: (None, ""))
    writes = []
    monkeypatch.setattr(
        co, "write_run_summary", lambda *a, **k: writes.append(k) or True
    )
    monkeypatch.setattr(co, "record_autonomy_event", lambda **k: None)

    async def boom(req):
        raise RuntimeError("runner exploded")
        yield  # pragma: no cover

    monkeypatch.setattr(co, "run_chat", boom)

    try:
        _collect(co.observe_chat(req))
    except RuntimeError:
        pass  # 异常仍向上传播，但 finally 必须已写 summary
    assert len(writes) == 1


def test_observer_error_event_sets_failed(monkeypatch):
    req = _make_req("p1")
    monkeypatch.setattr(co, "build_run_context", lambda p, s: (None, ""))
    writes = []
    monkeypatch.setattr(
        co, "write_run_summary", lambda *a, **k: writes.append(k) or True
    )
    monkeypatch.setattr(co, "record_autonomy_event", lambda **k: None)

    async def fake_chat(req):
        yield co.format_sse_event({"type": "error", "message": "bad"})

    monkeypatch.setattr(co, "run_chat", fake_chat)
    _collect(co.observe_chat(req))
    assert writes[0]["status"] == "failed"
    assert writes[0]["error"] == "bad"


def test_observer_no_project_no_devlog(monkeypatch):
    req = _make_req(None)
    called = {"brief": 0, "summary": 0}
    monkeypatch.setattr(
        co, "build_run_context", lambda p, s: (called.__setitem__("brief", called["brief"] + 1), "")
    )
    monkeypatch.setattr(
        co, "write_run_summary", lambda *a, **k: called.__setitem__("summary", called["summary"] + 1)
    )
    monkeypatch.setattr(co, "record_autonomy_event", lambda **k: None)

    async def fake_chat(req):
        yield co.format_sse_event({"type": "done"})

    monkeypatch.setattr(co, "run_chat", fake_chat)
    _collect(co.observe_chat(req))
    assert called == {"brief": 0, "summary": 0}
