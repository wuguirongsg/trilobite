from __future__ import annotations

import asyncio
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from tlb_agent.server import app
from tlb_agent.tools.visible_browser import (
    VisibleBrowserManager,
    _browser_backend,
    _browser_channel,
    _http_url,
    build_visible_browser_tools,
)


def test_browser_url_accepts_web_only():
    assert _http_url("https://example.com/path") == "https://example.com/path"
    for url in ("file:///tmp/a", "javascript:alert(1)", "https://user:pass@example.com"):
        with pytest.raises(ValueError):
            _http_url(url)


def test_browser_channel_prefers_installed_chrome_on_macos(monkeypatch):
    monkeypatch.delenv("TLB_VISIBLE_BROWSER_CHANNEL", raising=False)
    assert _browser_channel() == ("chrome" if sys.platform == "darwin" else None)
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_CHANNEL", "bundled")
    assert _browser_channel() is None
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_CHANNEL", "chrome")
    assert _browser_channel() == "chrome"
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_CHANNEL", "unknown")
    with pytest.raises(ValueError):
        _browser_channel()


def test_browser_backend_defaults_to_cdp_on_macos_with_legacy_fallback(monkeypatch):
    monkeypatch.delenv("TLB_VISIBLE_BROWSER_BACKEND", raising=False)
    assert _browser_backend() == ("cdp" if sys.platform == "darwin" else "playwright")
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_BACKEND", "playwright")
    assert _browser_backend() == "playwright"
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_BACKEND", "cdp")
    assert _browser_backend() == "cdp"
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_BACKEND", "unknown")
    with pytest.raises(ValueError):
        _browser_backend()


def test_installed_chrome_uses_separate_persistent_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    manager = VisibleBrowserManager()
    chrome = manager._profile("conversation-a", "chrome")
    bundled = manager._profile("conversation-a", None)
    cdp = manager._profile("conversation-a", "cdp")
    assert len({chrome, bundled, cdp}) == 3
    assert chrome.parent.name == "chrome-profiles"
    assert bundled.parent.name == "profiles"
    assert cdp.parent.name == "cdp-profiles"
    assert chrome.is_dir() and bundled.is_dir() and cdp.is_dir()


def test_browser_control_routes_require_ui_origin():
    client = TestClient(app)
    assert client.get("/visible-browser/test").status_code == 403
    assert client.post(
        "/visible-browser/test/start", headers={"Origin": "https://untrusted.example"}, json={}
    ).status_code == 403
    response = client.get(
        "/visible-browser/test", headers={"Origin": "http://localhost:31420"}
    )
    assert response.status_code == 200
    assert response.json()["open"] is False


def test_browser_control_routes_follow_session_state(monkeypatch):
    class StubManager:
        def __init__(self):
            self.open = False
            self.owner = None
            self.start = AsyncMock(side_effect=self._start)
            self.takeover = AsyncMock(side_effect=self._takeover)
            self.return_to_agent = AsyncMock(side_effect=self._return)
            self.close = AsyncMock(side_effect=self._close)

        def status(self, _conversation_id):
            return {"open": self.open, "owner": self.owner, "tabs": []}

        async def _start(self, _conversation_id):
            self.open, self.owner = True, "agent"

        async def _takeover(self, conversation_id):
            self.owner = "human"
            return self.status(conversation_id)

        async def _return(self, conversation_id):
            self.owner = "agent"
            return self.status(conversation_id)

        async def _close(self, _conversation_id):
            self.open, self.owner = False, None

    stub = StubManager()
    monkeypatch.setattr("tlb_agent.tools.visible_browser.visible_browser_manager", stub)
    client = TestClient(app)
    headers = {"Origin": "http://localhost:31420"}
    path = "/visible-browser/test-conversation"
    assert client.post(path + "/start", headers=headers, json={}).json()["owner"] == "agent"
    assert client.post(path + "/takeover", headers=headers, json={}).json()["owner"] == "human"
    assert client.post(path + "/return", headers=headers, json={}).json()["owner"] == "agent"
    assert client.post(path + "/close", headers=headers, json={}).json()["open"] is False


@pytest.mark.skipif(
    os.environ.get("TLB_RUN_VISIBLE_BROWSER_TEST") != "1",
    reason="Requires a visible desktop Chromium; run explicitly on macOS/Windows",
)
@pytest.mark.parametrize("backend", ["playwright", "cdp"])
def test_headed_session_takeover_cross_site_and_restart(tmp_path, monkeypatch, backend):
    if backend == "cdp" and sys.platform != "darwin":
        pytest.skip("CDP desktop integration is currently verified on macOS")
    asyncio.run(_exercise_headed_session(tmp_path, monkeypatch, backend))


async def _exercise_headed_session(tmp_path, monkeypatch, backend):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TLB_VISIBLE_BROWSER_BACKEND", backend)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            authenticated = "fixture_login=yes" in self.headers.get("Cookie", "")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            if self.path == "/login":
                self.send_header("Set-Cookie", "fixture_login=yes; Path=/; Max-Age=86400; SameSite=Strict")
            self.end_headers()
            label = "logged-in" if authenticated else "logged-out"
            self.wfile.write((
                f"<html><body><p id='state'>{label}</p>"
                "<input id='query'><button id='apply' onclick=\"document.querySelector('#result').textContent=document.querySelector('#query').value\">Apply</button>"
                "<p id='result'></p></body></html>"
            ).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    first = f"http://127.0.0.1:{server.server_port}"
    second = f"http://localhost:{server.server_port}"
    manager = VisibleBrowserManager()
    monkeypatch.setattr("tlb_agent.tools.visible_browser.visible_browser_manager", manager)
    try:
        session = await manager.start("conversation-a")
        assert session.backend == backend
        assert manager.status("conversation-a")["backend"] == backend
        if backend == "cdp":
            assert session.process.returncode is None
        await manager.act("conversation-a", "open", url=first)
        assert "logged-out" in (await manager.act("conversation-a", "observe"))["content"]
        session = manager._sessions["conversation-a"]
        await session.lock.acquire()
        queued = asyncio.create_task(manager.act("conversation-a", "observe"))
        await asyncio.sleep(0)
        taking_over = asyncio.create_task(manager.takeover("conversation-a"))
        await asyncio.sleep(0)
        session.lock.release()
        await taking_over
        with pytest.raises(PermissionError):
            await queued
        with pytest.raises(PermissionError):
            await manager.act("conversation-a", "observe")
        # Human fixture actor uses the visible page while agent commands are locked.
        page = manager._sessions["conversation-a"].pages[0]
        await page.goto(first + "/login")
        await manager.return_to_agent("conversation-a")
        await manager.act("conversation-a", "open", url=first)
        assert "logged-in" in (await manager.act("conversation-a", "observe"))["content"]
        filled = await manager.act("conversation-a", "fill", selector="#query", text="coffee")
        assert "coffee" not in str(filled)
        await manager.act("conversation-a", "click", selector="#apply")
        assert "coffee" in (await manager.act("conversation-a", "observe"))["content"]
        result = await manager.act("conversation-a", "evaluate", script="document.querySelector('#state').textContent")
        assert "logged-in" in result["result"]
        tool = build_visible_browser_tools("conversation-a")[0]
        tool_result = await tool.ainvoke({"action": "evaluate", "script": "document.title"})
        assert '"ok": false' not in tool_result
        await manager.act("conversation-a", "tab_new", url=second)
        assert "logged-out" in (await manager.act("conversation-a", "observe"))["content"]
        await manager.takeover("conversation-a")
        await manager._sessions["conversation-a"].pages[1].goto(second + "/login")
        await manager.return_to_agent("conversation-a")
        previous_process = manager._sessions["conversation-a"].process
        await manager.close("conversation-a")
        if backend == "cdp":
            assert previous_process.returncode is not None
        await manager.start("conversation-a")
        await manager.act("conversation-a", "open", url=first)
        assert "logged-in" in (await manager.act("conversation-a", "observe"))["content"]
        await manager.act("conversation-a", "tab_new", url=second)
        assert "logged-in" in (await manager.act("conversation-a", "observe"))["content"]
        assert manager.status("conversation-b")["open"] is False
    finally:
        await manager.close_all()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
