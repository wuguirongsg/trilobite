"""持久捕获游标与提取队列（M02）。

与 M01 的事件账本共用同一个 SQLite 文件（``memory/events-v1/events.db``），
但只新增独立的表，不改动 M01 已交付的表结构与契约。这里的状态只服务
于"把已持久化的原始记录交给抽取器"这一件事：

- ``memory_capture_cursors``：每个扫描器的持久游标，重启后从断点续接。
- ``memory_extract_queue``：待抽取/已抽取/失败的来源队列，按来源身份去重。
- ``memory_capture_state``：扫描器与 worker 的运行状态（最近扫描、最近错误）。

队列不执行业务动作，只读原始账本，因此重放不会产生外部副作用。
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .event_sources import absolute_root
from .events import MemorySource

STATES = frozenset({"pending", "running", "done", "failed", "suppressed"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_capture_cursors (
 scanner TEXT PRIMARY KEY, cursor TEXT NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_extract_queue (
 source_kind TEXT NOT NULL, source_id TEXT NOT NULL, revision TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','running','done','failed','suppressed')),
 attempts INTEGER NOT NULL DEFAULT 0, error TEXT, project_id TEXT,
 locator_json TEXT NOT NULL DEFAULT '{}',
 occurred_at REAL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
 PRIMARY KEY(source_kind, source_id)
);
CREATE INDEX IF NOT EXISTS memory_extract_queue_state
 ON memory_extract_queue(state, created_at);
CREATE TABLE IF NOT EXISTS memory_capture_state (
 key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL
);
"""


def memory_db_path(root: Path | None = None) -> Path:
    if root is None:
        from tlb_agent.core.paths import data_root

        root = data_root()
    root = absolute_root(root)
    return root / "memory" / "events-v1" / "events.db"


def canonical_locator(locator) -> str:
    """来源定位的稳定序列化；队列里只存身份，不存原文。"""
    try:
        value = json.dumps(dict(locator), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValueError("memory_locator_invalid") from exc
    if len(value) > 2048:
        raise ValueError("memory_locator_invalid")
    return value


class CaptureQueue:
    """Durable cursor + queue storage. Trusted adapters only, never a model tool."""

    def __init__(self, root: Path | None = None, *, db_path: Path | None = None, max_attempts: int = 3):
        self.path = Path(db_path) if db_path is not None else memory_db_path(root)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_attempts = max(1, int(max_attempts))
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ── cursors ────────────────────────────────────────────────────────────
    def cursor(self, scanner: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT cursor FROM memory_capture_cursors WHERE scanner=?", (scanner,)).fetchone()
        return row["cursor"] if row else None

    def set_cursor(self, scanner: str, cursor: str) -> None:
        if not isinstance(scanner, str) or not scanner or len(scanner) > 128:
            raise ValueError("memory_scanner_invalid")
        if not isinstance(cursor, str) or len(cursor) > 4096:
            raise ValueError("memory_cursor_invalid")
        with self._connect() as conn:
            conn.execute("INSERT INTO memory_capture_cursors VALUES (?,?,?) "
                         "ON CONFLICT(scanner) DO UPDATE SET cursor=excluded.cursor, "
                         "updated_at=excluded.updated_at", (scanner, cursor, time.time()))

    # ── queue ──────────────────────────────────────────────────────────────
    def enqueue(self, sources: list[MemorySource]) -> dict:
        """按来源身份去重入队；同一来源的新修订重新排队，旧运行结果不再生效。"""
        queued = skipped = 0
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for source in sources:
                descriptor = source.descriptor()
                locator = canonical_locator(source.locator)
                row = conn.execute(
                    "SELECT revision,state FROM memory_extract_queue WHERE source_kind=? AND source_id=?",
                    (source.kind, descriptor["source_id"]),
                ).fetchone()
                if row is None:
                    conn.execute(
                        "INSERT INTO memory_extract_queue(source_kind,source_id,revision,state,attempts,error,"
                        "project_id,locator_json,occurred_at,created_at,updated_at) "
                        "VALUES (?,?,?, 'pending',0,NULL,?,?,?,?,?)",
                        (source.kind, descriptor["source_id"], descriptor["revision"], source.project_id,
                         locator, source.occurred_at, now, now),
                    )
                    queued += 1
                elif row["revision"] == descriptor["revision"] and row["state"] in {
                        "pending", "running", "done", "suppressed"}:
                    skipped += 1
                else:
                    # 新修订覆盖旧修订；正在跑的旧批次完成后由 revision 校验丢弃结果。
                    conn.execute(
                        "UPDATE memory_extract_queue SET revision=?, state='pending', attempts=0, error=NULL, "
                        "project_id=?, locator_json=?, occurred_at=?, updated_at=? "
                        "WHERE source_kind=? AND source_id=?",
                        (descriptor["revision"], source.project_id, locator, source.occurred_at, now,
                         source.kind, descriptor["source_id"]),
                    )
                    queued += 1
        return {"queued": queued, "skipped": skipped}

    def claim(self, limit: int = 4, *, exclude: tuple[str, ...] = ()) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 32:
            raise ValueError("memory_claim_limit_invalid")
        now = time.time()
        sql = "SELECT * FROM memory_extract_queue WHERE state='pending'"
        args: list = []
        if exclude:
            sql += " AND source_kind NOT IN (%s)" % ",".join("?" * len(exclude))
            args.extend(exclude)
        sql += " ORDER BY created_at, rowid LIMIT ?"
        args.append(limit)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(sql, args).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE memory_extract_queue SET state='running', attempts=attempts+1, updated_at=? "
                    "WHERE source_kind=? AND source_id=? AND state='pending'",
                    (now, row["source_kind"], row["source_id"]),
                )
        return [dict(row) for row in rows]

    def pending_rows(self, kinds: tuple[str, ...], limit: int = 400) -> list[dict]:
        """按来源类型取待处理行（供会话聚合分组，不改变状态）。"""
        values = [kind for kind in kinds if isinstance(kind, str)]
        if not values:
            return []
        placeholders = ",".join("?" * len(values))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM memory_extract_queue WHERE state='pending' "
                f"AND source_kind IN ({placeholders}) ORDER BY created_at, rowid LIMIT ?",
                [*values, max(1, min(int(limit), 2000))],
            ).fetchall()
        return [dict(row) for row in rows]

    def claim_specific(self, pairs) -> list[dict]:
        """把指定来源置为 running；仅当仍是 pending 且修订未变时才成功。"""
        wanted = [(kind, source_id, revision) for kind, source_id, revision in pairs][:200]
        if not wanted:
            return []
        now = time.time()
        claimed: list[dict] = []
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for kind, source_id, revision in wanted:
                row = conn.execute(
                    "SELECT * FROM memory_extract_queue WHERE source_kind=? AND source_id=? "
                    "AND state='pending' AND revision=?",
                    (kind, source_id, revision),
                ).fetchone()
                if row is None:
                    continue
                conn.execute(
                    "UPDATE memory_extract_queue SET state='running', attempts=attempts+1, updated_at=? "
                    "WHERE source_kind=? AND source_id=? AND state='pending' AND revision=?",
                    (now, kind, source_id, revision),
                )
                claimed.append(dict(row))
        return claimed

    def mark_done(self, source_kind: str, source_id: str, revision: str) -> bool:
        """只在修订仍是最新时标记完成；过期运行的结论被丢弃。"""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE memory_extract_queue SET state='done', error=NULL, updated_at=? "
                "WHERE source_kind=? AND source_id=? AND revision=? AND state='running'",
                (time.time(), source_kind, source_id, revision),
            )
        return cursor.rowcount > 0

    def mark_failed(self, source_kind: str, source_id: str, revision: str, error: str) -> str:
        message = (error or "unknown")[:500]
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT attempts FROM memory_extract_queue WHERE source_kind=? AND source_id=? AND revision=?",
                (source_kind, source_id, revision),
            ).fetchone()
            if row is None:
                return "stale"
            state = "failed" if row["attempts"] >= self.max_attempts else "pending"
            conn.execute(
                "UPDATE memory_extract_queue SET state=?, error=?, updated_at=? "
                "WHERE source_kind=? AND source_id=? AND revision=?",
                (state, message, time.time(), source_kind, source_id, revision),
            )
        return state

    def mark_suppressed(self, source_kind: str, source_id: str, revision: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE memory_extract_queue SET state='suppressed', error=NULL, updated_at=? "
                "WHERE source_kind=? AND source_id=? AND revision=?",
                (time.time(), source_kind, source_id, revision),
            )

    def known_source_ids(self, source_kind: str, source_ids: list[str]) -> set[str]:
        """批量查询已登记来源，用于判断"已处理过"而不是"未知历史"。"""
        unique = [value for value in dict.fromkeys(source_ids) if isinstance(value, str)][:2000]
        if not unique:
            return set()
        known: set[str] = set()
        with self._connect() as conn:
            for start in range(0, len(unique), 500):
                chunk = unique[start:start + 500]
                rows = conn.execute(
                    "SELECT source_id FROM memory_extract_queue WHERE source_kind=? AND source_id IN ("
                    + ",".join("?" for _ in chunk) + ")", (source_kind, *chunk)).fetchall()
                known.update(row["source_id"] for row in rows)
        return known

    def recover_running(self) -> int:
        """重启后把中断的 running 放回 pending；已接受记录不丢。"""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE memory_extract_queue SET state='pending', updated_at=? WHERE state='running'",
                (time.time(),),
            )
        return cursor.rowcount

    def retry_failed(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE memory_extract_queue SET state='pending', attempts=0, error=NULL, updated_at=? "
                "WHERE state='failed'",
                (time.time(),),
            )
        return cursor.rowcount

    def retry_one(self, source_kind: str, source_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE memory_extract_queue SET state='pending', attempts=0, error=NULL, updated_at=? "
                "WHERE source_kind=? AND source_id=? AND state='failed'",
                (time.time(), source_kind, source_id),
            )
        return cursor.rowcount > 0

    def pending_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute(
                "SELECT count(*) FROM memory_extract_queue WHERE state IN ('pending','running')").fetchone()[0])

    def stats(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute("SELECT state, count(*) AS n FROM memory_extract_queue GROUP BY state").fetchall()
            failed = [dict(row) for row in conn.execute(
                "SELECT source_kind,source_id,attempts,error,updated_at FROM memory_extract_queue "
                "WHERE state='failed' ORDER BY updated_at DESC LIMIT 20").fetchall()]
            cursors = {row["scanner"]: row["cursor"] for row in conn.execute(
                "SELECT scanner,cursor FROM memory_capture_cursors").fetchall()}
        return {"states": {row["state"]: row["n"] for row in rows}, "failed": failed, "cursors": cursors}

    # ── worker state ───────────────────────────────────────────────────────
    def get_state(self, key: str, default=None):
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM memory_capture_state WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def set_state(self, key: str, value) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO memory_capture_state VALUES (?,?,?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                         (key, json.dumps(value, ensure_ascii=False), time.time()))
