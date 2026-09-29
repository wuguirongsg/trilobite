"""笔记文本处理辅助函数。

Agent 的文件读写已统一走 `tools/files.py`（list_dir/read_file/write_file/edit_file），
本模块只保留被 `files.py` 与 `research_agent` 复用的纯文本切片、大纲与替换/插入逻辑。
"""

from __future__ import annotations

import re

DEFAULT_READ_LIMIT = 8000
MAX_READ_LIMIT = 12000
AT_MENTION_FULL_BODY_LIMIT = 8000
# A1 兜底：unit="line" 时单次返回内容的字符预算，超出则在字符处截断并标记。
LINE_CHAR_BUDGET = 24000
VALID_UNITS = ("line", "char")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


def _line_index(text: str) -> tuple[list[int], int]:
    """返回 (每行起始字符偏移列表, 总行数)。

    行以 \\n 为界。若文本以 \\n 结尾，末尾空串不计为额外一行；
    空文本总行数为 1。与主流编辑器/`wc -l` 口径一致。
    """
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    if len(starts) > 1 and starts[-1] == len(text):
        starts.pop()
    return starts, len(starts)


def slice_text(
    text: str,
    offset: int,
    limit: int,
    *,
    unit: str = "line",
    char_offset: int = 0,
) -> dict:
    """按 unit 分页切片。

    unit="line"（默认）：offset 为 1 基行号，offset<=1 均视为文件头；limit 为行数。
      返回 meta 含 lines="x-y/total"、total_lines、next_line；单次内容超
      LINE_CHAR_BUDGET 时在字符处截断并置 truncated_by_chars=true。
      char_offset：行内字符偏移（仅 unit="line" 且 truncated_by_chars 续读时使用）。
      当发生行内截断时，返回 next_char_offset>0，续读应传
      offset=next_line, char_offset=next_char_offset，以保证不重复、不遗漏。
    unit="char"：offset/limit 为字符语义，行为与历史版本一致。
    """
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if unit not in VALID_UNITS:
        raise ValueError(f"未知 unit: {unit}（支持 line|char）")

    if unit == "char":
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
                "unit": "char",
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
            "unit": "char",
        }

    # unit == "line"
    starts, total_lines = _line_index(text)
    start_line = max(1, offset) if offset and offset > 1 else 1
    if start_line > total_lines:
        return {
            "content": "",
            "offset": offset,
            "line_start": total_lines,
            "line_end": total_lines - 1,
            "next_line": total_lines,
            "next_char_offset": 0,
            "lines": f"{total_lines}-{total_lines - 1}/{total_lines}",
            "total_lines": total_lines,
            "total_chars": len(text),
            "has_more": False,
            "truncated": False,
            "truncated_by_chars": False,
            "unit": "line",
        }
    end_line = min(total_lines, start_line + limit - 1)
    char_start = starts[start_line - 1]
    # 行内续读：调用方显式给出 char_offset，从该行内偏移起继续（不重复已读内容）。
    in_line = max(0, char_offset)
    if in_line:
        line_end_abs = starts[start_line] if start_line < total_lines else len(text)
        char_start = min(char_start + in_line, line_end_abs)
    char_end = starts[end_line] if end_line < total_lines else len(text)
    content = text[char_start:char_end]
    has_more = end_line < total_lines
    truncated_by_chars = False
    next_char_offset = 0
    # A1 兜底：预算内优先完整行；超出则在字符处截断，并给出该行内续读位。
    if len(content) > LINE_CHAR_BUDGET:
        content = content[:LINE_CHAR_BUDGET]
        truncated_by_chars = True
        # 续读仍在本行内：next_line 指向本行，next_char_offset 为行内已读字符数。
        next_line = start_line
        next_char_offset = (char_start - starts[start_line - 1]) + len(content)
    else:
        next_line = end_line + 1 if end_line < total_lines else total_lines
    return {
        "content": content,
        "offset": offset,
        "char_offset": in_line,
        "line_start": start_line,
        "line_end": end_line,
        "next_line": next_line,
        "next_char_offset": next_char_offset,
        "lines": f"{start_line}-{end_line}/{total_lines}",
        "total_lines": total_lines,
        "total_chars": len(text),
        "has_more": has_more or truncated_by_chars,
        "truncated": has_more or truncated_by_chars,
        "truncated_by_chars": truncated_by_chars,
        "unit": "line",
    }


def build_outline(text: str) -> list[dict]:
    items: list[dict] = []
    for m in _HEADING_RE.finditer(text):
        items.append({
            "level": len(m.group(1)),
            "title": m.group(2).strip(),
            "start_offset": m.start(),
            "line": text.count("\n", 0, m.start()) + 1,
        })
    return items


def format_read_result(meta: dict, *, outline: list[dict] | None = None) -> str:
    if meta.get("unit") == "line":
        header = (
            f"path_meta: unit=line offset={meta['offset']} lines={meta['lines']} "
            f"total_lines={meta['total_lines']} next_line={meta['next_line']} "
            f"total_chars={meta['total_chars']} has_more="
            f"{str(meta['has_more']).lower()} truncated={str(meta['truncated']).lower()}"
        )
        if meta.get("truncated_by_chars"):
            header += " truncated_by_chars=true"
            if meta.get("next_char_offset"):
                header += f" next_char_offset={meta['next_char_offset']}"
    else:
        header = (
            f"path_meta: unit=char offset={meta['offset']} next_offset={meta['next_offset']} "
            f"total_chars={meta['total_chars']} has_more="
            f"{str(meta['has_more']).lower()} truncated={str(meta['truncated']).lower()}"
        )
    if outline is not None:
        if not outline:
            return header + "\n\n(outline empty — no markdown headings found)"
        lines = [
            f"- L{o['level']} @line {o.get('line', '?')} ({o['start_offset']}): {o['title']}"
            for o in outline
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
