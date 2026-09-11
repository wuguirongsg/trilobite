"""网页爬取工具：静态 → StealthyFetcher 三级降级策略。"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from langchain_core.tools import tool

# 被反爬拦截时自动升级到隐身模式
_FALLBACK_STATUS = {403, 429, 503}

# JS 混淆特征：命中任一则说明内容未渲染，需要 headless 浏览器
_OBFUSCATION_PATTERNS = [
    r"0x[0-9a-f]{2},0x[0-9a-f]{2},0x[0-9a-f]{2}",   # hex 数组（如 CSDN 反爬）
    r"eval\s*\(\s*\(",                                  # eval(( 双层调用
    r"window\.onload\s*=\s*setTimeout",                 # onload 延迟执行
    r"\\x[0-9a-f]{2}\\x[0-9a-f]{2}\\x[0-9a-f]{2}",   # \x 转义序列堆叠
]

# 需要强制走 StealthyFetcher 的域名（UA 检测严格或依赖 JS 渲染）
_STEALTH_DOMAINS = frozenset({
    "mp.weixin.qq.com",   # 微信公众号：UA 检测 + 需要完整渲染
    "www.toutiao.com",    # 今日头条：React SPA，内容全靠 JS 渲染
})


def _is_obfuscated(text: str) -> bool:
    """检测 HTML 或提取文本中是否有 JS 混淆特征（内容需 JS 渲染）。"""
    sample = text[:51200]
    return any(re.search(p, sample, re.IGNORECASE) for p in _OBFUSCATION_PATTERNS)


def _preprocess_html(html: str) -> str:
    """将 img 的懒加载 data-src 提升为 src，确保图片被下游正确提取。"""
    def _fix(m: re.Match) -> str:
        tag = m.group(0)
        # 已有真实 src（http/https/data:）则不需要替换
        if re.search(r'\bsrc\s*=\s*["\'](?:https?://|data:)', tag, re.IGNORECASE):
            return tag
        for lazy in ("data-src", "data-lazysrc", "data-original", "data-actualsrc"):
            new_tag = re.sub(rf'\b{lazy}\s*=', 'src=', tag, count=1, flags=re.IGNORECASE)
            if new_tag != tag:
                return new_tag
        return tag

    return re.sub(r'<img\b[^>]{0,2000}>', _fix, html, flags=re.IGNORECASE | re.DOTALL)


@tool
def fetch_webpage(url: str, use_stealth: bool = False) -> str:
    """抓取网页正文并转换为 Markdown（仅供 LangChain tool 调用）。"""
    try:
        _, md = _fetch_with_stealth(url) if use_stealth else _fetch_with_scrapling(url)
        return md
    except Exception as e:
        return f"ERROR: {e}"


def fetch_page_excerpt(url: str, max_chars: int = 800) -> tuple[str, str]:
    """Fetch a page and return a short excerpt for world observation."""
    title, markdown = _fetch_with_scrapling(url)
    text = (markdown or "").strip()
    return (title or "").strip(), text[: max(80, int(max_chars))]


def _extract_title_and_markdown(page) -> tuple[str, str]:
    """优先用 trafilatura 提取正文（剔除导航/广告/评论/推荐），失败回退整页转换。"""
    # 预处理：修复懒加载图片属性
    full_html = _preprocess_html(page.html_content)

    title, markdown = _extract_with_trafilatura(full_html)
    if markdown:
        if not title:
            title = _title_from_dom(page)
        return title, markdown

    return _extract_fallback(page, full_html)


def _extract_weixin(page) -> tuple[str, str]:
    """微信公众号文章专用提取器：保留标题、图片、表格等完整结构。"""
    from markdownify import markdownify

    # 标题：按优先级依次尝试
    title = ""
    for sel in ("#activity-name", "h1", "title"):
        el = page.find(sel)
        if el and el.text.strip():
            title = el.text.strip()
            break

    # 正文区域：优先 #js_content，回退 body
    content_el = page.find("#js_content") or page.find("body")
    raw_html = content_el.html_content if content_el else page.html_content

    # 修复懒加载图片后转 Markdown（保留全部结构，不做启发式过滤）
    processed_html = _preprocess_html(raw_html)
    markdown = markdownify(
        processed_html,
        strip=["script", "style"],
        heading_style="ATX",
        bullets="-",
    ).strip()

    return title, markdown


def _extract_with_trafilatura(html: str) -> tuple[str, str]:
    import trafilatura

    markdown = trafilatura.extract(
        html,
        output_format="markdown",
        include_links=True,
        include_images=True,
        include_comments=False,
        include_tables=True,
    )
    if not markdown:
        return "", ""

    meta = trafilatura.extract_metadata(html)
    title = (meta.title or "").strip() if meta and meta.title else ""
    markdown = _strip_leading_title(markdown.strip(), title)
    return title, markdown


def _strip_leading_title(markdown: str, title: str) -> str:
    """剥离正文首行与标题重复的 H1，避免编辑器标题栏与正文重复。"""
    if not title:
        return markdown
    lines = markdown.split("\n", 1)
    first = lines[0].strip()
    if first == f"# {title}":
        return lines[1].lstrip("\n") if len(lines) > 1 else ""
    return markdown


def _title_from_dom(page) -> str:
    title_el = page.find("h1") or page.find("title")
    return title_el.text.strip() if title_el else ""


def _extract_fallback(page, preprocessed_html: str | None = None) -> tuple[str, str]:
    from markdownify import markdownify

    title = _title_from_dom(page)
    body = (
        page.find("article")
        or page.find("main")
        or page.find("body")
    )
    # 优先用预处理过的 HTML（已修复懒加载图片）
    if preprocessed_html and body:
        # 从预处理 HTML 中用 body 的 html 替代
        raw = body.html_content
        html = _preprocess_html(raw)
    else:
        html = preprocessed_html or (body.html_content if body else page.html_content)

    markdown = markdownify(html, strip=["script", "style"]).strip()
    return title, markdown


def _fetch_with_scrapling(url: str) -> tuple[str, str]:
    from scrapling import Fetcher

    # 特定域名直接走 headless 浏览器
    if urlparse(url).netloc in _STEALTH_DOMAINS:
        return _fetch_with_stealth(url)

    page = Fetcher().get(url)
    if page.status in _FALLBACK_STATUS:
        return _fetch_with_stealth(url)
    # 先检测原始 HTML——混淆代码必定在 HTML 里
    if _is_obfuscated(page.html_content):
        return _fetch_with_stealth(url)
    title, markdown = _extract_title_and_markdown(page)
    # 内容过短说明页面依赖 JS 渲染（SPA 空壳），自动升级 headless 浏览器
    if len(markdown.strip()) < 200:
        return _fetch_with_stealth(url)
    return title, markdown


def _fetch_toutiao(url: str) -> tuple[str, str]:
    """今日头条专用：StealthyFetcher 被反爬检测，改用 Playwright Chromium + webdriver 隐藏。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
        )
        ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_timeout(4_000)
            title = page.title().split(" - ")[0].strip()
            html = page.content()
        finally:
            browser.close()

    extracted_title, markdown = _extract_with_trafilatura(_preprocess_html(html))
    if not markdown:
        from markdownify import markdownify
        markdown = markdownify(_preprocess_html(html), strip=["script", "style"]).strip()
    return extracted_title or title, markdown


def _fetch_with_stealth(url: str) -> tuple[str, str]:
    from scrapling.fetchers import StealthyFetcher

    netloc = urlparse(url).netloc

    # 今日头条：StealthyFetcher 被反爬检测，改用原生 Playwright
    if netloc == "www.toutiao.com":
        return _fetch_toutiao(url)

    page = StealthyFetcher.fetch(url, headless=True, network_idle=True)

    # 微信文章用专用提取器（保留完整结构）
    if netloc in _STEALTH_DOMAINS:
        return _extract_weixin(page)
    return _extract_title_and_markdown(page)
