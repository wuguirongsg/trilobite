from __future__ import annotations

import re
from typing import Any

MAX_INJECT = 5
MAX_CONSULT = 30

_LOCAL_RE = re.compile(
    r"(这段代码|这个文件|帮我改|报错|traceback|pytest|typescript|"
    r"list_dir|read_file|write_file|edit_file|\.tsx|\.py\b|```|"
    r"def |async def |fn |import )",
    re.IGNORECASE,
)
_WORLD_RE = re.compile(
    r"(今天|现在|最新|新闻|行情|时事|发生了什么|目前|"
    r"\btoday\b|\btonight\b|\blatest\b|\bnews\b|\bheadline\b)",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{2,}|[\u4e00-\u9fff]{2,}")
_STOP = frozenset({
    "the", "and", "for", "with", "from", "this", "that", "are", "was",
    "you", "your", "about", "have", "has", "will", "can", "not",
    "这个", "一个", "我们", "可以", "没有", "什么", "怎么", "如果",
    "以及", "或者", "还是", "因为", "所以", "他们", "自己",
})
_TOPIC_ALIASES: dict[str, tuple[str, ...]] = {
    "current_affairs": ("时事", "政治", "选举", "外交", "地缘", "politics", "election"),
    "tech": ("科技", "互联网", "软件", "technology", "startup"),
    "hardware": ("硬件", "芯片", "gpu", "nvidia", "半导体", "chip", "semiconductor"),
    "ai": ("ai", "人工智能", "大模型", "llm", "gpt", "openai", "anthropic", "claude", "模型"),
    "finance": ("金融", "股市", "财经", "市场", "finance", "market", "stocks"),
    "entertainment": ("娱乐", "明星", "电影", "celebrity", "hollywood"),
    "pets": ("宠物", "猫", "狗", "pet"),
    "health": ("健康", "医疗", "养生", "health", "cancer", "医学"),
    "anime": ("动漫", "动画", "manga", "anime"),
    "gardening": ("园艺", "手工", "garden", "gardening"),
}
_TOPIC_IN_SUMMARY = re.compile(r"^\[(?P<topic>[^/\]]+)/")


def looks_local_task(text: str) -> bool:
    return bool(_LOCAL_RE.search(text or ""))


def looks_world_touching(text: str) -> bool:
    return bool(_WORLD_RE.search(text or ""))


def tokenize(text: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN_RE.findall(text or "")
        if token.lower() not in _STOP
    }


_ASCII_ALIAS_RE: dict[str, re.Pattern[str]] = {}


def _alias_hits(alias: str, lowered: str) -> bool:
    """Match Chinese aliases as substrings; English aliases as whole tokens.

    Otherwise ``ai`` would hit inside ``agent``.
    """
    if not alias:
        return False
    needle = alias.lower()
    if re.fullmatch(r"[a-z0-9][a-z0-9_\-]{0,31}", needle):
        pattern = _ASCII_ALIAS_RE.get(needle)
        if pattern is None:
            pattern = re.compile(rf"(?<![a-z0-9_]){re.escape(needle)}(?![a-z0-9_])")
            _ASCII_ALIAS_RE[needle] = pattern
        return bool(pattern.search(lowered))
    return needle in lowered


def matched_topics(text: str, selected: list[str]) -> set[str]:
    lowered = (text or "").lower()
    hits: set[str] = set()
    for topic_id in selected:
        aliases = _TOPIC_ALIASES.get(topic_id, (topic_id,))
        if any(_alias_hits(alias, lowered) for alias in aliases):
            hits.add(topic_id)
    return hits


_NEWS_FILLER_RE = re.compile(
    r"(什么|怎么|哪些|哪个|有没有|一下|[有吗呢啊呀的吧]+)",
)


def is_generic_news_query(text: str) -> bool:
    """True for '今天有什么新闻', false for a specific entity plus 现在."""
    if not looks_world_touching(text):
        return False
    remainder = _WORLD_RE.sub(" ", text or "")
    remainder = _NEWS_FILLER_RE.sub("", remainder)
    remainder = re.sub(r"[\s\W_]+", "", remainder, flags=re.UNICODE)
    return remainder == ""


def _to_web_fact(summary: str, url: str, observed_at: float) -> dict[str, Any]:
    text = summary.strip()
    topic_id = ""
    match = _TOPIC_IN_SUMMARY.match(text)
    if match:
        topic_id = match.group("topic")
    return {
        "summary": text,
        "url": url,
        "topic_id": topic_id,
        "observed_at": observed_at,
        "tokens": tokenize(text),
    }


def parse_web_facts(snapshot: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not snapshot:
        return []
    facts: list[dict[str, Any]] = []
    for item in snapshot.get("situation", {}).get("facts") or []:
        if str(item.get("channel") or "") != "web":
            continue
        facts.append(
            _to_web_fact(
                str(item.get("summary") or ""),
                str(item.get("evidence_ref") or ""),
                float(item.get("observed_at") or 0.0),
            )
        )
    facts.sort(key=lambda item: -float(item["observed_at"]))
    return facts


def parse_web_events(events: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Map stored percept events (``source="web"``) to consultable facts."""
    if not events:
        return []
    facts: list[dict[str, Any]] = []
    for item in events:
        if str(item.get("source") or "") != "web":
            continue
        facts.append(
            _to_web_fact(
                str(item.get("summary") or ""),
                str(item.get("payload_ref") or ""),
                float(item.get("observed_at") or 0.0),
            )
        )
    facts.sort(key=lambda item: -float(item["observed_at"]))
    return facts


def score_fact(
    fact: dict[str, Any],
    *,
    message_tokens: set[str],
    topic_hits: set[str],
) -> int:
    score = 0
    if fact.get("topic_id") in topic_hits:
        score += 3
    overlap = message_tokens & set(fact.get("tokens") or ())
    if overlap:
        score += min(4, len(overlap) * 2)
    return score


def select_for_chat(
    message: str,
    snapshot: dict[str, Any] | None,
    *,
    limit: int = MAX_INJECT,
) -> list[dict[str, Any]]:
    """Pick a few current-world facts for prompt injection. Empty means silence."""
    text = (message or "").strip()
    if not text:
        return []
    selected = list((snapshot or {}).get("web_world", {}).get("selected_topics") or [])
    topic_hits = matched_topics(text, selected)
    local = looks_local_task(text)
    world = looks_world_touching(text)
    if local and not world:
        return []
    facts = parse_web_facts(snapshot)
    if not facts:
        return []
    message_tokens = tokenize(text)
    generic_news = is_generic_news_query(text)
    ranked: list[tuple[int, dict[str, Any]]] = []
    for fact in facts:
        score = score_fact(fact, message_tokens=message_tokens, topic_hits=topic_hits)
        if score <= 0:
            if not generic_news:
                continue
            if selected and fact.get("topic_id") not in selected:
                continue
            score = 1
        ranked.append((score, fact))
    ranked.sort(key=lambda item: (-item[0], -item[1]["observed_at"]))
    return [item[1] for item in ranked[: max(1, int(limit))]]


def order_consult_facts(
    query: str,
    facts: list[dict[str, Any]],
    selected: list[str],
) -> list[dict[str, Any]]:
    """Return every matching fact, best first, with no local-task gate."""
    text = (query or "").strip()
    if not text:
        return []
    topic_hits = matched_topics(text, selected) or set(selected)
    message_tokens = tokenize(text)
    ranked: list[tuple[int, dict[str, Any]]] = []
    for fact in facts:
        score = score_fact(fact, message_tokens=message_tokens, topic_hits=topic_hits)
        if score <= 0:
            continue
        ranked.append((score, fact))
    ranked.sort(key=lambda item: (-item[0], -item[1]["observed_at"]))
    if ranked:
        return [item[1] for item in ranked]
    # If the query is too vague, return newest selected-topic facts.
    if selected:
        return [fact for fact in facts if fact.get("topic_id") in selected]
    return list(facts)


def rank_consult_facts(
    query: str,
    facts: list[dict[str, Any]],
    selected: list[str],
    *,
    limit: int = MAX_CONSULT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Slice an ordered consult result into a page."""
    ordered = order_consult_facts(query, facts, selected)
    start = max(0, int(offset or 0))
    return ordered[start : start + max(1, int(limit))]


def consult_facts(
    query: str,
    snapshot: dict[str, Any] | None,
    *,
    limit: int = MAX_CONSULT,
) -> list[dict[str, Any]]:
    """Explicit lookup against the recent situation snapshot."""
    selected = list((snapshot or {}).get("web_world", {}).get("selected_topics") or [])
    return rank_consult_facts(query, parse_web_facts(snapshot), selected, limit=limit)


def serialize_world_facts(facts: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "summary": str(fact.get("summary") or ""),
            "url": str(fact.get("url") or ""),
            "topic_id": str(fact.get("topic_id") or ""),
        }
        for fact in facts
    ]


def grounding_payload(message: str, snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """SSE/UI payload: offered facts, or an explicit miss for world-touching questions."""
    facts = select_for_chat(message, snapshot)
    return {
        "type": "world_grounding",
        "offered": bool(facts),
        "silent": not facts and not looks_world_touching(message),
        "facts": serialize_world_facts(facts),
    }


def format_world_lines(facts: list[dict[str, Any]]) -> str:
    if not facts:
        return ""
    lines = []
    for index, fact in enumerate(facts, start=1):
        url = fact.get("url") or ""
        lines.append(f"{index}. {fact.get('summary')}")
        if url:
            lines.append(f"   {url}")
    return "\n".join(lines)


def format_injected_world(facts: list[dict[str, Any]]) -> str | None:
    body = format_world_lines(facts)
    if not body:
        return None
    return (
        "【当下世界观察】以下条目来自自主层近期记录（订阅源或搜索标题），每条带 URL。"
        "它们是观察，不是已证实结论。先判断当前问题要不要结合这些事态；无关则忽略。"
        "已注入条目不够时，用 consult_world 查阅更多记录；记录没有或需要当场核实时再搜索。"
        "不要用预训练知识补全未列出的“新闻”。\n\n"
        + body
    )
