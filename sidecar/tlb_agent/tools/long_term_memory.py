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

from tlb_agent.memory.core_store import (
    CORE_KINDS,
    CoreMemoryOverBudget,
    get_store,
    resolve_section,
)
from tlb_agent.memory.events import REFERENCE_NOTICE

_VECTOR_CACHE: dict[str, tuple[str, list[float]]] = {}
# 一天日记常超过单次嵌入窗口：按小节切块，块内不超过这个字符数。
_CHUNK_MAX = 1200
_EMBED_MAX = 1200
_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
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


def _vectors(chunks: list[dict]) -> Optional[list[list[float]]]:
    """按块内容摘要缓存向量；模型不可用时返回 None，由调用方降级。"""
    try:
        from tlb_agent.memory.event_index import EventMemoryIndex
    except Exception:  # noqa: BLE001 - 缺依赖就走关键词
        return None
    index = EventMemoryIndex.get()
    resolved: dict[str, list[float]] = {}
    pending: list[tuple[str, str, str]] = []
    for chunk in chunks:
        key = chunk["key"]
        digest = hashlib.sha1(chunk["text"].encode()).hexdigest()
        cached = _VECTOR_CACHE.get(key)
        if cached is not None and cached[0] == digest:
            resolved[key] = cached[1]
        else:
            pending.append((key, chunk["text"], digest))
    if pending:
        try:
            embedded = index._embed([text[:_EMBED_MAX] for _, text, _ in pending])  # noqa: SLF001
        except Exception:  # noqa: BLE001 - 嵌入失败降级关键词
            return None
        for (key, _body, digest), vector in zip(pending, embedded):
            _VECTOR_CACHE[key] = (digest, vector)
            resolved[key] = vector
    return [resolved[chunk["key"]] for chunk in chunks]


def _query_vector(query: str) -> Optional[list[float]]:
    try:
        from tlb_agent.memory.event_index import EventMemoryIndex

        vectors = EventMemoryIndex.get()._embed([query])  # noqa: SLF001
    except Exception:  # noqa: BLE001
        return None
    return vectors[0] if vectors else None


def _split_long(piece: str, limit: int = _CHUNK_MAX) -> list[str]:
    """把超长小节按行切成不超过 limit 的段，尽量不打断条目。"""
    if len(piece) <= limit:
        return [piece]
    parts: list[str] = []
    buffer: list[str] = []
    used = 0
    for line in piece.splitlines():
        if used and used + len(line) + 1 > limit:
            parts.append("\n".join(buffer).strip())
            buffer, used = [], 0
        buffer.append(line)
        used += len(line) + 1
    if buffer:
        parts.append("\n".join(buffer).strip())
    return [part for part in parts if part]


def _chunks(day: str, body: str) -> list[dict]:
    """把一天日记切成检索块：优先按二级标题，无标题时整篇/按行切分。

    按天整篇嵌入的问题是：一天 5K 字符但只嵌入前 2000 字符，后半段永远搜不到，
    而且整篇向量会被多个主题摊薄。切块后命中直接落在小节上。
    """
    text = (body or "").strip()
    if not text:
        return []
    marks = list(_HEADING.finditer(text))
    pieces: list[tuple[str, str]] = []
    if marks:
        head = text[:marks[0].start()].strip()
        if head:
            pieces.append(("", head))
        for position, match in enumerate(marks):
            end = marks[position + 1].start() if position + 1 < len(marks) else len(text)
            pieces.append((match.group(1).strip(), text[match.start():end].strip()))
    else:
        pieces.append(("", text))
    chunks: list[dict] = []
    for section, piece in pieces:
        for part in _split_long(piece):
            chunks.append({
                "key": f"{day}#{len(chunks)}",
                "day": day,
                "section": section,
                "text": part,
            })
    return chunks


def _chunks_all() -> list[dict]:
    store = get_store()
    chunks: list[dict] = []
    for day in store.list_days():
        body = store.read_day(day) or ""
        chunks.extend(_chunks(day, body))
    return chunks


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
        chunks = _chunks_all()
        if not chunks:
            return json.dumps({
                "ok": True,
                "mode": "empty",
                "results": [],
                "notice": REFERENCE_NOTICE,
                "note": "还没有按天归档；每日归纳尚未运行过。",
            }, ensure_ascii=False)
        mode = "vector"
        scored: list[tuple[dict, float, str]]
        vectors = _vectors(chunks)
        query_vector = _query_vector(text) if vectors is not None else None
        if vectors is not None and query_vector is not None:
            scored = [
                (chunk, _cosine(query_vector, vector), _snippet(chunk["text"], text))
                for chunk, vector in zip(chunks, vectors)
            ]
        else:
            mode = "keyword"
            scored = [
                (chunk, _keyword_score(text, chunk["text"]), _snippet(chunk["text"], text))
                for chunk in chunks
            ]
        scored = [item for item in scored if item[1] > 0]
        scored.sort(key=lambda item: item[1], reverse=True)
        results: list[dict] = []
        seen_days: set[str] = set()
        for chunk, score, snippet in scored:
            if chunk["day"] in seen_days:
                continue  # 同一天只留最高分块，k 仍然是"最多几篇"
            seen_days.add(chunk["day"])
            results.append({
                "day": chunk["day"],
                "section": chunk["section"],
                "score": round(score, 4),
                "snippet": snippet,
            })
            if len(results) >= limit:
                break
        return json.dumps({
            "ok": True,
            "mode": mode,
            "results": results,
            "notice": REFERENCE_NOTICE,
            "note": "命中落在某个小节上；细节用 read_memory_day 读当天全文。",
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

    @tool
    def write_memory(
        text: str = "",
        op: str = "append",
        kind: str = "memory",
        old: str = "",
        section: str = "",
    ) -> str:
        """写入常驻长期记忆（每次对话都会注入的那部分）。

        只记「以后每次对话都该知道的隐性规则」：数据口径、踩过的坑、用户明确否决过的做法。
        不记过程状态（谁在等谁、执行到第几步）、临时进度，或能直接从代码/文件查到的事实。

        text: 要写入的一句话。
        op: append 追加一条 / replace 把包含 old 的那条改成 text / remove 删除包含 old 的整条。
        kind: memory（需求/完成/经验/坑/事实）或 user（用户偏好/沟通风格/雷区）。
        old: replace/remove 的目标子串，必须在当前内容里唯一出现。
        section: 归哪个分区（需求/完成/经验/事实）；留空按 text 前缀判断，再缺省进「客观事实」。
        """
        store = get_store()
        resolved_kind = kind if kind in CORE_KINDS else "memory"
        snapshot = store.read(resolved_kind)
        current = snapshot["text"].rstrip()
        action = (op or "append").strip().lower()
        payload_text = (text or "").strip()
        target = (old or "").strip()
        pending_count = len(store.read_pending())

        def _error(code: str, message: str) -> str:
            return json.dumps({
                "ok": False,
                "error": code,
                "message": message,
                "kind": resolved_kind,
                "op": action,
                "chars": snapshot["chars"],
                "budget": snapshot["budget"],
                "remaining": snapshot["remaining"],
                "pending": pending_count,
                "text": current,
            }, ensure_ascii=False)

        assigned_section = ""
        try:
            if action == "append":
                if not payload_text:
                    return _error("text_required", "append 需要 text")
                if payload_text in current:
                    return json.dumps({
                        "ok": True,
                        "duplicated": True,
                        "kind": resolved_kind,
                        "chars": snapshot["chars"],
                        "budget": snapshot["budget"],
                        "remaining": snapshot["remaining"],
                        "pending": pending_count,
                    }, ensure_ascii=False)
                if resolved_kind == "user":
                    # 偏好清单不分区：user.md 本就是一条条偏好，加标题反而更难扫读
                    body = f"{current}\n- {payload_text}".strip() if current else f"- {payload_text}"
                    written = store.write(resolved_kind, body)
                else:
                    assigned_section = resolve_section(payload_text, section or None)
                    written = store.append_item(resolved_kind, payload_text, section=assigned_section)
            elif action in {"replace", "remove"}:
                if not target:
                    return _error("old_required", f"{action} 需要 old")
                if action == "replace":
                    if not payload_text:
                        return _error("text_required", "replace 需要 text")
                    written = store.replace_in_item(resolved_kind, target, payload_text)
                else:
                    written = store.remove_item(resolved_kind, target)
            else:
                return _error("invalid_op", "op 只支持 append / replace / remove")
        except CoreMemoryOverBudget as exc:
            return json.dumps({
                "ok": False,
                "error": "over_budget",
                "code": exc.code,
                "message": str(exc),
                "kind": resolved_kind,
                "op": action,
                "chars": exc.chars,
                "budget": exc.budget,
                "pending": pending_count,
                "text": current,
                "advice": "先用 op=remove 或 op=replace 合并更旧、更不重要的条目，再重试。",
            }, ensure_ascii=False)
        except KeyError:
            return _error("old_not_found", "old 不在当前内容里；看返回的 text 再决定")
        except ValueError as exc:
            if "not_unique" in str(exc):
                return _error("old_not_unique", "old 命中多条，请给更长的唯一片段")
            return _error("invalid_argument", str(exc))
        return json.dumps({
            "ok": True,
            "kind": resolved_kind,
            "op": action,
            "section": assigned_section,
            "chars": written["chars"],
            "budget": written["budget"],
            "remaining": written["remaining"],
            "pending": pending_count,
            "text": written["text"],
        }, ensure_ascii=False)

    return [search_memory, read_memory_day, write_memory]

