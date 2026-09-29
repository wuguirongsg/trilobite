"""Playwright 浏览器自动化工具。

playwright_browse:    导航到页面并返回内容（只读，无需授权）。
playwright_interact:  交互操作（click / fill / evaluate，需用户授权）。
"""
from __future__ import annotations

from langchain_core.tools import tool


def _run_playwright(actions: list[dict], url: str, wait_for_selector: str = "") -> str:
    """在同步 Playwright 上下文中执行操作序列，返回最终结果文本。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        )
        page = ctx.new_page()
        results: list[str] = []
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if wait_for_selector:
                page.wait_for_selector(wait_for_selector, timeout=10_000)

            for act in actions:
                kind = act.get("type", "get_content")
                if kind == "get_content":
                    # 用 innerText 提取可读文本
                    text = page.inner_text("body")
                    if len(text) > 20_000:
                        text = text[:20_000] + "\n...[已截断]"
                    results.append(text)
                elif kind == "click":
                    sel = act.get("selector", "")
                    page.click(sel, timeout=10_000)
                    page.wait_for_load_state("domcontentloaded")
                    results.append(f"已点击: {sel}")
                elif kind == "fill":
                    sel = act.get("selector", "")
                    text_val = act.get("text", "")
                    page.fill(sel, text_val)
                    results.append(f"已填写 {sel}: {text_val!r}")
                elif kind == "evaluate":
                    script = act.get("script", "")
                    result = page.evaluate(script)
                    results.append(f"JS 执行结果: {result}")
                elif kind == "screenshot":
                    # 返回 data URI（LLM 通常无法直接显示，作为调试信息）
                    png = page.screenshot(full_page=True)
                    results.append(f"截图大小: {len(png)} 字节（base64 不展示）")
        finally:
            browser.close()

        return "\n\n".join(results) if results else "(无内容)"


@tool
def playwright_browse(url: str, wait_for_selector: str = "") -> str:
    """使用 Playwright 浏览器打开页面并提取文本内容（无需授权，只读操作）。

    url:               目标网页 URL
    wait_for_selector: 等待该 CSS 选择器出现后再提取内容（可选，如 "#main-content"）

    适合 JavaScript 渲染的 SPA 页面，或 fetch_webpage 无法获取内容时的备选方案。
    """
    try:
        return _run_playwright([{"type": "get_content"}], url, wait_for_selector)
    except Exception as e:
        return f"Playwright 获取失败: {e}"


@tool
def playwright_interact(
    url: str,
    actions: list[dict],
    wait_for_selector: str = "",
    purpose: str = "",
) -> str:
    """使用 Playwright 对页面进行交互操作（需用户授权）。

    url:     目标网页 URL
    actions: 操作序列，每个操作为 dict，支持以下类型：
             - {"type": "get_content"}               获取页面文本
             - {"type": "click", "selector": "..."}  点击元素
             - {"type": "fill", "selector": "...", "text": "..."}  填写输入框
             - {"type": "evaluate", "script": "..."}  执行 JavaScript
    wait_for_selector: 初始化等待的 CSS 选择器（可选）
    purpose: 一句话说明本次交互的目的（仅用于前端卡片展示，不影响执行）

    适合需要登录、点击、填写表单等交互场景。调用前需用户授权。
    """
    try:
        return _run_playwright(actions, url, wait_for_selector)
    except Exception as e:
        return f"Playwright 交互失败: {e}"
