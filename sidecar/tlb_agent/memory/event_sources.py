"""Read-only, typed original-source adapters. No model-supplied filesystem paths."""
from __future__ import annotations

import json
import sqlite3
import hashlib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .events import EventDraft, MemorySource, timestamp

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_DIGEST_CHARS = 12000


class SourceUnavailable(ValueError):
    pass


def absolute_root(root: Path) -> Path:
    if not root.is_absolute():
        raise ValueError("memory_absolute_data_root_required")
    return root.resolve()


def segment(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 512 or value in {".", ".."} or any(
            c in value for c in ("/", "\\", "\x00")):
        raise SourceUnavailable("invalid_source_identity")
    return value


class MemorySourceReader:
    def __init__(self, root: Path):
        self.root = absolute_root(root)

    def _path(self, *parts: str) -> Path:
        path = self.root.joinpath(*parts).resolve()
        if not path.is_relative_to(self.root):
            raise SourceUnavailable("source_outside_data_root")
        return path

    def _json(self, path: Path):
        try:
            with path.open("rb") as source:
                body = source.read(MAX_SOURCE_BYTES + 1)
            if len(body) > MAX_SOURCE_BYTES:
                raise SourceUnavailable("source_too_large")
            return json.loads(body)
        except (OSError, ValueError) as exc:
            if isinstance(exc, SourceUnavailable):
                raise
            raise SourceUnavailable("source_missing_or_invalid") from exc

    def load(self, kind: str, locator: dict[str, str]) -> MemorySource:
        if kind == "conversation_message" and set(locator) == {"conversation_id", "message_id"}:
            return self.conversation(**locator)
        if kind == "conversation_digest" and set(locator) == {
                "conversation_id", "from_message_id", "to_message_id"}:
            return self.conversation_digest(**locator)
        if kind == "companion_message" and set(locator) == {"message_id"}:
            return self.companion(**locator)
        if kind in {"legacy_user", "legacy_experience"} and set(locator) == {"project_id", "entry_id"}:
            return self.legacy(kind, **locator)
        if kind == "project_record" and set(locator) == {"project_id", "record_kind", "record_id"}:
            return self.project_record(**locator)
        if kind == "run_event" and set(locator) == {"run_id", "seq"}:
            return self.run_event(**locator)
        if kind == "voice_turn" and set(locator) == {"turn_id"}:
            return self.voice_turn(**locator)
        raise SourceUnavailable("source_adapter_unavailable")

    def _ledger(self, relative: str) -> sqlite3.Connection:
        """只读打开业务账本；绝不以写连接触碰正在使用的数据库。"""
        path = self._path(*relative.split("/"))
        if not path.is_file():
            raise SourceUnavailable("source_ledger_unavailable")
        try:
            conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error as exc:
            raise SourceUnavailable("source_ledger_unavailable") from exc

    def project_record(self, project_id: str, record_kind: str, record_id: str) -> MemorySource:
        """项目结构化记录：需求、任务、开发日志（只读当前状态）。"""
        segment(project_id)
        segment(record_id)
        table, title_col = {
            "requirement": ("requirements", "title"),
            "task": ("tasks", "title"),
            "dev_log": ("project_dev_log", "summary"),
        }.get(record_kind, (None, None))
        if table is None:
            raise SourceUnavailable("source_adapter_unavailable")
        with closing(self._ledger("trilobite.db")) as conn:
            row = conn.execute(f"SELECT * FROM {table} WHERE id=? AND project_id=?",
                               (record_id, project_id)).fetchone()
        if row is None:
            raise SourceUnavailable("source_missing_or_invalid")
        record = dict(row)
        body = project_record_text(record_kind, record)
        if not body.strip():
            raise SourceUnavailable("source_text_empty")
        occurred = _iso_time(record.get("updated_at") or record.get("created_at"))
        # 账本记录是系统当前状态的复述，不是已核验事实。
        return MemorySource("project_record", {"project_id": project_id, "record_kind": record_kind,
                                               "record_id": record_id}, "runtime", body, project_id, occurred,
                            "second" if occurred is not None else "unknown")

    def run_event(self, run_id: str, seq: str) -> MemorySource:
        """只把真正的运行错误事件当来源；不读取 thought/工具原始输出。"""
        segment(run_id)
        if not str(seq).isdigit():
            raise SourceUnavailable("source_identity_invalid")
        with closing(self._ledger("trilobite-chat/runs.db")) as conn:
            run = conn.execute("SELECT conversation_id FROM chat_runs WHERE run_id=?", (run_id,)).fetchone()
            row = conn.execute("SELECT event,created_at FROM chat_run_events WHERE run_id=? AND seq=?",
                               (run_id, int(seq))).fetchone()
        if row is None:
            raise SourceUnavailable("source_missing_or_invalid")
        try:
            payload = json.loads(row["event"])
        except ValueError as exc:
            raise SourceUnavailable("source_missing_or_invalid") from exc
        if not isinstance(payload, dict) or payload.get("type") != "error":
            raise SourceUnavailable("source_not_an_error_event")
        text = run_event_text(payload)
        if not text:
            raise SourceUnavailable("source_text_empty")
        occurred = timestamp(row["created_at"])
        project_id = None
        if run is not None and run["conversation_id"]:
            try:
                project_id = self.conversation_project(run["conversation_id"])
            except SourceUnavailable:
                project_id = None
        return MemorySource("run_event", {"run_id": run_id, "seq": str(int(seq))}, "runtime", text,
                            project_id, occurred, "second" if occurred is not None else "unknown")

    def voice_turn(self, turn_id: str) -> MemorySource:
        """语音可见文本：由侧车在每轮发生时追加，未持久化的旧音频无法回填。"""
        segment(turn_id)
        path = self._path("memory", "events-v1", "voice-turns.jsonl")
        found = []
        try:
            with path.open("rb") as source:
                consumed = 0
                while line := source.readline(MAX_SOURCE_BYTES + 1):
                    consumed += len(line)
                    if consumed > MAX_SOURCE_BYTES:
                        raise SourceUnavailable("source_too_large")
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("turn_id") == turn_id:
                        found.append(row)
        except (OSError, ValueError) as exc:
            if isinstance(exc, SourceUnavailable):
                raise
            raise SourceUnavailable("source_missing_or_invalid") from exc
        if len(found) != 1:
            raise SourceUnavailable("source_message_missing_or_ambiguous")
        row = found[0]
        occurred = timestamp(row.get("created_at"))
        return MemorySource("voice_turn", {"turn_id": turn_id}, str(row.get("role") or "user"),
                            str(row.get("text") or ""), row.get("project_id"), occurred,
                            "second" if occurred is not None else "unknown")

    def conversation_project(self, conversation_id: str) -> str | None:
        """会话绑定的项目；结构不合法时明确不可用，不猜测作用域。"""
        segment(conversation_id)
        meta = self._json(self._path("conversations", "_index.json"))
        if not isinstance(meta, list):
            raise SourceUnavailable("source_scope_unavailable")
        entries = [m for m in meta if isinstance(m, dict) and m.get("id") == conversation_id]
        if len(entries) != 1:
            raise SourceUnavailable("source_scope_unavailable")
        binding = entries[0].get("projectBinding")
        if binding is None:
            return None
        if not isinstance(binding, dict) or not binding.get("projectId"):
            raise SourceUnavailable("source_scope_unavailable")
        return str(binding["projectId"])

    def conversation(self, conversation_id: str, message_id: str) -> MemorySource:
        segment(conversation_id)
        segment(message_id)
        meta = self._json(self._path("conversations", "_index.json"))
        if not isinstance(meta, list):
            raise SourceUnavailable("source_scope_unavailable")
        entries = [m for m in meta if isinstance(m, dict) and m.get("id") == conversation_id]
        if len(entries) != 1:
            raise SourceUnavailable("source_scope_unavailable")
        binding = entries[0].get("projectBinding")
        if binding is not None and (not isinstance(binding, dict) or not binding.get("projectId")):
            raise SourceUnavailable("source_scope_unavailable")
        project_id = binding.get("projectId") if binding else None
        raw = self._json(self._path("conversations", f"{conversation_id}.json"))
        messages = raw.get("messages") if isinstance(raw, dict) else raw
        if not isinstance(messages, list):
            raise SourceUnavailable("source_missing_or_invalid")
        found = []
        for ordinal, msg in enumerate(messages):
            if not isinstance(msg, dict) or msg.get("role") not in {"user", "assistant"}:
                continue
            text = msg.get("content")
            if not isinstance(text, str) or not text.strip():
                continue
            identity = msg.get("messageId")
            if not identity:
                # Same deterministic identity as the existing conversation index.
                short_hash = hashlib.sha1(text.encode()).hexdigest()[:12]
                identity = f"legacy-{conversation_id}-{ordinal}-{short_hash}"
            if identity == message_id:
                found.append(msg)
        if len(found) != 1:
            raise SourceUnavailable("source_message_missing_or_ambiguous")
        message = found[0]
        occurred = timestamp(message.get("createdAt"), milliseconds=True)
        return MemorySource("conversation_message", {"conversation_id": conversation_id, "message_id": message_id},
                            message["role"], message["content"], project_id, occurred,
                            "second" if occurred is not None else "unknown")

    def conversation_digest(self, conversation_id: str, from_message_id: str,
                            to_message_id: str) -> MemorySource:
        """一段会话区间（含端点）拼成带角色的转录，作为日记式事件的来源。"""
        segment(conversation_id)
        if from_message_id:
            segment(from_message_id)
        if to_message_id:
            segment(to_message_id)
        meta = self._json(self._path("conversations", "_index.json"))
        if not isinstance(meta, list):
            raise SourceUnavailable("source_scope_unavailable")
        entries = [m for m in meta if isinstance(m, dict) and m.get("id") == conversation_id]
        if len(entries) != 1:
            raise SourceUnavailable("source_scope_unavailable")
        binding = entries[0].get("projectBinding")
        if binding is not None and (not isinstance(binding, dict) or not binding.get("projectId")):
            raise SourceUnavailable("source_scope_unavailable")
        project_id = binding.get("projectId") if binding else None
        raw = self._json(self._path("conversations", f"{conversation_id}.json"))
        messages = raw.get("messages") if isinstance(raw, dict) else raw
        if not isinstance(messages, list):
            raise SourceUnavailable("source_missing_or_invalid")
        # 端点为空表示「从头」/「到末尾」，用于通读整段会话。
        start = 0 if not from_message_id else None
        end = len(messages) - 1 if not to_message_id else None
        first_identity = last_identity = ""
        for ordinal, msg in enumerate(messages):
            if not isinstance(msg, dict):
                continue
            identity = msg.get("messageId")
            if not identity and isinstance(msg.get("content"), str) and msg["content"].strip():
                short_hash = hashlib.sha1(msg["content"].encode()).hexdigest()[:12]
                identity = f"legacy-{conversation_id}-{ordinal}-{short_hash}"
            if identity:
                first_identity = first_identity or identity
                last_identity = identity
            if from_message_id and identity == from_message_id:
                start = ordinal
            if to_message_id and identity == to_message_id:
                end = ordinal
        if start is None or end is None:
            raise SourceUnavailable("conversation_range_unavailable")
        if end < start:
            # 端点顺序无关：区间是两端消息的闭包。
            start, end = end, start
        lines: list[str] = []
        total = 0
        last = None
        for msg in messages[start:end + 1]:
            if not isinstance(msg, dict) or msg.get("role") not in {"user", "assistant"}:
                continue
            text = msg.get("content")
            if not isinstance(text, str) or not text.strip():
                continue
            lines.append(f"{'用户' if msg['role'] == 'user' else '助手'}：{text.strip()}")
            total += len(text)
            last = msg
            if total >= MAX_DIGEST_CHARS:
                break
        if not lines or last is None:
            raise SourceUnavailable("source_text_empty")
        body = "\n".join(lines)[:MAX_DIGEST_CHARS]
        occurred = timestamp(last.get("createdAt"), milliseconds=True)
        return MemorySource("conversation_digest",
                            {"conversation_id": conversation_id,
                             "from_message_id": from_message_id or first_identity,
                             "to_message_id": to_message_id or last_identity},
                            "runtime", body, project_id, occurred,
                            "second" if occurred is not None else "unknown")

    def companion(self, message_id: str) -> MemorySource:
        segment(message_id)
        path = self._path("trilobite-chat", "runs.db")
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT message_id,sender,content,project_id,created_at "
                                   "FROM companion_messages WHERE message_id=?", (message_id,)).fetchone()
        except sqlite3.Error as exc:
            raise SourceUnavailable("source_ledger_unavailable") from exc
        if row is None:
            raise SourceUnavailable("source_message_missing_or_ambiguous")
        occurred = timestamp(row["created_at"])
        return MemorySource("companion_message", {"message_id": message_id}, row["sender"], row["content"],
                            row["project_id"], occurred, "second" if occurred is not None else "unknown")

    def legacy(self, kind: str, project_id: str, entry_id: str) -> MemorySource:
        """旧「Agent 记忆 / 运行经验」文件的**只读**回读。

        旧偏好/事实记忆模式（remember/recall 与设置页条目）已移除，这里保留仅为
        让事件账本里已存在的 legacy 事件能回读原文；不再有任何写入方。
        """
        if kind not in {"legacy_user", "legacy_experience"}:
            raise SourceUnavailable("source_adapter_unavailable")
        segment(project_id)
        segment(entry_id)
        filename = "user_memory.jsonl" if kind == "legacy_user" else "agent_experience.jsonl"
        path = self._path("projects", project_id, "scratch", "memory", filename)
        matches = []
        try:
            with path.open("rb") as source:
                consumed = 0
                while line := source.readline(MAX_SOURCE_BYTES + 1):
                    consumed += len(line)
                    if consumed > MAX_SOURCE_BYTES:
                        raise SourceUnavailable("source_too_large")
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("id") == entry_id:
                        matches.append(row)
        except (OSError, ValueError) as exc:
            if isinstance(exc, SourceUnavailable):
                raise
            raise SourceUnavailable("source_missing_or_invalid") from exc
        if len(matches) != 1 or matches[0].get("disabled"):
            raise SourceUnavailable("source_missing_or_disabled")
        row = matches[0]
        text = row.get("content") if kind == "legacy_user" else row.get("candidate_rule")
        occurred = timestamp(row.get("created_at"))
        # The old store's `source`/confidence are claims, not verified evidence.
        actor = "user" if kind == "legacy_user" and row.get("source") == "user" else "legacy_agent"
        return MemorySource(kind, {"project_id": project_id, "entry_id": entry_id}, actor, text,
                            None if project_id == "default" else project_id, occurred,
                            "second" if occurred is not None else "unknown")


def legacy_event(source: MemorySource) -> EventDraft:
    """An attributed migration record, not a promotion to a verified fact."""
    if source.kind not in {"legacy_user", "legacy_experience"}:
        raise ValueError("legacy_source_required")
    if len(source.text) > 250:
        raise ValueError("legacy_event_requires_extraction")
    return EventDraft("legacy", "导入旧记忆" if source.kind == "legacy_user" else "导入旧运行经验",
                      f"旧记录载有：{source.text}", kind="legacy", evidence_state="reported")


def project_record_text(record_kind: str, record: dict) -> str:
    """项目账本记录的原文正文；扫描器与回读适配器必须用同一构造，否则修订不一致。"""
    if record_kind == "requirement":
        return "\n".join(filter(None, [
            record.get("title") or "",
            record.get("description") or "",
            f"验收标准：{record['acceptance_criteria']}" if record.get("acceptance_criteria") else "",
            f"状态：{record.get('status')}" if record.get("status") else "",
        ]))
    if record_kind == "task":
        return "\n".join(filter(None, [
            record.get("title") or "",
            record.get("description") or "",
            f"状态：{record.get('status')}" if record.get("status") else "",
        ]))
    return "\n".join(filter(None, [
        f"[{record.get('type') or 'log'}] {record.get('summary') or ''}",
        record.get("detail") or "",
    ]))


def run_event_text(payload: dict) -> str:
    """运行错误事件的可读正文（不含 thought、工具参数或凭据）。"""
    return "\n".join(filter(None, [
        str(payload.get("message") or payload.get("content") or payload.get("error") or "").strip(),
        f"code：{payload['code']}" if payload.get("code") else "",
    ])).strip()


def _iso_time(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()

