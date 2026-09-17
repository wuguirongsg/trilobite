"""文件写入/编辑的结构化 diff（仅供 UI 展示，不进 LLM 上下文）。

设计约束（对应 REQ-10）：
- 本模块产出的数据只经 WebSocket 的 tool_end.display 字段下发给前端，
  **绝不**写入 ToolMessage.output，因此不会增加模型上下文长度。
- 展示需带上限保护：hunk 数、总行数、单行长度都要截断，防止巨大 diff 拖垮前端。
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

# 上限保护参数（REQ-10 验收标准）
MAX_HUNKS = 20
MAX_LINES = 400
MAX_LINE_CHARS = 500
# write_file 全量覆盖时，首尾各保留的上下文行数
COVER_HEAD_LINES = 80
COVER_TAIL_LINES = 40


@dataclass
class DiffLine:
    """单行展示数据。kind: context | add | del。行号为 1 基，none 表示该侧无此行。"""

    kind: str
    text: str
    old_no: int | None = None
    new_no: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "text": self.text,
            "old_no": self.old_no,
            "new_no": self.new_no,
        }


@dataclass
class DiffHunk:
    header: str
    lines: list[DiffLine] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"header": self.header, "lines": [ln.to_dict() for ln in self.lines]}


def _clip_line(text: str) -> str:
    if len(text) <= MAX_LINE_CHARS:
        return text
    return text[:MAX_LINE_CHARS] + "…"


def build_diff(old_text: str, new_text: str) -> dict[str, Any]:
    """生成结构化 diff。

    返回 dict，字段：
      - added / removed：增删行数统计
      - hunks：list[DiffHunk.to_dict()]
      - truncated：是否因上限被截断
      - omitted_hunks / omitted_lines：被省略的数量
      - full_cover：是否触发了「全量覆盖」的摘要策略
    """
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()

    added = 0
    removed = 0
    hunks: list[DiffHunk] = []
    current: DiffHunk | None = None
    total_lines = 0
    omitted_hunks = 0
    omitted_lines = 0
    truncated = False

    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    for group in matcher.get_grouped_opcodes(3):
        # group 首尾各含 3 行上下文
        first_old = group[0][1]
        first_new = group[0][3]
        header = f"@@ -{first_old + 1} +{first_new + 1} @@"

        if len(hunks) >= MAX_HUNKS:
            # 超上限：统计剩余增删但不渲染
            for tag, i1, i2, j1, j2 in group:
                if tag in ("replace", "delete"):
                    removed += i2 - i1
                if tag in ("replace", "insert"):
                    added += j2 - j1
            omitted_hunks += 1
            truncated = True
            continue

        current = DiffHunk(header=header)
        hunks.append(current)

        old_no = first_old + 1
        new_no = first_new + 1
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for k in range(i2 - i1):
                    if total_lines >= MAX_LINES:
                        omitted_lines += 1
                        truncated = True
                        continue
                    current.lines.append(
                        DiffLine("context", _clip_line(old_lines[i1 + k]), old_no + k, new_no + k)
                    )
                    total_lines += 1
                old_no += i2 - i1
                new_no += j2 - j1
            elif tag == "delete":
                for k in range(i2 - i1):
                    removed += 1
                    if total_lines >= MAX_LINES:
                        omitted_lines += 1
                        truncated = True
                        continue
                    current.lines.append(DiffLine("del", _clip_line(old_lines[i1 + k]), old_no + k, None))
                    total_lines += 1
                old_no += i2 - i1
            elif tag == "insert":
                for k in range(j2 - j1):
                    added += 1
                    if total_lines >= MAX_LINES:
                        omitted_lines += 1
                        truncated = True
                        continue
                    current.lines.append(DiffLine("add", _clip_line(new_lines[j1 + k]), None, new_no + k))
                    total_lines += 1
                new_no += j2 - j1
            else:  # replace
                for k in range(i2 - i1):
                    removed += 1
                    if total_lines >= MAX_LINES:
                        omitted_lines += 1
                        truncated = True
                        continue
                    current.lines.append(DiffLine("del", _clip_line(old_lines[i1 + k]), old_no + k, None))
                    total_lines += 1
                for k in range(j2 - j1):
                    added += 1
                    if total_lines >= MAX_LINES:
                        omitted_lines += 1
                        truncated = True
                        continue
                    current.lines.append(DiffLine("add", _clip_line(new_lines[j1 + k]), None, new_no + k))
                    total_lines += 1
                old_no += i2 - i1
                new_no += j2 - j1

    return {
        "added": added,
        "removed": removed,
        "hunks": [h.to_dict() for h in hunks],
        "truncated": truncated,
        "omitted_hunks": omitted_hunks,
        "omitted_lines": omitted_lines,
        "full_cover": False,
    }


def build_cover_summary(new_text: str, *, created: bool) -> dict[str, Any]:
    """全量覆盖 / 新建：不逐行铺满，只给首尾若干行的摘要。"""
    new_lines = new_text.splitlines()
    total = len(new_lines)
    if total <= COVER_HEAD_LINES + COVER_TAIL_LINES:
        head = new_lines
        tail: list[str] = []
    else:
        head = new_lines[:COVER_HEAD_LINES]
        tail = new_lines[-COVER_TAIL_LINES:]

    lines = [DiffLine("add", _clip_line(t), None, i + 1) for i, t in enumerate(head)]
    omitted = total - len(head) - len(tail)
    if tail:
        start_no = total - len(tail) + 1
        lines.extend(DiffLine("add", _clip_line(t), None, start_no + i) for i, t in enumerate(tail))

    return {
        "added": total,
        "removed": 0,
        "hunks": [DiffHunk(header="", lines=lines).to_dict()] if lines else [],
        "truncated": omitted > 0,
        "omitted_hunks": 0,
        "omitted_lines": omitted,
        "full_cover": True,
        "created": created,
    }
