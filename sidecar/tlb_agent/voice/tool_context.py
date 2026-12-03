"""Bounded, turn-local evidence for the voice model's tool loop."""
from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage


RECENT_CHARS = 18_000
RECENT_BATCHES = 3
INDEX_CHARS = 5_000
ARCHIVE_CHARS = 768_000
ARCHIVE_RECORDS = 96
PAGE_CHARS = 4_000

_RECEIPT_FIELDS = (
    "ok", "error", "error_code", "status", "message", "tool_task_id", "tool_name", "requires_scope_check",
    "requires_refresh", "submission_status", "draft_id", "job_id", "package_id", "request_id",
    "result_id", "revision", "state_seq", "shown", "saved", "display_requested", "playback_completed",
    "playback_id", "response_text", "confirmed", "wait_id", "handle", "task_id", "project_id",
    "source", "fetched_at", "cached", "next_offset", "next_line", "next_char_offset", "truncated",
    "partial", "index_ready", "exit_code", "requires_followup", "expected_revision", "next_task_offset",
    "next_reply_offset", "scope_revision", "skipped", "failed_checks", "url", "tool_ref",
    "offset", "content_hash", "total_lines", "total_chars", "content_chars",
    "page", "pageCount",
)
_ARG_FIELDS = (
    "action", "draft_id", "result_id", "revision", "title", "project_id", "segment_id", "view",
    # 检索与读取类参数。索引里没有它们，模型就看不出「上次查的是什么」，
    # 只能把同一次检索重做一遍——这是重复工具调用最直接的来源。
    "query", "query_text", "path", "file_path", "url", "prompt", "expression", "speaker",
    "offset", "limit", "char_offset",
)
_CONTENT_TOOLS = frozenset({"read_file", "read_pptx", "read_pdf", "read_word", "read_excel"})
_CONTENT_METADATA = ("offset", "content_hash", "total_lines", "total_chars", "next_offset", "next_line",
                     "next_char_offset", "truncated")
_EXCERPT_KEYS = {
    "message", "response_text", "title", "query", "query_text", "path", "file_path", "url",
    "prompt", "expression",
}
# 折叠进索引后仍保留的结果标题预览：模型看到标题就知道够不够，不必重新检索。
_PREVIEW_COLLECTIONS = ("hits", "matches", "results", "items", "entries", "records", "articles", "pages")
_PREVIEW_TITLE_KEYS = ("title", "headline", "name", "path", "subject")
PREVIEW_ITEMS = 3
PREVIEW_CHARS = 60


def _metadata(value: dict, keys: tuple[str, ...]) -> dict:
    result = {}
    for key in keys:
        item = value.get(key)
        if isinstance(item, (int, float, bool)):
            result[key] = item
        elif isinstance(item, str):
            # Mark previews explicitly. Do not manufacture shortened handles.
            if key in _EXCERPT_KEYS and len(item) > 240:
                result[f"{key}_excerpt"] = item[:240]
            elif len(item) <= 512:
                result[key] = item
        elif item is None and key in value and key.startswith("next_"):
            result[key] = None  # EOF is evidence too; omitted is not the same as finished.
    return result


def _preview(payload: dict) -> tuple[str, ...]:
    """Collect a few result titles so a folded batch still shows what came back."""
    for key in _PREVIEW_COLLECTIONS:
        values = payload.get(key)
        if not isinstance(values, list):
            continue
        titles: list[str] = []
        for item in values:
            if isinstance(item, dict):
                for title_key in _PREVIEW_TITLE_KEYS:
                    text = item.get(title_key)
                    if isinstance(text, str) and text.strip():
                        titles.append(text.strip()[:PREVIEW_CHARS])
                        break
            elif isinstance(item, str) and item.strip():
                titles.append(item.strip()[:PREVIEW_CHARS])
            if len(titles) >= PREVIEW_ITEMS:
                break
        if titles:
            return tuple(titles)
    return ()


@dataclass
class _Record:
    record_id: str
    batch: int
    name: str
    call_id: str
    arguments: str
    result: str
    receipt: dict
    scoped: bool
    preview: tuple[str, ...] = ()
    has_content: bool = False

    @property
    def size(self) -> int:
        return (len(self.arguments) + len(self.result) + len(self.name) + len(self.call_id) + 100
                + sum(len(item) for item in self.preview))

    def index_entry(self) -> dict:
        entry = {"record_id": self.record_id, "tool": self.name,
                 **self.receipt, **({"scope_recheck_required": True} if self.scoped else {})}
        if self.preview:
            entry["result_preview"] = list(self.preview)
        return entry


class VoiceToolContext:
    def __init__(self, scoped_tools: set[str]):
        self.scoped_tools = scoped_tools
        self.records: deque[_Record] = deque()
        self.namespace = uuid4().hex
        self.next_number = 1
        self.batch = 0
        self.size = 0
        self.evicted = False

    def _record(self, call: dict, result: dict, batch: int, record_id: str) -> _Record:
        scoped = call["name"] in self.scoped_tools or (
            call["name"] == "query_status" and
            (result.get("tool_name") in self.scoped_tools or result.get("requires_scope_check")
             or result.get("requires_refresh")))
        receipt = _metadata(result, _RECEIPT_FIELDS)
        if isinstance(result.get("arguments"), dict):
            receipt.update(_metadata(result["arguments"], _ARG_FIELDS + ("page",)))
        if isinstance(result.get("content_metadata"), dict) and result["content_metadata"]:
            receipt["content_metadata"] = _metadata(
                result["content_metadata"], _CONTENT_METADATA + ("path", "content_chars"))
        payload = result.get("result")
        if isinstance(payload, str) and result.get("tool_name") and len(payload) <= ARCHIVE_CHARS:
            try:
                payload = json.loads(payload)
            except ValueError:
                pass
        data = payload.get("data") if isinstance(payload, dict) else None
        has_content = ((result.get("tool_name") or call["name"]) in _CONTENT_TOOLS
                       and isinstance(data, dict) and isinstance(data.get("content"), str)
                       and bool(data["content"]) and payload.get("ok") is True)
        if isinstance(payload, dict):
            reference = _metadata(payload, ("ok", "error", "error_code", "truncated") if scoped else _RECEIPT_FIELDS)
            if isinstance(payload.get("receipt"), dict) and not scoped:
                reference["receipt"] = _metadata(payload["receipt"], _RECEIPT_FIELDS + ("actionId",))
                if isinstance(payload["receipt"].get("result"), dict):
                    reference["receipt"]["result"] = _metadata(
                        payload["receipt"]["result"], ("path", "page", "pageCount", "state_seq"))
            if isinstance(data, dict):
                details = _metadata(data, _CONTENT_METADATA)
                if isinstance(data.get("content"), str):
                    details["content_chars"] = len(data["content"])
                if details:
                    reference["data"] = details
            if reference:
                receipt["result_ref"] = reference
        receipt.update({key: value for key, value in _metadata(call["args"], _ARG_FIELDS).items()
                        if key not in receipt})
        preview_source = payload if isinstance(payload, dict) else result
        preview = _preview(preview_source) if isinstance(preview_source, dict) and not scoped else ()
        return _Record(record_id, batch, call["name"], call["id"],
                       json.dumps(call["args"], ensure_ascii=False),
                       json.dumps(result, ensure_ascii=False), receipt, bool(scoped), preview, has_content)

    def _trim(self) -> None:
        while self.size > ARCHIVE_CHARS or len(self.records) > ARCHIVE_RECORDS:
            self.size -= self.records.popleft().size
            self.evicted = True

    def append(self, calls: list[dict], results: list[dict]) -> None:
        self.batch += 1
        for call, result in zip(calls, results, strict=True):
            record = self._record(call, result, self.batch, f"{self.namespace}-{self.next_number}")
            self.next_number += 1
            self.records.append(record)
            self.size += record.size
            self._trim()

    def receipts(self, values: list[dict], key: str) -> None:
        unmatched = []
        for value in values:
            matching = next((i for i in range(len(self.records) - 1, -1, -1)
                             if self.records[i].receipt.get("tool_task_id") == value["tool_task_id"]), None)
            if matching is None:
                unmatched.append(value)
                continue
            previous = self.records[matching]
            call = {"name": previous.name, "id": previous.call_id, "args": json.loads(previous.arguments)}
            updated = self._record(call, value, previous.batch, previous.record_id)
            self.size += updated.size - previous.size
            self.records[matching] = updated
        self._trim()
        if unmatched:
            self.append([{"name": "query_status", "args": {"tool_task_id": value["tool_task_id"]},
                          "id": f"receipt-{self.namespace}-{key}-{index}"}
                         for index, value in enumerate(unmatched)], unmatched)

    def clear_project(self) -> None:
        self.records = deque(record for record in self.records if not record.scoped)
        self.size = sum(record.size for record in self.records)

    def read(self, record_id: str, field: str, offset: int) -> dict:
        record = next((entry for entry in self.records if entry.record_id == record_id), None)
        if record is None or record.name == "read_voice_tool_context":
            return {"ok": False, "error": "context_record_unavailable"}
        if record.scoped:
            return {"ok": False, "error": "scope_recheck_required",
                    "message": "请用原只读工具重新核对当前范围，或用查询编号读取回执。",
                    **_metadata(record.receipt, ("tool_task_id",))}
        body = record.arguments if field == "arguments" else record.result
        end = offset + PAGE_CHARS
        return {"ok": True, "record_id": record_id, "field": field, "encoding": "json",
                "text": body[offset:end], "next_offset": end if end < len(body) else None}

    def model_messages(self, *, scope_revision: int | None = None) -> tuple[list, bool, int]:
        """Keep authentic call/result pairs. Omitted pairs become a labeled index."""
        if scope_revision is not None:
            self.records = deque(record for record in self.records if not record.scoped
                                 or record.receipt.get("scope_revision", scope_revision) == scope_revision)
            self.size = sum(record.size for record in self.records)
        kept = []
        folded = []
        remaining = RECENT_CHARS
        for record in reversed(self.records):
            # Keep read bodies under the same character budget across planning rounds.
            if (record.batch > self.batch - RECENT_BATCHES or record.has_content) and record.size <= remaining:
                kept.append(record)
                remaining -= record.size
            elif record.name != "read_voice_tool_context":
                folded.append(record)
        messages = []
        index = []
        index_size = 0
        # Keep the original visual evidence and last user feedback discoverable
        # even after several build/validate calls.
        important = {"inspect_screen", "inspect_camera", "wait_for_user_response", "load_presentation"}
        prioritized = []
        for record in folded:
            if record.name in important:
                prioritized.append(record)
                important.remove(record.name)
        priority_ids = {record.record_id for record in prioritized}
        for record in prioritized + [record for record in folded if record.record_id not in priority_ids]:
            line = json.dumps(record.index_entry(), ensure_ascii=False)
            if index_size + len(line) + 1 <= INDEX_CHARS:
                index.append(line)
                index_size += len(line) + 1
        if index or self.evicted:
            prefix = ("本轮工具回执索引。content_chars是已读到的正文长度，折叠或未回读不等于空文件。"
                      "范围性结果优先按tool_task_id用query_status核对后取回，不要重做读取；"
                      "其它细节按record_id分页回读。")
            if self.evicted or len(index) < len(folded):
                prefix += "更早记录可能已省略，按原工具或持久回执核对。"
            messages.append(AIMessage(content="\n".join([prefix, *index])))
        groups: dict[int, list[_Record]] = {}
        for record in reversed(kept):
            groups.setdefault(record.batch, []).append(record)
        for group in groups.values():
            messages.append(AIMessage(content="", tool_calls=[
                {"name": record.name, "id": record.call_id, "type": "tool_call",
                 "args": json.loads(record.arguments)} for record in group
            ]))
            messages.extend(ToolMessage(content=record.result, tool_call_id=record.call_id, name=record.name)
                            for record in group)
        return messages, bool(index), RECENT_CHARS - remaining + index_size
