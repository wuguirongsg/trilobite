"""应用内待办：需要用户处理或知晓的事，统一收在这里。

两类，语义不同，不能混：

- ``action``：不处理，那件事就停在那（日程卡在写操作、审批请求）。计入角标。
- ``info``：知道就行，不影响推进（日程执行结果、邮件摘要）。不计入角标。

混在一起的话，「3 个订单等你确认」会被「今天收了 5 封邮件」淹掉。

同一条来源（``source`` + ``ref_id``）在未处理期间只保留一条：日程每小时重试都
卡在同一步时，列表里不应该出现十条一模一样的待办。
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tlb_agent.core.paths import data_root

ACTION = "action"
INFO = "info"
KINDS = (ACTION, INFO)

PENDING = "pending"
RESOLVED = "resolved"
DISMISSED = "dismissed"
EXPIRED = "expired"

# action 类超过这个时长没人处理就记为过期：第二天的同一条日程会重新登记，
# 旧的不该一直压在列表顶上。
ACTION_TTL_SECONDS = 24 * 3600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS inbox_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    ref_id TEXT,
    title TEXT NOT NULL,
    summary TEXT,
    detail_json TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    resolved_at REAL,
    resolution TEXT,
    project_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_inbox_open
    ON inbox_items(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_inbox_kind
    ON inbox_items(kind, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_inbox_ref_open
    ON inbox_items(source, ref_id)
    WHERE status = 'pending' AND ref_id IS NOT NULL;
"""


def inbox_db_path() -> Path:
    return data_root() / "trilobite-inbox" / "inbox.db"


class InboxValidationError(ValueError):
    """待办参数不合法。"""


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads(raw: str | None, fallback: Any = None) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


class InboxStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else inbox_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ---------- 写入 ----------

    def add(
        self,
        *,
        kind: str,
        source: str,
        title: str,
        ref_id: str | None = None,
        summary: str = "",
        detail: dict[str, Any] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """登记一条待办；同一来源未处理期间只保留一条（幂等）。"""
        if kind not in KINDS:
            raise InboxValidationError(f"inbox_kind_invalid: {kind}")
        title = (title or "").strip()
        if not title:
            raise InboxValidationError("inbox_title_required")
        source = (source or "").strip()
        if not source:
            raise InboxValidationError("inbox_source_required")

        now = time.time()
        detail_json = _dumps(detail) if detail else None
        with self._connect() as conn:
            if ref_id:
                row = conn.execute(
                    "SELECT * FROM inbox_items WHERE source = ? AND ref_id = ?"
                    " AND status = 'pending'",
                    (source, ref_id),
                ).fetchone()
                if row is not None:
                    # 同一条来源反复卡住只占一行：刷新内容，不新增行。
                    # 但「同一次卡住被重复登记」和「新一次卡住复用这行」要分开：
                    # 过期按 created_at 算，新一次若沿用旧时间，刚登记的待办会在
                    # 十几分钟内被判「超过时限未处理」而静默消失——磁盘清理日程
                    # 12-09 13:00 卡住，内容写进 12-08 13:16 建的那一行，13:16 就
                    # 过期，用户在待办列表里什么都看不到。用明细里的 run_id 区分：
                    # 不同即续期，相同则保持原创建时间（幂等重复登记不延长寿命）。
                    prev_detail = _loads(row["detail_json"], {})
                    prev_run = prev_detail.get("run_id") if isinstance(prev_detail, dict) else None
                    this_run = (detail or {}).get("run_id")
                    created = now if (this_run and this_run != prev_run) else row["created_at"]
                    conn.execute(
                        "UPDATE inbox_items SET title = ?, summary = ?, detail_json = ?,"
                        " kind = ?, project_id = COALESCE(?, project_id), created_at = ?"
                        " WHERE id = ?",
                        (title, summary or None, detail_json, kind, project_id,
                         created, row["id"]),
                    )
                    fresh = conn.execute(
                        "SELECT * FROM inbox_items WHERE id = ?", (row["id"],)
                    ).fetchone()
                    return self._serialize(fresh)

            item_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO inbox_items (id, kind, source, ref_id, title, summary,"
                " detail_json, status, created_at, project_id)"
                " VALUES (?,?,?,?,?,?,?,'pending',?,?)",
                (item_id, kind, source, ref_id, title, summary or None,
                 detail_json, now, project_id),
            )
            row = conn.execute("SELECT * FROM inbox_items WHERE id = ?", (item_id,)).fetchone()
            return self._serialize(row)

    def resolve(self, item_id: str, resolution: str = "") -> dict[str, Any] | None:
        """标记已处理。已结束的条目再点一次不报错，返回当前状态。"""
        return self._close(item_id, RESOLVED, resolution)

    def dismiss(self, item_id: str, resolution: str = "") -> dict[str, Any] | None:
        return self._close(item_id, DISMISSED, resolution)

    def _close(self, item_id: str, status: str, resolution: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM inbox_items WHERE id = ?", (item_id,)
            ).fetchone()
            if row is None:
                return None
            if row["status"] == PENDING:
                conn.execute(
                    "UPDATE inbox_items SET status = ?, resolved_at = ?, resolution = ?"
                    " WHERE id = ?",
                    (status, time.time(), (resolution or "").strip()[:500] or None, item_id),
                )
                row = conn.execute(
                    "SELECT * FROM inbox_items WHERE id = ?", (item_id,)
                ).fetchone()
            return self._serialize(row)

    def expire_stale(self, now: float | None = None, ttl: int = ACTION_TTL_SECONDS) -> int:
        """把超时未处理的 action 类待办标记为过期，返回条数。"""
        now = now or time.time()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE inbox_items SET status = ?, resolved_at = ?,"
                " resolution = COALESCE(resolution, '超过时限未处理')"
                " WHERE status = 'pending' AND kind = 'action' AND created_at < ?",
                (EXPIRED, now, now - ttl),
            )
            return int(cur.rowcount or 0)

    # ---------- 读取 ----------

    def list_items(
        self,
        *,
        status: str = "open",
        kind: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """status: open（未处理）| all（全部）| pending/resolved/... 具体值。"""
        if status == "open":
            where, params = "status = 'pending'", []
        elif status == "all":
            where, params = "1 = 1", []
        else:
            where, params = "status = ?", [status]

        if kind:
            if kind not in KINDS:
                raise InboxValidationError(f"inbox_kind_invalid: {kind}")
            where += " AND kind = ?"
            params.append(kind)

        sql = (
            "SELECT * FROM inbox_items WHERE " + where +
            " ORDER BY CASE kind WHEN 'action' THEN 0 ELSE 1 END,"
            " created_at DESC LIMIT ?"
        )
        params.append(max(1, min(int(limit or 50), 200)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._serialize(row) for row in rows]

    def get(self, item_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM inbox_items WHERE id = ?", (item_id,)).fetchone()
        return self._serialize(row) if row else None

    def counts(self) -> dict[str, int]:
        """未处理计数。只有 action 计入角标，info 不计。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT kind, COUNT(*) AS n FROM inbox_items WHERE status = 'pending'"
                " GROUP BY kind"
            ).fetchall()
        data = {ACTION: 0, INFO: 0}
        for row in rows:
            data[str(row["kind"])] = int(row["n"])
        data["badge"] = data[ACTION]
        return data

    @staticmethod
    def _serialize(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "source": row["source"],
            "ref_id": row["ref_id"],
            "title": row["title"],
            "summary": row["summary"] or "",
            "detail": _loads(row["detail_json"], {}) or {},
            "status": row["status"],
            "created_at": row["created_at"],
            "resolved_at": row["resolved_at"],
            "resolution": row["resolution"] or "",
            "project_id": row["project_id"],
        }


_store: InboxStore | None = None


def get_inbox_store() -> InboxStore:
    global _store
    if _store is None:
        _store = InboxStore()
    return _store


def reset_inbox_store() -> None:
    """测试用：丢弃单例，下次重新按默认路径打开。"""
    global _store
    _store = None
