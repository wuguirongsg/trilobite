"""Conversation episodic-memory retrieval (REQ-CONV-MEMORY step B3).

设计文档：``docs/design/2026-09-08-conversation-memory-retrieval.md``。

这是一个**独立于工作区检索**的向量投影：
- 落点：``{data_root}/memory/conversations-v1/``（全局，与 ``conversations/`` 同级）。
- 权威源：``{data_root}/conversations/{id}.json``（原始会话）。本索引只是可重建投影，
  损坏或模型更换时可整体重建，原始会话永不因索引失败而受影响。
- 独立性约束：不与文件检索（``retrieval/vector-v2``）混用表、manifest、分块规则或删除策略。

只索引用户可见内容：用户消息、Agent 最终回答。**不索引** thought / 内部推理 /
工具原始参数 / 大段工具输出 / 潜在凭据。

注意：设计文档写的是 ``projects/{project_id}/history/``，但代码已演进为
**全局 conversations/ 目录 + projectBinding 关联**。因此本索引落在全局数据根下，
按会话的 ``projectBinding.projectId`` 做项目过滤，而非按物理目录隔离。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
_VECTOR_DIM = 512
_TABLE = "conversation_turns_v1"
_MANIFEST_VERSION = 1

# 对话轮次窗口：每块最多 6 条相邻可见消息，相邻块重叠一个轮次（见设计文档）。
# 短会话（不足一个窗口）也索引，只是作为一个较小的块，避免单轮对话不可检索。
_WINDOW_MAX = 6
_MAX_CHUNK_CHARS = 1200
_MAX_CHUNKS_PER_CONVERSATION = 512

_VISIBLE_ROLES = {"user", "assistant"}

# 敏感字段过滤：明显像密钥/令牌的片段不进入索引。
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)\b(api[_-]?key|secret|token|password|authorization)\b\s*[:=]\s*\S+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]
_REDACTED = "[redacted]"


@dataclass(frozen=True)
class ConversationTurn:
    """一个可索引的对话轮次窗口。"""

    conversation_id: str
    title: str
    project_id: str
    start_message_id: str
    end_message_id: str
    created_at: int
    speaker: str  # "user" | "assistant" | "mixed"
    text: str
    ordinal: int
    archived: bool = False


@dataclass
class ConversationRecord:
    conversation_id: str
    title: str
    project_id: str
    archived: bool
    messages: list[dict] = field(default_factory=list)


def _redact(text: str) -> str:
    cleaned = text or ""
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(_REDACTED, cleaned)
    return cleaned


def visible_text(message: dict) -> str:
    """取出用户可见正文；排除 thought / 工具参数 / 原始输出。"""
    content = message.get("content")
    if not isinstance(content, str):
        return ""
    return _redact(content).strip()


def is_visible(message: dict) -> bool:
    return message.get("role") in _VISIBLE_ROLES and bool(visible_text(message))


def chunk_conversation(record: ConversationRecord) -> list[ConversationTurn]:
    """把会话按对话轮次窗口切块。

    - 只保留用户可见消息（user / assistant 正文）。
    - 每块 2-6 条相邻消息；当可见消息更多时滑动窗口并重叠一个轮次。
    """
    visible = [m for m in record.messages if is_visible(m)]
    if not visible:
        return []

    turns: list[ConversationTurn] = []
    index = 0
    ordinal = 0
    total = len(visible)
    while index < total:
        window = visible[index : index + _WINDOW_MAX]
        lines: list[str] = []
        roles: set[str] = set()
        for message in window:
            role = message.get("role", "assistant")
            roles.add(role)
            lines.append(f"{role}: {visible_text(message)}")
        text = "\n".join(lines).strip()
        if len(text) > _MAX_CHUNK_CHARS:
            text = text[:_MAX_CHUNK_CHARS]
        if text:
            speaker = next(iter(roles)) if len(roles) == 1 else "mixed"
            turns.append(
                ConversationTurn(
                    conversation_id=record.conversation_id,
                    title=record.title,
                    project_id=record.project_id,
                    start_message_id=str(window[0].get("messageId") or f"{record.conversation_id}:{index}"),
                    end_message_id=str(window[-1].get("messageId") or f"{record.conversation_id}:{index + len(window) - 1}"),
                    created_at=int(window[0].get("createdAt") or 0),
                    speaker=speaker,
                    text=text,
                    ordinal=ordinal,
                    archived=record.archived,
                )
            )
            ordinal += 1
        # 滑动：重叠一个轮次（回退 1 条），保证窗口间语境连续。
        if index + _WINDOW_MAX >= total:
            break
        index += _WINDOW_MAX - 1
        if ordinal >= _MAX_CHUNKS_PER_CONVERSATION:
            break
    return turns


# ── 会话读取（原始会话是权威源） ──────────────────────────────────────────


def _memories_dir_from(data_root: Path) -> Path:
    return data_root / "memory" / "conversations-v1"


def _conversations_dir_from(data_root: Path) -> Path:
    return data_root / "conversations"


def load_conversation_records(data_root: Path) -> list[ConversationRecord]:
    """读取全部原始会话。旧数据缺 messageId 时用确定性迁移 ID 补齐。"""
    conv_dir = _conversations_dir_from(data_root)
    if not conv_dir.is_dir():
        return []

    meta = _load_index_meta(conv_dir / "_index.json")
    records: list[ConversationRecord] = []
    for path in sorted(conv_dir.glob("*.json")):
        if path.name.startswith("_"):
            continue
        conversation_id = path.stem
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw, list):
            continue
        entry = meta.get(conversation_id, {})
        project_id = _project_of(entry)
        title = str(entry.get("title") or conversation_id)
        archived = entry.get("status") == "archived"
        messages = _ensure_message_ids(raw, conversation_id)
        records.append(
            ConversationRecord(
                conversation_id=conversation_id,
                title=title,
                project_id=project_id,
                archived=archived,
                messages=messages,
            )
        )
    return records


def _load_index_meta(index_path: Path) -> dict[str, dict]:
    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, list):
        return {}
    return {
        str(entry.get("id")): entry
        for entry in raw
        if isinstance(entry, dict) and entry.get("id")
    }


def _project_of(entry: dict) -> str:
    binding = entry.get("projectBinding")
    if isinstance(binding, dict):
        return str(binding.get("projectId") or "")
    return ""


def _content_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def _ensure_message_ids(messages: Iterable[dict], conversation_id: str) -> list[dict]:
    """与前端 messageIdentity 对齐：缺 messageId 时用确定性 ID。"""
    result: list[dict] = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        if not message.get("messageId"):
            digest = _content_hash(str(message.get("content") or ""))
            message = {
                **message,
                "messageId": f"legacy-{conversation_id}-{index}-{digest}",
            }
        result.append(message)
    return result


# ── 向量投影 ─────────────────────────────────────────────────────────────


class ConversationSemanticIndex:
    """conversations-v1 的可重建向量投影（LanceDB）。"""

    _instance: Optional["ConversationSemanticIndex"] = None
    _instance_lock = threading.Lock()

    def __init__(self, data_root: Path) -> None:
        import lancedb
        import pyarrow as pa

        db_dir = _memories_dir_from(data_root)
        db_dir.mkdir(parents=True, exist_ok=True)
        self._db_dir = db_dir
        self._data_root = data_root
        self._manifest_path = db_dir / "manifest.json"
        self._manifest = self._load_manifest()
        self._lock = threading.RLock()
        self._embed_lock = threading.Lock()
        self._embedder = None
        self._db = lancedb.connect(str(db_dir / "lancedb"))
        schema = pa.schema(
            [
                pa.field("chunk_id", pa.string()),
                pa.field("conversation_id", pa.string()),
                pa.field("title", pa.string()),
                pa.field("project_id", pa.string()),
                pa.field("start_message_id", pa.string()),
                pa.field("end_message_id", pa.string()),
                pa.field("created_at", pa.int64()),
                pa.field("speaker", pa.string()),
                pa.field("text", pa.string()),
                pa.field("archived", pa.bool_()),
                pa.field("vector", pa.list_(pa.float32(), _VECTOR_DIM)),
            ]
        )
        if _TABLE in self._db.list_tables().tables:
            self._table = self._db.open_table(_TABLE)
        else:
            self._table = self._db.create_table(_TABLE, schema=schema)

    @classmethod
    def get(cls, data_root: Path | None = None) -> "ConversationSemanticIndex":
        if data_root is None:
            from tlb_agent.core.paths import data_root as resolve_root

            data_root = resolve_root()
        key = str(data_root)
        if cls._instance is None or getattr(cls._instance, "_data_root_key", None) != key:
            with cls._instance_lock:
                if cls._instance is None or getattr(cls._instance, "_data_root_key", None) != key:
                    instance = cls(data_root)
                    instance._data_root_key = key
                    cls._instance = instance
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        with cls._instance_lock:
            cls._instance = None

    def _load_manifest(self) -> dict:
        try:
            raw = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {"version": _MANIFEST_VERSION, "conversations": {}}
        except Exception:
            return {"version": _MANIFEST_VERSION, "conversations": {}}

    def _save_manifest(self) -> None:
        temporary = self._manifest_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(self._manifest, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(self._manifest_path)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._embed_lock:
            if self._embedder is None:
                from fastembed import TextEmbedding

                self._embedder = TextEmbedding(model_name=_MODEL_NAME)
            return [vector.tolist() for vector in self._embedder.embed(texts)]

    def _delete_conversation_rows(self, conversation_id: str) -> None:
        escaped = conversation_id.replace("'", "''")
        self._table.delete(f"conversation_id = '{escaped}'")

    def index_conversation(self, record: ConversationRecord) -> int:
        """增量重建单个会话的投影（先删后插，幂等）。"""
        turns = chunk_conversation(record)
        digest = _conversation_digest(record)
        with self._lock:
            self._delete_conversation_rows(record.conversation_id)
            rows: list[dict] = []
            if turns:
                inputs = [f"{t.title}\n{t.text}" for t in turns]
                vectors = self._embed(inputs)
                rows = [
                    {
                        "chunk_id": f"{t.conversation_id}::{t.ordinal}",
                        "conversation_id": t.conversation_id,
                        "title": t.title,
                        "project_id": t.project_id,
                        "start_message_id": t.start_message_id,
                        "end_message_id": t.end_message_id,
                        "created_at": t.created_at,
                        "speaker": t.speaker,
                        "text": t.text,
                        "archived": t.archived,
                        "vector": vector,
                    }
                    for t, vector in zip(turns, vectors)
                ]
            if rows:
                self._table.add(rows)
            self._manifest.setdefault("conversations", {})[record.conversation_id] = {
                "digest": digest,
                "chunks": len(turns),
                "archived": record.archived,
            }
            self._save_manifest()
            return len(turns)

    def sync(self, *, force: bool = False) -> dict[str, int]:
        """按会话内容摘要做增量同步；内容未变则跳过。"""
        records = load_conversation_records(self._data_root)
        seen = {r.conversation_id for r in records}
        indexed = 0
        skipped = 0
        for record in records:
            digest = _conversation_digest(record)
            with self._lock:
                previous = self._manifest.get("conversations", {}).get(record.conversation_id)
            if not force and previous and previous.get("digest") == digest:
                skipped += 1
                continue
            self.index_conversation(record)
            indexed += 1
        deleted = 0
        with self._lock:
            known = set(self._manifest.get("conversations", {}))
            for stale in known - seen:
                self._delete_conversation_rows(stale)
                self._manifest["conversations"].pop(stale, None)
                deleted += 1
            if deleted:
                self._save_manifest()
        return {"indexed": indexed, "skipped": skipped, "deleted": deleted, "total": len(seen)}

    def rebuild(self) -> dict[str, int]:
        """从原始会话完全重建投影（丢弃既有行）。"""
        with self._lock:
            self._db.drop_table(_TABLE, ignore_missing=True)
            import pyarrow as pa

            schema = pa.schema(
                [
                    pa.field("chunk_id", pa.string()),
                    pa.field("conversation_id", pa.string()),
                    pa.field("title", pa.string()),
                    pa.field("project_id", pa.string()),
                    pa.field("start_message_id", pa.string()),
                    pa.field("end_message_id", pa.string()),
                    pa.field("created_at", pa.int64()),
                    pa.field("speaker", pa.string()),
                    pa.field("text", pa.string()),
                    pa.field("archived", pa.bool_()),
                    pa.field("vector", pa.list_(pa.float32(), _VECTOR_DIM)),
                ]
            )
            self._table = self._db.create_table(_TABLE, schema=schema)
            self._manifest = {"version": _MANIFEST_VERSION, "conversations": {}}
            self._save_manifest()
        return self.sync(force=True)

    def search(
        self,
        query: str,
        *,
        k: int = 5,
        project_scope: str | None = None,
        exclude_conversation_id: str | None = None,
        archive_scope: str = "all",
    ) -> list[dict]:
        """检索候选片段。默认不排除归档；归档仅轻微降权。"""
        with self._lock:
            if self._table.count_rows() == 0:
                return []
            query_vector = self._embed([query])[0]
            rows = self._table.search(query_vector).limit(max(k * 4, k)).to_list()
        results: list[dict] = []
        for row in rows:
            if project_scope is not None and row.get("project_id") != project_scope:
                continue
            if exclude_conversation_id and row.get("conversation_id") == exclude_conversation_id:
                continue
            if archive_scope == "active" and row.get("archived"):
                continue
            if archive_scope == "archived" and not row.get("archived"):
                continue
            distance = row.get("_distance")
            # 归档轻微降权：把距离放大 10%。
            adjusted = distance * 1.1 if row.get("archived") and distance is not None else distance
            results.append(
                {
                    "conversation_id": row["conversation_id"],
                    "title": row["title"],
                    "project_id": row["project_id"],
                    "start_message_id": row["start_message_id"],
                    "end_message_id": row["end_message_id"],
                    "created_at": row["created_at"],
                    "speaker": row["speaker"],
                    "text": row["text"],
                    "archived": bool(row.get("archived")),
                    "distance": distance,
                    "score": adjusted,
                }
            )
        results.sort(key=lambda item: item["score"] if item["score"] is not None else 1e9)
        return results[:k]

    def status(self) -> dict[str, object]:
        with self._lock:
            return {
                "state": "ready",
                "chunks": self._table.count_rows(),
                "conversations": len(self._manifest.get("conversations", {})),
                "dir": str(self._db_dir),
            }


def _conversation_digest(record: ConversationRecord) -> str:
    """会话内容摘要：任何可见消息变化都会改变它，用于增量判定。"""
    hasher = hashlib.sha1()
    hasher.update(record.conversation_id.encode("utf-8"))
    hasher.update(b"\x00archived\x00")
    hasher.update(b"1" if record.archived else b"0")
    hasher.update(b"\x00project\x00")
    hasher.update(record.project_id.encode("utf-8"))
    hasher.update(b"\x00title\x00")
    hasher.update(record.title.encode("utf-8"))
    for message in record.messages:
        hasher.update(b"\x00")
        hasher.update(str(message.get("messageId") or "").encode("utf-8"))
        hasher.update(b"=")
        hasher.update(visible_text(message).encode("utf-8"))
    return hasher.hexdigest()
