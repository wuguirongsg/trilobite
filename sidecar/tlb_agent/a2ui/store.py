"""会话级 A2UI surface 状态：组件树 + 数据模型 + revision。

surface 归属会话，不跨会话/项目共享；revision 单调递增，供 L2 的 action 门控使用。

**必须落盘**（REQ-153）：`a2ui/submission.py` 的准入判定先查 surface 再比 revision，
若这份状态只活在进程内存里，sidecar 一重启，历史对话里前端仍按消息快照渲染的界面
就变成"看得见、点不动"——提交一律被判"界面已失效"。所以内存只是 L1 缓存，
`<数据根>/trilobite-chat/runs.db` 的 `a2ui_surfaces` 表是权威：与
`context/session_cache.py` 同库同模式（WAL、busy_timeout、异常降级不中断聊天），
`conversation_id + surface_id` 已是全局唯一键，不必按项目再分桶。

注意持久化**不放松任何门控**：revision 仍由服务端掌握并单调递增，从库里读回的
只是"这个 surface 存在过、当前修订是几"，提交照旧要过 revision 与幂等键两道判定。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

from tlb_agent.core.paths import data_root

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS a2ui_surfaces (
  conversation_id TEXT NOT NULL,
  surface_id TEXT NOT NULL,
  record TEXT NOT NULL,
  updated_at REAL NOT NULL,
  PRIMARY KEY (conversation_id, surface_id)
);
"""


def surface_db_path() -> Path:
    """surface 状态的落盘位置：与聊天账本同库（单 sidecar 进程、WAL 并发安全）。"""
    return data_root() / "trilobite-chat" / "runs.db"


class SurfaceStore:
    _instance: "SurfaceStore | None" = None

    def __init__(self, db_path: Path | None = None, *, persist: bool = True) -> None:
        self._by_conversation: dict[str, dict[str, dict[str, Any]]] = {}
        self._db_path = Path(db_path) if db_path is not None else None
        self._persist = persist
        self._schema_ready = False
        self._db_broken = False

    @classmethod
    def get(cls) -> "SurfaceStore":
        if cls._instance is None:
            cls._instance = SurfaceStore()
        return cls._instance

    @classmethod
    def reset(cls, *, clear_persisted: bool = True) -> None:
        """丢弃进程内单例。

        ``clear_persisted=True``（默认，供测试）连持久层一起清空，保持"reset 后世界干净"
        的既有语义；``clear_persisted=False`` 只丢内存、保留库，等价于**进程重启**——
        回归测试用它验证重启后的恢复能力。
        """
        store = cls._instance
        cls._instance = None
        if clear_persisted:
            (store or cls())._clear_persisted()

    # ── 内存缓存 ────────────────────────────────────────────────────────────

    def bucket(self, conversation_id: str) -> dict[str, dict[str, Any]]:
        return self._by_conversation.setdefault(str(conversation_id), {})

    def get_record(self, conversation_id: str, surface_id: str) -> dict[str, Any] | None:
        cid, sid = str(conversation_id), str(surface_id)
        cached = self._by_conversation.get(cid, {}).get(sid)
        if cached is not None:
            return cached
        record = self._load(cid, sid)
        if record is not None:
            self.bucket(cid)[sid] = record
        return record

    def put(self, conversation_id: str, record: dict[str, Any]) -> dict[str, Any]:
        cid = str(conversation_id)
        self.bucket(cid)[str(record["surface_id"])] = record
        self._save(cid, record)
        return record

    def delete(self, conversation_id: str, surface_id: str) -> bool:
        cid, sid = str(conversation_id), str(surface_id)
        removed = self._by_conversation.get(cid, {}).pop(sid, None) is not None
        return self._delete_persisted(cid, sid) or removed

    def list_records(self, conversation_id: str) -> list[dict[str, Any]]:
        cid = str(conversation_id)
        merged = self._load_conversation(cid)
        merged.update(self._by_conversation.get(cid, {}))
        return list(merged.values())

    def count(self, conversation_id: str) -> int:
        return len(self.list_records(conversation_id))

    # ── 持久层 ──────────────────────────────────────────────────────────────

    def _resolved_db_path(self) -> Path:
        return self._db_path or surface_db_path()

    def _connect(self) -> sqlite3.Connection:
        path = self._resolved_db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        if not self._schema_ready:
            conn.executescript(_SCHEMA)
            self._schema_ready = True
        return conn

    def _degrade(self, action: str, exc: BaseException) -> None:
        """持久层故障时降级为纯内存：界面不该因为磁盘问题整体不可用。"""
        if not self._db_broken:
            logger.warning(
                "A2UI surface 持久层不可用（%s），本进程降级为纯内存：%s", action, exc
            )
        self._db_broken = True

    def _save(self, conversation_id: str, record: dict[str, Any]) -> None:
        if not self._persist or self._db_broken:
            return
        try:
            payload = json.dumps(record, ensure_ascii=False)
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO a2ui_surfaces (conversation_id, surface_id, record, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(conversation_id, surface_id) DO UPDATE SET
                        record = excluded.record,
                        updated_at = excluded.updated_at
                    """,
                    (conversation_id, str(record["surface_id"]), payload, time.time()),
                )
        except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
            self._degrade("write", exc)

    def _load(self, conversation_id: str, surface_id: str) -> dict[str, Any] | None:
        if not self._persist or self._db_broken:
            return None
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT record FROM a2ui_surfaces
                    WHERE conversation_id = ? AND surface_id = ?
                    """,
                    (conversation_id, surface_id),
                ).fetchone()
        except (sqlite3.Error, OSError) as exc:
            self._degrade("read", exc)
            return None
        return self._decode(row["record"] if row is not None else None, conversation_id, surface_id)

    def _load_conversation(self, conversation_id: str) -> dict[str, dict[str, Any]]:
        if not self._persist or self._db_broken:
            return {}
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT surface_id, record FROM a2ui_surfaces
                    WHERE conversation_id = ? ORDER BY surface_id
                    """,
                    (conversation_id,),
                ).fetchall()
        except (sqlite3.Error, OSError) as exc:
            self._degrade("read", exc)
            return {}
        loaded: dict[str, dict[str, Any]] = {}
        for row in rows:
            record = self._decode(row["record"], conversation_id, str(row["surface_id"]))
            if record is not None:
                loaded[str(record.get("surface_id") or row["surface_id"])] = record
        return loaded

    @staticmethod
    def _decode(raw: Any, conversation_id: str, surface_id: str) -> dict[str, Any] | None:
        """坏行只跳过、不抛：一条记录损坏不该让整轮对话的界面不可用。"""
        if not isinstance(raw, str):
            return None
        try:
            record = json.loads(raw)
        except ValueError as exc:
            logger.warning(
                "A2UI surface 记录无法解析（%s/%s）：%s", conversation_id, surface_id, exc
            )
            return None
        return record if isinstance(record, dict) else None

    def _delete_persisted(self, conversation_id: str, surface_id: str) -> bool:
        if not self._persist or self._db_broken:
            return False
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    "DELETE FROM a2ui_surfaces WHERE conversation_id = ? AND surface_id = ?",
                    (conversation_id, surface_id),
                )
                return cursor.rowcount > 0
        except (sqlite3.Error, OSError) as exc:
            self._degrade("delete", exc)
            return False

    def _clear_persisted(self) -> None:
        if not self._persist or self._db_broken:
            return
        try:
            with self._connect() as conn:
                conn.execute("DELETE FROM a2ui_surfaces")
        except (sqlite3.Error, OSError) as exc:
            logger.warning("A2UI surface 持久层清空失败：%s", exc)
