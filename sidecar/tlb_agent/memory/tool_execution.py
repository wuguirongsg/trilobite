"""Request-local tool execution facts shared by chat and nested runtimes.

Task completion review must reason about what actually finished, not merely the
tool calls emitted by the outermost model.  This ledger deliberately stores a
small, serialisable summary so Deep Analysis and Plan runtimes can report their
internal work without leaking full tool inputs or outputs.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Literal


ToolExecutionStatus = Literal["success", "partial", "error", "denied", "cancelled"]
ToolExecutionSource = Literal["parent", "deep_analysis", "plan"]


@dataclass(frozen=True, slots=True)
class ToolExecutionRecord:
    name: str
    source: ToolExecutionSource
    status: ToolExecutionStatus
    output_summary: str = ""
    context: dict[str, Any] = field(default_factory=dict)

    def model_dump(self) -> dict[str, Any]:
        return asdict(self)


_DENIED_MARKERS = (
    "用户拒绝了执行授权",
    "无法请求用户授权",
    "操作已取消",
)
_ERROR_PREFIXES = (
    "工具执行错误:",
    "执行错误:",
    "拒绝写入：",
    "搜索失败:",
    "读取失败:",
    "未知工具:",
    "未知工具包",
    "授权登记失败:",
    "错误：",
    "❌",
)


def classify_tool_result(name: str, output: Any) -> ToolExecutionStatus:
    """Classify the explicit result contract without guessing task quality."""
    text = str(output or "").strip()
    if name in {"shell_exec", "shell_exec_global"}:
        header = text.partition("\n")[0]
        if header.startswith("执行错误:"):
            return "error"
        if header.startswith("shell="):
            # Shell output can contain arbitrary error/denial words; only the
            # executor's metadata, not a command's log text, determines status.
            code = re.search(r"\bexit_code=(-?\d+)(?:\s|$)", header)
            if code is not None:
                return "success" if int(code.group(1)) == 0 else "error"
            if text.partition("\n")[2].startswith("命令执行超时"):
                return "error"  # previous shell timeout result contract
    if any(marker in text for marker in _DENIED_MARKERS):
        return "denied"
    if text.startswith(_ERROR_PREFIXES):
        return "error"

    try:
        parsed = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        parsed = None

    if isinstance(parsed, dict):
        if parsed.get("ok") is False:
            return "error"
        if "error" in parsed and not parsed.get("ok"):
            return "error"
        if name == "run_deep_analysis" and parsed.get("ok") is True:
            artifact = parsed.get("artifact")
            if isinstance(artifact, dict) and artifact.get("partial") is True:
                return "partial"
    return "success"


class ToolExecutionLedger:
    """Append-only execution facts for one chat or plan run."""

    def __init__(self) -> None:
        self._records: list[ToolExecutionRecord] = []

    def record_result(
        self,
        name: str,
        *,
        source: ToolExecutionSource,
        output: Any,
        context: dict[str, Any] | None = None,
        status: ToolExecutionStatus | None = None,
    ) -> ToolExecutionRecord:
        text = str(output or "")
        record = ToolExecutionRecord(
            name=name,
            source=source,
            status=status or classify_tool_result(name, output),
            output_summary=text[:1000],
            context=dict(context or {}),
        )
        self._records.append(record)
        return record

    def record_error(
        self,
        name: str,
        *,
        source: ToolExecutionSource,
        error: Any,
        context: dict[str, Any] | None = None,
    ) -> ToolExecutionRecord:
        record = ToolExecutionRecord(
            name=name,
            source=source,
            status="error",
            output_summary=str(error or "")[:1000],
            context=dict(context or {}),
        )
        self._records.append(record)
        return record

    def snapshot(self) -> list[ToolExecutionRecord]:
        return list(self._records)

    def successful_tool_names(self) -> list[str]:
        return [record.name for record in self._records if record.status == "success"]
