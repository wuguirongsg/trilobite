"""笔记文本处理辅助函数。

Agent 的文件读写已统一走 `tools/files.py`（list_dir/read_file/write_file/edit_file），
本模块只保留被 `files.py` 与 `research_agent` 复用的纯文本切片、大纲与替换/插入逻辑。
"""

from __future__ import annotations

import re

DEFAULT_READ_LIMIT = 8000
MAX_READ_LIMIT = 12000
AT_MENTION_FULL_BODY_LIMIT = 8000

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


def slice_text(text: str, offset: int, limit: int) -> dict:
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if limit > MAX_READ_LIMIT:
        raise ValueError(f"limit exceeds max {MAX_READ_LIMIT}")
    offset = max(0, offset)
    total = len(text)
    if offset >= total:
        return {
            "content": "",
            "offset": offset,
            "next_offset": total,
            "total_chars": total,
            "has_more": False,
            "truncated": False,
        }
    end = min(total, offset + limit)
    content = text[offset:end]
    has_more = end < total
    return {
        "content": content,
        "offset": offset,
        "next_offset": end,
        "total_chars": total,
        "has_more": has_more,
        "truncated": has_more,
    }


def build_outline(text: str) -> list[dict]:
    items: list[dict] = []
    for m in _HEADING_RE.finditer(text):
        items.append({
            "level": len(m.group(1)),
            "title": m.group(2).strip(),
            "start_offset": m.start(),
        })
    return items


def format_read_result(meta: dict, *, outline: list[dict] | None = None) -> str:
    header = (
        f"path_meta: offset={meta['offset']} next_offset={meta['next_offset']} "
        f"total_chars={meta['total_chars']} has_more="
        f"{str(meta['has_more']).lower()} truncated={str(meta['truncated']).lower()}"
    )
    if outline is not None:
        if not outline:
            return header + "\n\n(outline empty — no markdown headings found)"
        lines = [
            f"- L{o['level']} @{o['start_offset']}: {o['title']}" for o in outline
        ]
        return header + "\n\n## Outline\n" + "\n".join(lines)
    return header + "\n\n" + meta["content"]


def apply_str_replace(
    body: str,
    old_str: str,
    new_str: str,
    *,
    replace_all: bool = False,
) -> tuple[str, int]:
    if not old_str:
        raise ValueError("old_str must be non-empty")
    count = body.count(old_str)
    if count == 0:
        raise ValueError("old_str not found")
    if count > 1 and not replace_all:
        raise ValueError(
            f"old_str matched {count}>1 times; widen context or set replace_all"
        )
    if replace_all:
        return body.replace(old_str, new_str), count
    return body.replace(old_str, new_str, 1), 1


def apply_insert(
    body: str,
    anchor: str,
    content: str,
    *,
    position: str = "after",
) -> str:
    if not anchor:
        raise ValueError("anchor must be non-empty")
    count = body.count(anchor)
    if count == 0:
        raise ValueError("anchor not found")
    if count > 1:
        raise ValueError(f"anchor matched {count}>1 times; widen unique anchor")
    idx = body.index(anchor)
    if position == "before":
        return body[:idx] + content + body[idx:]
    if position == "after":
        at = idx + len(anchor)
        return body[:at] + content + body[at:]
    raise ValueError("position must be 'before' or 'after'")


def compute_hint_next_offset(old_body: str, old_str: str, new_str: str) -> int:
    idx = old_body.index(old_str)
    return idx + len(new_str)
