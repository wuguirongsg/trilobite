"""按需工具包的「工具级检索」：让 Agent 不加载整包也能先找到具体工具。

检索是确定性字面打分（名称 > 用途 > 包关键词），不做向量，也不做加载。
命中结果里的 pack 字段交给 load_tool_pack 决定加载哪个包。
"""

from __future__ import annotations

import re

from langchain_core.tools import tool

from tlb_agent.tools.tool_packs import PACK_CATALOG

_SPLIT = re.compile(r"[\s,，、;；/|]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_MIN_TOKEN_LEN = 2


def _tokens(text: str) -> list[str]:
    """切词：先按标点/空白切，再对中文长片段补 2-gram。

    中文查询常无空格（「截图看看屏幕」），整串做子串匹配几乎必然落空，
    所以补 2-gram 提高在工具名与用途里的命中率。
    """
    out: list[str] = []
    for chunk in _SPLIT.split(text):
        if len(chunk) < _MIN_TOKEN_LEN:
            continue
        out.append(chunk)
        if len(chunk) > _MIN_TOKEN_LEN and _CJK.search(chunk):
            out.extend(chunk[i : i + 2] for i in range(len(chunk) - 1))
    return out


def search_catalog_tools(query: str, limit: int = 8) -> list[dict[str, str]]:
    """在全部按需包内按名称/用途/包关键词做字面检索，返回按分数排序的命中。"""
    text = (query or "").strip().casefold()
    if not text:
        return []
    tokens = _tokens(text)
    scored: list[tuple[float, str, str, str]] = []
    for pack_id, pack in PACK_CATALOG.items():
        pack_keyword_hit = any(kw.casefold() in text for kw in pack.keywords)
        for pack_tool in pack.tools:
            name = pack_tool.name.casefold()
            desc = (pack_tool.description or "").casefold()
            score = 0.0
            if text in name or text in desc:
                score += 2.0
            for tok in tokens:
                if tok in name:
                    score += 3.0
                elif tok in desc:
                    score += 1.0
            if pack_keyword_hit:
                score += 1.5
            if score <= 0:
                continue
            first_line = (pack_tool.description or "").strip().split("\n")[0][:70]
            scored.append((score, pack_id, pack_tool.name, first_line))
    scored.sort(key=lambda item: (-item[0], item[2]))
    return [
        {"tool": name, "pack": pack_id, "description": desc}
        for _, pack_id, name, desc in scored[: max(1, limit)]
    ]


def _pack_overview() -> str:
    return "、".join(f"{pid}（{pack.name}）" for pid, pack in PACK_CATALOG.items())


@tool
def search_tools(query: str, limit: int = 8) -> str:
    """在按需工具包里检索具体工具（按名称、用途、包关键词）。

    手头工具不够用、或不确定某个能力在哪个包时先调它。返回工具名、所属包与一句用途，
    再用 load_tool_pack("<包名>") 加载后即可调用。不要为了凑合拿不合适的工具硬做。
    """
    hits = search_catalog_tools(query, limit)
    if not hits:
        return f"未找到匹配工具。可按分区继续找：{_pack_overview()}"
    lines = [f"- {h['tool']}（包 {h['pack']}）{h['description']}" for h in hits]
    return "命中工具：\n" + "\n".join(lines) + "\n用 load_tool_pack('<包名>') 加载后调用。"
