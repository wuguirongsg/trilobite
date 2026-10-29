"""Bounded adapters over the existing public web readers, for query workers only.

These reuse the readers' transport/redirect behavior, including their existing
DNS precheck limitation; they are not a network sandbox. No browser interaction
tool or caller-provided script is exposed.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from urllib.parse import urlsplit

MAX_CONTENT_BYTES = 9000


def _clip(text: str, budget: int = MAX_CONTENT_BYTES) -> tuple[str, bool]:
    # Count the escaped JSON representation, not only the raw text bytes.
    if len(json.dumps(text, ensure_ascii=False).encode("utf-8")) <= budget:
        return text, False
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if len(json.dumps(text[:mid], ensure_ascii=False).encode("utf-8")) <= budget:
            low = mid
        else:
            high = mid - 1
    return text[:low], True


def read_web(name: str, args: dict) -> dict:
    from tlb_agent.tools.datasource import _reject_unsafe_url

    url = args["url"].strip()
    try:
        parsed = urlsplit(url)
        # Do not accept credentials or non-web schemes, including file://.
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError("invalid_public_url")
        parsed.port  # Reject malformed ports before handing off to a reader.
        reason = _reject_unsafe_url(url)
    except ValueError as error:
        raise ValueError("invalid_public_url") from error
    if reason:
        raise ValueError("public_url_required")

    source = {"url": url, "host": parsed.hostname}
    fetched_at = datetime.now(timezone.utc).isoformat()
    if name == "fetch_json":
        from tlb_agent.tools.datasource import fetch_json
        result = json.loads(fetch_json.func(url=url, ttl_seconds=args["ttl_seconds"]))
        if "error" in result:
            # Existing readers encode failures as strings/JSON. Propagate a
            # failure, without echoing exception bodies or arbitrary URLs.
            raise ValueError("json_fetch_failed")
        serialized = json.dumps(result["data"], ensure_ascii=False)
        metadata = {key: value for key, value in result.items() if key != "data"}
        budget = min(MAX_CONTENT_BYTES, 12000 - len(json.dumps(metadata, ensure_ascii=False).encode("utf-8")))
        excerpt, truncated = _clip(serialized, budget)
        if truncated:
            result["data"] = None
            result["data_excerpt"] = excerpt
        result["truncated"] = truncated
        return result
    if name == "fetch_webpage":
        from tlb_agent.tools.crawler import fetch_webpage
        text = fetch_webpage.func(url=url, use_stealth=args["use_stealth"])
        if text.startswith("ERROR:"):
            raise ValueError("webpage_fetch_failed")
    elif name == "playwright_browse":
        from tlb_agent.tools.browser import playwright_browse
        text = playwright_browse.func(url=url, wait_for_selector=args["wait_for_selector"])
        if text.startswith("Playwright 获取失败:"):
            raise ValueError("browser_fetch_failed")
    else:
        raise ValueError("unknown_web_query")
    if not text.strip() or text.strip() == "(无内容)":
        raise ValueError("webpage_empty")
    budget = min(MAX_CONTENT_BYTES, 12000 - len(json.dumps(source, ensure_ascii=False).encode("utf-8")))
    content, truncated = _clip(text, budget)
    return {"source": source, "fetched_at": fetched_at, "content": content, "truncated": truncated}
