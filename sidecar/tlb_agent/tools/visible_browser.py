"""Conversation-scoped visible browser, driven through Playwright (experimental)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from langchain_core.tools import tool

from tlb_agent.core.paths import data_root


def _http_url(value: str) -> str:
    candidate = value.strip()
    parsed = urlsplit(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("仅支持不含凭据的 HTTP(S) 网页地址")
    return candidate


def _browser_channel() -> str | None:
    """Select the browser used by the legacy Playwright-launch backend."""
    configured = os.environ.get("TLB_VISIBLE_BROWSER_CHANNEL", "").strip().lower()
    if configured == "chrome":
        return "chrome"
    if configured == "bundled":
        return None
    if configured:
        raise ValueError("TLB_VISIBLE_BROWSER_CHANNEL 只支持 chrome 或 bundled")
    return "chrome" if sys.platform == "darwin" else None


def _browser_backend() -> Literal["cdp", "playwright"]:
    configured = os.environ.get("TLB_VISIBLE_BROWSER_BACKEND", "").strip().lower()
    if configured == "cdp":
        return "cdp"
    if configured == "playwright":
        return "playwright"
    if configured:
        raise ValueError("TLB_VISIBLE_BROWSER_BACKEND 只支持 cdp 或 playwright")
    return "cdp" if sys.platform == "darwin" else "playwright"


def _chrome_executable() -> Path:
    configured = os.environ.get("TLB_VISIBLE_BROWSER_CHROME_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
    elif sys.platform == "darwin":
        path = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    else:
        found = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
        if not found:
            raise ValueError("未找到 Chrome；请配置 TLB_VISIBLE_BROWSER_CHROME_PATH")
        path = Path(found)
    if not path.is_file():
        raise ValueError("未找到 Chrome；请配置 TLB_VISIBLE_BROWSER_CHROME_PATH")
    return path.resolve()


def _loopback_port() -> int:
    # A fixed, nonzero port for this process, not Chrome's port=0 automation flag.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


async def _read_cdp_endpoint(process: Any, port: int, ready: asyncio.Future[str]) -> None:
    """Confirm that the Chrome process we started, not another process, owns CDP."""
    pattern = re.compile(rf"DevTools listening on (ws://127\.0\.0\.1:{port}/devtools/browser/[^\s]+)")
    try:
        while line := await process.stderr.readline():
            match = pattern.search(line.decode("utf-8", errors="replace"))
            if match and not ready.done():
                ready.set_result(match.group(1))
        if not ready.done():
            ready.set_exception(RuntimeError("Chrome 未启动本机 CDP 调试端口"))
    except asyncio.CancelledError:
        raise
    except Exception:
        if not ready.done():
            ready.set_exception(RuntimeError("读取 Chrome CDP 端口失败"))


async def _stop_managed_chrome(process: Any, stderr_task: Any, *, grace_period: float = 0) -> None:
    if process is not None and process.returncode is None:
        if grace_period:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=grace_period)
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
        try:
            await asyncio.wait_for(process.wait(), timeout=8)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    if stderr_task is not None:
        stderr_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await stderr_task


@dataclass
class VisibleSession:
    context: Any
    backend: Literal["cdp", "playwright"] = "playwright"
    browser: Any = None
    process: Any = None
    stderr_task: Any = None
    pages: list[Any] = field(default_factory=list)
    active: int = 0
    owner: Literal["agent", "human"] = "agent"
    epoch: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False
    stopping: bool = False
    needs_observe: bool = True
    last_observation_id: str = ""
    last_observed_url: str = ""


class VisibleBrowserManager:
    def __init__(self) -> None:
        self._sessions: dict[str, VisibleSession] = {}
        self._start_lock = asyncio.Lock()
        self._playwright: Any = None

    def _profile(self, conversation_id: str, channel: str | None) -> Path:
        if not conversation_id or len(conversation_id) > 256:
            raise ValueError("无效对话 ID")
        digest = hashlib.sha256(conversation_id.encode()).hexdigest()
        profile_group = (
            "cdp-profiles" if channel == "cdp" else
            "chrome-profiles" if channel == "chrome" else "profiles"
        )
        root = (data_root() / "visible-browser" / profile_group).resolve()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        profile = root / digest
        profile.mkdir(mode=0o700, exist_ok=True)
        return profile

    async def _start_cdp(self, conversation_id: str) -> VisibleSession:
        profile = self._profile(conversation_id, "cdp")
        port = _loopback_port()
        process = await asyncio.create_subprocess_exec(
            str(_chrome_executable()),
            f"--user-data-dir={profile}",
            "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={port}",
            "--no-first-run",
            "--no-default-browser-check",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        ready: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        stderr_task = asyncio.create_task(_read_cdp_endpoint(process, port, ready))
        browser = None
        try:
            endpoint = await asyncio.wait_for(ready, timeout=20)
            browser = await self._playwright.chromium.connect_over_cdp(
                endpoint, no_defaults=True, timeout=15_000,
            )
            if not browser.contexts:
                raise RuntimeError("Chrome CDP 未返回默认浏览器会话")
            context = browser.contexts[0]
            pages = list(context.pages)
            if not pages:
                pages = [await context.new_page()]
            return VisibleSession(
                context=context, backend="cdp", browser=browser, process=process,
                stderr_task=stderr_task, pages=pages, active=len(pages) - 1,
            )
        except BaseException:
            if browser is not None:
                with contextlib.suppress(Exception):
                    await browser.close()
            await _stop_managed_chrome(process, stderr_task)
            raise

    async def start(self, conversation_id: str) -> VisibleSession:
        existing = self._sessions.get(conversation_id)
        if existing is not None and not existing.closed:
            return existing
        async with self._start_lock:
            existing = self._sessions.get(conversation_id)
            if existing is not None and not existing.closed:
                return existing
            from playwright.async_api import async_playwright

            backend = _browser_backend()
            if self._playwright is None:
                self._playwright = await async_playwright().start()
            if backend == "cdp":
                session = await self._start_cdp(conversation_id)
            else:
                channel = _browser_channel()
                context = await self._playwright.chromium.launch_persistent_context(
                    str(self._profile(conversation_id, channel)),
                    channel=channel,
                    headless=False,
                    chromium_sandbox=True,
                    accept_downloads=False,
                )
                pages = list(context.pages)
                if not pages:
                    pages = [await context.new_page()]
                session = VisibleSession(context=context, pages=pages, active=len(pages) - 1)
            session.context.on("close", lambda: self._on_context_closed(conversation_id, session))
            if session.browser is not None:
                session.browser.on("disconnected", lambda: self._on_context_closed(conversation_id, session))
            self._sessions[conversation_id] = session
            return session

    def _on_context_closed(self, conversation_id: str, session: VisibleSession) -> None:
        if session.closed:
            return
        session.closed = True
        if self._sessions.get(conversation_id) is session:
            self._sessions.pop(conversation_id, None)
        if session.backend == "cdp" and not session.stopping:
            # A user-closed Chrome may still be flushing its profile.
            asyncio.create_task(_stop_managed_chrome(session.process, session.stderr_task, grace_period=3))

    @staticmethod
    def _sync_pages(session: VisibleSession) -> None:
        pages = [page for page in session.pages if not page.is_closed()]
        for page in session.context.pages:
            if not page.is_closed() and page not in pages:
                pages.append(page)
        session.pages = pages
        session.active = min(session.active, max(0, len(pages) - 1))

    def status(self, conversation_id: str) -> dict[str, Any]:
        session = self._sessions.get(conversation_id)
        if session is None or session.closed:
            return {"open": False, "owner": None, "tabs": []}
        self._sync_pages(session)
        tabs = [
            {"id": index, "url": "" if session.owner == "human" else page.url}
            for index, page in enumerate(session.pages)
            if not page.is_closed()
        ]
        return {"open": True, "owner": session.owner, "active": session.active,
                "backend": session.backend,
                "tabs": tabs, "epoch": session.epoch}

    def _agent_session(self, conversation_id: str) -> VisibleSession:
        session = self._sessions.get(conversation_id)
        if session is None or session.closed:
            raise ValueError("请先在对话栏开启可见浏览器")
        if session.owner != "agent":
            raise PermissionError("用户正在操作浏览器，请等待明确交还")
        return session

    def observation_id(self, conversation_id: str) -> str:
        return self._agent_session(conversation_id).last_observation_id

    def observation(self, conversation_id: str) -> tuple[str, str]:
        session = self._agent_session(conversation_id)
        if session.needs_observe:
            raise ValueError("请先重新观察当前页面")
        return session.last_observation_id, session.last_observed_url

    async def takeover(self, conversation_id: str) -> dict[str, Any]:
        session = self._sessions.get(conversation_id)
        if session is None or session.closed:
            raise ValueError("浏览器尚未打开")
        session.owner = "human"
        session.epoch += 1
        session.needs_observe = True
        # Mark human ownership before waiting; queued Agent actions fail their
        # second ownership check. Already running Playwright calls drain here.
        async with session.lock:
            return self.status(conversation_id)

    async def return_to_agent(self, conversation_id: str) -> dict[str, Any]:
        session = self._sessions.get(conversation_id)
        if session is None or session.closed:
            raise ValueError("浏览器尚未打开")
        async with session.lock:
            session.owner = "agent"
            session.epoch += 1
            session.needs_observe = True
            return self.status(conversation_id)

    async def close(self, conversation_id: str) -> None:
        session = self._sessions.get(conversation_id)
        if session is None or session.closed:
            return
        session.owner = "human"
        session.epoch += 1
        session.stopping = True
        async with session.lock:
            self._sessions.pop(conversation_id, None)
            try:
                if session.browser is not None:
                    # Disconnecting Playwright does not gracefully exit a CDP-attached
                    # Chrome. Ask Chrome to close first so it flushes its profile.
                    try:
                        cdp = await session.browser.new_browser_cdp_session()
                        await cdp.send("Browser.close")
                    except Exception:
                        pass
                    if session.process is not None:
                        with contextlib.suppress(asyncio.TimeoutError):
                            await asyncio.wait_for(session.process.wait(), timeout=8)
                    with contextlib.suppress(Exception):
                        await session.browser.close()
                else:
                    await session.context.close()
            finally:
                await _stop_managed_chrome(session.process, session.stderr_task)
                session.closed = True

    async def close_all(self) -> None:
        for conversation_id in list(self._sessions):
            await self.close(conversation_id)
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def act(
        self,
        conversation_id: str,
        action: str,
        *,
        url: str = "",
        selector: str = "",
        text: str = "",
        script: str = "",
        tab_id: int = -1,
        delta_y: int = 0,
    ) -> dict[str, Any]:
        session = self._agent_session(conversation_id)
        async with session.lock:
            if session.owner != "agent":
                raise PermissionError("用户正在操作浏览器，请等待明确交还")
            if action in {"click", "fill", "evaluate"}:
                if session.needs_observe:
                    raise PermissionError("页面状态可能已变化，请先 observe 再操作")
                from tlb_agent.tools.browser_workflow import browser_workflow_store

                if browser_workflow_store().read(conversation_id)["pending_action"]:
                    raise PermissionError("存在结果未知的外部动作；请先重新观察并核对，不能继续点击、填写或执行脚本")
            self._sync_pages(session)
            if not session.pages:
                session.pages = [await session.context.new_page()]
                session.active = 0
            if tab_id >= 0:
                if tab_id >= len(session.pages):
                    raise ValueError("标签页编号不存在，请重新观察")
                session.active = tab_id
            else:
                session.active = min(session.active, len(session.pages) - 1)
            page = session.pages[session.active]
            wait_until = "commit" if session.backend == "cdp" else "domcontentloaded"
            if action == "tab_new":
                page = await session.context.new_page()
                session.pages.append(page)
                session.active = len(session.pages) - 1
                if url:
                    await page.goto(_http_url(url), wait_until=wait_until, timeout=30_000)
            elif action == "open":
                await page.goto(_http_url(url), wait_until=wait_until, timeout=30_000)
            elif action == "observe":
                content = await page.locator("body").inner_text(timeout=10_000)
                session.needs_observe = False
                session.last_observation_id = uuid.uuid4().hex
                session.last_observed_url = page.url
                return {"tab_id": session.active, "url": page.url, "title": await page.title(),
                        "content": content[:16_000], "truncated": len(content) > 16_000}
            elif action == "click":
                if not selector:
                    raise ValueError("click 需要 selector")
                await page.locator(selector).first.click(timeout=10_000)
            elif action == "fill":
                if not selector:
                    raise ValueError("fill 需要 selector")
                await page.locator(selector).first.fill(text, timeout=10_000)
            elif action == "scroll":
                await page.mouse.wheel(0, max(-3000, min(3000, delta_y)))
            elif action == "evaluate":
                if not script or len(script) > 16_000:
                    raise ValueError("JavaScript 须为 1–16000 字符")
                value = await asyncio.wait_for(page.evaluate(script), timeout=20)
                rendered = json.dumps(value, ensure_ascii=False, default=str)
                return {"tab_id": session.active, "url": page.url, "result": rendered[:16_000],
                        "truncated": len(rendered) > 16_000}
            elif action == "back":
                await page.go_back(wait_until=wait_until, timeout=15_000)
            elif action == "forward":
                await page.go_forward(wait_until=wait_until, timeout=15_000)
            elif action == "reload":
                await page.reload(wait_until=wait_until, timeout=15_000)
            elif action != "tab_select":
                raise ValueError(f"不支持的动作: {action}")
            if action in {"open", "tab_new", "tab_select", "back", "forward", "reload"}:
                session.needs_observe = True
            previous_count = len(session.pages)
            self._sync_pages(session)
            if action == "click" and len(session.pages) > previous_count:
                session.active = len(session.pages) - 1
                page = session.pages[session.active]
            await page.bring_to_front()
            return {"tab_id": session.active, "url": page.url, "title": await page.title(),
                    "action": action, "ok": True,
                    "tabs": [{"id": i, "url": tab.url} for i, tab in enumerate(session.pages)]}


visible_browser_manager = VisibleBrowserManager()


def build_visible_browser_tools(conversation_id: str) -> list[Any]:
    @tool
    async def visible_browser(
        action: Literal["open", "observe", "click", "fill", "scroll", "evaluate", "tab_new", "tab_select", "back", "forward", "reload"],
        url: str = "", selector: str = "", text: str = "", script: str = "",
        tab_id: int = -1, delta_y: int = 0, purpose: str = "",
    ) -> str:
        """操作当前对话的可见 Chromium。每次只执行一个动作。purpose 用简短中文说明本步意图（如“打开订单页”“点击搜索按钮”），不要包含密码或输入值。先 observe 获取页面，再 click/fill；evaluate 可执行页面 JavaScript。用户接管时工具会拒绝。不要读取密码、验证码、Cookie 或令牌；不要提交订单、付款、发消息或删除数据。"""
        try:
            return json.dumps(await visible_browser_manager.act(
                conversation_id, action, url=url, selector=selector, text=text,
                script=script, tab_id=tab_id, delta_y=delta_y,
            ), ensure_ascii=False)
        except (ValueError, PermissionError) as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    return [visible_browser]
