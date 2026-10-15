from __future__ import annotations

import asyncio
import json
import os
import threading
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, MagicMock

import pytest

from tlb_agent.tools.browser_workflow import (
    BrowserWorkflowStore, build_browser_workflow_tools, format_browser_workflow_context,
)
from tlb_agent.tools.visible_browser import VisibleBrowserManager, VisibleSession


def _save(store: BrowserWorkflowStore, revision: int = 0):
    return store.save(
        "conversation-a", goal="比较虚构订单与采购候选", stage="订单已读取",
        evidence="测试订单 TEST-001 已在页面出现", next_step="核对采购候选",
        expected_revision=revision,
    )


def test_checkpoint_survives_restart_and_rejects_stale_revision(tmp_path):
    path = tmp_path / "visible-browser" / "workflows.db"
    first = BrowserWorkflowStore(path)
    assert _save(first)["checkpoint"]["revision"] == 1
    second = BrowserWorkflowStore(path)
    state = second.read("conversation-a")
    assert state["checkpoint"]["goal"] == "比较虚构订单与采购候选"
    with pytest.raises(ValueError, match="已变化"):
        _save(second, revision=0)
    assert _save(second, revision=1)["checkpoint"]["revision"] == 2
    assert path.stat().st_mode & 0o077 == 0


def test_unknown_external_action_requires_fresh_evidence_and_cannot_be_repeated(tmp_path):
    path = tmp_path / "workflows.db"
    store = BrowserWorkflowStore(path)
    _save(store)
    state = store.reserve_external(
        "conversation-a", action_key="TEST-001-submit", summary="提交虚构采购单",
        site="fixture.local", observation_id="before-submit",
    )
    assert state["pending_action"]["status"] == "unknown"
    reopened = BrowserWorkflowStore(path)
    assert reopened.read("conversation-a")["pending_action"]["action_key"] == "TEST-001-submit"
    with pytest.raises(ValueError, match="必须先核对"):
        reopened.reserve_external(
            "conversation-a", action_key="TEST-002-submit", summary="重复提交",
            site="fixture.local", observation_id="after-restart",
        )
    with pytest.raises(ValueError, match="重新观察"):
        reopened.resolve_external(
            "conversation-a", action_key="TEST-001-submit", outcome="confirmed",
            evidence="回执 TEST-001", evidence_url="https://fixture.local/orders?token=secret",
            observation_id="before-submit",
        )
    state = reopened.resolve_external(
        "conversation-a", action_key="TEST-001-submit", outcome="confirmed",
        evidence="页面显示回执 TEST-001", evidence_url="https://fixture.local/orders?token=secret",
        observation_id="after-restart",
    )
    assert state["pending_action"] is None
    with pytest.raises(ValueError, match="已使用"):
        reopened.reserve_external(
            "conversation-a", action_key="TEST-001-submit", summary="重复提交",
            site="fixture.local", observation_id="another",
        )
    with reopened._connect() as conn:
        action = conn.execute("SELECT * FROM external_actions").fetchone()
    assert action["evidence_url"] == "https://fixture.local/orders"


def test_browser_requires_reobserve_and_blocks_mutation_while_outcome_unknown(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    page = MagicMock()
    page.url = "https://fixture.local/orders"
    page.is_closed.return_value = False
    page.title = AsyncMock(return_value="Orders")
    page.bring_to_front = AsyncMock()
    page.locator.return_value.inner_text = AsyncMock(return_value="Order TEST-001")
    page.locator.return_value.first.click = AsyncMock()
    context = MagicMock()
    context.pages = [page]
    manager = VisibleBrowserManager()
    manager._sessions["conversation-a"] = VisibleSession(context=context, pages=[page])
    store = BrowserWorkflowStore(tmp_path / "visible-browser" / "workflows.db")
    _save(store)

    async def exercise():
        with pytest.raises(PermissionError, match="先 observe"):
            await manager.act("conversation-a", "click", selector="#submit")
        await manager.act("conversation-a", "observe")
        store.reserve_external(
            "conversation-a", action_key="TEST-001-submit", summary="提交虚构订单",
            site="fixture.local", observation_id=manager.observation_id("conversation-a"),
        )
        with pytest.raises(PermissionError, match="结果未知"):
            await manager.act("conversation-a", "click", selector="#submit")
        await manager.takeover("conversation-a")
        await manager.return_to_agent("conversation-a")
        with pytest.raises(PermissionError, match="先 observe"):
            await manager.act("conversation-a", "click", selector="#submit")
        await manager.act("conversation-a", "observe")
        observed_id, observed_url = manager.observation("conversation-a")
        store.resolve_external(
            "conversation-a", action_key="TEST-001-submit", outcome="confirmed",
            evidence="页面可见回执 TEST-001", evidence_url=observed_url,
            observation_id=observed_id,
        )
        await manager.act("conversation-a", "click", selector="#next")
        page.locator.return_value.first.click.assert_awaited_once()

    asyncio.run(exercise())


def test_context_distinguishes_checkpoint_from_live_page(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    from tlb_agent.tools.browser_workflow import browser_workflow_store

    store = browser_workflow_store()
    _save(store)
    context = format_browser_workflow_context("conversation-a")
    assert "持久数据，不是当前页面证据" in context
    assert "订单已读取" in context


def test_workflow_tool_reads_saves_and_reconciles_without_executing_page_action(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    fake_manager = SimpleNamespace(
        _agent_session=lambda _conversation_id: None,
        observation_id=lambda _conversation_id: "before",
        observation=lambda _conversation_id: ("after", "https://fixture.local/receipt?secret=1"),
    )
    monkeypatch.setattr("tlb_agent.tools.visible_browser.visible_browser_manager", fake_manager)
    tool = build_browser_workflow_tools("conversation-a")[0]

    async def exercise():
        initial = json.loads(await tool.ainvoke({"action": "read"}))
        assert initial["checkpoint"] is None
        saved = json.loads(await tool.ainvoke({
            "action": "save", "goal": "核对测试订单", "stage": "订单站",
            "evidence": "看见 TEST-001", "next_step": "人工处理", "expected_revision": 0,
            "purpose": "保存订单检查点",
        }))
        assert saved["checkpoint"]["revision"] == 1
        reserved = json.loads(await tool.ainvoke({
            "action": "reserve_external", "action_key": "TEST-001-submit",
            "summary": "提交虚构采购单", "site": "fixture.local",
        }))
        assert reserved["pending_action"]["status"] == "unknown"
        resolved = json.loads(await tool.ainvoke({
            "action": "resolve_external", "action_key": "TEST-001-submit",
            "outcome": "confirmed", "evidence": "看到回执 TEST-001",
        }))
        assert resolved["pending_action"] is None
        assert resolved["recent_actions"][0]["evidence_url"] == "https://fixture.local/receipt"

    asyncio.run(exercise())


@pytest.mark.skipif(
    os.environ.get("TLB_RUN_VISIBLE_BROWSER_TEST") != "1",
    reason="Requires a visible desktop Chromium and loopback fixture",
)
def test_lost_receipt_restart_does_not_replay_pending_submit(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    submissions = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if self.path == "/receipt":
                body = f"<p id='receipt'>TEST-001 submitted {len(submissions)} time(s)</p>"
            else:
                body = "<form method='post' action='/submit'><button id='submit'>Submit TEST-001</button></form>"
            self.wfile.write(f"<html><body>{body}</body></html>".encode())

        def do_POST(self):
            if self.path == "/submit":
                submissions.append("TEST-001")
                self.send_response(303)
                self.send_header("Location", "/receipt")
                self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    store = BrowserWorkflowStore(tmp_path / "visible-browser" / "workflows.db")

    async def exercise():
        manager = VisibleBrowserManager()
        try:
            await manager.start("conversation-a")
            await manager.act("conversation-a", "open", url=base)
            await manager.act("conversation-a", "observe")
            _save(store)
            store.reserve_external(
                "conversation-a", action_key="TEST-001-submit", summary="虚构订单提交",
                site="fixture.local", observation_id=manager.observation_id("conversation-a"),
            )
            await manager.takeover("conversation-a")
            # Simulate the human submitting once while the agent loses the receipt.
            await manager._sessions["conversation-a"].pages[0].locator("#submit").click()
            assert submissions == ["TEST-001"]
            await manager.close_all()
            # A fresh process has no in-memory session but keeps the checkpoint and profile.
            reopened = VisibleBrowserManager()
            try:
                await reopened.start("conversation-a")
                await reopened.act("conversation-a", "open", url=base + "/receipt")
                with pytest.raises(PermissionError, match="先 observe"):
                    await reopened.act("conversation-a", "click", selector="#submit")
                observation = await reopened.act("conversation-a", "observe")
                assert "submitted 1 time(s)" in observation["content"]
                with pytest.raises(PermissionError, match="结果未知"):
                    await reopened.act("conversation-a", "evaluate", script="document.title")
                restart_store = BrowserWorkflowStore(store.db_path)
                observation_id, evidence_url = reopened.observation("conversation-a")
                restart_store.resolve_external(
                    "conversation-a", action_key="TEST-001-submit", outcome="confirmed",
                    evidence="回执显示 TEST-001 仅提交一次", evidence_url=evidence_url,
                    observation_id=observation_id,
                )
                with pytest.raises(ValueError, match="已使用"):
                    restart_store.reserve_external(
                        "conversation-a", action_key="TEST-001-submit", summary="再次提交",
                        site="fixture.local", observation_id=observation_id,
                    )
                assert submissions == ["TEST-001"]
            finally:
                await reopened.close_all()
        finally:
            await manager.close_all()

    try:
        asyncio.run(exercise())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
