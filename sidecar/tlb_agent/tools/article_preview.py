"""从原文页读取资讯卡需要的公开元信息（配图与发布时间）。"""

from __future__ import annotations

import ipaddress
import json
import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import requests
from langchain_core.tools import tool

_MAX_URLS = 6
_MAX_HTML_BYTES = 256 * 1024
_META_KEYS = {
    "og:title": "title",
    "og:image": "image_url",
    "twitter:image": "image_url",
    "og:site_name": "site_name",
    "article:published_time": "published_at",
    "datepublished": "published_at",
    "pubdate": "published_at",
}


def _public_url(value: str) -> str:
    if not isinstance(value, str) or not value or re.search(r"\s", value):
        return ""
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
            return ""
        if host == "localhost" or host.endswith((".local", ".localhost", ".internal")) or "." not in host:
            return ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None:
            return ""
        parsed.port  # Invalid ports raise ValueError.
    except ValueError:
        return ""
    return value


class _PreviewParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "meta":
            return
        item = dict(attrs)
        key = (item.get("property") or item.get("name") or "").lower()
        field = _META_KEYS.get(key)
        value = (item.get("content") or "").strip()
        if field and value and field not in self.meta:
            self.meta[field] = value[:2000]


def _fetch_one(url: str) -> dict[str, str]:
    original = _public_url(url)
    if not original:
        return {"url": str(url)[:200], "error": "只接受公开的 http/https 原文地址"}
    current = original
    try:
        for _ in range(4):
            response = requests.get(
                current,
                headers={"User-Agent": "Trilobite/0.4", "Accept": "text/html"},
                timeout=(3, 7),
                allow_redirects=False,
                stream=True,
            )
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("Location", "")
                    next_url = _public_url(urljoin(current, location)) if location else ""
                    if not next_url:
                        return {"url": original, "error": "跳转地址无效"}
                    current = next_url
                    continue
                response.raise_for_status()
                if "html" not in response.headers.get("Content-Type", "").lower():
                    return {"url": original, "error": "原文不是 HTML 页面"}
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_content(chunk_size=8192):
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= _MAX_HTML_BYTES:
                        break
                parser = _PreviewParser()
                parser.feed(b"".join(chunks)[:_MAX_HTML_BYTES].decode(response.encoding or "utf-8", errors="replace"))
                meta = parser.meta
                image = _public_url(urljoin(current, meta.get("image_url", ""))) if meta.get("image_url") else ""
                return {
                    "url": original,
                    "resolved_url": current,
                    "title": meta.get("title", ""),
                    "site_name": meta.get("site_name", ""),
                    "published_at": meta.get("published_at", ""),
                    "image_url": image,
                }
            finally:
                response.close()
    except requests.RequestException as exc:
        return {"url": original, "error": type(exc).__name__}
    return {"url": original, "error": "跳转次数过多"}


@tool
def fetch_article_previews(urls: list[str]) -> str:
    """批量读取已检索新闻原文页的配图和发布时间（最多 6 个 URL）。

    只返回原文页面公开声明的 og:image / article:published_time 等元信息；
    若没有就返回空字段，不能凭空编造图片、时间或原文链接。
    """
    if not isinstance(urls, list) or not urls or len(urls) > _MAX_URLS:
        return json.dumps({"error": f"urls 需要 1～{_MAX_URLS} 个地址"}, ensure_ascii=False)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_fetch_one, urls))
    return json.dumps({"items": results}, ensure_ascii=False)
