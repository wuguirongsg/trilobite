"""Durable voice presentation revisions, independent of windows and projects."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid
from contextlib import contextmanager

from pydantic import BaseModel, ConfigDict, Field

from .models import TurnRequest, VoiceError


class ResultReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    result_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)


class PresentMarkdown(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=120)
    markdown: str = Field(min_length=1, max_length=60000)
    result_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    expected_revision: int | None = Field(default=None, ge=1)


class ListResults(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(default="", max_length=200)
    limit: int = Field(default=10, ge=1, le=30)


class ReadResult(ResultReference):
    offset: int = Field(default=0, ge=0, le=60000)
    limit: int = Field(default=4000, ge=1, le=8000)


class ResultDisplayRequest(TurnRequest):
    result_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)


class ResultDisplayAck(ResultDisplayRequest):
    display_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    shown: bool


METADATA = "v.result_id,v.revision,v.thread_id,v.turn_id,v.title,v.summary,v.created_at,r.deleted"


class ResultStore:
    def __init__(self, root: Path):
        root = Path(root)
        if not root.is_absolute():
            raise ValueError("absolute data root required")
        self.path = root / "voice" / "results.sqlite3"

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS results (
                id TEXT PRIMARY KEY, latest INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS revisions (
                result_id TEXT NOT NULL, revision INTEGER NOT NULL,
                thread_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                title TEXT NOT NULL, markdown TEXT NOT NULL, summary TEXT NOT NULL,
                created_at REAL NOT NULL, operation TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
                PRIMARY KEY (result_id, revision)
            );
            CREATE INDEX IF NOT EXISTS result_turn ON revisions(thread_id, turn_id);
        """)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _metadata(row):
        return {"result_id": row["result_id"], "revision": row["revision"], "kind": "markdown",
                "thread_id": row["thread_id"], "turn_id": row["turn_id"],
                "title": row["title"], "summary": "" if row["deleted"] else row["summary"],
                "created_at": row["created_at"], "status": "deleted" if row["deleted"] else "saved"}

    def present(self, args: PresentMarkdown, *, thread_id: str, turn_id: str, operation: str):
        if not thread_id or not args.title.strip() or not args.markdown.strip():
            raise VoiceError("invalid_result", "文档需要标题、正文和有效语音对话")
        if bool(args.result_id) != (args.expected_revision is not None):
            raise VoiceError("revision_required", "修改文档必须提供结果ID和所依据的版本")
        fingerprint = hashlib.sha256(json.dumps(args.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT v.*, r.deleted FROM revisions v JOIN results r ON r.id=v.result_id WHERE operation=?", (operation,)).fetchone()
            if old:
                if old["fingerprint"] != fingerprint or old["turn_id"] != turn_id or old["thread_id"] != thread_id:
                    raise VoiceError("result_operation_changed", "同一展示请求不能更换内容", 409)
                if old["deleted"]:
                    raise VoiceError("result_deleted", "此结果已删除", 410)
                return self._metadata(old)
            result_id = args.result_id or uuid.uuid4().hex
            revision = 1
            if args.result_id:
                current = conn.execute("SELECT * FROM results WHERE id=?", (result_id,)).fetchone()
                if not current or current["deleted"]:
                    raise VoiceError("result_unavailable", "文档不存在或已删除", 404)
                if current["latest"] != args.expected_revision:
                    raise VoiceError("result_revision_changed", "文档已有新版本，请先读取再修改", 409)
                revision = current["latest"] + 1
                conn.execute("UPDATE results SET latest=? WHERE id=?", (revision, result_id))
            else:
                conn.execute("INSERT INTO results(id,latest) VALUES (?,1)", (result_id,))
            conn.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (result_id, revision, thread_id, turn_id, args.title.strip(), args.markdown,
                          " ".join(args.markdown.split())[:160], time.time(), operation, fingerprint))
            row = conn.execute("SELECT v.*, r.deleted FROM revisions v JOIN results r ON r.id=v.result_id WHERE result_id=? AND revision=?", (result_id, revision)).fetchone()
            return self._metadata(row)

    def read(self, result_id: str, revision: int):
        with self._connect() as conn:
            row = conn.execute("SELECT v.*, r.deleted FROM revisions v JOIN results r ON r.id=v.result_id WHERE result_id=? AND revision=?", (result_id, revision)).fetchone()
            if not row:
                raise VoiceError("result_not_found", "找不到这份文档，请返回语音历史重新打开", 404)
            return {**self._metadata(row), "markdown": "" if row["deleted"] else row["markdown"]}

    def list(self, query: str = "", limit: int = 30, *, thread_id: str | None = None):
        if not self.path.exists():
            return []
        with self._connect() as conn:
            if thread_id is not None:
                rows = conn.execute(f"SELECT {METADATA} FROM revisions v JOIN results r ON r.id=v.result_id WHERE thread_id=? ORDER BY created_at", (thread_id,)).fetchall()
                # A card pins the last saved revision of this document in this turn.
                grouped = {(r["turn_id"], r["result_id"]): r for r in rows}
                return [self._metadata(r) for r in grouped.values()]
            pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            rows = conn.execute(f"SELECT {METADATA} FROM revisions v JOIN results r ON r.id=v.result_id AND r.latest=v.revision WHERE r.deleted=0 AND (title LIKE ? ESCAPE '\\' OR markdown LIKE ? ESCAPE '\\') ORDER BY created_at DESC LIMIT ?", (pattern, pattern, limit)).fetchall()
            return [self._metadata(r) for r in rows]

    def history(self):
        if not self.path.exists():
            return []
        with self._connect() as conn:
            rows = conn.execute(f"SELECT {METADATA} FROM revisions v JOIN results r ON r.id=v.result_id ORDER BY created_at").fetchall()
            grouped = {(r["thread_id"], r["turn_id"], r["result_id"]): r for r in rows}
            return [self._metadata(row) for row in grouped.values()]

    def delete(self, result_id: str, revision: int):
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT * FROM results WHERE id=?", (result_id,)).fetchone()
            if not current:
                raise VoiceError("result_not_found", "文档不存在", 404)
            if not current["deleted"] and current["latest"] != revision:
                raise VoiceError("result_revision_changed", "文档已有新版本，请打开最新版本后再删除", 409)
            conn.execute("UPDATE results SET deleted=1 WHERE id=?", (result_id,))
            conn.execute("UPDATE revisions SET markdown='', summary='' WHERE result_id=?", (result_id,))
        return {"deleted": True}
