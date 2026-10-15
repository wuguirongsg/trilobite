"""Conversation-scoped, visible Playwright browser (experimental)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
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
    """Prefer the installed Chrome on macOS without touching its user profile."""
    configured = os.environ.get("TLB_VISIBLE_BROWSER_CHANNEL", "").strip().lower()
    if configured == "chrome":
        return "chrome"
    if configured == "bundled":
        return None
    if configured:
        raise ValueError("TLB_VISIBLE_BROWSER_CHANNEL 只支持 chrome 或 bundled")
    return "chrome" if sys.platform == "darwin" else None


@dataclass
class VisibleSession:
    context: Any
    pages: list[Any] = field(default_factory=list)
    active: int = 0
    owner: Literal["agent", "human"] = "agent"
    epoch: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False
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
        profile_group = "chrome-profiles" if channel == "chrome" else "profiles"
        root = (data_root() / "visible-browser" / profile_group).resolve()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        profile = root / digest
        profile.mkdir(mode=0o700, exist_ok=True)
        return profile

    async def start(self, conversation_id: str) -> VisibleSession:
        existing = self._sessions.get(conversation_id)
        if existing is not None and not existing.closed:
            return existing
        async with self._start_lock:
            existing = self._sessions.get(conversation_id)
            if existing is not None and not existing.closed:
                return existing
            from playwright.async_api import async_playwright

            channel = _browser_channel()
            if self._playwright is None:
                self._playwright = await async_playwright().start()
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
            context.on("close", lambda: self._on_context_closed(conversation_id, session))
            self._sessions[conversation_id] = session
            return session

    def _on_context_closed(self, conversation_id: str, session: VisibleSession) -> None:
        session.closed = True
        if self._sessions.get(conversation_id) is session:
            self._sessions.pop(conversation_id, None)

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
        async with session.lock:
            self._sessions.pop(conversation_id, None)
            await session.context.close()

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
            if action == "tab_new":
                page = await session.context.new_page()
                session.pages.append(page)
                session.active = len(session.pages) - 1
                if url:
                    await page.goto(_http_url(url), wait_until="domcontentloaded", timeout=30_000)
            elif action == "open":
                await page.goto(_http_url(url), wait_until="domcontentloaded", timeout=30_000)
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
                await page.go_back(wait_until="domcontentloaded", timeout=15_000)
            elif action == "forward":
                await page.go_forward(wait_until="domcontentloaded", timeout=15_000)
            elif action == "reload":
                await page.reload(wait_until="domcontentloaded", timeout=15_000)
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
