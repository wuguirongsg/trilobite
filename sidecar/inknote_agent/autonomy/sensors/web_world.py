from __future__ import annotations

import hashlib
import json
import logging
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from inknote_agent.autonomy.models import PerceptEvent

from .web_topics import TOPICS, topic_by_id

logger = logging.getLogger(__name__)

RSS_INTERVAL_SECONDS = 15 * 60
SEARCH_INTERVAL_SECONDS = 6 * 60 * 60
MAX_NEW_PER_SOURCE = 3
MAX_NEW_PER_SEARCH = 5
MAX_SEEN = 200
_UA = "Trilobite/0.4 (world sensor; +https://github.com/inknode)"


FetchFeed = Callable[[str, str], tuple[int, str, str]]
SearchFn = Callable[[str, int], list[dict[str, str]]]
PageFn = Callable[[str], tuple[str, str]]


def _default_fetch_feed(url: str, etag: str) -> tuple[int, str, str]:
    headers = {"User-Agent": _UA}
    if etag:
        headers["If-None-Match"] = etag
    response = requests.get(url, headers=headers, timeout=20)
    return response.status_code, response.text or "", response.headers.get("ETag", "")


def _default_search(query: str, max_results: int) -> list[dict[str, str]]:
    from inknote_agent.tools.search import _do_web_search

    results = _do_web_search(query, max_results)
    return [
        {
            "title": str(item.get("title") or ""),
            "snippet": str(item.get("snippet") or ""),
            "url": str(item.get("url") or item.get("link") or ""),
        }
        for item in results
        if isinstance(item, dict)
    ]


def _default_page(url: str) -> tuple[str, str]:
    from inknote_agent.tools.crawler import fetch_page_excerpt

    return fetch_page_excerpt(url)


def parse_feed_items(xml_text: str) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items: list[dict[str, str]] = []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag not in {"item", "entry"}:
            continue
        title = ""
        link = ""
        guid = ""
        for child in list(node):
            child_tag = child.tag.rsplit("}", 1)[-1].lower()
            if child_tag == "title" and child.text:
                title = child.text.strip()
            elif child_tag == "guid" and child.text:
                guid = child.text.strip()
            elif child_tag == "id" and child.text:
                guid = guid or child.text.strip()
            elif child_tag == "link":
                href = (child.attrib.get("href") or child.text or "").strip()
                if href:
                    link = href
        if title or link:
            items.append({"title": title, "url": link, "guid": guid or link or title})
    return items


class WebWorldSensor:
    """Poll allowlisted topic sources and budgeted search. No LLM, no notes."""

    def __init__(
        self,
        data_dir: Path,
        *,
        clock: Callable[[], float] = time.time,
        fetch_feed: FetchFeed | None = None,
        search: SearchFn | None = None,
        fetch_page: PageFn | None = None,
        rss_interval: float = RSS_INTERVAL_SECONDS,
        search_interval: float = SEARCH_INTERVAL_SECONDS,
    ) -> None:
        self.path = Path(data_dir) / "web-world.json"
        self._clock = clock
        self._fetch_feed = fetch_feed or _default_fetch_feed
        self._search = search or _default_search
        self._fetch_page = fetch_page or _default_page
        self.rss_interval = float(rss_interval)
        self.search_interval = float(search_interval)
        self._state = self._load()

    def snapshot(self) -> dict[str, Any]:
        selected = list(self._state.get("selected_topics") or [])
        return {
            "selected_topics": selected,
            "connected": bool(selected),
            "catalog": [
                {
                    "id": topic.id,
                    "label_zh": topic.label_zh,
                    "label_en": topic.label_en,
                    "source_names": [source.name for source in topic.sources],
                    "selected": topic.id in selected,
                }
                for topic in TOPICS
            ],
            "last_poll_at": self._state.get("last_poll_at"),
        }

    def set_topics(self, topic_ids: list[str]) -> None:
        allowed = {topic.id for topic in TOPICS}
        selected = [item for item in topic_ids if item in allowed]
        self._state["selected_topics"] = selected
        self._save()

    def poll(self, now: float | None = None) -> list[PerceptEvent]:
        current = float(now if now is not None else self._clock())
        selected = [item for item in self._state.get("selected_topics") or [] if topic_by_id(item)]
        if not selected:
            return []
        events: list[PerceptEvent] = []
        for topic_id in selected:
            topic = topic_by_id(topic_id)
            if topic is None:
                continue
            for source in topic.sources:
                events.extend(self._poll_source(topic_id, source.name, source.url, source.kind, current))
            events.extend(self._poll_search(topic_id, topic.search_queries, current))
        self._state["last_poll_at"] = current
        self._save()
        return events

    def _poll_source(
        self,
        topic_id: str,
        name: str,
        url: str,
        kind: str,
        now: float,
    ) -> list[PerceptEvent]:
        cursors = self._state.setdefault("sources", {})
        cursor = cursors.setdefault(url, {"etag": "", "seen": [], "next_at": 0.0})
        if float(cursor.get("next_at") or 0.0) > now:
            return []
        cursor["next_at"] = now + self.rss_interval
        seen = list(cursor.get("seen") or [])
        try:
            if kind == "page":
                return self._poll_page(topic_id, name, url, cursor, seen, now)
            status, body, etag = self._fetch_feed(url, str(cursor.get("etag") or ""))
        except Exception as exc:  # noqa: BLE001 — sensor must cool down, not crash
            logger.warning("web source fetch failed %s: %s", url, exc)
            cursor["next_at"] = now + self.rss_interval
            return []
        if status == 304:
            return []
        cursor["etag"] = etag or cursor.get("etag") or ""
        items = parse_feed_items(body)
        if not items and body.strip():
            return self._poll_page(topic_id, name, url, cursor, seen, now)
        events: list[PerceptEvent] = []
        for item in items:
            key = item.get("guid") or item.get("url") or item.get("title") or ""
            if not key or key in seen:
                continue
            seen.append(key)
            events.append(
                self._event(
                    topic_id,
                    name,
                    item.get("title") or name,
                    item.get("url") or url,
                    "feed",
                    now,
                )
            )
            if len(events) >= MAX_NEW_PER_SOURCE:
                break
        cursor["seen"] = seen[-MAX_SEEN:]
        return events

    def _poll_page(
        self,
        topic_id: str,
        name: str,
        url: str,
        cursor: dict[str, Any],
        seen: list[str],
        now: float,
    ) -> list[PerceptEvent]:
        try:
            title, excerpt = self._fetch_page(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("web page fetch failed %s: %s", url, exc)
            return []
        digest = hashlib.sha256(excerpt.encode("utf-8", errors="ignore")).hexdigest()[:20]
        if digest in seen:
            return []
        seen.append(digest)
        cursor["seen"] = seen[-MAX_SEEN:]
        return [
            self._event(topic_id, name, title or name, url, "page", now, excerpt),
        ]

    def _poll_search(
        self,
        topic_id: str,
        queries: tuple[str, ...],
        now: float,
    ) -> list[PerceptEvent]:
        if not queries:
            return []
        cursors = self._state.setdefault("searches", {})
        cursor = cursors.setdefault(topic_id, {"seen": [], "next_at": 0.0})
        if float(cursor.get("next_at") or 0.0) > now:
            return []
        cursor["next_at"] = now + self.search_interval
        seen = list(cursor.get("seen") or [])
        events: list[PerceptEvent] = []
        try:
            results = self._search(queries[0], MAX_NEW_PER_SEARCH)
        except Exception as exc:  # noqa: BLE001
            logger.warning("web search failed %s: %s", topic_id, exc)
            return []
        for item in results:
            url = str(item.get("url") or "")
            title = str(item.get("title") or "")
            key = url or title
            if not key or key in seen:
                continue
            if not _looks_like_http(url) and not title:
                continue
            seen.append(key)
            snippet = str(item.get("snippet") or "")
            events.append(
                self._event(
                    topic_id,
                    "search",
                    title or url,
                    url or f"search:{topic_id}",
                    "search",
                    now,
                    snippet,
                )
            )
            if len(events) >= MAX_NEW_PER_SEARCH:
                break
        cursor["seen"] = seen[-MAX_SEEN:]
        return events

    def _event(
        self,
        topic_id: str,
        source_name: str,
        title: str,
        url: str,
        kind: str,
        now: float,
        excerpt: str = "",
    ) -> PerceptEvent:
        summary = title.strip().replace("\n", " ")[:240]
        if excerpt:
            summary = f"{summary} — {excerpt.strip().replace(chr(10), ' ')[:160]}"
        payload = url or f"web:{topic_id}:{source_name}"
        return PerceptEvent(
            source="web",
            kind="new_evidence",
            summary=f"[{topic_id}/{source_name}] {summary}",
            salience=0.48,
            novelty=0.72,
            confidence=0.7 if kind == "search" else 0.85,
            cost=0.15 if kind == "search" else 0.08,
            risk=0.1,
            dedupe_key=f"web:{kind}:{payload}"[:300],
            payload_ref=payload[:1000],
            observed_at=now,
        )

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"selected_topics": [], "sources": {}, "searches": {}}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"selected_topics": [], "sources": {}, "searches": {}}
        return raw if isinstance(raw, dict) else {"selected_topics": [], "sources": {}, "searches": {}}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _looks_like_http(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
