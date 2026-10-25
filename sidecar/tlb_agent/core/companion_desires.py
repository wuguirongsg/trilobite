"""Persistent motivation state for B's autonomous home conversation.

This is separate from user/B and B/A speech. A desire is a durable, evidenced
goal, not a synthetic user message or an A task contract.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tlb_agent.core.chat_run_supervisor import supervisor_db_path

HOME_CONVERSATION_ID = "companion:b:home"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_desire_state (
    conversation_id TEXT PRIMARY KEY,
    desire_id TEXT,
    statement TEXT NOT NULL DEFAULT '',
    why_now TEXT NOT NULL DEFAULT '',
    success_signal TEXT NOT NULL DEFAULT '',
    tension REAL NOT NULL DEFAULT 0 CHECK(tension BETWEEN 0 AND 1),
    evidence_json TEXT NOT NULL DEFAULT '[]',
    observation_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('no_goal', 'active', 'running', 'paused', 'satisfied')),
    enabled INTEGER NOT NULL DEFAULT 1,
    pause_reason TEXT NOT NULL DEFAULT '',
    cycle_no INTEGER NOT NULL DEFAULT 0,
    waiting_task_id TEXT,
    next_wake_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_desire_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    desire_id TEXT,
    kind TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_companion_desire_events_home
    ON companion_desire_events(conversation_id, event_id);
"""


class CompanionDesireStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(companion_desire_state)")}
            if 'control_version' not in columns:
                conn.execute('ALTER TABLE companion_desire_state ADD COLUMN control_version INTEGER NOT NULL DEFAULT 1')
            if "enabled" not in columns:
                conn.execute("ALTER TABLE companion_desire_state ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
                conn.execute("UPDATE companion_desire_state SET enabled=0, pause_reason='用户停止' "
                             "WHERE status='paused' AND pause_reason='用户暂停'")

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

    def state(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM companion_desire_state WHERE conversation_id = ?",
                (HOME_CONVERSATION_ID,),
            ).fetchone()
        if row is None:
            return {"conversation_id": HOME_CONVERSATION_ID, "desire_id": None,
                    "statement": "", "why_now": "", "success_signal": "", "tension": 0,
                    "evidence": [], "observation_hash": "", "status": "no_goal",
                    "enabled": True, "control_version": 1,
                    "pause_reason": "尚无已验证的环境依据", "cycle_no": 0,
                    "next_wake_at": None, "waiting_task_id": None,
                    "created_at": None, "updated_at": None}
        result = dict(row)
        result["enabled"] = bool(result["enabled"])
        result["evidence"] = json.loads(result.pop("evidence_json"))
        return result

    def events(self, after_id: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        if after_id < 0 or not 1 <= limit <= 500:
            raise ValueError("invalid_desire_event_page")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM companion_desire_events WHERE conversation_id = ? "
                "AND event_id > ? ORDER BY event_id LIMIT ?",
                (HOME_CONVERSATION_ID, after_id, limit),
            ).fetchall()
        return [{**dict(row), "detail": json.loads(row["detail_json"])} for row in rows]

    @staticmethod
    def _event(conn: sqlite3.Connection, desire_id: str | None, kind: str,
               detail: dict[str, Any], now: float) -> None:
        conn.execute(
            "INSERT INTO companion_desire_events(conversation_id, desire_id, kind, detail_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (HOME_CONVERSATION_ID, desire_id, kind, json.dumps(detail, ensure_ascii=False), now),
        )

    def note_no_goal(self, observation_hash: str, reason: str) -> dict[str, Any]:
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM companion_desire_state WHERE conversation_id = ?",
                               (HOME_CONVERSATION_ID,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO companion_desire_state(conversation_id, observation_hash, status, "
                    "pause_reason, created_at, updated_at) VALUES (?, ?, 'no_goal', ?, ?, ?)",
                    (HOME_CONVERSATION_ID, observation_hash, reason, now, now),
                )
                self._event(conn, None, "no_goal", {"reason": reason}, now)
            elif row["status"] in {"no_goal", "satisfied"} and row["observation_hash"] != observation_hash:
                conn.execute(
                    "UPDATE companion_desire_state SET observation_hash = ?, status = 'no_goal', "
                    "desire_id = NULL, statement = '', why_now = '', success_signal = '', "
                    "evidence_json = '[]', tension = 0, cycle_no = 0, waiting_task_id = NULL, "
                    "pause_reason = ?, next_wake_at = NULL, updated_at = ? WHERE conversation_id = ?",
                    (observation_hash, reason, now, HOME_CONVERSATION_ID),
                )
                self._event(conn, row["desire_id"], "no_goal", {"reason": reason}, now)
        return self.state()

    def form(self, *, statement: str, why_now: str, success_signal: str,
             tension: float, evidence: list[dict[str, Any]], observation_hash: str) -> dict[str, Any]:
        if not all((statement.strip(), why_now.strip(), success_signal.strip(), evidence)):
            raise ValueError("desire_requires_evidence_and_success_signal")
        if not 0 <= tension <= 1:
            raise ValueError("invalid_desire_tension")
        now = time.time()
        desire_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT status, observation_hash FROM companion_desire_state "
                               "WHERE conversation_id = ?", (HOME_CONVERSATION_ID,)).fetchone()
            if old is not None and old["status"] in {"active", "running", "paused"}:
                raise ValueError("desire_already_active")
            if old is not None and old["observation_hash"] == observation_hash:
                raise ValueError("observation_already_considered")
            conn.execute(
                "INSERT INTO companion_desire_state(conversation_id, desire_id, statement, why_now, "
                "success_signal, tension, evidence_json, observation_hash, status, pause_reason, "
                "cycle_no, waiting_task_id, next_wake_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                "'active', '', 0, NULL, ?, ?, ?) ON CONFLICT(conversation_id) DO UPDATE SET "
                "desire_id=excluded.desire_id, statement=excluded.statement, why_now=excluded.why_now, "
                "success_signal=excluded.success_signal, tension=excluded.tension, "
                "evidence_json=excluded.evidence_json, observation_hash=excluded.observation_hash, "
                "status='active', pause_reason='', cycle_no=0, waiting_task_id=NULL, next_wake_at=excluded.next_wake_at, "
                "created_at=excluded.created_at, updated_at=excluded.updated_at",
                (HOME_CONVERSATION_ID, desire_id, statement.strip(), why_now.strip(),
                 success_signal.strip(), tension, json.dumps(evidence, ensure_ascii=False),
                 observation_hash, now, now, now),
            )
            self._event(conn, desire_id, "formed", {"statement": statement, "evidence": evidence}, now)
        return self.state()

    def begin_cycle(self) -> dict[str, Any] | None:
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM companion_desire_state WHERE conversation_id = ?",
                               (HOME_CONVERSATION_ID,)).fetchone()
            if row is None or not row["enabled"] or row["status"] != "active" or (row["next_wake_at"] or 0) > now:
                return None
            conn.execute("UPDATE companion_desire_state SET status='running', cycle_no=cycle_no+1, "
                         "updated_at=? WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
            self._event(conn, row["desire_id"], "cycle_started", {"cycle_no": row["cycle_no"] + 1}, now)
        return self.state()

    def finish_cycle(self, *, desire_id: str, status: str, tension: float,
                     reason: str, next_wake_at: float | None,
                     waiting_task_id: str | None = None) -> dict[str, Any]:
        if status not in {"active", "paused", "satisfied"} or not 0 <= tension <= 1:
            raise ValueError("invalid_desire_transition")
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM companion_desire_state WHERE conversation_id = ?",
                               (HOME_CONVERSATION_ID,)).fetchone()
            if row is None or row["desire_id"] != desire_id:
                raise ValueError("desire_changed")
            # An explicit user pause wins over an in-flight cycle's conclusion.
            if not row["enabled"]:
                status, reason, next_wake_at = "paused", "用户停止", None
            elif row["status"] != "running":
                raise ValueError("desire_not_running")
            conn.execute("UPDATE companion_desire_state SET status=?, tension=?, pause_reason=?, "
                         "waiting_task_id=?, next_wake_at=?, updated_at=? WHERE conversation_id=?",
                         (status, tension, reason if status == "paused" else "", waiting_task_id,
                          next_wake_at,
                          now, HOME_CONVERSATION_ID))
            self._event(conn, desire_id, "cycle_finished",
                        {"status": status, "tension": tension, "reason": reason}, now)
        return self.state()

    def control(self, action: str) -> dict[str, Any]:
        if action not in {"pause", "resume"}:
            raise ValueError("invalid_desire_control")
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM companion_desire_state WHERE conversation_id = ?",
                               (HOME_CONVERSATION_ID,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO companion_desire_state(conversation_id, status, enabled, "
                             "created_at, updated_at) VALUES (?, 'no_goal', ?, ?, ?)",
                             (HOME_CONVERSATION_ID, int(action == "resume"), now, now))
                self._event(conn, None, "user_enabled" if action == "resume" else "user_stopped", {}, now)
            elif action == "pause" and row["enabled"]:
                if row["status"] in {"active", "running"}:
                    conn.execute("UPDATE companion_desire_state SET enabled=0, status='paused', "
                                 "pause_reason='用户停止', next_wake_at=NULL, updated_at=? "
                                 "WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
                else:
                    conn.execute("UPDATE companion_desire_state SET enabled=0, updated_at=? "
                                 "WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "user_stopped", {}, now)
            elif action == "resume" and not row["enabled"]:
                if row["status"] == "paused":
                    reason = "等待 A 回报" if row["waiting_task_id"] else ""
                    status = "paused" if row["waiting_task_id"] else "active"
                    conn.execute("UPDATE companion_desire_state SET enabled=1, status=?, pause_reason=?, "
                                 "next_wake_at=?, updated_at=? WHERE conversation_id=?",
                                 (status, reason, None if reason else now, now, HOME_CONVERSATION_ID))
                else:
                    conn.execute("UPDATE companion_desire_state SET enabled=1, updated_at=? "
                                 "WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "user_enabled", {}, now)
            if row is not None and bool(row['enabled']) != (action == 'resume'):
                conn.execute('UPDATE companion_desire_state SET control_version=control_version+1 WHERE conversation_id=?',
                             (HOME_CONVERSATION_ID,))
        return self.state()

    def wake_after_a(self, task_id: str, task_status: str) -> dict[str, Any]:
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT desire_id, status, pause_reason, waiting_task_id, enabled "
                               "FROM companion_desire_state WHERE conversation_id=?",
                               (HOME_CONVERSATION_ID,)).fetchone()
            if row and row["enabled"] and row["status"] == "paused" and row["pause_reason"] == "等待 A 回报" \
                    and row["waiting_task_id"] == task_id and task_status == "completed":
                conn.execute("UPDATE companion_desire_state SET status='active', pause_reason='', "
                             "waiting_task_id=NULL, next_wake_at=?, updated_at=? "
                             "WHERE conversation_id=?", (now, now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "woken_by_a", {"task_id": task_id}, now)
        return self.state()

    def reconcile_waiting_task(self, task_id: str, completed: bool) -> dict[str, Any]:
        """A manual resume cannot start a duplicate autonomous A assignment."""
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT desire_id, status, waiting_task_id FROM companion_desire_state "
                               "WHERE conversation_id=?", (HOME_CONVERSATION_ID,)).fetchone()
            if row and row["status"] == "active" and row["waiting_task_id"] == task_id:
                if completed:
                    conn.execute("UPDATE companion_desire_state SET waiting_task_id=NULL, updated_at=? "
                                 "WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
                else:
                    conn.execute("UPDATE companion_desire_state SET status='paused', "
                                 "pause_reason='等待 A 回报', next_wake_at=NULL, updated_at=? "
                                 "WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "a_wait_reconciled",
                            {"task_id": task_id, "completed": completed}, now)
        return self.state()

    def note_a_blocked(self, task_id: str) -> dict[str, Any]:
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT desire_id, status, waiting_task_id FROM companion_desire_state "
                               "WHERE conversation_id=?", (HOME_CONVERSATION_ID,)).fetchone()
            if row and row["status"] == "paused" and row["waiting_task_id"] == task_id:
                conn.execute("UPDATE companion_desire_state SET pause_reason='A 任务受阻，等待新依据或人工继续', "
                             "waiting_task_id=NULL, updated_at=? WHERE conversation_id=?",
                             (now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "a_blocked", {"task_id": task_id}, now)
        return self.state()

    def wake_for_new_evidence(self, observation_hash: str,
                              evidence: list[dict[str, Any]]) -> dict[str, Any]:
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT desire_id, status, pause_reason, observation_hash, evidence_json, enabled "
                               "FROM companion_desire_state WHERE conversation_id=?",
                               (HOME_CONVERSATION_ID,)).fetchone()
            if row and row["enabled"] and row["status"] == "paused" and row["pause_reason"] not in {
                "用户停止", "用户暂停", "等待 A 回报", "上次执行中断，请核对工具记录后继续",
                "执行中断或失败，请核对工具记录",
            } and row["observation_hash"] != observation_hash:
                original = json.loads(row["evidence_json"])
                by_id = {item.get("evidence_id"): item for item in original + evidence
                         if isinstance(item, dict) and item.get("evidence_id")}
                conn.execute("UPDATE companion_desire_state SET status='active', pause_reason='', "
                             "observation_hash=?, evidence_json=?, next_wake_at=?, updated_at=? "
                             "WHERE conversation_id=?",
                             (observation_hash, json.dumps(list(by_id.values())[:32], ensure_ascii=False),
                              now, now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "woken_by_evidence",
                            {"observation_hash": observation_hash}, now)
        return self.state()

    def invalidate_scope(self, reason: str) -> dict[str, Any]:
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT desire_id, status FROM companion_desire_state WHERE "
                               "conversation_id=?", (HOME_CONVERSATION_ID,)).fetchone()
            if row and row["status"] == "active":
                conn.execute("UPDATE companion_desire_state SET status='no_goal', desire_id=NULL, "
                             "statement='', why_now='', success_signal='', evidence_json='[]', "
                             "observation_hash='', tension=0, cycle_no=0, waiting_task_id=NULL, "
                             "pause_reason=?, next_wake_at=NULL, updated_at=? WHERE conversation_id=?",
                             (reason, now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "scope_changed", {"reason": reason}, now)
        return self.state()

    def recover_running(self) -> None:
        """Never replay a possibly side-effecting ReAct turn after a crash."""
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT desire_id FROM companion_desire_state WHERE "
                               "conversation_id=? AND status='running'", (HOME_CONVERSATION_ID,)).fetchone()
            if row:
                conn.execute("UPDATE companion_desire_state SET status='paused', "
                             "pause_reason='上次执行中断，请核对工具记录后继续', next_wake_at=NULL, "
                             "updated_at=? WHERE conversation_id=?", (now, HOME_CONVERSATION_ID))
                self._event(conn, row["desire_id"], "interrupted", {}, now)


_store: CompanionDesireStore | None = None


def get_companion_desire_store() -> CompanionDesireStore:
    global _store
    path = supervisor_db_path()
    if _store is None or _store.db_path != path:
        _store = CompanionDesireStore(path)
    return _store
