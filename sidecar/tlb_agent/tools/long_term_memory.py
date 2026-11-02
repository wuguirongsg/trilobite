"""长期记忆检索（REQ-168）。

检索对象是**按天归档**：core 两块常驻内容本来就在上下文里，不需要再检索一遍。

两级策略，并如实标注用的是哪级：

1. 本地向量（fastembed，复用事件索引已加载的模型，按内容摘要缓存）
2. 向量不可用时降级关键词二元组打分

降级结果会带 ``mode="keyword"``，不假装是语义命中——记忆检索最怕「看起来
召回了」，其实只是字面撞上。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Optional

from langchain_core.tools import tool

from tlb_agent.memory.core_store import get_store
from tlb_agent.memory.events import REFERENCE_NOTICE

_VECTOR_CACHE: dict[str, tuple[str, list[float]]] = {}
_SEPARATORS = re.compile(r"[\s，。、；：？！（）【】「」《》\"'“”‘’,.!?;:()\[\]{}<>/\\|+=*&^%$#@~`_-]+")


def _bigrams(text: str) -> set[str]:
    cleaned = _SEPARATORS.sub(" ", (text or "").lower())
    grams: set[str] = set()
    for chunk in cleaned.split():
        if len(chunk) == 1:
            grams.add(chunk)
        for index in range(len(chunk) - 1):
            grams.add(chunk[index:index + 2])
    return grams


def _keyword_score(query: str, body: str) -> float:
    wanted = _bigrams(query)
    if not wanted:
        return 0.0
    return len(wanted & _bigrams(body)) / len(wanted)


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    if norm_left == 0 or norm_right == 0:
        return 0.0
    return dot / (norm_left * norm_right)


def _snippet(body: str, query: str, width: int = 160) -> str:
    text = (body or "").strip()
    if not text:
        return ""
    for token in sorted(_bigrams(query), key=len, reverse=True):
        position = text.find(token)
        if position >= 0:
            start = max(0, position - width // 2)
            return text[start:start + width].replace("\n", " ").strip()
    return text[:width].replace("\n", " ").strip()


def _vectors(docs: list[tuple[str, str]]) -> Optional[list[list[float]]]:
    """按内容摘要缓存向量；模型不可用时返回 None，由调用方降级。"""
    try:
        from tlb_agent.memory.event_index import EventMemoryIndex
    except Exception:  # noqa: BLE001 - 缺依赖就走关键词
        return None
    index = EventMemoryIndex.get()
    resolved: dict[str, list[float]] = {}
    pending: list[tuple[str, str, str]] = []
    for day, body in docs:
        digest = hashlib.sha1(body.encode()).hexdigest()
        cached = _VECTOR_CACHE.get(day)
        if cached is not None and cached[0] == digest:
            resolved[day] = cached[1]
        else:
            pending.append((day, body, digest))
    if pending:
        try:
            embedded = index._embed([body[:2000] for _, body, _ in pending])  # noqa: SLF001
        except Exception:  # noqa: BLE001 - 嵌入失败降级关键词
            return None
        for (day, _body, digest), vector in zip(pending, embedded):
            _VECTOR_CACHE[day] = (digest, vector)
            resolved[day] = vector
    return [resolved[day] for day, _ in docs]


def _query_vector(query: str) -> Optional[list[float]]:
    try:
        from tlb_agent.memory.event_index import EventMemoryIndex

        vectors = EventMemoryIndex.get()._embed([query])  # noqa: SLF001
    except Exception:  # noqa: BLE001
        return None
    return vectors[0] if vectors else None


def _documents() -> list[tuple[str, str]]:
    store = get_store()
    docs: list[tuple[str, str]] = []
    for day in store.list_days():
        body = store.read_day(day) or ""
        if body.strip():
            docs.append((day, body))
    return docs


def build_long_term_memory_tools(session_id: Optional[str] = None) -> list:
    """长期记忆工具组：按天归档的检索与回读。"""
    _ = session_id  # 归档是全局的，不按项目过滤；保留参数以对齐工具组签名

    @tool
    def search_memory(query: str, k: int = 5) -> str:
        """检索按天归档的长期记忆，覆盖：重大决策、经验、踩过的坑、客观事实、用户偏好。

        query: 想找什么，用自然语言描述。
        k: 最多返回几篇日记，默认 5。
        """
        text = (query or "").strip()
        if not text:
            return json.dumps({"ok": False, "error": "query_required"}, ensure_ascii=False)
        try:
            limit = max(1, min(int(k or 5), 20))
        except (TypeError, ValueError):
            limit = 5
        docs = _documents()
        if not docs:
            return json.dumps({
                "ok": True,
                "mode": "empty",
                "results": [],
                "notice": REFERENCE_NOTICE,
                "note": "还没有按天归档；每日归纳尚未运行过。",
            }, ensure_ascii=False)
        mode = "vector"
        scored: list[tuple[str, float, str]]
        vectors = _vectors(docs)
        query_vector = _query_vector(text) if vectors is not None else None
        if vectors is not None and query_vector is not None:
            scored = [
                (day, _cosine(query_vector, vector), _snippet(body, text))
                for (day, body), vector in zip(docs, vectors)
            ]
        else:
            mode = "keyword"
            scored = [
                (day, _keyword_score(text, body), _snippet(body, text))
                for day, body in docs
            ]
        scored.sort(key=lambda item: item[1], reverse=True)
        results = [
            {"day": day, "score": round(score, 4), "snippet": snippet}
            for day, score, snippet in scored[:limit]
            if score > 0
        ]
        return json.dumps({
            "ok": True,
            "mode": mode,
            "results": results,
            "notice": REFERENCE_NOTICE,
            "note": "这是按天归档的片段；细节用 read_memory_day 读当天全文。",
        }, ensure_ascii=False)

    @tool
    def read_memory_day(day: str) -> str:
        """读取某一天的记忆全文。

        day: 日期，格式 YYYY-MM-DD。
        """
        store = get_store()
        try:
            body = store.read_day(day)
        except ValueError:
            return json.dumps(
                {"ok": False, "error": "invalid_day", "expected": "YYYY-MM-DD"},
                ensure_ascii=False,
            )
        if body is None:
            return json.dumps({"ok": False, "error": "not_found", "day": day}, ensure_ascii=False)
        return json.dumps(
            {"ok": True, "day": day, "text": body, "notice": REFERENCE_NOTICE},
            ensure_ascii=False,
        )

    return [search_memory, read_memory_day]
