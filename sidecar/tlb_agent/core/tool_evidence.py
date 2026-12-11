"""工具轨迹的证据行：一次调用只留一行可核对结论。

历史回放不能整段搬运工具输出（长会话实测近百万字符），但也不能留空——
「调过但没结果」会让模型重复调用，或把没做成的事当成做完了。这里把一次
调用压成一行 ``动作(关键参数) → 结论``：参数只保留能定位这次动作的字段，
结论只保留能核对的结论（退出码、行数、命中数、写入结果、失败原因）。

原始输出仍留在会话存储与运行账本里，需要细节时可以按动作重新取一次新鲜证据，
这比回放一段可能已被截断的旧输出更可靠。
"""

from __future__ import annotations

import re
from typing import Any

# 单条参数值上限：够写出完整命令/路径，又不至于把长参数带进历史。
MAX_ARG_CHARS = 120
# 整条证据行上限：一行就是一条证据，不展开。
MAX_EVIDENCE_CHARS = 220
# 参数摘要整体上限：一个调用最多一行参数。
MAX_ARGS_TOTAL_CHARS = 240

# 体积型参数：只报大小，绝不进历史（写入正文、代码、SQL、UI 组件树等）。
_BULK_ARG_KEYS = frozenset({
    "content", "text", "code", "script", "sql", "body", "data", "payload",
    "messages", "components", "rows", "value", "expression", "answer",
    "old_str", "new_str", "prompt", "description",
})

# 可核对的参数优先展示，顺序稳定（同一调用每次渲染都一样）。
_PRIORITY_ARG_KEYS = (
    "path", "file_path", "filepath", "target", "dest", "pattern", "glob",
    "command", "query", "url", "name", "title", "tool_name", "skill_id",
    "task_id", "schedule_id", "call_id",
)

_SHELL_TOOLS = frozenset({"shell_exec", "shell_exec_global"})
_READ_TOOLS = frozenset({
    "read_file", "read_text", "read_document", "read_pdf",
    "read_word", "read_excel", "read_pptx",
})
_WRITE_TOOLS = frozenset({"write_file", "edit_file"})
_SEARCH_TOOLS = frozenset({
    "search_files", "search_workspace_semantic", "web_search", "search_arxiv",
    "search_github", "search_wikipedia", "search_academic", "search_memory",
})

_LINES_META = re.compile(r"lines=(\d+)-(\d+)/(\d+)")
_TRACEBACK_HEAD = "Traceback (most recent call last):"
# 装饰行不含结论：纯符号分隔线、首尾同款符号包裹的横幅、pytest 进度条。
# 取「首个有效行」时若撞上这些，会把「=== 标题 ===」当成工具结论。
_DECORATION_ONLY = re.compile(r"^[\s=#*~_+\-|/\\·.,:;!?\[\](){}<>\"'`]+$")
_BANNER_WRAP = re.compile(r"^([=\-#*~_+])\1{1,}\s*\S.*?\s*\1{2,}$")
_PROGRESS_LINE = re.compile(r"^\s*[.sFExX ]*\[\s*\d{1,3}%\]\s*$")
_EXIT_CODE = re.compile(r"exit_code=(-?\d+)")
_HIT_COUNT = re.compile(r"(?:返回|命中|found)\s*(\d+)\s*(?:条|个|hits?)", re.IGNORECASE)
_WROTE_PREFIXES = ("已更新：", "已创建：", "已写入：", "已保存：", "已删除：")

# 这些行是运行时包装头，不是工具结论。
_HEADER_PREFIXES = (
    "shell=", "path_meta:", "cargo_target_dir=", "timeout_seconds=",
    "encoding=", "exit_code=",
)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _one_line(text: str) -> str:
    """证据必须是单行：折叠换行与连续空白，避免撑开历史结构。"""
    return " ".join(text.split())


def _render_arg_value(value: Any) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        text = _one_line(value)
        if not text:
            return None
        text = _clip(text, MAX_ARG_CHARS)
        if any(ch.isspace() for ch in text) or "," in text:
            return f'"{text}"'
        return text
    return None


def _bulk_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (list, tuple)):
        return len(value)
    if isinstance(value, dict):
        return len(value)
    return 0


def summarize_tool_args(args: Any) -> str:
    """把一次调用的参数压成 ``k=v, k=v`` 的一行摘要。

    只保留能定位这次动作的字段；体积型参数（正文/代码/SQL/组件树）只报大小。
    未知但短小的标量参数会追加在后面，上限固定，渲染结果可预测。
    """
    if not isinstance(args, dict) or not args:
        return ""

    parts: list[str] = []
    used: set[str] = set()
    total = 0

    def _append(key: str, piece: str) -> bool:
        nonlocal total
        cost = len(piece) + (2 if parts else 0)
        if total + cost > MAX_ARGS_TOTAL_CHARS:
            return False
        parts.append(piece)
        used.add(key)
        total += cost
        return True

    for key in _PRIORITY_ARG_KEYS:
        if key not in args:
            continue
        rendered = _render_arg_value(args[key])
        if rendered:
            if not _append(key, f"{key}={rendered}"):
                return ", ".join(parts)

    for key, value in args.items():
        if key in used or key in _BULK_ARG_KEYS:
            continue
        rendered = _render_arg_value(value)
        if rendered and not _append(key, f"{key}={rendered}"):
            break

    for key in _BULK_ARG_KEYS:
        if key in args:
            size = _bulk_size(args[key])
            if size:
                unit = "项" if isinstance(args[key], (list, tuple, dict)) else "字符"
                _append(key, f"{key}=<{size}{unit}>")

    return ", ".join(parts)


def _is_decoration(line: str) -> bool:
    """这条行只是排版，不含任何可核对结论。"""
    return bool(
        _DECORATION_ONLY.match(line)
        or _BANNER_WRAP.match(line)
        or _PROGRESS_LINE.match(line)
    )


def _first_content_line(text: str, *, skip_decoration: bool = True) -> str:
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(_HEADER_PREFIXES):
            continue
        if skip_decoration and _is_decoration(line):
            continue
        return line
    return ""


def _failure_reason(text: str) -> str:
    """失败原因：首行是真实错误就用它，只有 traceback 才往下找异常行。"""
    first = _first_content_line(text)
    if first and not first.startswith((_TRACEBACK_HEAD, 'File "')):
        return first
    for raw in reversed(text.splitlines()):
        line = raw.strip()
        if not line or line.startswith(_HEADER_PREFIXES):
            continue
        if line.startswith(_TRACEBACK_HEAD) or line.startswith('File "'):
            continue
        if _is_decoration(line):
            continue
        return line
    return _first_content_line(text, skip_decoration=False)


def _shell_evidence(name: str, text: str) -> str:
    match = _EXIT_CODE.search(text)
    body = text.split("\n", 1)[1] if "\n" in text else ""
    if match:
        code = match.group(1)
        # 非零退出码是失败语义：结论要能说清为什么失败，异常末行比 traceback 头有用。
        first = _first_content_line(body) if code == "0" else _failure_reason(body)
        head = f"exit={code}"
        return f"{head} · {first}" if first else head
    return _first_content_line(body)


def _read_evidence(text: str) -> str:
    match = _LINES_META.search(text)
    first = _first_content_line(text)
    if match:
        total_lines = match.group(3)
        head = f"已读 {total_lines} 行"
        return f"{head} · {first}" if first else head
    return first


def _search_evidence(text: str) -> str:
    match = _HIT_COUNT.search(text)
    # 首行往往就是「返回 N 条：」这类计数行，跳过它取第一条真实命中。
    first = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(_HEADER_PREFIXES) or _is_decoration(line):
            continue
        if _HIT_COUNT.search(line):
            continue
        first = line
        break
    if match:
        head = f"命中 {match.group(1)} 条"
        return f"{head} · {first}" if first else head
    return first


def _write_evidence(text: str) -> str:
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(_WROTE_PREFIXES):
            return line
    return _first_content_line(text)


def build_tool_evidence(name: str, output: Any, ok: bool = True) -> str:
    """把一次工具调用压成一行可核对结论。

    失败优先报原因；成功按工具语义抽取（退出码 / 行数 / 命中数 / 写入结果），
    其余工具取首个有效输出行。任何分支都返回单行、受长度上限约束。
    """
    text = str(output or "").strip()
    tool = (name or "").strip()

    if not text:
        return "无输出"

    if not ok:
        return _clip(_one_line(f"失败：{_failure_reason(text)}"), MAX_EVIDENCE_CHARS)

    if tool in _SHELL_TOOLS:
        evidence = _shell_evidence(tool, text)
    elif tool in _READ_TOOLS:
        evidence = _read_evidence(text)
    elif tool in _SEARCH_TOOLS:
        evidence = _search_evidence(text)
    elif tool in _WRITE_TOOLS:
        evidence = _write_evidence(text)
    else:
        evidence = _first_content_line(text)

    if not evidence:
        # 全是装饰行时宁可不加工，也不编造结论。
        evidence = _first_content_line(text, skip_decoration=False) or text[:MAX_EVIDENCE_CHARS]
    return _clip(_one_line(evidence), MAX_EVIDENCE_CHARS)
