"""Consult recorded current-world observations without a live web search."""

from __future__ import annotations

import time

from langchain_core.tools import tool

from tlb_agent.autonomy.world_context import (
    format_world_lines,
    order_consult_facts,
    parse_web_events,
)

_MAX_DAYS = 730
_MAX_RESULTS = 30
_QUERY_LIMIT = 1000


@tool
def consult_world(query: str, days: int = 7, k: int = 8, offset: int = 0) -> str:
    """查阅自主层已经记录的当下世界观察（订阅源与搜索标题）。

    在判断当前问题需要结合当下事态之后调用：先查已有记录，不是当场搜网。
    没有命中就说没有，再决定是否改用 web_search；不要把预训练知识当成刚发生的事。
    命中较多时结果会提示总条数，可提高 k 或用 offset 继续翻页。

    query: 主题、实体或问题摘要
    days: 回溯最近多少天的记录，默认 7，最多 730
    k: 返回条数，默认 8，最多 30
    offset: 跳过前多少条（翻页），默认 0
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
    ordered = order_consult_facts(query, parse_web_events(events), selected)
    start = max(0, int(offset or 0))
    window = max(1, min(_MAX_RESULTS, int(k or 8)))
    page = ordered[start : start + window]
    if not page:
        if ordered:
            return f"当下世界记录里命中 {len(ordered)} 条，offset={start} 超出范围。"
        return "当下世界记录里没有与该查询匹配的观察。"
    body = format_world_lines(page)
    returned = start + len(page)
    header = "当下世界观察（记录，非实时搜索）："
    if returned < len(ordered):
        header += (
            f"\n命中 {len(ordered)} 条，本次返回第 {start + 1}-{returned} 条；"
            f"可用 offset={returned} 继续翻页。"
        )
    else:
        header += f"\n命中 {len(ordered)} 条。"
    return header + "\n" + body
