"""持续事件捕获（M02）。

只读各业务账本，把**已持久化**的原始记录排进持久队列，再由抽取器生成简洁事件。
设计边界：

- 只在业务写入之后安排抽取，不改写、不删除任何原始记录，也不执行业务动作；
  因此重复处理不产生外部副作用。
- 首次启动只把游标初始化到当前末尾（``bootstrap``），不自动回填历史；历史回填
  是独立的显式操作（M06）。
- 队列与游标落在 ``memory/events-v1/events.db``，重启后 ``recover_running`` 把
  中断的 running 放回 pending，已接受记录不丢。
- 对话/语音的语义抽取统一走 ``get_llm()``；平台记录与运行错误用确定性适配器。
  模型不可用或输出不合格时退回确定性抽取，并保留失败状态可见。
- 报告不是核验：只有 ``run_event`` + ``runtime`` 允许 ``verified``，其余最高
  ``observed``；模型输出里的 ``verified`` 一律降级。
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .event_queue import CaptureQueue, memory_db_path
from .event_sources import (
    MemorySourceReader,
    SourceUnavailable,
    absolute_root,
    project_record_text,
    run_event_text,
    segment,
)
from .event_store import EventMemoryStore
from .events import EventDraft, MemorySource, timestamp

logger = logging.getLogger(__name__)

MAX_EVENT_CHARS = 300
MAX_EVENTS_PER_SOURCE = 8
MAX_DIGEST_ENTRIES = 2
# 日记式归纳：对话/语音按会话聚合后再归纳，不再逐条产出事件。
DIARY_KINDS = frozenset({"conversation_message", "voice_turn"})
MIN_DIGEST_TURNS = 20
MAX_DIGEST_AGE = 1200.0
MAX_DIGEST_TURNS = 120
OVERVIEW_CHECK_INTERVAL = 300.0
MAX_SCAN_SOURCES = 400
_PROJECT_TABLES = {"requirement": "requirements", "task": "tasks", "dev_log": "project_dev_log"}
_CONVERSATIONAL = frozenset({"conversation_message", "companion_message", "voice_turn"})


@dataclass
class ScanResult:
    sources: list[MemorySource]
    cursor: str
    notes: dict[str, int] = field(default_factory=dict)


def _bump(notes: dict[str, int], key: str, amount: int = 1) -> None:
    notes[key] = notes.get(key, 0) + amount


def digest_of_source(kind: str, locator: dict) -> str:
    """与 MemorySource.source_id 完全一致的身份摘要。"""
    from .events import digest

    return digest([kind, dict(locator)])


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class ConversationScanner:
    """普通主对话：只取用户可见的 user/assistant 正文。

    游标分两层：``conversation_message`` 记录已扫描到的 ``updatedAt``；每个会话
    另有一条 ``conv:{id}`` 游标记录已处理到的消息时间与内容摘要。这样首次启动
    只登记当前边界（不回填历史），而运行期的新消息、被编辑的已登记消息仍能被
    捕获（被编辑的旧消息必须已在队列中，否则属于回填范围）。
    """

    key = "conversation_message"

    def __init__(self, root: Path, queue=None):
        self.root = absolute_root(root)
        self.queue = queue

    def _entries(self) -> list[dict]:
        raw = _read_json(self.root / "conversations" / "_index.json")
        if not isinstance(raw, list):
            raise SourceUnavailable("conversation_index_unavailable")
        return [entry for entry in raw if isinstance(entry, dict) and isinstance(entry.get("id"), str)]

    def _messages(self, conversation_id: str) -> list:
        segment(conversation_id)
        raw = _read_json(self.root / "conversations" / f"{conversation_id}.json")
        if isinstance(raw, dict):
            raw = raw.get("messages")
        return raw if isinstance(raw, list) else []

    def _sources_for(self, conversation_id: str, messages: list, project_id: str | None,
                     *, since_count: int, notes: dict) -> tuple[list[MemorySource], int]:
        import hashlib

        candidates = []
        for ordinal, message in enumerate(messages):
            if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
                continue
            text = message.get("content")
            if not isinstance(text, str) or not text.strip():
                continue
            identity = message.get("messageId")
            if not isinstance(identity, str) or not identity:
                identity = f"legacy-{conversation_id}-{ordinal}-{hashlib.sha1(text.encode()).hexdigest()[:12]}"
            created = message.get("createdAt")
            created_ms = int(created) if isinstance(created, (int, float)) else None
            candidates.append((created_ms, identity, message["role"], text, created))

        # 已登记过的来源允许重新排队（内容被编辑时以新修订替换）；未知历史不回填。
        known: set[str] = set()
        if self.queue is not None:
            known = self.queue.known_source_ids(
                "conversation_message",
                [digest_of_source("conversation_message",
                                  {"conversation_id": conversation_id, "message_id": identity})
                 for _, identity, _, _, _ in candidates])

        sources: list[MemorySource] = []
        for position, (created_ms, identity, role, text, created) in enumerate(candidates):
            source_id = digest_of_source("conversation_message",
                                         {"conversation_id": conversation_id, "message_id": identity})
            # 位置就是边界：bootstrap 之前的可见消息属于历史，之后追加的才算新。
            # 时间未知的新消息因此不会因为缺 createdAt 而被漏掉。
            if position < since_count and source_id not in known:
                continue
            occurred = timestamp(created, milliseconds=True)
            try:
                sources.append(MemorySource(
                    "conversation_message", {"conversation_id": conversation_id, "message_id": identity},
                    role, text, project_id, occurred,
                    "second" if occurred is not None else "unknown",
                ))
            except ValueError:
                _bump(notes, "invalid_message")
        return sources, len(candidates)

    def bootstrap(self) -> str:
        entries = self._entries()
        latest = max([int(entry.get("updatedAt") or 0) for entry in entries] or [0])
        if self.queue is not None:
            for entry in entries:
                conversation_id = entry["id"]
                try:
                    messages = self._messages(conversation_id)
                except SourceUnavailable:
                    continue
                visible = sum(1 for message in messages if isinstance(message, dict)
                              and message.get("role") in {"user", "assistant"}
                              and isinstance(message.get("content"), str) and message["content"].strip())
                self.queue.set_cursor(f"conv:{conversation_id}",
                                      json.dumps({"count": visible, "at": int(entry.get("updatedAt") or 0)},
                                                 ensure_ascii=False))
        return json.dumps({"updated": latest})

    def scan(self, cursor: str | None) -> ScanResult:
        try:
            state = json.loads(cursor) if cursor else {}
            cutoff = int(state.get("updated") or 0)
        except (ValueError, TypeError):
            raise SourceUnavailable("memory_cursor_invalid")
        max_seen, notes = cutoff, {}
        sources: list[MemorySource] = []
        for entry in self._entries():
            updated = int(entry.get("updatedAt") or 0)
            if updated <= cutoff:
                continue
            max_seen = max(max_seen, updated)
            conversation_id = entry["id"]
            binding = entry.get("projectBinding")
            if binding is not None and (not isinstance(binding, dict) or not binding.get("projectId")):
                _bump(notes, "scope_unavailable")
                continue
            project_id = str(binding["projectId"]) if binding else None
            try:
                messages = self._messages(conversation_id)
            except SourceUnavailable:
                _bump(notes, "unreadable_conversation")
                continue
            since_count = 0
            if self.queue is not None:
                raw = self.queue.cursor(f"conv:{conversation_id}")
                try:
                    since_count = int((json.loads(raw) if raw else {}).get("count") or 0)
                except (ValueError, TypeError):
                    since_count = 0
            batch, count = self._sources_for(conversation_id, messages, project_id,
                                             since_count=since_count, notes=notes)
            sources.extend(batch)
            if self.queue is not None:
                self.queue.set_cursor(f"conv:{conversation_id}",
                                      json.dumps({"count": count, "at": updated}, ensure_ascii=False))
            if len(sources) >= MAX_SCAN_SOURCES:
                break
        return ScanResult(sources, json.dumps({"updated": max_seen}), notes)


class CompanionScanner:
    """用户↔B、B↔A 的真实消息账本（只读连接）。"""

    key = "companion_message"

    def __init__(self, root: Path):
        self.root = absolute_root(root)
        self.path = self.root / "trilobite-chat" / "runs.db"

    def _connect(self) -> sqlite3.Connection:
        if not self.path.is_file():
            raise SourceUnavailable("source_ledger_unavailable")
        try:
            conn = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error as exc:
            raise SourceUnavailable("source_ledger_unavailable") from exc

    def _query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        conn = self._connect()
        try:
            return conn.execute(sql, args).fetchall()
        except sqlite3.Error as exc:
            raise SourceUnavailable("source_ledger_unavailable") from exc
        finally:
            conn.close()

    def bootstrap(self) -> str:
        rows = self._query("SELECT max(created_at) AS m FROM companion_messages")
        return str(rows[0]["m"] or 0) if rows else "0"

    def scan(self, cursor: str | None) -> ScanResult:
        since = float(cursor or 0)
        rows = self._query(
            "SELECT message_id,sender,content,project_id,created_at FROM companion_messages "
            "WHERE created_at>? ORDER BY created_at LIMIT ?", (since, MAX_SCAN_SOURCES))
        sources, notes, max_seen = [], {}, since
        for row in rows:
            if row["sender"] not in {"user", "agent_a", "agent_b"}:
                _bump(notes, "unknown_sender")
                continue
            text = row["content"]
            if not isinstance(text, str) or not text.strip():
                _bump(notes, "empty_message")
                continue
            occurred = timestamp(row["created_at"])
            max_seen = max(max_seen, float(row["created_at"] or 0))
            try:
                sources.append(MemorySource("companion_message", {"message_id": row["message_id"]}, row["sender"],
                                            text, row["project_id"], occurred,
                                            "second" if occurred is not None else "unknown"))
            except ValueError:
                _bump(notes, "invalid_message")
        return ScanResult(sources, str(max_seen), notes)


class ProjectRecordScanner:
    """项目需求、任务与开发日志：结构化记录的当前状态。"""

    key = "project_record"

    def __init__(self, root: Path):
        self.root = absolute_root(root)
        self.path = self.root / "trilobite.db"

    def _query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        if not self.path.is_file():
            return []
        try:
            conn = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                return conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                # 账本尚未创建该表：视为没有记录，不是失败。
                return []
            raise SourceUnavailable("source_ledger_unavailable") from exc
        except sqlite3.Error as exc:
            raise SourceUnavailable("source_ledger_unavailable") from exc

    @staticmethod
    def _stamp(record: dict) -> str:
        return str(record.get("updated_at") or record.get("created_at") or "")

    def bootstrap(self) -> str:
        stamps = []
        for table in _PROJECT_TABLES.values():
            for row in self._query(f"SELECT max(updated_at) AS m FROM {table}"):
                if row["m"]:
                    stamps.append(str(row["m"]))
        return max(stamps) if stamps else ""

    def scan(self, cursor: str | None) -> ScanResult:
        since = cursor or ""
        sources, notes = [], {}
        max_seen = since
        for record_kind, table in _PROJECT_TABLES.items():
            columns = "id,project_id,updated_at,created_at"
            if record_kind == "requirement":
                columns += ",title,description,acceptance_criteria,status"
            elif record_kind == "task":
                columns += ",title,description,status"
            else:
                columns += ",type,summary,detail"
            rows = self._query(
                f"SELECT {columns} FROM {table} WHERE COALESCE(updated_at,created_at)>=? "
                f"ORDER BY COALESCE(updated_at,created_at) LIMIT ?", (since, MAX_SCAN_SOURCES))
            for row in rows:
                record = dict(row)
                project_id = record.get("project_id")
                if not isinstance(project_id, str) or not project_id:
                    _bump(notes, "missing_project")
                    continue
                max_seen = max(max_seen, self._stamp(record))
                body = project_record_text(record_kind, record)
                if not body.strip():
                    _bump(notes, "empty_record")
                    continue
                occurred = _iso_seconds(record.get("updated_at") or record.get("created_at"))
                try:
                    sources.append(MemorySource(
                        "project_record",
                        {"project_id": project_id, "record_kind": record_kind, "record_id": str(record["id"])},
                        "runtime", body, project_id, occurred,
                        "second" if occurred is not None else "unknown"))
                except ValueError:
                    _bump(notes, "invalid_record")
        return ScanResult(sources, max_seen, notes)


class RunErrorScanner:
    """运行错误事件：不读取 thought、工具参数或整段输出。"""

    key = "run_event"

    def __init__(self, root: Path):
        self.root = absolute_root(root)
        self.path = self.root / "trilobite-chat" / "runs.db"

    def _query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        if not self.path.is_file():
            raise SourceUnavailable("source_ledger_unavailable")
        try:
            conn = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                return conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise SourceUnavailable("source_ledger_unavailable") from exc

    def bootstrap(self) -> str:
        rows = self._query("SELECT max(rowid) AS m FROM chat_run_events")
        return str(rows[0]["m"] or 0) if rows else "0"

    def scan(self, cursor: str | None) -> ScanResult:
        since = int(cursor or 0)
        rows = self._query(
            "SELECT rowid,run_id,seq,event,created_at FROM chat_run_events WHERE rowid>? ORDER BY rowid LIMIT ?",
            (since, MAX_SCAN_SOURCES))
        sources, notes, max_seen = [], {}, since
        projects: dict[str, str | None] = {}
        for row in rows:
            max_seen = max(max_seen, int(row["rowid"]))
            try:
                payload = json.loads(row["event"])
            except ValueError:
                _bump(notes, "invalid_event")
                continue
            if not isinstance(payload, dict) or payload.get("type") != "error":
                continue
            text = run_event_text(payload)
            if not text:
                _bump(notes, "empty_error")
                continue
            conversation_id = None
            try:
                run = self._query("SELECT conversation_id FROM chat_runs WHERE run_id=?", (row["run_id"],))
                conversation_id = run[0]["conversation_id"] if run else None
            except SourceUnavailable:
                conversation_id = None
            project_id = None
            if conversation_id:
                if conversation_id not in projects:
                    try:
                        projects[conversation_id] = MemorySourceReader(self.root).conversation_project(conversation_id)
                    except SourceUnavailable:
                        projects[conversation_id] = None
                project_id = projects[conversation_id]
            occurred = timestamp(row["created_at"])
            try:
                sources.append(MemorySource("run_event", {"run_id": row["run_id"], "seq": str(int(row["seq"]))},
                                            "runtime", text, project_id, occurred,
                                            "second" if occurred is not None else "unknown"))
            except ValueError:
                _bump(notes, "invalid_event")
        return ScanResult(sources, str(max_seen), notes)


def _iso_seconds(value: object) -> float | None:
    from datetime import datetime, timezone

    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def default_scanners(root: Path, queue: CaptureQueue | None = None) -> list:
    root = absolute_root(root)
    return [ConversationScanner(root, queue), CompanionScanner(root), ProjectRecordScanner(root),
            RunErrorScanner(root)]


# ── 抽取 ──────────────────────────────────────────────────────────────────────

def _split_segments(text: str, limit: int = MAX_EVENT_CHARS) -> list[str]:
    """超长正文切成有来源的多个片段，而不是截断后冒充完整。"""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    segments: list[str] = []
    remaining = text
    while remaining and len(segments) < MAX_EVENTS_PER_SOURCE:
        if len(remaining) <= limit:
            segments.append(remaining)
            break
        window = remaining[:limit]
        cut = max(window.rfind("\n"), window.rfind("。"), window.rfind("."))
        if cut <= limit // 2:
            cut = limit
        segments.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    return [segment for segment in segments if segment]


def _title_of(text: str, index: int, total: int) -> str:
    first = text.strip().splitlines()[0] if text.strip() else ""
    title = " ".join(first.split())[:60] or "记录"
    if total > 1:
        title = f"{title}（片段 {index}/{total}）"
    return title[:80]


def _classification(source: MemorySource) -> tuple[str, str]:
    if source.kind == "run_event":
        return "error", "verified"
    if source.kind == "project_record":
        record_kind = source.locator.get("record_kind")
        if record_kind == "requirement":
            return "requirement", "stated"
        if record_kind == "task":
            return "action", "reported"
        head = source.text.lstrip()[:16]
        if head.startswith("[decision]") or head.startswith("[rejected]"):
            return "decision", "reported"
        if head.startswith("[constraint]"):
            return "requirement", "reported"
        return "result", "reported"
    return "discussion", ("stated" if source.actor == "user" else "reported")


class MemoryEventExtractor:
    """把一条原始记录转成简洁事件。语义抽取走 get_llm，失败退回确定性。"""

    extractor_version = "capture-v1"
    _PROMPT = (
        "你是长期记忆的守门人。给你一条原始记录（伙伴消息、运行错误等），"
        "判断它有没有值得半年后还记得的内容。\n"
        "只有这四类才算：\n"
        "1. 关键决策：选了什么、为什么这么选、放弃了什么；\n"
        "2. 遇到的问题与坑：现象、根因、以后要避开的做法；\n"
        "3. 独特想法或洞见：不显然的判断；\n"
        "4. 客观事实：环境约束、外部限制、不可改变的前提。\n"
        "以下一律不记：进度状态（做到第几步、成功失败、待办）、"
        "执行细节（命令、路径、报错原文、任务编号）、日常往来（建议、确认、复述、寒暄）、"
        "尚未定论的探索。\n"
        "判断标准：这句话半年后还能帮上忙吗？帮不上就返回 []。"
        "多数记录不值得记，返回 [] 是常态且被鼓励。\n"
        "最多 1 条。title ≤20 字，description ≤60 字，只写关键点，不铺开过程。\n"
        "返回 JSON 数组，每项字段：key（短标识）、title、description、"
        "kind（decision|result|error 三选一）、evidence_state（stated|reported|observed）。"
        "记录里没出现的信息不要写。只输出 JSON，不要解释。"
    )

    # 项目账本与运行日志本身就可查询，把它们再复制进事件记忆只是噪音；
    # 真正值得记的「坑」会体现在会话归纳里（人讨论过的那部分）。
    _NOT_MEMORABLE = frozenset({"project_record", "run_event"})

    def __init__(self, *, llm_factory=None, timeout: float = 60.0, extractor_version: str | None = None):
        self._llm_factory = llm_factory
        self.timeout = float(timeout)
        if extractor_version:
            self.extractor_version = extractor_version

    def _factory(self):
        if self._llm_factory is not None:
            return self._llm_factory
        from tlb_agent.core.llm import get_llm

        return get_llm

    def deterministic(self, source: MemorySource) -> list[EventDraft]:
        segments = _split_segments(source.text)
        kind, evidence = _classification(source)
        drafts = []
        for index, text in enumerate(segments, start=1):
            drafts.append(EventDraft(
                key=f"s{index}", title=_title_of(text, index, len(segments)), description=text,
                kind=kind, evidence_state=evidence,
            ))
        return drafts

    # ── 日记式归纳（会话片段 → 1~3 条主线） ──

    _DIGEST_PROMPT = (
        "你是长期记忆的守门人，不是会议记录员。输入是一段用户与助手的完整对话。\n"
        "\n"
        "第一步：通读全文，判断有没有值得长期记住的东西。只有这四类才算——\n"
        "1. 关键决策：选了什么、为什么这么选、放弃了什么；\n"
        "2. 遇到的问题与坑：现象、根因、以后要避开的做法；\n"
        "3. 独特想法或洞见：不显然的判断；\n"
        "4. 客观事实：环境约束、外部限制、不可改变的前提。\n"
        "\n"
        "以下一律不记（明天就过期，或对日后毫无用处）：\n"
        "- 进度状态：做到第几步、验收过没过、待办、计划、待重启、待确认；\n"
        "- 执行细节：跑了什么命令、改了哪个文件或路径、提交号、测试数量；\n"
        "- 日常往来：打招呼、确认收到、复述上一句、纯问答与解释；\n"
        "- 尚未定论的探索、临时结论。\n"
        "\n"
        "判断标准：这句话半年后还能帮上忙吗？帮不上就不记。\n"
        "多数对话一条都不值得记，返回 [] 是正常且被鼓励的。最多 1~2 条。\n"
        "每条只用几句话写清关键点，不要把过程铺开。\n"
        "若输入里给出了「已记过的主线」，不要重复。\n"
        "返回 JSON 数组，每项字段：key（短标识）、title（≤20字，点出价值）、"
        "description（≤60字，只写关键点）、kind（requirement|decision|result 三选一）、"
        "evidence_state 固定为 reported。没有值得记的就返回 []，只输出 JSON。"
    )

    async def digest(self, transcript: str) -> tuple[list[EventDraft], str]:
        """把一段会话转录归纳成日记式条目（0~3 条）；无实质进展就返回空。"""
        text = (transcript or "").strip()
        if not text:
            return [], "empty"
        try:
            drafts = await self._llm_digest(text)
        except Exception as exc:  # noqa: BLE001 - 模型不可用时宁可不记，也不产出机械转述
            logger.warning("memory digest failed: %s", exc)
            return [], "llm_failed"
        if drafts:
            return drafts, "llm"
        return [], "llm_empty"

    async def _llm_digest(self, transcript: str) -> list[EventDraft]:
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = self._factory()()
        response = await asyncio.wait_for(
            llm.ainvoke([
                SystemMessage(content=self._DIGEST_PROMPT),
                HumanMessage(content=f"对话转录开始\n{transcript[:12000]}\n对话转录结束"),
            ]),
            timeout=self.timeout,
        )
        content = getattr(response, "content", response)
        if isinstance(content, list):
            content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
        return self._parse_digest(str(content))

    def _parse_digest(self, text: str) -> list[EventDraft]:
        start, end = text.find("["), text.rfind("]")
        if start < 0 or end <= start:
            return []
        try:
            items = json.loads(text[start:end + 1])
        except ValueError:
            return []
        if not isinstance(items, list):
            return []
        drafts: list[EventDraft] = []
        for ordinal, item in enumerate(items[:MAX_DIGEST_ENTRIES]):
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "result")
            if kind not in {"requirement", "decision", "result"}:
                kind = "result"
            try:
                drafts.append(EventDraft(
                    key=str(item.get("key") or f"d{ordinal + 1}")[:128],
                    title=str(item.get("title") or "")[:60],
                    description=str(item.get("description") or "")[:MAX_EVENT_CHARS],
                    kind=kind,
                    # 归纳产物一律是自述，不得自升为核验。
                    evidence_state="reported",
                ))
            except ValueError:
                continue
        keys = [draft.key for draft in drafts]
        if len(set(keys)) != len(keys):
            return []
        return drafts

    def digest_fallback(self, transcript: str) -> list[EventDraft]:
        """模型不可用时的保守兜底：一段会话只留一条主线，不逐条转录。"""
        asks = [line[3:].strip() for line in transcript.splitlines() if line.startswith("用户：")]
        asks = [ask for ask in asks if ask]
        if asks:
            head = asks[0]
            if len(asks) > 1 and asks[-1] != head:
                head = f"{head}；后续又提出 {asks[-1]}"
            kind, evidence = "requirement", "stated"
        else:
            # 没有用户发言时退一步用最后一条助手结论（如「已报告完成，尚未核验」）。
            replies = [line[3:].strip() for line in transcript.splitlines() if line.startswith("助手：")]
            replies = [reply for reply in replies if reply]
            if not replies:
                return []
            head = replies[-1]
            kind, evidence = "result", "reported"
        return [EventDraft(key="d1", title=head[:40] or "会话记录",
                           description=head[:MAX_EVENT_CHARS], kind=kind,
                           evidence_state=evidence)]

    async def extract(self, source: MemorySource) -> tuple[list[EventDraft], str]:
        if source.kind in self._NOT_MEMORABLE:
            # 账本/运行日志不进记忆：它们本身就是可查询的事实源。
            return [], "not_memorable"
        if source.kind not in _CONVERSATIONAL:
            return self.deterministic(source), "deterministic"
        try:
            drafts = await self._llm_extract(source)
        except Exception as exc:  # noqa: BLE001 - 模型不可用时宁可不记，不产出机械转述
            logger.warning("memory event llm extraction failed (%s): %s", source.kind, exc)
            return [], "llm_failed"
        if not drafts:
            # 模型判定不值得记：尊重这个判断，不要用兜底把它强行转述成事件。
            return [], "llm_empty"
        return drafts, "llm"

    async def _llm_extract(self, source: MemorySource) -> list[EventDraft]:
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = self._factory()()
        payload = (
            f"来源类型：{source.kind}\n角色：{source.actor}\n"
            f"发生时间：{'未知' if source.occurred_at is None else source.occurred_at}\n"
            f"原始记录开始\n{source.text[:6000]}\n原始记录结束"
        )
        response = await asyncio.wait_for(
            llm.ainvoke([SystemMessage(content=self._PROMPT), HumanMessage(content=payload)]),
            timeout=self.timeout,
        )
        content = getattr(response, "content", response)
        if isinstance(content, list):
            content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
        return self._parse(str(content), source)

    def _parse(self, text: str, source: MemorySource) -> list[EventDraft]:
        start, end = text.find("["), text.rfind("]")
        if start < 0 or end <= start:
            return []
        try:
            items = json.loads(text[start:end + 1])
        except ValueError:
            return []
        if not isinstance(items, list):
            return []
        drafts: list[EventDraft] = []
        for ordinal, item in enumerate(items[:MAX_EVENTS_PER_SOURCE]):
            if not isinstance(item, dict):
                continue
            state = item.get("evidence_state")
            if state == "verified" and not (source.kind == "run_event" and source.actor == "runtime"):
                # 模型无权提升证据等级：报告不是核验。
                state = "observed" if state == "verified" else state
            try:
                drafts.append(EventDraft(
                    key=str(item.get("key") or f"e{ordinal + 1}")[:128],
                    title=str(item.get("title") or "")[:80],
                    description=str(item.get("description") or "")[:MAX_EVENT_CHARS],
                    kind=str(item.get("kind") or "discussion"),
                    evidence_state=str(state or "reported"),
                ))
            except ValueError:
                continue
        keys = [draft.key for draft in drafts]
        if len(set(keys)) != len(keys):
            return []
        return drafts


# ── 语音可见文本 ──────────────────────────────────────────────────────────────

def record_voice_turn(root: Path, *, turn_id: str, role: str, text: str, project_id: str | None = None,
                      created_at: float | None = None,
                      thread_id: str | None = None,
                      tools: list[dict] | None = None) -> MemorySource | None:
    """持久化语音轮次的可见文本（不含音频）；同一 turn_id 只写一次。"""
    root = absolute_root(root)
    segment(turn_id)
    if role not in {"user", "assistant"}:
        raise ValueError("voice_role_invalid")
    if not isinstance(text, str) or not text.strip():
        return None
    path = root / "memory" / "events-v1" / "voice-turns.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    reader = MemorySourceReader(root)
    try:
        return reader.voice_turn(turn_id)
    except SourceUnavailable:
        pass
    row = {"turn_id": turn_id, "role": role, "text": text[:20000], "project_id": project_id,
           "created_at": float(created_at if created_at is not None else time.time())}
    if thread_id:
        # 会话段边界由 voice/threads.json 维护，这里只附带指针；旧行没有这个字段，
        # 读取方必须容忍缺失（threads.py 就是按「匹配不上就跳过」处理的）。
        row["thread_id"] = thread_id
    if tools:
        # 工具轨迹跟结论存在同一行：回看一句回答时，能顺着它看到为这句话查了什么
        # （REQ-197）。留 40 条上限——单轮工具额度本就更小，超出说明有异常。
        row["tools"] = [item for item in tools if isinstance(item, dict)][:40]
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return reader.voice_turn(turn_id)


# ── Worker ────────────────────────────────────────────────────────────────────

class CaptureService:
    """有界、可恢复的捕获服务。扫描与抽取都在后台线程，不阻塞对话响应。"""

    def __init__(self, root: Path | None = None, *, store: EventMemoryStore | None = None,
                 queue: CaptureQueue | None = None, extractor: MemoryEventExtractor | None = None,
                 scanners: Iterable | None = None, interval: float = 60.0, index=None, overview=None,
                 min_digest_turns: int = MIN_DIGEST_TURNS, max_digest_age: float = MAX_DIGEST_AGE):
        if root is None:
            from tlb_agent.core.paths import data_root

            root = data_root()
        self.root = absolute_root(root)
        self.store = store or EventMemoryStore(self.root)
        self.queue = queue or CaptureQueue(db_path=memory_db_path(self.root))
        self.extractor = extractor or MemoryEventExtractor()
        self.index = index
        self.overview = overview
        self.scanners = list(scanners) if scanners is not None else default_scanners(self.root, self.queue)
        for scanner in self.scanners:
            if isinstance(scanner, ConversationScanner) and scanner.queue is None:
                scanner.queue = self.queue
        self.interval = max(5.0, float(interval))
        self.min_digest_turns = max(1, int(min_digest_turns))
        self.max_digest_age = max(0.0, float(max_digest_age))
        self._work_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last: dict = {}
        self._overview_checked_at = 0.0

    # ── 扫描 ──
    def scan(self) -> dict:
        with self._work_lock:
            results: dict[str, dict] = {}
            for scanner in self.scanners:
                try:
                    cursor = self.queue.cursor(scanner.key)
                    if cursor is None:
                        # 首次运行只标记当前末尾，不回填历史。
                        self.queue.set_cursor(scanner.key, scanner.bootstrap())
                        results[scanner.key] = {"state": "initialized", "queued": 0, "skipped": 0, "sources": 0}
                        continue
                    batch = scanner.scan(cursor)
                    outcome = self.queue.enqueue(batch.sources)
                    if batch.cursor is not None:
                        self.queue.set_cursor(scanner.key, batch.cursor)
                    results[scanner.key] = {"state": "ok", **outcome,
                                            "sources": len(batch.sources), "notes": batch.notes}
                except Exception as exc:  # noqa: BLE001 - 单个来源失败不拖垮其余来源
                    logger.warning("memory capture scan failed for %s: %s", scanner.key, exc)
                    results[scanner.key] = {"state": "error", "error": str(exc)[:200]}
            self.queue.set_state("last_scan_at", time.time())
            self.queue.set_state("last_scan_result", results)
            self._last["scan"] = results
            return results

    # ── 抽取 ──
    async def process(self, limit: int = 8) -> dict:
        """先按会话做日记式归纳，再处理结构化来源的单条抽取。"""
        totals = {"claimed": 0, "processed": 0, "skipped": 0, "failed": 0}
        for part in (await self.digest_sessions(limit=max(1, limit // 2)),
                     await self.process_single(limit=limit)):
            for key in totals:
                totals[key] += part.get(key, 0)
        return totals

    # ── 日记式归纳：会话片段 → 1~3 条主线，不逐条记执行细节 ──
    @staticmethod
    def _diary_key(row: dict) -> str | None:
        try:
            locator = json.loads(row["locator_json"])
        except (KeyError, ValueError):
            return None
        if not isinstance(locator, dict):
            return None
        if row["source_kind"] == "conversation_message":
            conversation_id = locator.get("conversation_id")
            return f"conv:{conversation_id}" if isinstance(conversation_id, str) and conversation_id else None
        # 语音轮次带 request_id，无法还原会话，按半小时窗口聚合。
        return f"voice:{int(float(row.get('occurred_at') or 0.0) // 1800)}"

    def pending_sessions(self, *, now: float | None = None) -> list[dict]:
        """把待处理的对话/语音来源按会话分组，挑出已「告一段落」的会话。"""
        now = time.time() if now is None else float(now)
        groups: dict[str, list[dict]] = {}
        for row in self.queue.pending_rows(tuple(DIARY_KINDS)):
            key = self._diary_key(row)
            if key is None:
                continue
            groups.setdefault(key, []).append(row)
        ready = []
        for key, items in groups.items():
            items.sort(key=lambda row: (row.get("created_at") or 0.0, row["source_id"]))
            oldest = float(items[0].get("created_at") or now)
            if len(items) >= self.min_digest_turns or (now - oldest) >= self.max_digest_age:
                ready.append({"key": key, "rows": items[:MAX_DIGEST_TURNS]})
        ready.sort(key=lambda group: float(group["rows"][0].get("created_at") or 0.0))
        return ready

    async def digest_sessions(self, *, limit: int = 4) -> dict:
        processed = skipped = failed = claimed = 0
        for group in self.pending_sessions()[:max(1, limit)]:
            # 先按最新原文校验修订：源已变化则作废旧结论并重新排队（与单条路径一致）。
            verified: list = []
            for row in group["rows"]:
                try:
                    locator = json.loads(row["locator_json"])
                    source = MemorySourceReader(self.root).load(row["source_kind"], locator)
                except (SourceUnavailable, ValueError) as exc:
                    self.queue.mark_suppressed(row["source_kind"], row["source_id"], row["revision"])
                    logger.info("memory digest source unavailable (%s): %s", row["source_id"], exc)
                    skipped += 1
                    continue
                if source.descriptor()["revision"] != row["revision"]:
                    self.queue.enqueue([source])
                    self.queue.mark_done(row["source_kind"], row["source_id"], row["revision"])
                    skipped += 1
                    continue
                verified.append((row, source))
            if not verified:
                continue
            claimed_rows = self.queue.claim_specific(
                [(row["source_kind"], row["source_id"], row["revision"]) for row, _ in verified])
            if not claimed_rows:
                continue
            claimed += len(claimed_rows)
            wanted = {(row["source_kind"], row["source_id"]) for row in claimed_rows}
            sources = [(row, source) for row, source in verified
                       if (row["source_kind"], row["source_id"]) in wanted]
            if not sources:
                continue
            # 归纳输入用整段会话，让模型先通读全文再判断该记什么；
            # 事件来源仍钉在本批窗口，保证可回原文且不随新消息漂移。
            first_source = sources[0][1]
            conversation_id = first_source.locator.get("conversation_id")
            transcript = ""
            if isinstance(conversation_id, str) and conversation_id:
                try:
                    transcript = MemorySourceReader(self.root).conversation_digest(
                        conversation_id, "", "").text
                except (SourceUnavailable, ValueError):
                    transcript = ""
            if not transcript:
                transcript = "\n".join(
                    f"{'用户' if source.actor == 'user' else '助手'}：{source.text}" for _, source in sources)
            if isinstance(conversation_id, str) and conversation_id:
                known = self._known_titles(conversation_id)
                if known:
                    transcript += "\n\n【已记过的主线，不要重复】\n" + "\n".join(
                        f"- {title}" for title in known)
            try:
                drafts, mode = await self.extractor.digest(transcript)
            except Exception as exc:  # noqa: BLE001 - 失败可重试且状态可见
                for row, _ in sources:
                    self.queue.mark_failed(row["source_kind"], row["source_id"], row["revision"], str(exc))
                    failed += 1
                logger.warning("memory digest failed (%s): %s", group["key"], exc)
                continue
            if drafts:
                try:
                    digest_source = self._digest_source(sources)
                    head = self.store.head(digest_source.kind, digest_source.source_id)
                    self.store.ingest(digest_source, drafts,
                                      extractor_version=self.extractor.extractor_version,
                                      expected_head=head)
                except Exception as exc:  # noqa: BLE001
                    for row, _ in sources:
                        self.queue.mark_failed(row["source_kind"], row["source_id"], row["revision"], str(exc))
                        failed += 1
                    logger.warning("memory digest ingest failed (%s): %s", group["key"], exc)
                    continue
            for row, _ in sources:
                self.queue.mark_done(row["source_kind"], row["source_id"], row["revision"])
            processed += 1
            self.queue.set_state("last_extract_mode", f"digest:{mode}")
        if processed:
            self._refresh_overview()
        return {"claimed": claimed, "processed": processed, "skipped": skipped, "failed": failed}

    def _known_titles(self, conversation_id: str) -> tuple[str, ...]:
        """该会话已经记过的主线标题，供归纳时去重。"""
        from .events import MemoryScope

        try:
            payload = self.store.list(scope=MemoryScope(all_projects=True), limit=200)
        except Exception:  # noqa: BLE001 - 去重提示失败不影响归纳
            return ()
        titles: list[str] = []
        for item in payload.get("items", []):
            for ref in item.get("source_refs") or []:
                locator = ref.get("locator") or {}
                if ref.get("kind") == "conversation_digest" and str(locator.get("conversation_id")) == conversation_id:
                    titles.append(str(item.get("title") or ""))
                    break
        return tuple(title for title in titles if title)

    def _refresh_overview(self) -> None:
        """事件有变化后补一次总体记忆；模型调用节流到 5 分钟一次。"""
        now = time.time()
        if now - self._overview_checked_at < OVERVIEW_CHECK_INTERVAL:
            return
        self._overview_checked_at = now
        service = self.overview
        if service is None:
            return
        try:
            service.refresh_all(force=False, max_scopes=2)
        except Exception as exc:  # noqa: BLE001 - 概览失败不阻塞捕获
            logger.warning("memory overview refresh failed: %s", exc)

    def _digest_source(self, sources: list) -> MemorySource:
        """日记事件的来源：对话用区间转录，语音用该组最后一条轮次。"""
        last_row, last_source = sources[-1]
        if last_source.kind != "conversation_message":
            return last_source
        first_row, first_source = sources[0]
        return MemorySourceReader(self.root).conversation_digest(
            first_source.locator["conversation_id"],
            first_source.locator["message_id"],
            last_source.locator["message_id"],
        )

    async def process_single(self, limit: int = 8) -> dict:
        """结构化来源（项目记录、运行错误）仍按单条抽取；对话/语音已由归纳消费。"""
        processed = skipped = failed = 0
        rows = self.queue.claim(limit, exclude=tuple(DIARY_KINDS))
        for row in rows:
            kind, source_id, revision = row["source_kind"], row["source_id"], row["revision"]
            try:
                locator = json.loads(row["locator_json"])
                if not isinstance(locator, dict):
                    raise ValueError("memory_locator_invalid")
                source = MemorySourceReader(self.root).load(kind, locator)
            except (SourceUnavailable, ValueError) as exc:
                # 源已删除/改绑/不可读：不补白，标记不可用而不是失败重试。
                self.queue.mark_suppressed(kind, source_id, revision)
                logger.info("memory capture source unavailable (%s %s): %s", kind, source_id, exc)
                skipped += 1
                continue
            if source.descriptor()["revision"] != revision:
                # 源在排队后变化：以最新修订重新排队，旧结论作废。
                self.queue.enqueue([source])
                self.queue.mark_done(kind, source_id, revision)
                skipped += 1
                continue
            try:
                drafts, mode = await self.extractor.extract(source)
                if not drafts:
                    # 价值门判定为不值得记：标记完成，避免同一来源被反复重试。
                    self.queue.mark_done(kind, source_id, revision)
                    skipped += 1
                    continue
                head = self.store.head(kind, source_id)
                result = self.store.ingest(source, drafts,
                                           extractor_version=self.extractor.extractor_version,
                                           expected_head=head)
            except Exception as exc:  # noqa: BLE001 - 失败可重试，且状态可见
                state = self.queue.mark_failed(kind, source_id, revision, str(exc))
                logger.warning("memory capture extract failed (%s %s -> %s): %s", kind, source_id, state, exc)
                failed += 1
                continue
            if result.get("state") == "suppressed":
                self.queue.mark_suppressed(kind, source_id, revision)
                skipped += 1
            elif self.queue.mark_done(kind, source_id, revision):
                processed += 1
                self.queue.set_state("last_extract_mode", mode)
            else:
                skipped += 1
        return {"claimed": len(rows), "processed": processed, "skipped": skipped, "failed": failed}

    async def run_once(self, *, rounds: int = 4) -> dict:
        scan = self.scan()
        totals = {"claimed": 0, "processed": 0, "skipped": 0, "failed": 0}
        for _ in range(max(1, rounds)):
            result = await self.process()
            for key in totals:
                totals[key] += result[key]
            if result["claimed"] == 0:
                break
        # 抽取成功后增量投影进检索索引；索引失败只降级，不影响已入库事件。
        index_sync = self.sync_index()
        overview = self.refresh_overview()
        return {"scan": scan, "process": totals, "index": index_sync, "overview": overview}

    def sync_index(self) -> dict:
        """把新事件增量投影进 LanceDB；失败只记录状态，不抛出。"""
        if self.index is None:
            return {"state": "disabled"}
        try:
            return self.index.sync()
        except Exception as exc:  # noqa: BLE001 - 索引失败不得影响捕获
            logger.warning("memory event index sync failed: %s", exc)
            return {"state": "degraded", "error": str(exc)[:200]}

    def index_status(self) -> dict:
        if self.index is None:
            return {"state": "disabled"}
        try:
            return self.index.status()
        except Exception as exc:  # noqa: BLE001
            return {"state": "degraded", "error": str(exc)[:200]}

    def refresh_overview(self) -> dict:
        """按水位刷新总体记忆；水位未变时直接 idle（不调用模型）。"""
        if self.overview is None:
            return {"state": "disabled"}
        try:
            return self.overview.refresh_all()
        except Exception as exc:  # noqa: BLE001 - 概览失败不得影响捕获
            logger.warning("memory overview refresh failed: %s", exc)
            return {"state": "failed", "error": str(exc)[:200]}

    # ── 生命周期 ──
    def start(self) -> dict:
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return {"state": "running"}
            recovered = self.queue.recover_running()
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="memory-event-capture", daemon=True)
            self._thread.start()
        return {"state": "started", "recovered": recovered}

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                asyncio.run(self.run_once())
            except Exception as exc:  # noqa: BLE001 - 后台循环必须自愈
                logger.exception("memory capture cycle failed")
                self.queue.set_state("last_error", {"at": time.time(), "error": str(exc)[:300]})
            self._stop.wait(self.interval)

    def stop(self, timeout: float = 5.0) -> dict:
        self._stop.set()
        with self._lifecycle_lock:
            thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout)
        return {"state": "stopped"}

    def status(self) -> dict:
        worker = self._thread is not None and self._thread.is_alive()
        return {
            "worker": {"running": worker, "interval": self.interval},
            "scanners": [scanner.key for scanner in self.scanners],
            "queue": self.queue.stats(),
            "last_scan_at": self.queue.get_state("last_scan_at"),
            "last_scan_result": self.queue.get_state("last_scan_result") or {},
            "last_error": self.queue.get_state("last_error"),
        }


_service: CaptureService | None = None
_service_lock = threading.Lock()


def get_capture_service() -> CaptureService:
    global _service
    with _service_lock:
        if _service is None:
            index = None
            try:
                from .event_index import EventMemoryIndex

                index = EventMemoryIndex.get()
            except Exception:  # noqa: BLE001 - 索引不可用不影响捕获入库
                logger.warning("memory event index unavailable", exc_info=True)
            # 事件概览已不再进入上下文（REQ-166）：不再后台生成，省掉无用的模型调用。
            _service = CaptureService(index=index, overview=None)
        return _service


def reset_capture_service() -> None:
    global _service
    with _service_lock:
        service, _service = _service, None
    if service is not None:
        service.stop()
