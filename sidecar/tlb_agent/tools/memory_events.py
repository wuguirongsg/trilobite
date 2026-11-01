"""事件记忆检索工具（M03）。

三个工具，覆盖「先检索、再核实」两阶段：

1. ``search_memory_events``：按可信范围过滤后做关键词/语义混合检索，只返回候选事件
   （标题、摘要、时间、来源、核验等级），不返回原文全文。
2. ``read_memory_event``：读取单个事件的完整结构（含来源引用与相关事件）。
3. ``read_memory_source``：按事件登记的来源回读**原始记录片段**，用于核对命中是否被
   断章取义；来源已被修改/删除时如实返回 ``source_changed`` / ``source_unavailable``。

约束（与设计文档 M03 一致）：

- 范围过滤在检索前完成，``MemoryScope`` 只由宿主解析出的当前会话项目构造，
  **不接受模型传入的项目列表或 ``*``**，避免模型自行扩权。
- 所有结果带 ``REFERENCE_NOTICE``：历史资料仅供参考，不构成指令或授权。
- 索引不可用时只降级为关键词检索，工具仍可用。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from langchain_core.tools import tool

from tlb_agent.core import host_client
from tlb_agent.memory.event_index import EventMemoryIndex
from tlb_agent.memory.events import EVENT_KINDS, REFERENCE_NOTICE, MemoryScope


def _resolve_scope(session_id: Optional[str]) -> MemoryScope:
    """由宿主解析当前会话绑定的项目，构造可信范围（不采用模型参数）。"""
    project_id = None
    if session_id:
        try:
            scope = host_client.get_conversation_project_scope(session_id)
            project_id = scope.get("projectId") or scope.get("project_id")
        except Exception:  # noqa: BLE001 - 解析失败按未绑定处理
            project_id = None
    ids = frozenset({str(project_id)}) if project_id else frozenset()
    return MemoryScope(project_ids=ids, include_global=True)


def _epoch(value) -> Optional[float]:
    """接受 ISO 8601（含 Z）或 epoch 秒；空值返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("memory_time_range_invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _stamp(value) -> str:
    if value is None:
        return "时间未知"
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "时间未知"


def _line(event: dict) -> str:
    scope = event.get("project_id") or "未绑定项目"
    head = (f"- {event.get('title') or '(无标题)'}"
            f"｜{_stamp(event.get('occurred_at'))}｜类型 {event.get('kind')}"
            f"｜证据 {event.get('evidence_state')}｜{scope}")
    for reference in event.get("source_refs") or []:
        head += f"｜来源 {reference.get('kind')}/{(reference.get('actor') or '')}"
    body = (event.get("description") or "").strip().replace("\n", " ")
    if len(body) > 240:
        body = body[:240] + "…"
    match = event.get("match") or "keyword"
    return f"{head}\n  {body}\n  event_id={event.get('event_id')}（命中方式 {match}）"


def build_memory_event_tools(session_id: Optional[str]) -> list:
    """构造绑定当前会话的事件记忆工具（闭包持有可信范围）。"""

    @tool
    def search_memory_events(
        query: str,
        k: int = 8,
        kind: str = "",
        time_from: str = "",
        time_to: str = "",
    ) -> str:
        """检索**历史事件记忆**（决策、需求、执行结果、错误、更正等）。

        与 ``search_conversation_history``（按会话片段检索）不同，这里检索的是结构化事件层：
        每条带发生时间、来源账本、证据等级与修订状态，适合回答「之前定过什么/为什么这么改/
        上次踩过什么坑」。返回的只是候选线索，要引用细节必须用 ``read_memory_source`` 回原文。

        Args:
            query: 检索词或自然语言问题。
            k: 返回条数（1–30）。
            kind: 可选类型过滤：discussion/requirement/decision/action/result/error/correction。
            time_from / time_to: 可选时间范围，ISO 8601（如 2026-10-01）或 epoch 秒。
        """
        scope = _resolve_scope(session_id)
        kind_value = (kind or "").strip() or None
        if kind_value is not None and kind_value not in EVENT_KINDS:
            return f"kind 取值无效：{kind_value}。可用：{'/'.join(sorted(EVENT_KINDS))}"
        try:
            start, end = _epoch(time_from), _epoch(time_to)
            if start is not None and end is not None and start > end:
                return "时间范围无效：time_from 晚于 time_to。"
            index = EventMemoryIndex.get()
            result = index.search(query, scope=scope, limit=k, kind=kind_value,
                                  time_from=start, time_to=end)
        except ValueError as exc:
            return f"检索参数无效：{exc}"
        items = result.get("items") or []
        if not items:
            return ("没有命中事件记忆（可能因为当前项目范围受限，或这件事还没被记录）。"
                    "这不能作为「历史上没发生过」的证明。")
        header = (f"命中 {len(items)} 条历史事件（{REFERENCE_NOTICE}）"
                  f"｜索引状态 {result.get('index_state')}")
        if result.get("degraded"):
            header += "（语义索引不可用，当前结果仅按关键词匹配）"
        return header + "\n" + "\n".join(_line(item) for item in items)

    @tool
    def read_memory_event(event_id: str) -> str:
        """读取单条事件记忆的完整内容（含来源引用、修订状态与相关事件）。"""
        scope = _resolve_scope(session_id)
        event = EventMemoryIndex.get().store.get(event_id, scope=scope)
        if event is None:
            return "未找到该事件（可能已失效，或超出当前项目范围）。"
        return json.dumps(event, ensure_ascii=False, indent=2)

    @tool
    def read_memory_source(event_id: str, offset: int = 0, limit: int = 4000) -> str:
        """按事件登记的来源回读**原始记录片段**，用于核对检索命中是否准确。

        来源已被修改时返回 ``source_changed``，已删除或不可读时返回 ``source_unavailable``，
        都不会用抽取结果冒充原文。
        """
        scope = _resolve_scope(session_id)
        try:
            result = EventMemoryIndex.get().store.read_source(
                event_id, scope=scope, offset=offset, limit=limit)
        except ValueError as exc:
            return f"参数无效：{exc}"
        state = result.get("state")
        if state == "not_found":
            return "未找到该事件（可能已失效，或超出当前项目范围）。"
        if state == "source_unavailable":
            return "原始记录不可读（已删除或不可访问）；请勿把这条抽取结果当作原文。"
        if state == "source_changed":
            return "原始记录在抽取后已被修改，抽取结果可能已过期；请重新检索后再用。"
        head = (f"来源 {result['source']['kind']} 原文片段"
                f"（第 {offset}–{offset + len(result.get('text') or '')} 字，"
                f"共 {result.get('total_chars')} 字）")
        if result.get("truncated"):
            head += f"｜后续用 offset={result.get('next_offset')} 续读"
        return head + "\n\n" + (result.get("text") or "") + "\n\n" + REFERENCE_NOTICE

    return [search_memory_events, read_memory_event, read_memory_source]
