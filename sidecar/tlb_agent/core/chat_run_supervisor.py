"""Persistent ledger and supervisor for foreground chat runs.

Different conversations may run in parallel; every run owns a monotonic event
sequence persisted in SQLite so a browser can reconnect with ``after_seq`` and
replay without gaps or duplicates. A disconnected subscriber never cancels the
run, and sidecar restarts mark leftover non-terminal runs as ``interrupted``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from tlb_agent.core.chat_admission import AdmissionLane, chat_admission
from tlb_agent.core.chat_observer import observe_chat
from tlb_agent.core.observability import correlation
from tlb_agent.core.paths import data_root
from tlb_agent.core.models import ChatRequest
from tlb_agent.core.llm import prepare_run_llm
from tlb_agent.core.llm_errors import describe_llm_error

logger = logging.getLogger("tlb_agent.chat_runs")

ACTIVE_STATUSES = ("queued", "running", "awaiting_auth")
TERMINAL_STATUSES = ("completed", "failed", "cancelled", "interrupted")
_UPDATABLE_COLUMNS = {"status", "started_at", "finished_at", "cancel_requested", "error"}

# thought 占事件流 97%，且是逐个 token 落库的。一行正文摊成一条记录后，行开销
# （约 90 B）和被索引项（约 51 B）都比正文本身（均值 68 B）更贵。缓冲到 1 KB
# 或 400 ms 再落一条：同样的文本量下行数与索引项降一个量级。UI 本来就把连续
# thought 拼成一个块渲染（streamBlocks.ts），重连后的粒度变化不影响观感。
_THOUGHT_FLUSH_CHARS = 1024
_THOUGHT_FLUSH_SECONDS = 0.4
# 伙伴 lane 的轮次墙钟上限。云端请求超时只能保证「单次模型调用」不会永远挂着，
# 管不住「一轮里几十次调用叠加」——一轮跑了两小时，目标的下一次唤醒就被它一直占住。
# 只约束 companion_a/companion_b：用户自己的对话不该因为跑得久而被打断。
_COMPANION_TURN_WALL_CLOCK_SECONDS = 45 * 60
_WALL_CLOCK_LANES = ("companion_a", "companion_b")
# append_event 用 json.dumps 落库，type 恒为第一个键，因此可用前缀匹配裁剪，
# 不必逐行解析 JSON。
_THOUGHT_EVENT_PREFIX = '{"type": "thought"%'

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_runs (
  run_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL,
  turn_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  created_at REAL NOT NULL,
  started_at REAL,
  finished_at REAL,
  last_event_seq INTEGER NOT NULL DEFAULT 0,
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  lane_kind TEXT NOT NULL DEFAULT 'chat',
  lane_id TEXT NOT NULL DEFAULT '',
  task_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_chat_runs_conversation_status
  ON chat_runs(conversation_id, status);
CREATE TABLE IF NOT EXISTS chat_run_events (
  run_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  event TEXT NOT NULL,
  created_at REAL NOT NULL,
  PRIMARY KEY (run_id, seq)
);
"""


@dataclass
class ChatRunRecord:
    run_id: str
    conversation_id: str
    turn_id: str
    status: str
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    last_event_seq: int = 0
    cancel_requested: bool = False
    error: str | None = None
    lane_kind: str = "chat"
    lane_id: str = ""
    task_id: str | None = None
    # 成本口径；None 表示这一轮没有模型调用（或尚未结算），要与 0 token 区分开。
    model_calls: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "conversation_id": self.conversation_id,
            "turn_id": self.turn_id,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "last_event_seq": self.last_event_seq,
            "cancel_requested": self.cancel_requested,
            "error": self.error,
            "lane_kind": self.lane_kind,
            "lane_id": self.lane_id,
            "task_id": self.task_id,
            "model_calls": self.model_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
        }


def _row_to_record(row: sqlite3.Row) -> ChatRunRecord:
    return ChatRunRecord(
        run_id=row["run_id"],
        conversation_id=row["conversation_id"],
        turn_id=row["turn_id"],
        status=row["status"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        last_event_seq=row["last_event_seq"],
        cancel_requested=bool(row["cancel_requested"]),
        error=row["error"],
        lane_kind=row["lane_kind"],
        lane_id=row["lane_id"],
        task_id=row["task_id"],
        model_calls=row["model_calls"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        cache_read_tokens=row["cache_read_tokens"],
    )


class ChatRunStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_runs)")}
            for name, definition in (
                ("lane_kind", "TEXT NOT NULL DEFAULT 'chat'"),
                ("lane_id", "TEXT NOT NULL DEFAULT ''"),
                ("task_id", "TEXT"),
                # 每轮的成本口径。之前只数工具调用次数，模型调用与 token 从来没落库，
                # 于是「这一轮花了多少」只能靠翻 4 万条 context_usage 事件现算。
                ("model_calls", "INTEGER"),
                ("input_tokens", "INTEGER"),
                ("output_tokens", "INTEGER"),
                ("cache_read_tokens", "INTEGER"),
            ):
                if name not in columns:
                    conn.execute(f"ALTER TABLE chat_runs ADD COLUMN {name} {definition}")
            conn.execute("UPDATE chat_runs SET lane_id = conversation_id WHERE lane_id = ''")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        # 裁剪与前台 run 会同时写这个库；没有 busy_timeout 时并发写直接报 locked。
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def create_run(self, record: ChatRunRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_runs (
                    run_id, conversation_id, turn_id, status, created_at,
                    started_at, finished_at, last_event_seq, cancel_requested, error,
                    lane_kind, lane_id, task_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.run_id,
                    record.conversation_id,
                    record.turn_id,
                    record.status,
                    record.created_at,
                    record.started_at,
                    record.finished_at,
                    record.last_event_seq,
                    1 if record.cancel_requested else 0,
                    record.error,
                    record.lane_kind,
                    record.lane_id or record.conversation_id,
                    record.task_id,
                ),
            )
        # 事件：对话开始（key=run_id，重复创建幂等）。发布端先于订阅端存在——
        # 阶段目标是先把「真实动作被记录并发布」跑通。
        self._report_started(record)

    def _report_started(self, record: ChatRunRecord) -> None:
        try:
            from tlb_agent.core.event_bus import get_event_reporter

            get_event_reporter().submit(
                kind="conversation.started",
                key=f"chat:{record.run_id}",
                actor="user",
                conversation_id=record.conversation_id,
                refs={
                    "conversationId": record.conversation_id,
                    "runId": record.run_id,
                    "turnId": record.turn_id,
                },
                payload={
                    "channel": record.lane_kind or "chat",
                    "taskId": record.task_id or "",
                },
            )
        except Exception:
            logger.debug("对话开始事件上报失败", exc_info=True)

    def _report_terminal(self, run_id: str, updates: dict) -> None:
        """只在终态上报一次：同一 run 的中间状态（running/awaiting_auth）不算「运行完成」。"""
        status = updates.get("status")
        if status not in ("completed", "failed", "cancelled"):
            return
        try:
            record = self.get_run(run_id)
            if record is None:
                return
            from tlb_agent.core.event_bus import get_event_reporter

            started = record.started_at or record.created_at
            finished = record.finished_at or time.time()
            get_event_reporter().submit(
                kind="conversation.finished",
                key=f"chat-finished:{run_id}",
                actor="runtime",
                conversation_id=record.conversation_id,
                refs={
                    "conversationId": record.conversation_id,
                    "runId": run_id,
                },
                payload={
                    "outcome": status,
                    "durationSeconds": round(max(0.0, finished - started), 1),
                    "error": (record.error or "")[:200],
                },
            )
        except Exception:
            logger.debug("对话结束事件上报失败", exc_info=True)

    def update_run(self, run_id: str, **fields) -> None:
        updates = {key: value for key, value in fields.items() if key in _UPDATABLE_COLUMNS}
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key in updates)
        values = [1 if key == "cancel_requested" and value else value for key, value in updates.items()]
        with self._connect() as conn:
            conn.execute(
                f"UPDATE chat_runs SET {assignments} WHERE run_id = ?",
                (*values, run_id),
            )
        self._report_terminal(run_id, updates)

    def get_run(self, run_id: str) -> ChatRunRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM chat_runs WHERE run_id = ?", (run_id,)).fetchone()
        return _row_to_record(row) if row else None

    def find_by_turn(
        self, conversation_id: str, turn_id: str, lane: AdmissionLane | None = None,
    ) -> ChatRunRecord | None:
        if not turn_id:
            return None
        lane = lane or ("chat", conversation_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM chat_runs
                WHERE conversation_id = ? AND turn_id = ?
                  AND lane_kind = ? AND lane_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (conversation_id, turn_id, *lane),
            ).fetchone()
        return _row_to_record(row) if row else None

    def active_runs(self) -> list[ChatRunRecord]:
        placeholders = ", ".join("?" for _ in ACTIVE_STATUSES)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM chat_runs WHERE status IN ({placeholders}) ORDER BY created_at",
                ACTIVE_STATUSES,
            ).fetchall()
        return [_row_to_record(row) for row in rows]

    def companion_runs(
        self, conversation_id: str, lane: Literal["b", "a"],
        task_id: str | None = None, limit: int = 200,
    ) -> list[ChatRunRecord]:
        if not conversation_id.startswith("companion:") or lane not in {"a", "b"}:
            raise ValueError("companion_conversation_required")
        if lane == "a" and not task_id:
            raise ValueError("task_id_required")
        lane_kind = "companion_a" if lane == "a" else "companion_b"
        with self._connect() as conn:
            if lane == "a":
                rows = conn.execute(
                    "SELECT * FROM chat_runs WHERE conversation_id = ? AND lane_kind = ? "
                    "AND task_id = ? ORDER BY created_at DESC LIMIT ?",
                    (conversation_id, lane_kind, task_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_runs WHERE conversation_id = ? AND lane_kind = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (conversation_id, lane_kind, limit),
                ).fetchall()
        return [_row_to_record(row) for row in rows]

    def append_event(self, run_id: str, event: dict) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS seq FROM chat_run_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            seq = int(row["seq"]) + 1
            conn.execute(
                "INSERT INTO chat_run_events (run_id, seq, event, created_at) VALUES (?, ?, ?, ?)",
                (run_id, seq, json.dumps(event, ensure_ascii=False), time.time()),
            )
            conn.execute(
                "UPDATE chat_runs SET last_event_seq = ? WHERE run_id = ?",
                (seq, run_id),
            )
            return seq

    # context_usage 事件的固定前缀。口径计算与历史回填共用这一份字面量，
    # 避免两处各写一遍 LIKE 前缀后悄悄漂移。
    _CONTEXT_USAGE_PREFIX = '{"type": "context_usage"%'

    def _cost_snapshot(self, conn: sqlite3.Connection, run_id: str) -> dict:
        """按既有口径算出某个 run 的成本，不写库。

        新事件按 usage_stage 区分调用开始、回执、准备输入和累计快照；摘要
        回执单独计一次，预览/结束不计次。旧事件沿用估算开始的兼容口径，
        排除已知预览/完成阶段；无usage的超时不据此推断供应商实际账单。
        token 取末条 run_total，回执即时包含本次用量，取消也不漏已知结果。
        """
        prefix = self._CONTEXT_USAGE_PREFIX
        calls = conn.execute(
            "SELECT COUNT(*) FROM chat_run_events WHERE run_id=? AND event LIKE ? "
            "  AND (json_extract(event,'$.usage_stage') IN ('invocation_start','auxiliary_result') "
            "    OR (json_extract(event,'$.usage_stage') IS NULL "
            "      AND COALESCE(json_extract(event,'$.phase'),'') NOT IN ('context_preparation','complete') "
            "      AND json_extract(event,'$.current.source')='estimate'))",
            (run_id, prefix),
        ).fetchone()[0]
        if not calls:
            return {"model_calls": 0, "input_tokens": 0, "output_tokens": 0,
                    "cache_read_tokens": 0}
        # run_total 是累计值且只随事件增长，取 seq 最大的一条就是全轮总数。
        totals = conn.execute(
            "SELECT json_extract(event,'$.run_total.input_tokens') AS i, "
            "       json_extract(event,'$.run_total.output_tokens') AS o, "
            "       json_extract(event,'$.run_total.cache_read_tokens') AS c "
            "FROM chat_run_events WHERE run_id=? AND event LIKE ? "
            "ORDER BY seq DESC LIMIT 1",
            (run_id, prefix),
        ).fetchone()
        return {
            "model_calls": int(calls),
            "input_tokens": int((totals["i"] if totals else 0) or 0),
            "output_tokens": int((totals["o"] if totals else 0) or 0),
            "cache_read_tokens": int((totals["c"] if totals else 0) or 0),
        }

    def record_cost(self, run_id: str) -> dict | None:
        """把本轮的成本口径算出来并落在 run 行上。

        为什么落库而不是每次现算：这些事件单轮就有上百条，跨轮统计要扫数万行；
        而「每轮成本」是要长期观察、做预算基线的指标，必须能直接按列聚合。

        直写而不用 ``update_run``：那个方法按 ``_UPDATABLE_COLUMNS`` 白名单过滤，
        成本列不在其中，走它会被静默丢弃、看起来「做了」实际没写。
        """
        with self._connect() as conn:
            cost = self._cost_snapshot(conn, run_id)
            # 零调用没有需要表达的成本，保持 model_calls 为 NULL 而不是写 0：
            # NULL 表示「没有结算出成本」，0 会被读成「确认调用过零次」。
            if not cost["model_calls"]:
                return cost
            conn.execute(
                "UPDATE chat_runs SET model_calls=?, input_tokens=?, output_tokens=?, "
                "cache_read_tokens=? WHERE run_id=?",
                (cost["model_calls"], cost["input_tokens"], cost["output_tokens"],
                 cost["cache_read_tokens"], run_id),
            )
        return cost

    def backfill_cost(self, limit: int | None = None) -> dict:
        """为历史 run 补算成本口径（幂等，可反复执行）。

        ``record_cost`` 只在 run 收尾时调用，因此它上线之前的每一轮都没有成本列。
        这里按完全相同的口径从既有 context_usage 事件补算，让成本在时间轴上连续；
        否则界面上线后会把「没记账」显示成「没花钱」。

        只补「有 context_usage 事件」且 ``model_calls IS NULL`` 的 run。其余保持
        NULL：那些 run 里，有的确实一次模型都没调用（run 在进入循环前就结束了），
        但也有的有 token 输出却缺 usage 事件。两者现今无法区分，写 0 会造出精确
        的假数据；NULL 至少诚实地表示「这轮花了多少不知道」。
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id FROM chat_runs WHERE model_calls IS NULL AND EXISTS ("
                "  SELECT 1 FROM chat_run_events e WHERE e.run_id=chat_runs.run_id"
                "    AND e.event LIKE ?)",
                (self._CONTEXT_USAGE_PREFIX,),
            ).fetchall()
            run_ids = [row["run_id"] for row in rows]
            if limit is not None:
                run_ids = run_ids[:limit]
            filled = 0
            calls = 0
            for run_id in run_ids:
                cost = self._cost_snapshot(conn, run_id)
                if not cost["model_calls"]:
                    continue
                conn.execute(
                    "UPDATE chat_runs SET model_calls=?, input_tokens=?, output_tokens=?, "
                    "cache_read_tokens=? WHERE run_id=? AND model_calls IS NULL",
                    (cost["model_calls"], cost["input_tokens"], cost["output_tokens"],
                     cost["cache_read_tokens"], run_id),
                )
                filled += 1
                calls += cost["model_calls"]
                # 分批提交：一次补上千行若放在单个事务里，会把写锁持住整段耗时，
                # 前台 run 的写入只能排队等 busy_timeout。
                if filled % 200 == 0:
                    conn.commit()
            conn.commit()
        return {"candidates": len(run_ids), "filled": filled, "model_calls": calls}

    def cost_summary(self, run_ids: list[str]) -> dict:
        """汇总若干 run 的成本。没有成本的 run（未结算或零调用）不参与平均。"""
        if not run_ids:
            return {"runs": 0, "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
                    "cache_read_tokens": 0, "measured_runs": 0}
        chunks = ",".join("?" * len(run_ids))
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS runs, "
                f"  COALESCE(SUM(model_calls),0) AS calls, "
                f"  COALESCE(SUM(input_tokens),0) AS i, "
                f"  COALESCE(SUM(output_tokens),0) AS o, "
                f"  COALESCE(SUM(cache_read_tokens),0) AS c, "
                f"  COUNT(model_calls) AS measured "
                f"FROM chat_runs WHERE run_id IN ({chunks})",
                run_ids,
            ).fetchone()
        return {"runs": int(row["runs"]), "model_calls": int(row["calls"]),
                "input_tokens": int(row["i"]), "output_tokens": int(row["o"]),
                "cache_read_tokens": int(row["c"]), "measured_runs": int(row["measured"])}

    def prune_thought_events(self, keep_days: int = 7) -> int:
        """删除 keep_days 前、已终结 run 的 thought 事件，返回删除行数。

        只删 ``seq < last_event_seq`` 的行：run 的末条事件必须保留，否则
        ``events_page`` 的 ``has_more``（events[-1].seq < last_event_seq）会恒真，
        轨迹面板会一直翻页。删除形成的 seq 空洞对 ``seq > after_seq`` 无影响。

        用 chat_runs.created_at 定位旧 run（该表仅千余行），再按 (run_id, seq)
        主键范围删除，避免给 480 万行的事件表加 created_at 索引。
        """
        cutoff = time.time() - max(1, int(keep_days)) * 86400
        deleted = 0
        # autocommit + 每个 run 一条 DELETE：锁是间歇性释放的。若用一个大事务删
        # 444 万行，前台 run 的写入会被写锁卡住十几秒（实测痛点）。
        conn = sqlite3.connect(self.db_path, isolation_level=None, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=15000")
            run_ids = [
                row["run_id"]
                for row in conn.execute(
                    "SELECT run_id FROM chat_runs WHERE created_at < ? AND status IN (?, ?, ?, ?)",
                    (cutoff, *TERMINAL_STATUSES),
                ).fetchall()
            ]
            for run_id in run_ids:
                cursor = conn.execute(
                    "DELETE FROM chat_run_events "
                    "WHERE run_id = ? "
                    "AND seq < (SELECT last_event_seq FROM chat_runs WHERE run_id = ?) "
                    "AND event LIKE ?",
                    (run_id, run_id, _THOUGHT_EVENT_PREFIX),
                )
                deleted += max(cursor.rowcount, 0)
        finally:
            conn.close()
        return deleted

    def freelist_bytes(self) -> int:
        """已释放但仍占着文件的空闲页字节数。"""
        with self._connect() as conn:
            pages = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
            size = int(conn.execute("PRAGMA page_size").fetchone()[0])
        return pages * size

    def vacuum(self) -> bool:
        """收缩库文件。删除事件只释放页，不 VACUUM 不会还盘。

        需要独占访问：sidecar 正在服务时可能拿不到锁，返回 False，
        由下一次启动的裁剪重试（按 freelist 大小判断，不依赖本次删除量）。
        """
        conn = sqlite3.connect(self.db_path, isolation_level=None, timeout=30)
        try:
            conn.execute("VACUUM")
            return True
        except sqlite3.OperationalError:
            logger.warning("runs.db vacuum skipped: database is locked")
            return False
        finally:
            conn.close()

    def events_after(self, run_id: str, after_seq: int = 0) -> list[dict]:
        return self._events(run_id, after_seq)

    def events_page(self, run_id: str, after_seq: int = 0, limit: int = 200) -> list[dict]:
        return self._events(run_id, after_seq, max(1,min(limit,500)))

    def _events(self, run_id, after_seq, limit=None):
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT seq, event FROM chat_run_events
                WHERE run_id = ? AND seq > ?
                ORDER BY seq
                """ + (' LIMIT ?' if limit is not None else ''),
                (run_id, after_seq, limit) if limit is not None else (run_id, after_seq),
            ).fetchall()
        events: list[dict] = []
        for row in rows:
            # 单条坏行不能让整个 run 的事件不可读。真实踩过：runs.db 里 8 行
            # 恢复残留写成了裸字符串而非 JSON，_events 裸 json.loads 直接抛
            # JSONDecodeError，导致这些 run 的事件页永久 500——一条坏数据
            # 把整轮历史连带废掉。口径与同文件 inner_run_events 一致。
            try:
                payload = json.loads(row["event"])
            except (TypeError, ValueError):
                logger.warning("skip malformed run event run_id=%s seq=%s",
                               run_id, row["seq"])
                continue
            if isinstance(payload, dict):
                payload["seq"] = row["seq"]
                events.append(payload)
        return events

    def list_inner_runs(
        self, conversation_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[dict]:
        """列出「A/B 自驱循环」run 的历史（只读，含终态）。

        与 ``active_runs`` 互补：后者只返回活动态 run，本方法专供「自驱轨迹」
        页的历史列表——一次 A/B 循环对应一行，含初始目标与终态。

        判定方式是「该 run 的账本里存在 inner_* 领域事件」，覆盖已完成/已取消
        的历史 run；不改动任何 run 的生命周期状态。
        """
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        inner_marker = '"type": "inner_'
        where = [
            "EXISTS (SELECT 1 FROM chat_run_events e "
            "WHERE e.run_id = r.run_id AND e.event LIKE ?)"
        ]
        params: list[object] = [f"%{inner_marker}%"]
        if conversation_id:
            where.append("r.conversation_id = ?")
            params.append(conversation_id)
        sql = (
            "SELECT r.* FROM chat_runs r WHERE " + " AND ".join(where)
            + " ORDER BY r.created_at DESC LIMIT ? OFFSET ?"
        )
        params.extend([limit, offset])
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_row_to_record(row).as_dict() for row in rows]

    def inner_run_goal(self, run_id: str) -> str:
        """取一个 A/B run 的初始目标（取自首个 inner_b_goal_received 事件）。"""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT event FROM chat_run_events
                WHERE run_id = ? AND event LIKE '%inner_b_goal_received%'
                ORDER BY seq LIMIT 1
                """,
                (run_id,),
            ).fetchone()
        if row is None:
            return ""
        try:
            payload = json.loads(row["event"])
        except (TypeError, ValueError):
            return ""
        return str(payload.get("goal") or "") if isinstance(payload, dict) else ""

    def get_run_event(self, run_id: str, seq: int) -> dict | None:
        """Read one authoritative event without scanning a long token stream."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT event FROM chat_run_events WHERE run_id = ? AND seq = ?",
                (run_id, seq),
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["event"])
        except (TypeError, ValueError):
            # 与 _events 同口径：单条坏行视为「这条事件不存在」，不连坐整轮。
            logger.warning("skip malformed run event run_id=%s seq=%s", run_id, seq)
            return None
        if not isinstance(payload, dict):
            return None
        return {**payload, "seq": seq}

    def inner_run_events(self, run_id: str, limit: int = 4000) -> list[dict]:
        """取一个 run 的全部事件（上限保护），供父 run 进度摘要聚合。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT seq, event FROM chat_run_events
                WHERE run_id = ? ORDER BY seq LIMIT ?
                """,
                (run_id, max(1, int(limit))),
            ).fetchall()
        out: list[dict] = []
        for row in rows:
            try:
                payload = json.loads(row["event"])
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict):
                payload["seq"] = row["seq"]
                out.append(payload)
        return out

    def mark_interrupted(self) -> int:
        placeholders = ", ".join("?" for _ in ACTIVE_STATUSES)
        with self._connect() as conn:
            cursor = conn.execute(
                f"""
                UPDATE chat_runs SET status = 'interrupted', finished_at = ?
                WHERE status IN ({placeholders})
                """,
                (time.time(), *ACTIVE_STATUSES),
            )
            return cursor.rowcount


@dataclass
class StartResult:
    kind: str
    run: ChatRunRecord | None


class ChatRunSupervisor:
    def __init__(
        self,
        db_path: Path,
        runner: Callable[[object], AsyncIterator[dict]] | None = None,
    ) -> None:
        self._store = ChatRunStore(db_path)
        self._runner = runner or observe_chat
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._subscribers: dict[str, set[asyncio.Queue]] = {}
        # thought 合并缓冲：run_id -> {"content", "started", "template"}。
        # control_event_sink 可能从工具执行线程调用 _emit，故用锁保护。
        self._thought_buffers: dict[str, dict] = {}
        self._thought_lock = threading.Lock()
        self.interrupted_count = self._store.mark_interrupted()

    async def start(
        self,
        req,
        *,
        provider: str = "",
        base_url: str = "",
        runner: Callable[[object], AsyncIterator[dict]] | None = None,
    ) -> StartResult:
        # Public /chat and legacy callers always keep one run per conversation.
        return await self._start(
            req, lane=("chat", req.session_id), task_id=None,
            provider=provider, base_url=base_url, runner=runner,
        )

    async def start_companion_lane(
        self,
        req,
        *,
        role: Literal["b", "a"],
        task_id: str | None = None,
        expected_scope: tuple[str | None, int | None] | None = None,
        provider: str = "",
        base_url: str = "",
        runner: Callable[[object], AsyncIterator[dict]] | None = None,
    ) -> StartResult:
        """Internal scheduler entry. The Host owns the parent conversation scope."""
        from tlb_agent.core import host_client
        from tlb_agent.core.companion_messages import get_companion_message_store

        conversation_id = req.session_id
        if not isinstance(conversation_id, str) or not conversation_id.startswith("companion:"):
            raise ValueError("companion_conversation_required")
        if (role == "b" and task_id is not None) or (role == "a" and not task_id):
            raise ValueError("invalid_companion_lane")
        if role not in {"a", "b"}:
            raise ValueError("invalid_companion_lane")

        # This endpoint rejects missing/main-owner conversations. Do not use a
        # derived lane ID for project resolution or tool authorization.
        scope = await asyncio.to_thread(host_client.get_companion_project_scope, conversation_id)
        if not isinstance(scope, dict) or "binding" not in scope:
            raise ValueError("invalid_companion_scope")
        binding = scope["binding"]
        if binding is not None and not isinstance(binding, dict):
            raise ValueError("invalid_companion_scope")
        project_id = (binding.get("projectId") or binding.get("project_id")) if binding else None
        binding_version = (
            binding.get("bindingVersion") or binding.get("binding_version")
        ) if binding else None
        if (project_id is None) != (binding_version is None):
            raise ValueError("invalid_companion_scope")
        if binding is not None and (
            not isinstance(project_id, str) or not project_id
            or type(binding_version) is not int or binding_version < 1
        ):
            raise ValueError("invalid_companion_scope")
        if role == "a":
            task = await asyncio.to_thread(
                get_companion_message_store().task_for_conversation, conversation_id, task_id
            )
            task_scope = (task["project_id"], task["binding_version"])
            if expected_scope is not None and expected_scope != task_scope:
                raise ValueError("task_scope_mismatch")
            grant = None
            from tlb_agent.core.companion_goal_conversations import is_global_b
            if is_global_b(conversation_id) and task_scope != (None, None):
                try:
                    grant = await asyncio.to_thread(
                        host_client.get_companion_task_scope, task_id, conversation_id
                    )
                except RuntimeError as exc:
                    if "task_scope_missing" not in str(exc):
                        if any(code in str(exc) for code in (
                            "task_project_unavailable", "task_project_moved",
                            "companion_conversation_unavailable", "task_scope_mismatch",
                        )):
                            raise ValueError("task_scope_mismatch") from exc
                        raise
                    # Legacy home task: retain its original parent-binding check.
            if grant is not None:
                if (grant.get("projectId"), grant.get("version")) != task_scope:
                    raise ValueError("task_scope_mismatch")
                scope_session_id = grant.get("scopeSessionId")
                if not isinstance(scope_session_id, str) or not scope_session_id:
                    raise ValueError("invalid_companion_task_scope")
                project_id, binding_version = task_scope
                setattr(req, "_project_scope_session_id", scope_session_id)
            elif task_scope != (project_id, binding_version):
                raise ValueError("task_scope_mismatch")
        requested_project = getattr(req, "project_id", None)
        if requested_project is not None and requested_project != project_id:
            raise ValueError("task_scope_mismatch")
        if role == "b" and expected_scope is not None and expected_scope != (project_id, binding_version):
            raise ValueError("task_scope_mismatch")
        req.project_id = project_id
        req.origin = "inner_b" if role == "b" else "inner_a"
        lane: AdmissionLane = (
            "companion_b" if role == "b" else "companion_a",
            conversation_id if role == "b" else task_id,
        )
        return await self._start(
            req, lane=lane, task_id=task_id,
            provider=provider, base_url=base_url, runner=runner,
        )

    async def _start(
        self,
        req,
        *,
        lane: AdmissionLane,
        task_id: str | None,
        provider: str,
        base_url: str,
        runner: Callable[[object], AsyncIterator[dict]] | None,
    ) -> StartResult:
        run_id = req.run_id
        conversation_id = req.session_id
        turn_id = getattr(req, "turn_id", "") or ""

        existing = self._store.find_by_turn(conversation_id, turn_id, lane)
        if existing is not None:
            return StartResult(kind="duplicate", run=existing)

        if isinstance(req, ChatRequest):
            config = await prepare_run_llm(req)
            provider = config["provider"]
            base_url = config["baseUrl"]
            # 对话绑定就是这一轮真正要用的模型，快照里的生成参数对所有车道都要生效：
            # 以前只对 companion 车道合并，主 Agent 会丢掉绑定的上下文窗口，界面便
            # 显示成默认 128K（而本地服务实际只开了 32K）。没有绑定时 config 不含
            # 这些键，合并是空操作，行为不变。
            options = req.inference.model_dump()
            for source, target in (
                ("reasoningEffort", "reasoning_effort"),
                ("maxOutputTokens", "max_output_tokens"),
                ("temperature", "temperature"),
                ("contextWindowTokens", "context_window_tokens"),
            ):
                if config.get(source) is not None:
                    options[target] = config[source]
            req.inference = type(req.inference).model_validate(options)

        admission = await chat_admission.reserve(
            run_id=run_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            provider=provider,
            base_url=base_url,
            lane=lane,
        )
        if admission.status == "duplicate":
            duplicate = self._store.get_run(admission.duplicate_of or "")
            return StartResult(kind="duplicate", run=duplicate)
        if admission.status == "busy":
            return StartResult(kind="busy", run=None)

        record = ChatRunRecord(
            run_id=run_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            status="queued" if admission.status == "queued" else "running",
            created_at=time.time(),
            started_at=time.time() if admission.status != "queued" else None,
            lane_kind=lane[0],
            lane_id=lane[1],
            task_id=task_id,
        )
        try:
            self._store.create_run(record)
        except Exception:
            await chat_admission.release(run_id, completed=False)
            raise
        self._tasks[run_id] = asyncio.create_task(self._run(req, admission, runner))
        logger.info(
            "chat run started",
            extra=correlation(
                run_id=run_id,
                conversation_id=conversation_id,
                session_id=conversation_id,
                event="chat.run.started",
            ),
        )
        return StartResult(kind="started", run=record)

    async def _enforce_wall_clock(self, run_id: str, req) -> None:
        """终止跑太久的伙伴轮次。

        为什么要一个独立的 watchdog 而不是 ``asyncio.wait_for``：wait_for 到点会
        向 run 抛 CancelledError，而 ``_run`` 把 CancelledError 一律当作「用户取消」
        ——那样超时会变成不重试、不消耗预算，目标是永久停摆而不是重试。这里先打下
        标记再取消，让收尾分支能区分「用户取消」与「我们自己叫停」。
        """
        try:
            await asyncio.sleep(_COMPANION_TURN_WALL_CLOCK_SECONDS)
        except asyncio.CancelledError:
            raise
        record = self._store.get_run(run_id)
        if record is None or record.status not in ACTIVE_STATUSES:
            return
        setattr(req, "_wall_clock_exceeded", True)
        task = self._tasks.get(run_id)
        if task is not None and not task.done():
            task.cancel()

    async def _run(self, req, admission, runner=None) -> None:
        run_id = req.run_id
        from tlb_agent.core.companion_execution import bind_control_event_sink, reset_control_event_sink
        control_token = bind_control_event_sink(lambda event: self._emit(run_id, event))
        watchdog = None
        queued_record = self._store.get_run(run_id)
        if queued_record is not None and queued_record.lane_kind in _WALL_CLOCK_LANES:
            watchdog = asyncio.create_task(self._enforce_wall_clock(run_id, req))
        try:
            record = self._store.get_run(run_id)
            if record is not None and record.cancel_requested:
                raise asyncio.CancelledError
            if admission.status == "queued":
                self._emit(run_id, {"type": "queued", "position": admission.position})
                await chat_admission.acquire(run_id)
                self._store.update_run(run_id, status="running", started_at=time.time())
                self._emit(run_id, {"type": "running"})

            async for event in (runner or self._runner)(req):
                current = self._store.get_run(run_id)
                if current is None or current.status == "cancelled":
                    break
                self._emit(run_id, event)
                event_type = event.get("type")
                if event_type == "auth_required":
                    self._store.update_run(run_id, status="awaiting_auth")
                elif event_type == "tool_end" and current.status == "awaiting_auth":
                    self._store.update_run(run_id, status="running")
                elif event_type == "done":
                    self._store.update_run(run_id, status="completed", finished_at=time.time())
                    self._log_terminal(run_id, req, "chat.run.completed")

            record = self._store.get_run(run_id)
            if record is not None and record.status in ACTIVE_STATUSES:
                self._store.update_run(run_id, status="completed", finished_at=time.time())
                self._log_terminal(run_id, req, "chat.run.completed")
        except asyncio.CancelledError:
            if getattr(req, "_wall_clock_exceeded", False):
                # 是我们自己叫停的：记为 failed，让它按退避重试，而不是像用户取消
                # 那样不重试地把目标挂住。
                message = (f"本轮超过 {_COMPANION_TURN_WALL_CLOCK_SECONDS // 60} 分钟墙钟上限，"
                           "已终止；工具可能已有副作用，下一轮先核对实际环境与执行记录")
                self._store.update_run(
                    run_id, status="failed", finished_at=time.time(), error=message
                )
                self._emit(run_id, {"type": "error", "message": message})
                self._log_terminal(run_id, req, "chat.run.wall_clock_exceeded")
            else:
                self._store.update_run(run_id, status="cancelled", finished_at=time.time())
                self._emit(run_id, {"type": "cancelled"})
                self._log_terminal(run_id, req, "chat.run.cancelled")
        except Exception as exc:  # noqa: BLE001 - surface any runner failure as a run error
            config = getattr(req, "_run_llm_config", None) or {}
            message = describe_llm_error(
                exc,
                provider=str(config.get("provider") or ""),
                base_url=str(config.get("baseUrl") or ""),
            )
            self._store.update_run(
                run_id, status="failed", finished_at=time.time(), error=message
            )
            self._emit(run_id, {"type": "error", "message": message})
            self._log_terminal(run_id, req, "chat.run.failed")
        finally:
            if watchdog is not None:
                watchdog.cancel()
            # 结算成本口径：无论成功、失败、取消还是超时，这一轮花了多少都要落库，
            # 否则「卡死的轮次」恰恰是成本最高、最需要被看到的那一类。
            try:
                self._store.record_cost(run_id)
            except Exception:  # noqa: BLE001 - 度量失败不能影响 run 的收尾语义
                logger.exception("record_cost failed: %s", run_id)
            reset_control_event_sink(control_token)
            # 兜底：异常路径下可能还有未 flush 的 thought 批次。
            self._flush_thought(run_id)
            await chat_admission.release(run_id)
            self._tasks.pop(run_id, None)
            self._close_subscribers(run_id)

    def _log_terminal(self, run_id: str, req, event: str) -> None:
        conversation_id = getattr(req, "session_id", "")
        logger.info(
            event,
            extra=correlation(
                run_id=run_id,
                conversation_id=conversation_id,
                session_id=conversation_id,
                event=event,
            ),
        )

    def _emit(self, run_id: str, event: dict) -> int:
        """落库并广播一个事件；thought 先攒成批次。

        返回本次落库分配的 seq。thought 被缓冲时返回 0（尚未分配 seq）；
        现有调用方（control_event_sink、_run 内的状态事件）都不使用返回值。
        """
        if event.get("type") == "thought":
            self._buffer_thought(run_id, event)
            return 0
        # 非 thought 事件必须排在自己之前的思考之后：先 flush 再落库。
        self._flush_thought(run_id)
        return self._emit_now(run_id, event)

    def _emit_now(self, run_id: str, event: dict) -> int:
        seq = self._store.append_event(run_id, event)
        payload = {**event, "seq": seq}
        for queue in list(self._subscribers.get(run_id, ())):
            queue.put_nowait(payload)
        return seq

    def _buffer_thought(self, run_id: str, event: dict) -> None:
        content = event.get("content")
        if not isinstance(content, str) or not content:
            # 非文本 thought（inner_agent 的结构化事件）原样落库，不改形态。
            self._flush_thought(run_id)
            self._emit_now(run_id, event)
            return
        source = event.get("source")
        now = time.time()
        with self._thought_lock:
            buffer = self._thought_buffers.get(run_id)
            if buffer is not None and buffer["template"].get("source") != source:
                # source 变了（模型推理 ↔ agent 旁白），不混成一批。
                stale = self._thought_buffers.pop(run_id)
                buffer = None
            else:
                stale = None
            if buffer is None:
                buffer = {
                    "content": "",
                    "started": now,
                    "template": {key: value for key, value in event.items()
                                 if key not in ("type", "content")},
                }
                self._thought_buffers[run_id] = buffer
            buffer["content"] += content
            ready = (
                len(buffer["content"]) >= _THOUGHT_FLUSH_CHARS
                or now - buffer["started"] >= _THOUGHT_FLUSH_SECONDS
            )
            flushed = self._thought_buffers.pop(run_id) if ready else None
        if stale:
            self._emit_pending_thought(run_id, stale)
        if flushed:
            self._emit_pending_thought(run_id, flushed)

    def _flush_thought(self, run_id: str) -> None:
        with self._thought_lock:
            buffer = self._thought_buffers.pop(run_id, None)
        self._emit_pending_thought(run_id, buffer)

    def _emit_pending_thought(self, run_id: str, buffer: dict | None) -> None:
        if not buffer or not buffer["content"]:
            return
        self._emit_now(run_id, {
            **buffer["template"], "type": "thought", "content": buffer["content"],
        })

    def _close_subscribers(self, run_id: str) -> None:
        for queue in list(self._subscribers.get(run_id, ())):
            queue.put_nowait(None)

    def subscribe(self, run_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.setdefault(run_id, set()).add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(run_id)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(run_id, None)

    async def cancel(self, run_id: str) -> bool:
        record = self._store.get_run(run_id)
        if record is None or record.cancel_requested:
            return False
        task = self._tasks.get(run_id)
        if task is None or task.done():
            return False
        self._store.update_run(run_id, cancel_requested=True)
        # A coroutine cancelled before its first step never executes finally.
        # Let a not-yet-started owner enter _run and release its lane itself.
        if inspect.getcoroutinestate(task.get_coro()) != inspect.CORO_CREATED:
            task.cancel()
        logger.info(
            "chat run cancel requested",
            extra=correlation(
                run_id=run_id,
                conversation_id=record.conversation_id,
                session_id=record.conversation_id,
                event="chat.run.cancel_requested",
            ),
        )
        return True

    async def wait_for_lane(self, run_id: str, timeout: float | None = None) -> bool:
        """等某个 run 释放执行 lane，返回是否已释放。

        与 ``wait_for_run`` 的区别：这里用 ``asyncio.wait`` 而不是 ``shield``。
        被取消的 run 会让 ``await shield(task)`` 把 CancelledError 抛给等待方，
        而「立即发送」正是在取消之后等这一下；这里只关心 lane 是否放手，
        不消费也不传播 run 自身的取消/异常。
        """
        task = self._tasks.get(run_id)
        if task is None:
            return True
        done, _ = await asyncio.wait({task}, timeout=timeout)
        return bool(done)

    def get_run(self, run_id: str) -> ChatRunRecord | None:
        return self._store.get_run(run_id)

    def find_companion_turn(self, conversation_id: str, task_id: str, turn_id: str) -> ChatRunRecord | None:
        return self._store.find_by_turn(conversation_id, turn_id, ("companion_a", task_id))

    def find_companion_b_turn(self, conversation_id: str, turn_id: str) -> ChatRunRecord | None:
        return self._store.find_by_turn(conversation_id, turn_id, ("companion_b", conversation_id))

    def companion_runs(
        self, conversation_id: str, lane: Literal["b", "a"], task_id: str | None = None,
    ) -> list[ChatRunRecord]:
        return self._store.companion_runs(conversation_id, lane, task_id)

    async def wait_for_run(self, run_id: str) -> ChatRunRecord | None:
        """Wait for an internal run to release its admission lane."""
        task = self._tasks.get(run_id)
        if task is not None:
            await asyncio.shield(task)
        return self._store.get_run(run_id)

    def active_runs(self) -> list[ChatRunRecord]:
        return self._store.active_runs()

    def events_after(self, run_id: str, after_seq: int = 0) -> list[dict]:
        return self._store.events_after(run_id, after_seq)

    def events_page(self, run_id: str, after_seq: int = 0, limit: int = 200) -> list[dict]:
        return self._store.events_page(run_id,after_seq,limit)

    def cost_summary(self, run_ids: list[str]) -> dict:
        return self._store.cost_summary(run_ids)

    def companion_run_ids(self, goal_id: str) -> list[str]:
        """这个目标所有 B 轮次的 run_id。只读，供成本汇总使用。"""
        with self._store._connect() as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='companion_goal_runs'"
            ).fetchone():
                return []
            rows = conn.execute(
                "SELECT g.run_id FROM companion_goal_runs g JOIN chat_runs r ON r.run_id=g.run_id "
                "WHERE g.goal_id=? ORDER BY r.created_at",
                (goal_id,),
            ).fetchall()
        return [row[0] for row in rows]

    def get_store(self) -> ChatRunStore:
        return self._store

    def prune_events(self, keep_thought_days: int = 7, vacuum: bool = True) -> dict:
        """裁剪已终结 run 的 thought 事件，并按需收缩库文件。

        不裁剪任何正在进行中的 run（status 非终态），也不裁 run 的末条事件，
        因此 SSE 重连与 events_page 分页语义不变。
        """
        deleted = self._store.prune_thought_events(keep_thought_days)
        reclaimed = self._store.freelist_bytes()
        vacuumed = False
        # 本次可能因为 sidecar 正忙而 VACUUM 失败，留下大片 freelist；
        # 下次启动据 freelist 大小重试，不依赖「这次删了多少」。
        if vacuum and (deleted or reclaimed > 16 * 1024 * 1024):
            vacuumed = self._store.vacuum()
        return {"deleted": deleted, "vacuumed": vacuumed, "freelist_bytes": reclaimed}

    def backfill_cost(self, limit: int | None = None) -> dict:
        """补算历史 run 的成本列，复用 record_cost 的同一份口径。"""
        return self._store.backfill_cost(limit=limit)

    def list_inner_runs(
        self, conversation_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[dict]:
        return self._store.list_inner_runs(conversation_id, limit=limit, offset=offset)

    def inner_run_goal(self, run_id: str) -> str:
        return self._store.inner_run_goal(run_id)

    def get_run_event(self, run_id: str, seq: int) -> dict | None:
        return self._store.get_run_event(run_id, seq)

    def inner_run_events(self, run_id: str, limit: int = 4000) -> list[dict]:
        return self._store.inner_run_events(run_id, limit=limit)


_supervisor: ChatRunSupervisor | None = None


def supervisor_db_path() -> Path:
    return data_root() / "trilobite-chat" / "runs.db"


def get_chat_supervisor() -> ChatRunSupervisor:
    global _supervisor
    if _supervisor is None:
        _supervisor = ChatRunSupervisor(supervisor_db_path())
    return _supervisor


def reset_chat_supervisor() -> None:
    global _supervisor
    _supervisor = None
