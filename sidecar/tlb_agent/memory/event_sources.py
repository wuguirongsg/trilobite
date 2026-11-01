"""Read-only, typed original-source adapters. No model-supplied filesystem paths."""
from __future__ import annotations

import json
import sqlite3
import hashlib
from contextlib import closing
from pathlib import Path

from .events import EventDraft, MemorySource, timestamp

MAX_SOURCE_BYTES = 16 * 1024 * 1024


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
        if kind == "companion_message" and set(locator) == {"message_id"}:
            return self.companion(**locator)
        if kind in {"legacy_user", "legacy_experience"} and set(locator) == {"project_id", "entry_id"}:
            return self.legacy(kind, **locator)
        raise SourceUnavailable("source_adapter_unavailable")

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
