"""搜索工具集合。

通用搜索：
  web_search       — 多引擎统一接口，按 settings 自动路由

垂直搜索（均免费，按需使用）：
  search_arxiv     — arXiv 学术论文
  search_github    — GitHub 代码仓库
  search_wikipedia — 维基百科词条（中英文自动切换）

## web_search 引擎路由优先级

  Tavily（配 key）> Serper（配 key）> Google CSE（配 key + CSE_ID）
  > Bing（配 key）> Baidu（scrapling 抓取，中文友好）> DuckDuckGo（免费兜底）

所有 key 由 Rust sidecar.rs spawn 时从 Keychain 读取后注入 env。
"""

from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from typing import Any

import requests
from langchain_core.tools import tool

_UA = "InkNote/0.1 (research assistant; https://github.com/inknode)"


def _settings():
    from inknote_agent.core.settings import AgentSettings
    return AgentSettings()


# ── 通用结果格式 ──────────────────────────────────────────────────────────────

def _fmt(results: list[dict]) -> str:
    """将 [{title, snippet, url}] 格式化为易读文本。"""
    if not results:
        return "没有找到结果。"
    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. **{r.get('title', '(无标题)')}**")
        if r.get("snippet"):
            lines.append(f"   {r['snippet']}")
        if r.get("url"):
            lines.append(f"   {r['url']}")
    return "\n".join(lines)


# ── web_search backends ───────────────────────────────────────────────────────

def _search_baidu(query: str, max_results: int) -> list[dict]:
    """用 scrapling 抓取百度搜索结果（无官方 API，降级抓取）。"""
    try:
        from scrapling import Fetcher
        import urllib.parse

        url = f"https://www.baidu.com/s?wd={urllib.parse.quote(query)}&rn={max_results}"
        page = Fetcher().get(
            url,
            headers={"Accept-Language": "zh-CN,zh;q=0.9"},
        )
        results = []
        for item in page.find_all("div", {"class": lambda c: c and "result" in c.split()})[:max_results]:
            title_el = item.find("h3")
            if not title_el:
                continue
            link_el = title_el.find("a")
            if not link_el:
                continue
            title = link_el.text.strip()
            href = link_el.get("href", "")
            # 摘要文字
            snippet_el = item.find("div", {"class": lambda c: c and any(x in (c or "") for x in ["c-abstract", "content-right"])})
            snippet = snippet_el.text.strip() if snippet_el else ""
            results.append({"title": title, "snippet": snippet[:200], "url": href})
        return results
    except Exception:
        return []


def _search_duckduckgo(query: str, max_results: int) -> list[dict]:
    from ddgs import DDGS
    with DDGS() as client:
        raw = client.text(query, max_results=max_results)
    return [{"title": r.get("title", ""), "snippet": r.get("body", ""), "url": r.get("href", "")} for r in raw]


def _search_tavily(query: str, max_results: int, api_key: str) -> list[dict]:
    from tavily import TavilyClient
    client = TavilyClient(api_key=api_key)
    resp = client.search(query, max_results=max_results)
    return [
        {"title": r.get("title", ""), "snippet": r.get("content", ""), "url": r.get("url", "")}
        for r in resp.get("results", [])
    ]


def _search_serper(query: str, max_results: int, api_key: str) -> list[dict]:
    resp = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "num": max_results},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return [
        {"title": r.get("title", ""), "snippet": r.get("snippet", ""), "url": r.get("link", "")}
        for r in data.get("organic", [])
    ]


def _search_bing(query: str, max_results: int, api_key: str) -> list[dict]:
    resp = requests.get(
        "https://api.bing.microsoft.com/v7.0/search",
        headers={"Ocp-Apim-Subscription-Key": api_key},
        params={"q": query, "count": max_results, "mkt": "zh-CN"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return [
        {"title": r.get("name", ""), "snippet": r.get("snippet", ""), "url": r.get("url", "")}
        for r in data.get("webPages", {}).get("value", [])
    ]


def _search_google(query: str, max_results: int, api_key: str, cse_id: str) -> list[dict]:
    resp = requests.get(
        "https://www.googleapis.com/customsearch/v1",
        params={"key": api_key, "cx": cse_id, "q": query, "num": min(max_results, 10)},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return [
        {"title": r.get("title", ""), "snippet": r.get("snippet", ""), "url": r.get("link", "")}
        for r in data.get("items", [])
    ]


def _do_web_search(query: str, max_results: int) -> list[dict]:
    """按优先级路由到可用引擎。

    Tavily > Serper > Google CSE > Bing > Baidu（中文友好）> DuckDuckGo（兜底）
    """
    s = _settings()
    if s.inknote_tavily_api_key:
        return _search_tavily(query, max_results, s.inknote_tavily_api_key)
    if s.inknote_serper_api_key:
        return _search_serper(query, max_results, s.inknote_serper_api_key)
    if s.inknote_google_api_key and s.inknote_google_cse_id:
        return _search_google(query, max_results, s.inknote_google_api_key, s.inknote_google_cse_id)
    if s.inknote_bing_api_key:
        return _search_bing(query, max_results, s.inknote_bing_api_key)
    # 百度抓取（中文查询时结果质量好于 DuckDuckGo）
    baidu = _search_baidu(query, max_results)
    if baidu:
        return baidu
    return _search_duckduckgo(query, max_results)


@tool
def web_search(query: str, max_results: int = 8) -> str:
    """搜索网络内容，返回标题+摘要+链接列表。

    query: 搜索关键词或问题（支持中英文）
    max_results: 最多返回结果数（默认 8）

    自动选择最优可用引擎（Tavily > Serper > Google > Bing > DuckDuckGo）。
    获得链接后，用 fetch_webpage 深入阅读原文。
    """
    try:
        results = _do_web_search(query, max_results)
        return _fmt(results)
    except Exception as e:
        return f"搜索失败: {e}"


# ── search_arxiv ──────────────────────────────────────────────────────────────

@tool
def search_arxiv(query: str, max_results: int = 5) -> str:
    """搜索 arXiv 学术预印本论文库。

    query: 搜索关键词（英文效果更好）
    max_results: 最多返回结果数（默认 5）

    返回论文标题、作者、摘要和 PDF 链接，适合查找研究论文/技术报告。
    """
    try:
        params = {
            "search_query": f"all:{query}",
            "start": 0,
            "max_results": max_results,
            "sortBy": "relevance",
        }
        headers = {"User-Agent": _UA}
        resp = None
        for wait in [0, 10, 20]:
            if wait:
                time.sleep(wait)
            resp = requests.get(
                "https://export.arxiv.org/api/query",
                params=params,
                headers=headers,
                timeout=30,
            )
            if resp.status_code != 429:
                break
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entries = root.findall("atom:entry", ns)
        if not entries:
            return "没有找到相关论文。"
        parts = []
        for e in entries:
            title = (e.findtext("atom:title", "", ns) or "").strip().replace("\n", " ")
            authors = [a.findtext("atom:name", "", ns) for a in e.findall("atom:author", ns)]
            summary = (e.findtext("atom:summary", "", ns) or "").strip().replace("\n", " ")[:300]
            link = next(
                (lk.get("href", "") for lk in e.findall("atom:link", ns) if lk.get("title") == "pdf"),
                e.findtext("atom:id", "", ns) or "",
            )
            parts.append(f"**{title}**\n作者: {', '.join(authors[:3])}\n摘要: {summary}...\n{link}")
        return "\n\n---\n\n".join(parts)
    except Exception as e:
        return f"arXiv 搜索失败: {e}"


# ── search_github ─────────────────────────────────────────────────────────────

@tool
def search_github(query: str, max_results: int = 6, language: str = "") -> str:
    """搜索 GitHub 代码仓库。

    query: 搜索关键词
    max_results: 最多返回仓库数（默认 6）
    language: 限定编程语言，如 'Python'/'Rust'/'TypeScript'（空=不限）

    配置 INKNOTE_GITHUB_TOKEN 可提升速率限制（从 60→5000 req/h）。
    """
    try:
        s = _settings()
        headers: dict[str, str] = {"Accept": "application/vnd.github+json"}
        if s.inknote_github_token:
            headers["Authorization"] = f"Bearer {s.inknote_github_token}"

        q = query
        if language:
            q += f" language:{language}"

        resp = requests.get(
            "https://api.github.com/search/repositories",
            headers=headers,
            params={"q": q, "sort": "stars", "order": "desc", "per_page": max_results},
            timeout=15,
        )
        resp.raise_for_status()
        items = resp.json().get("items", [])
        if not items:
            return "没有找到相关仓库。"
        parts = []
        for r in items:
            desc = (r.get("description") or "（无描述）")[:120]
            parts.append(
                f"**{r['full_name']}** ⭐{r.get('stargazers_count', 0)}\n"
                f"语言: {r.get('language') or '—'} | {desc}\n"
                f"{r.get('html_url', '')}"
            )
        return "\n\n".join(parts)
    except Exception as e:
        return f"GitHub 搜索失败: {e}"


# ── search_wikipedia ──────────────────────────────────────────────────────────

@tool
def search_wikipedia(query: str, lang: str = "zh") -> str:
    """搜索维基百科词条并返回摘要内容。

    query: 搜索词
    lang: 语言版本，'zh'（中文，默认）或 'en'（英文）

    先搜索匹配词条，再返回最相关词条的摘要（约 1000 字以内）。
    """
    try:
        base = f"https://{lang}.wikipedia.org/w/api.php"

        headers = {"User-Agent": _UA}

        # 搜索词条
        search_resp = requests.get(
            base,
            params={"action": "query", "list": "search", "srsearch": query, "srlimit": 3, "format": "json"},
            headers=headers,
            timeout=15,
        )
        search_resp.raise_for_status()
        hits = search_resp.json().get("query", {}).get("search", [])
        if not hits:
            # 中文找不到时自动重试英文
            if lang == "zh":
                return search_wikipedia.invoke({"query": query, "lang": "en"})
            return "没有找到相关词条。"

        title = hits[0]["title"]

        # 读取词条摘要
        extract_resp = requests.get(
            base,
            params={
                "action": "query",
                "prop": "extracts",
                "exintro": True,
                "explaintext": True,
                "titles": title,
                "format": "json",
            },
            headers=headers,
            timeout=15,
        )
        extract_resp.raise_for_status()
        pages = extract_resp.json().get("query", {}).get("pages", {})
        page = next(iter(pages.values()))
        extract = (page.get("extract") or "（无摘要）").strip()
        if len(extract) > 2000:
            extract = extract[:2000] + "…"
        url = f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"
        return f"**{title}**\n{url}\n\n{extract}"
    except Exception as e:
        return f"Wikipedia 搜索失败: {e}"
