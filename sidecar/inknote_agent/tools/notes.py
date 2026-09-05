"""笔记构建、编辑与检索工具。

create_note / edit_note 通过 Rust host API 落盘（单写入者原则）。
list_notes / read_note / search_notes_text 仍为只读直读 vault。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from langchain_core.tools import tool

from inknote_agent.core import host_client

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


def _vault_path() -> Path:
    from inknote_agent.core.settings import AgentSettings

    s = AgentSettings()
    if not s.inknote_vault_path:
        raise ValueError("vault path 未配置")
    return Path(s.inknote_vault_path).resolve()


@tool
def create_note(
    title: str,
    content: str,
    tags: list[str] | None = None,
    source: str = "",
    folder: str = "",
) -> str:
    """将研究结果整理为正式笔记，保存到 vault 并建立索引。

    title:   笔记标题
    content: 笔记正文（Markdown 格式）
    tags:    标签列表，如 ["AI", "研究"]（可选）
    source:  来源说明，如原始 URL 或文件名（可选）
    folder:  保存到 vault 内的子目录（可选，默认根目录）

    调用成功后，vault 中会出现对应 .md 文件，并自动完成 git commit 和索引更新。
    """
    try:
        from inknote_agent.memory.pre_save_reflect import pre_save_check

        check = pre_save_check(
            title=title,
            content=content,
            enabled=True,  # 空稿硬闸；任务完成复盘由 run_chat 结束前负责
        )
        if not check["ok"]:
            return str(check["message"])

        saved = host_client.save_note(
            title=title,
            body=content,
            tags=tags,
            source=source,
            folder=folder,
        )
        note_id = saved.get("note_id", "")
        return f"笔记已保存：{note_id}（{len(content)} 字）"
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"保存失败: {e}"


def _parse_note(note_path: Path) -> tuple[dict, str]:
    """解析笔记为 (front_matter_dict, body)。front matter 不存在时返回 ({}, 全文)。"""
    text = note_path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    end = text.find("---", 3)
    if end == -1:
        return {}, text
    try:
        fm: dict = yaml.safe_load(text[3:end]) or {}
    except Exception:
        fm = {}
    body = text[end + 3 :].lstrip("\n")
    return fm, body


@tool
def edit_note(
    path: str,
    content: str = "",
    tags: list[str] | None = None,
    mode: str = "replace",
    old_str: str = "",
    new_str: str = "",
    replace_all: bool = False,
    anchor: str = "",
    position: str = "after",
) -> str:
    """编辑 vault 笔记正文（保留 front matter），经 host API 落盘。

    path: 相对 vault 根目录路径
    mode:
      - replace: 用 content 整篇替换正文
      - append: 在正文末尾追加 content
      - str_replace: 将 old_str 替换为 new_str（new_str="" 即删除）；默认要求唯一匹配
      - insert: 在唯一 anchor 的 before/after 插入 content
    """
    try:
        vault = _vault_path()
        target = (vault / path).resolve()
        if not str(target).startswith(str(vault)):
            return f"路径不在 vault 范围内: {path}"
        if not target.exists():
            return f"笔记不存在: {path}"
        if not target.is_file():
            return f"不是文件: {path}"

        if mode not in {"replace", "append", "str_replace", "insert"}:
            return f"未知 mode: {mode}（支持 replace|append|str_replace|insert）"

        note_id = str(target.relative_to(vault)).replace("\\", "/")
        snapshot = host_client.get_note_snapshot(note_id)
        if snapshot.get("encrypted") or snapshot.get("locked"):
            return "笔记已加密且当前不可编辑，请先在 InkNote 中解锁。"
        old_body = str(snapshot.get("body") or "")

        hint: int | None = None
        matched: int | None = None
        if mode == "replace":
            new_body = content
        elif mode == "append":
            new_body = (
                (old_body.rstrip("\n") + "\n\n" + content) if content else old_body
            )
        elif mode == "str_replace":
            new_body, matched = apply_str_replace(
                old_body, old_str, new_str, replace_all=replace_all
            )
            if matched == 1:
                hint = compute_hint_next_offset(old_body, old_str, new_str)
        elif mode == "insert":
            new_body = apply_insert(old_body, anchor, content, position=position)
        saved = host_client.apply_note_body_draft(
            note_id=note_id,
            expected_revision=str(snapshot["revision"]),
            body=new_body,
            tags=tags,
        )
        parts = [
            f"笔记已更新：{saved.get('note_id', note_id)}",
            "updated=true",
            f"mode={mode}",
            f"body_chars={len(new_body)}",
        ]
        if matched is not None:
            parts.append(f"matched_count={matched}")
        if hint is not None:
            parts.append(f"hint_next_offset={hint}")
        return " ".join(parts)

    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"编辑失败: {e}"


@tool
def list_notes(folder: str = "", recursive: bool = True) -> str:
    """列出 vault 中的笔记文件（路径 + 标题），用于浏览笔记库结构或定位笔记路径。

    folder:    相对于 vault 根目录的子目录（默认为 vault 根目录，即列出全部笔记）
    recursive: 是否递归列出子目录（默认 True）

    返回格式：每行 "[相对路径] | [标题]"，可将路径直接传给 read_note 或 edit_note。
    """
    try:
        vault = _vault_path()
        base = (vault / folder).resolve() if folder else vault
        if not str(base).startswith(str(vault)):
            return f"路径不在 vault 范围内: {folder}"
        if not base.exists():
            return f"目录不存在: {folder or '(vault 根目录)'}"

        pattern = "**/*.md" if recursive else "*.md"
        notes = sorted(base.glob(pattern))

        if not notes:
            return "没有找到笔记。"

        lines = []
        for p in notes:
            rel = p.relative_to(vault)
            title = ""
            try:
                head = p.read_text(encoding="utf-8", errors="replace")[:500]
                if head.startswith("---"):
                    end = head.find("---", 3)
                    if end != -1:
                        parsed = yaml.safe_load(head[3:end]) or {}
                        title = parsed.get("title", "")
            except Exception:
                pass
            title = title or p.stem
            lines.append(f"{rel} | {title}")

        return f"共 {len(lines)} 篇笔记：\n" + "\n".join(lines)

    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"列举失败: {e}"


@tool
def read_note(
    path: str,
    offset: int = 0,
    limit: int = DEFAULT_READ_LIMIT,
    outline_only: bool = False,
) -> str:
    """读取 vault 笔记（含 front matter）。默认分段：offset/limit（字符）。

    path: 相对于 vault 根目录的笔记路径
    offset: 字符起点（默认 0）
    limit: 本段最大字符数（默认 8000，上限 12000）
    outline_only: True 时只返回标题大纲与 start_offset

    长文请根据返回的 has_more / next_offset 循环读取。
    """
    try:
        vault = _vault_path()
        target = (vault / path).resolve()
        if not str(target).startswith(str(vault)):
            return f"路径不在 vault 范围内: {path}"
        if not target.exists():
            return f"笔记不存在: {path}"
        if not target.is_file():
            return f"不是文件: {path}"

        fm, content = _parse_note(target)
        if fm.get("encrypted"):
            return "笔记已加密且当前不可读取，请先在 InkNote 中解锁。"
        if outline_only:
            outline = build_outline(content)
            meta = {
                "content": "",
                "offset": 0,
                "next_offset": 0,
                "total_chars": len(content),
                "has_more": False,
                "truncated": False,
            }
            return format_read_result(meta, outline=outline)

        meta = slice_text(content, offset, limit)
        return format_read_result(meta)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"读取失败: {e}"


@tool
def search_notes_text(query: str, folder: str = "", case_sensitive: bool = False) -> str:
    """在 vault 笔记正文中做关键词文本搜索，返回匹配行及上下文。

    query:          要搜索的关键词或短语
    folder:         限定搜索范围到某个子目录（默认搜索全部笔记）
    case_sensitive: 是否区分大小写（默认不区分）

    适合精确查找笔记名称、特定概念、代码片段等，与 search_notes_semantic 互补。
    返回格式：每条匹配显示文件路径、行号和上下文（前后各 1 行）。
    """
    try:
        vault = _vault_path()
        base = (vault / folder).resolve() if folder else vault
        if not str(base).startswith(str(vault)):
            return f"路径不在 vault 范围内: {folder}"

        notes = sorted(base.glob("**/*.md"))
        if not notes:
            return "没有找到任何笔记。"

        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(re.escape(query), flags)

        results = []
        for note_path in notes:
            try:
                lines = note_path.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:
                continue
            for i, line in enumerate(lines):
                if pattern.search(line):
                    rel = note_path.relative_to(vault)
                    ctx_start = max(0, i - 1)
                    ctx_end = min(len(lines), i + 2)
                    ctx = "\n".join(
                        f"  {'>' if j == i else ' '} L{j+1}: {lines[j]}"
                        for j in range(ctx_start, ctx_end)
                    )
                    results.append(f"[{rel}]\n{ctx}")
                    if len(results) >= 50:
                        break
            if len(results) >= 50:
                break

        if not results:
            return f"没有找到包含「{query}」的笔记。"

        header = f"搜索「{query}」，共找到 {len(results)} 处匹配：\n\n"
        return header + "\n\n".join(results)

    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"搜索失败: {e}"
