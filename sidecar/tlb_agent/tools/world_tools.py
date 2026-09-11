"""Consult recorded current-world observations without a live web search."""

from __future__ import annotations

import time

from langchain_core.tools import tool

from tlb_agent.autonomy.world_context import (
    format_world_lines,
    parse_web_events,
    rank_consult_facts,
)

_MAX_DAYS = 730
_QUERY_LIMIT = 200


@tool
def consult_world(query: str, days: int = 7, k: int = 5) -> str:
    """查阅自主层已经记录的当下世界观察（订阅源与搜索标题）。

    在判断当前问题需要结合当下事态之后调用：先查已有记录，不是当场搜网。
    没有命中就说没有，再决定是否改用 web_search；不要把预训练知识当成刚发生的事。

    query: 主题、实体或问题摘要
    days: 回溯最近多少天的记录，默认 7，最多 730
    k: 返回条数，默认 5，最多 8
    """
    try:
        from tlb_agent.autonomy import get_autonomy_runtime

        runtime = get_autonomy_runtime()
        selected = list(
            (runtime.snapshot().get("web_world") or {}).get("selected_topics") or []
        )
        window_days = max(1, min(_MAX_DAYS, int(days or 7)))
        events, _ = runtime.query_events(
            from_ts=time.time() - window_days * 86_400,
            sources=["web"],
            limit=_QUERY_LIMIT,
        )
    except Exception as exc:  # noqa: BLE001
        return f"当下世界观察不可用：{exc}"
    facts = rank_consult_facts(
        query,
        parse_web_events(events),
        selected,
        limit=max(1, min(8, int(k or 5))),
    )
    body = format_world_lines(facts)
    if not body:
        return "当下世界记录里没有与该查询匹配的观察。"
    return "当下世界观察（记录，非实时搜索）：\n" + body
