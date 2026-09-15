"""Read the unified JSONL logs for diagnostics and self-inspection."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from langchain_core.tools import tool

from tlb_agent.core.observability import SOURCES, logs_root

MAX_LIMIT = 200
_LEVEL_RANK = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}


def _log_files(source: str | None) -> list[Path]:
    root = logs_root()
    names = [source] if source else list(SOURCES)
    files: list[Path] = []
    for name in names:
        directory = root / name
        if not directory.is_dir():
            continue
        files.extend(
            sorted(directory.glob("trilobite.jsonl*"), key=lambda path: path.stat().st_mtime)
        )
    return files


def _parse_since(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    match = re.fullmatch(r"(\d+)\s*([smhd])", text)
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        delta = {
            "s": timedelta(seconds=amount),
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
        }[unit]
        return datetime.now().astimezone() - delta
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _entry_time(entry: dict) -> datetime | None:
    ts = entry.get("ts")
    if not isinstance(ts, str):
        return None
    try:
        parsed = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def read_log_entries(
    *,
    source: str | None = None,
    level: str | None = None,
    since: str | None = None,
    pattern: str | None = None,
    limit: int = 50,
) -> list[dict]:
    capped = max(1, min(int(limit), MAX_LIMIT))
    min_rank = _LEVEL_RANK.get((level or "").upper(), 0)
    since_dt = _parse_since(since)
    matcher = re.compile(pattern) if pattern else None

    entries: list[dict] = []
    for path in reversed(_log_files(source)):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            if _LEVEL_RANK.get(str(entry.get("level", "")).upper(), 0) < min_rank:
                continue
            if since_dt is not None:
                observed = _entry_time(entry)
                if observed is None or observed < since_dt:
                    continue
            if matcher is not None and not matcher.search(str(entry.get("message", ""))):
                continue
            entries.append(entry)
            if len(entries) >= capped:
                return entries
    return entries


@tool
def read_logs(
    source: str = "",
    level: str = "",
    since: str = "",
    pattern: str = "",
    limit: int = 50,
) -> str:
    """读取本机统一日志（host/sidecar/ui 的 JSONL），用于排查问题与自我诊断。

    source: host|sidecar|ui（空 = 全部）。
    level: 最低级别 DEBUG|INFO|WARNING|ERROR|CRITICAL。
    since: ISO 时间，或相对最近窗口（如 "30m"、"2h"、"7d"）。
    pattern: 在 message 中匹配的正则（可选）。
    limit: 最多返回条数（1-200），按时间倒序。
    只读，不修改任何文件。
    """
    try:
        entries = read_log_entries(
            source=source.strip() or None,
            level=level.strip() or None,
            since=since.strip() or None,
            pattern=pattern.strip() or None,
            limit=limit,
        )
    except Exception as exc:  # noqa: BLE001 - tool must return text, never raise
        return f"读取日志失败: {exc}"
    if not entries:
        return "没有匹配的日志。"
    header = (
        f"返回 {len(entries)} 条（最多 {MAX_LIMIT}），来源={source or 'all'}，"
        f"level>={level or 'all'}，since={since or 'all'}"
    )
    body = "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries)
    return f"{header}\n{body}"
