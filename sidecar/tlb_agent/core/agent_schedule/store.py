"""Agent 日程存储：日程、运行记录、审计事件三张表。

关键约束：
- `UNIQUE(schedule_id, occurrence_key)` 是幂等的唯一来源。认领先插入，
  插入成功才执行，重启后同一 occurrence 不会再跑一次。
- 任何被跳过或错过的 occurrence 都要有 run 记录，不允许静默消失。
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tlb_agent.core.agent_schedule.recurrence import validate_rule
from tlb_agent.core.paths import data_root

STATUSES = frozenset({"active", "paused", "done", "missed"})
RUN_STATUSES = frozenset(
    {
        "queued", "running", "success", "blocked", "failed", "late", "missed",
        "skipped_busy",
        # 核查器判「做了一部分」：不算成功也不算失败，不自动重跑，只提醒。
        "partial",
        # 正常结束但核查没做成（模型不可用/超时/证据对不上）：明确标未核查，
        # 不能混进 success，否则等于把「不知道」记成「做成了」。
        "success_unverified",
    }
)
# 执行体语义：
#   prompt = 把提示词交给智能体现场判断执行；
#   script = 直接跑模型生成的脚本，零模型调用。
# task/remind 是历史值，_migrate 会改写为 prompt（remind 额外置 instant=1）。
ACTION_KINDS = frozenset({"prompt", "script", "task", "remind"})
EXECUTION_KINDS = frozenset({"prompt", "script"})
SCRIPT_LANGS = frozenset({"python", "shell"})
POLICIES = frozenset({"asap", "on_deadline"})
AUTONOMY = frozenset({"notify_only", "ask", "auto"})

MAX_SPAN_SECONDS = 400 * 24 * 3600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_schedules (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    intent_text TEXT NOT NULL,
    action_kind TEXT NOT NULL,
    script_body TEXT,
    script_lang TEXT NOT NULL DEFAULT 'python',
    announce_text TEXT,
    instant INTEGER NOT NULL DEFAULT 0,
    execution_reason TEXT,
    interpretation TEXT,
    conversation_id TEXT,
    project_id TEXT,
    not_before REAL NOT NULL,
    not_after REAL,
    trigger_policy TEXT NOT NULL DEFAULT 'asap',
    recurrence_json TEXT,
    tz TEXT NOT NULL,
    autonomy TEXT NOT NULL DEFAULT 'ask',
    allowed_actions_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    next_fire_at REAL,
    last_run_at REAL,
    run_count INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    retryable INTEGER NOT NULL DEFAULT 0,
    retry_reason TEXT,
    retry_max INTEGER NOT NULL DEFAULT 2,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_schedule_runs (
    run_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL,
    occurrence_key TEXT NOT NULL,
    planned_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    status TEXT NOT NULL,
    outcome TEXT,
    summary TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    chat_run_id TEXT,
    attempt INTEGER NOT NULL DEFAULT 1,
    notified INTEGER NOT NULL DEFAULT 0,
    UNIQUE(schedule_id, occurrence_key)
);
CREATE INDEX IF NOT EXISTS idx_agent_schedule_runs_schedule
    ON agent_schedule_runs(schedule_id, planned_at DESC);
CREATE TABLE IF NOT EXISTS agent_schedule_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_schedule_events_schedule
    ON agent_schedule_events(schedule_id, event_id);
CREATE TABLE IF NOT EXISTS agent_schedule_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id TEXT NOT NULL,
    run_id TEXT,
    role TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_schedule_messages_schedule
    ON agent_schedule_messages(schedule_id, id);
CREATE TABLE IF NOT EXISTS agent_schedule_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class ScheduleValidationError(ValueError):
    """入参非法。message 直接面向调用方（工具/HTTP）。"""


def schedule_db_path() -> Path:
    return data_root() / "trilobite-schedule" / "schedule.db"


def _now() -> float:
    return time.time()


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


class AgentScheduleStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else schedule_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            self._migrate(conn)

    @staticmethod
    def _migrate(conn) -> None:
        """幂等补列与语义迁移：老库升级时不重建表。"""
        run_cols = {row[1] for row in conn.execute("PRAGMA table_info(agent_schedule_runs)")}
        if "notified" not in run_cols:
            conn.execute(
                "ALTER TABLE agent_schedule_runs ADD COLUMN notified INTEGER NOT NULL DEFAULT 0"
            )

        sched_cols = {row[1] for row in conn.execute("PRAGMA table_info(agent_schedules)")}
        additions = {
            "script_body": "TEXT",
            "script_lang": "TEXT NOT NULL DEFAULT 'python'",
            "announce_text": "TEXT",
            "instant": "INTEGER NOT NULL DEFAULT 0",
            "execution_reason": "TEXT",
            "interpretation": "TEXT",
            "retryable": "INTEGER NOT NULL DEFAULT 0",
            "retry_reason": "TEXT",
            "retry_max": "INTEGER NOT NULL DEFAULT 2",
        }
        for name, ddl in additions.items():
            if name not in sched_cols:
                conn.execute(f"ALTER TABLE agent_schedules ADD COLUMN {name} {ddl}")

        # 旧语义迁移：task → prompt；remind → prompt + instant（保留原标题作播报兜底）。
        conn.execute("UPDATE agent_schedules SET action_kind='prompt' WHERE action_kind='task'")
        conn.execute(
            "UPDATE agent_schedules SET action_kind='prompt', instant=1,"
            " announce_text=COALESCE(NULLIF(announce_text,''), title)"
            " WHERE action_kind='remind'"
        )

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

    # ---------- 规范化 ----------

    @staticmethod
    def normalize(
        *,
        title: str,
        intent_text: str,
        action_kind: str,
        not_before: float,
        not_after: float | None,
        trigger_policy: str,
        recurrence: dict | None,
        tz: str,
        autonomy: str,
        allowed_actions: list[str] | None,
        script_body: str | None = None,
        script_lang: str = "python",
        announce_text: str | None = None,
        instant: bool = False,
        execution_reason: str | None = None,
        interpretation: str | None = None,
        retryable: bool = False,
        retry_reason: str | None = None,
        retry_max: int = 2,
    ) -> dict[str, Any]:
        title = (title or "").strip()
        if not title:
            raise ScheduleValidationError("schedule_title_required: 日程必须有标题。")
        if len(title) > 200:
            raise ScheduleValidationError("schedule_title_too_long: 标题最多 200 字。")
        intent_text = (intent_text or "").strip()
        if not intent_text:
            raise ScheduleValidationError("schedule_intent_required: 必须保留用户的原话。")
        if len(intent_text) > 4000:
            raise ScheduleValidationError("schedule_intent_too_long: 原话最多 4000 字。")

        # 旧语义入口归一：新写入的行也直接是新语义，不依赖库迁移。
        if action_kind == "task":
            action_kind = "prompt"
        elif action_kind == "remind":
            action_kind = "prompt"
            instant = True
            announce_text = announce_text or title

        if action_kind not in ACTION_KINDS:
            raise ScheduleValidationError(f"schedule_action_kind_invalid: {action_kind}")

        script_body = (script_body or "").strip() or None
        script_lang = (script_lang or "python").strip() or "python"
        announce_text = (announce_text or "").strip() or None
        execution_reason = (execution_reason or "").strip() or None
        interpretation = (interpretation or "").strip()[:300] or None
        instant = bool(instant)

        if action_kind == "script":
            if not script_body:
                raise ScheduleValidationError(
                    "schedule_script_required: 脚本型日程必须带脚本正文。"
                )
            if script_lang not in SCRIPT_LANGS:
                raise ScheduleValidationError(
                    f"schedule_script_lang_invalid: {script_lang}"
                )
        elif action_kind == "prompt" and instant:
            # 零模型播报没有提示词兜底，必须有话说。
            if not announce_text:
                raise ScheduleValidationError(
                    "schedule_announce_required: 直接播报型日程必须给出播报词。"
                )
        if trigger_policy not in POLICIES:
            raise ScheduleValidationError(f"schedule_policy_invalid: {trigger_policy}")
        if autonomy not in AUTONOMY:
            raise ScheduleValidationError(f"schedule_autonomy_invalid: {autonomy}")

        now = _now()
        if not isinstance(not_before, (int, float)) or isinstance(not_before, bool):
            raise ScheduleValidationError("schedule_not_before_invalid: 需要一个时间戳。")
        not_before = float(not_before)
        not_after = None if not_after is None else float(not_after)
        if not_after is not None and not_after < not_before:
            raise ScheduleValidationError("schedule_range_invalid: 最晚时间早于开始时间。")
        if not_after is not None and not_after - not_before > MAX_SPAN_SECONDS:
            raise ScheduleValidationError("schedule_range_too_long: 时间跨度超过 400 天。")
        # 一次性任务的窗口已经过去则直接拒绝，避免建出一条永远不会触发的日程。
        if recurrence is None:
            horizon = not_after if not_after is not None else not_before
            if horizon < now - 1:
                raise ScheduleValidationError(
                    "schedule_in_past: 这条日程的时间已经过去了，请确认是不是要提醒现在。"
                )

        cleaned_rule = None
        if recurrence is not None:
            cleaned_rule = validate_rule(recurrence)
            if not_after is not None and not_after <= not_before:
                raise ScheduleValidationError("schedule_range_invalid: 循环任务的窗口需要非空。")

        tz = (tz or "UTC").strip()
        if not tz:
            raise ScheduleValidationError("schedule_tz_invalid: 时区不能为空。")

        actions: list[str] = []
        for item in (allowed_actions or []):
            text = str(item).strip()
            if text and text not in actions:
                actions.append(text)

        return {
            "title": title,
            "intent_text": intent_text,
            "action_kind": action_kind,
            "script_body": script_body,
            "script_lang": script_lang,
            "announce_text": announce_text,
            "instant": instant,
            "execution_reason": execution_reason,
            "interpretation": interpretation,
            "retryable": bool(retryable),
            "retry_reason": retry_reason,
            "retry_max": max(0, min(int(retry_max or 0), 5)),
            "not_before": not_before,
            "not_after": not_after,
            "trigger_policy": trigger_policy,
            "recurrence": cleaned_rule,
            "tz": tz,
            "autonomy": autonomy,
            "allowed_actions": actions,
        }

    # ---------- 写入 ----------

    def create(self, *, fields: dict[str, Any], conversation_id: str | None = None,
               project_id: str | None = None) -> dict[str, Any]:
        schedule_id = f"sch_{uuid.uuid4().hex}"
        now = _now()
        next_fire = fields["not_before"]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_schedules (
                    id, title, intent_text, action_kind, conversation_id, project_id,
                    script_body, script_lang, announce_text, instant, execution_reason,
                    interpretation,
                    not_before, not_after, trigger_policy, recurrence_json, tz,
                    autonomy, allowed_actions_json, status, next_fire_at,
                    run_count, enabled, retryable, retry_reason, retry_max,
                    created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'active', ?, 0, 1, ?, ?, ?, ?, ?)
                """,
                (
                    schedule_id, fields["title"], fields["intent_text"],
                    fields["action_kind"], conversation_id, project_id,
                    fields["script_body"], fields["script_lang"], fields["announce_text"],
                    1 if fields["instant"] else 0, fields["execution_reason"],
                    fields["interpretation"],
                    fields["not_before"], fields["not_after"], fields["trigger_policy"],
                    _dumps(fields["recurrence"]) if fields["recurrence"] else None,
                    fields["tz"], fields["autonomy"], _dumps(fields["allowed_actions"]),
                    next_fire,
                    1 if fields["retryable"] else 0, fields["retry_reason"], fields["retry_max"],
                    now, now,
                ),
            )
            self._event(conn, schedule_id, "created", {
                "title": fields["title"],
                "not_before": fields["not_before"],
                "not_after": fields["not_after"],
                "recurrence": fields["recurrence"],
                "autonomy": fields["autonomy"],
            })
        return self.get(schedule_id)  # type: ignore[return-value]

    def update(self, schedule_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.get(schedule_id)
        if current is None:
            raise ScheduleValidationError(f"schedule_not_found: {schedule_id}")
        merged = {
            "title": patch.get("title", current["title"]),
            "intent_text": patch.get("intent_text", current["intent_text"]),
            "action_kind": patch.get("action_kind", current["action_kind"]),
            "script_body": patch.get("script_body", current.get("script_body")),
            "script_lang": patch.get("script_lang", current.get("script_lang") or "python"),
            "announce_text": patch.get("announce_text", current.get("announce_text")),
            "instant": patch.get("instant", current.get("instant") or False),
            "execution_reason": patch.get("execution_reason", current.get("execution_reason")),
            "interpretation": patch.get("interpretation", current.get("interpretation")),
            "not_before": patch.get("not_before", current["not_before"]),
            "not_after": patch.get("not_after", current["not_after"]),
            "trigger_policy": patch.get("trigger_policy", current["trigger_policy"]),
            "recurrence": patch.get("recurrence", current["recurrence"]),
            "tz": patch.get("tz", current["tz"]),
            "autonomy": patch.get("autonomy", current["autonomy"]),
            "allowed_actions": patch.get("allowed_actions", current["allowed_actions"]),
            "retryable": patch.get("retryable", current.get("retryable") or False),
            "retry_reason": patch.get("retry_reason", current.get("retry_reason")),
            "retry_max": patch.get("retry_max", current.get("retry_max") or 2),
        }
        fields = self.normalize(**merged)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_schedules SET
                    title=?, intent_text=?, action_kind=?,
                    script_body=?, script_lang=?, announce_text=?, instant=?, execution_reason=?,
                    interpretation=?,
                    not_before=?, not_after=?,
                    trigger_policy=?, recurrence_json=?, tz=?, autonomy=?,
                    allowed_actions_json=?, retryable=?, retry_reason=?, retry_max=?,
                    next_fire_at=?, updated_at=?
                WHERE id=?
                """,
                (
                    fields["title"], fields["intent_text"], fields["action_kind"],
                    fields["script_body"], fields["script_lang"], fields["announce_text"],
                    1 if fields["instant"] else 0, fields["execution_reason"],
                    fields["interpretation"],
                    fields["not_before"], fields["not_after"], fields["trigger_policy"],
                    _dumps(fields["recurrence"]) if fields["recurrence"] else None,
                    fields["tz"], fields["autonomy"], _dumps(fields["allowed_actions"]),
                    1 if fields["retryable"] else 0, fields["retry_reason"], fields["retry_max"],
                    fields["not_before"] if current["status"] != "done" else current["next_fire_at"],
                    now, schedule_id,
                ),
            )
            self._event(conn, schedule_id, "updated", {
                "changed": sorted(patch.keys()),
                "autonomy": fields["autonomy"],
                "not_before": fields["not_before"],
                "not_after": fields["not_after"],
            })
        return self.get(schedule_id)  # type: ignore[return-value]

    def set_status(self, schedule_id: str, status: str, *, reason: str = "") -> dict[str, Any]:
        if status not in STATUSES:
            raise ScheduleValidationError(f"schedule_status_invalid: {status}")
        now = _now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM agent_schedules WHERE id=?", (schedule_id,)
            ).fetchone()
            if row is None:
                raise ScheduleValidationError(f"schedule_not_found: {schedule_id}")
            conn.execute(
                "UPDATE agent_schedules SET status=?, updated_at=? WHERE id=?",
                (status, now, schedule_id),
            )
            self._event(conn, schedule_id, status, {"reason": reason})
        return self.get(schedule_id)  # type: ignore[return-value]

    def delete(self, schedule_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM agent_schedules WHERE id=?", (schedule_id,))
            if cur.rowcount:
                self._event(conn, schedule_id, "deleted", {})
        return bool(cur.rowcount)

    # ---------- 读取 ----------

    @staticmethod
    def _row_to_schedule(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["recurrence"] = _loads(data.pop("recurrence_json", None), None)
        data["allowed_actions"] = _loads(data.pop("allowed_actions_json", None), [])
        data["enabled"] = bool(data.get("enabled", 1))
        data["instant"] = bool(data.get("instant", 0))
        data["script_lang"] = data.get("script_lang") or "python"
        data["retryable"] = bool(data.get("retryable", 0))
        data["retry_max"] = int(data.get("retry_max") or 0)
        return data

    def get(self, schedule_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_schedules WHERE id=?", (schedule_id,)
            ).fetchone()
        return self._row_to_schedule(row) if row else None

    def list(self, *, include_done: bool = False, limit: int = 200) -> list[dict[str, Any]]:
        sql = "SELECT * FROM agent_schedules"
        params: list[Any] = []
        if not include_done:
            sql += " WHERE status != 'done'"
        sql += " ORDER BY COALESCE(next_fire_at, not_before) ASC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_schedule(r) for r in rows]

    def list_history(self, *, limit: int = 30) -> list[dict[str, Any]]:
        """已结束的日程（done / missed），按最近更新倒序。

        与 list() 分开：进行中列表不该混入已经跑完的一次性任务，
        但用户需要能回看它到底做了什么、什么时候做的。
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_schedules
                WHERE status IN ('done', 'missed')
                ORDER BY updated_at DESC LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [self._row_to_schedule(r) for r in rows]

    def due_candidates(self, now: float, *, window_grace: float = 0.0) -> list[dict[str, Any]]:
        """到点且仍在窗口内（含 grace 余量）的日程，按计划时刻升序。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_schedules
                WHERE status='active' AND enabled=1
                  AND next_fire_at IS NOT NULL AND next_fire_at <= ?
                  AND (not_after IS NULL OR not_after >= ?)
                ORDER BY next_fire_at ASC LIMIT 50
                """,
                (now, now - window_grace),
            ).fetchall()
        return [self._row_to_schedule(r) for r in rows]

    def overdue_candidates(self, now: float) -> list[dict[str, Any]]:
        """已过窗口但仍是 active 的日程，启动时补跑判定用。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_schedules
                WHERE status='active' AND enabled=1
                  AND next_fire_at IS NOT NULL AND next_fire_at <= ?
                  AND not_after IS NOT NULL AND not_after < ?
                ORDER BY next_fire_at ASC LIMIT 50
                """,
                (now, now),
            ).fetchall()
        return [self._row_to_schedule(r) for r in rows]

    # ---------- 运行记录 ----------

    @staticmethod
    def occurrence_key(schedule: dict[str, Any], planned_at: float) -> str:
        """一次性用 once；循环用计划时刻的分钟级时间戳。"""
        if not schedule.get("recurrence"):
            return "once"
        return str(int(planned_at // 60 * 60))

    def claim(self, schedule: dict[str, Any], planned_at: float,
              *, attempt: int = 1,
              occurrence_key: str | None = None) -> dict[str, Any] | None:
        """认领一次执行；已被认领过则返回 None。

        ``occurrence_key`` 显式给定时用它（补跑用「父 key/retryN」），否则按计划
        时刻算——补跑与父运行往往落在同一分钟，不区分就会撞唯一索引而静默丢一次。
        """
        key = occurrence_key or self.occurrence_key(schedule, planned_at)
        run_id = f"run_{uuid.uuid4().hex}"
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO agent_schedule_runs
                    (run_id, schedule_id, occurrence_key, planned_at, status, attempt)
                VALUES (?,?,?,?, 'queued', ?)
                """,
                (run_id, schedule["id"], key, planned_at, max(1, int(attempt))),
            )
            claimed = cur.rowcount == 1
            if not claimed:
                return None
            conn.execute(
                "UPDATE agent_schedules SET last_run_at=?, run_count=run_count+1 WHERE id=?",
                (planned_at, schedule["id"]),
            )
            self._event(conn, schedule["id"], "run_claimed", {"run_id": run_id, "key": key})
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_schedule_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        return self._row_to_run(row) if row else None

    def schedule_for_chat_run(self, chat_run_id: str) -> dict[str, Any] | None:
        """由 chat run 反查它属于哪条日程（轨迹读取的归属校验用）。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT schedule_id FROM agent_schedule_runs WHERE chat_run_id=? LIMIT 1",
                (chat_run_id,),
            ).fetchone()
        return self.get(row["schedule_id"]) if row else None

    def latest_blocked_run(self, schedule_id: str) -> dict[str, Any] | None:
        """最近一条停在「等用户确认」的运行。确认后要接着跑的是它，不是新的一次执行。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_schedule_runs WHERE schedule_id=? AND status='blocked' "
                "ORDER BY planned_at DESC LIMIT 1",
                (schedule_id,),
            ).fetchone()
        return self._row_to_run(row) if row else None

    def reopen_run(self, run_id: str) -> dict[str, Any] | None:
        """把被确认的那一轮重新置为进行中。

        条件更新只放行一次（重复点确认/并发请求第二个拿不到）；刻意不动
        run_count / last_run_at —— 确认是同一轮的继续，不是新的一次触发，
        执行记录里不该多出第二条。
        """
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE agent_schedule_runs SET status='running', started_at=?, "
                "finished_at=NULL, attempt=attempt+1 WHERE run_id=? AND status='blocked'",
                (_now(), run_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_run(run_id)

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["detail"] = _loads(data.pop("detail_json", None), {})
        return data

    def start_run(self, run_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE agent_schedule_runs SET status='running', started_at=? WHERE run_id=?",
                (_now(), run_id),
            )
            self._report_run_started(conn, run_id)

    def _report_run_started(self, conn: sqlite3.Connection, run_id: str) -> None:
        """事件：定时任务开始执行。发布端记录事实，不判断该不该提醒。"""
        try:
            row = conn.execute(
                "SELECT r.schedule_id, s.title FROM agent_schedule_runs r "
                "LEFT JOIN agent_schedules s ON s.id = r.schedule_id WHERE r.run_id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                return
            from tlb_agent.core.event_bus import get_event_reporter

            get_event_reporter().submit(
                kind="schedule.run_started",
                key=f"schedule-run:{run_id}",
                actor="schedule",
                refs={
                    "scheduleId": row["schedule_id"],
                    "scheduleRunId": run_id,
                },
                payload={"title": row["title"] or ""},
            )
        except Exception:
            import logging

            logging.getLogger(__name__).debug("日程开始事件上报失败", exc_info=True)

    def finish_run(self, run_id: str, *, status: str, outcome: str = "",
                   summary: str = "", detail: dict | None = None,
                   chat_run_id: str | None = None) -> None:
        if status not in RUN_STATUSES:
            raise ScheduleValidationError(f"run_status_invalid: {status}")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT schedule_id FROM agent_schedule_runs WHERE run_id=?", (run_id,)
            ).fetchone()
            if row is None:
                raise ScheduleValidationError(f"run_not_found: {run_id}")
            conn.execute(
                """
                UPDATE agent_schedule_runs
                SET status=?, outcome=?, summary=?, detail_json=?, finished_at=?, chat_run_id=COALESCE(?, chat_run_id)
                WHERE run_id=?
                """,
                (status, outcome or None, summary[:4000], _dumps(detail or {}),
                 _now(), chat_run_id, run_id),
            )
            self._event(conn, row["schedule_id"], "run_finished", {
                "run_id": run_id, "status": status, "outcome": outcome,
            })
            self._report_run_finished(
                conn, row["schedule_id"], run_id, status, outcome, chat_run_id
            )

    def _report_run_finished(
        self,
        conn: sqlite3.Connection,
        schedule_id: str,
        run_id: str,
        status: str,
        outcome: str,
        chat_run_id: str | None,
    ) -> None:
        """事件：定时任务执行结束。key 与 start 区分开，否则会被幂等去重掉。"""
        try:
            title = ""
            row = conn.execute(
                "SELECT title FROM agent_schedules WHERE id=?", (schedule_id,)
            ).fetchone()
            if row is not None:
                title = row["title"] or ""
            from tlb_agent.core.event_bus import get_event_reporter

            get_event_reporter().submit(
                kind="schedule.run_finished",
                key=f"schedule-finished:{run_id}",
                actor="schedule",
                refs={
                    "scheduleId": schedule_id,
                    "scheduleRunId": run_id,
                    "chatRunId": chat_run_id or "",
                },
                payload={
                    "title": title,
                    "status": status,
                    "outcome": outcome or status,
                },
            )
        except Exception:
            import logging

            logging.getLogger(__name__).debug("日程结束事件上报失败", exc_info=True)

    def skip_occurrence(self, schedule: dict[str, Any], planned_at: float, *,
                        status: str, reason: str) -> None:
        """记录一次没执行的 occurrence（错过/占用/超窗），保证不留空白。"""
        key = self.occurrence_key(schedule, planned_at)
        run_id = f"run_{uuid.uuid4().hex}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO agent_schedule_runs
                    (run_id, schedule_id, occurrence_key, planned_at, status,
                     outcome, summary, finished_at)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (run_id, schedule["id"], key, planned_at, status,
                 "missed", reason[:4000], _now()),
            )
            self._event(conn, schedule["id"], status, {"key": key, "reason": reason})

    def pending_notifications(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """取走尚未投递的提醒（remind 类且已成功）。

        只取提醒类：任务类的结果在面板与会话里可见，不需要系统通知打扰。
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.run_id, r.planned_at, r.summary, r.status,
                       s.id AS schedule_id, s.title, s.action_kind
                  FROM agent_schedule_runs r
                  JOIN agent_schedules s ON s.id = r.schedule_id
                 WHERE r.notified = 0
                   AND s.instant = 1
                   AND r.status IN ('success', 'late')
                 ORDER BY r.planned_at ASC
                 LIMIT ?
                """,
                (max(1, min(limit, 50)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_notified(self, run_ids: list[str]) -> int:
        if not run_ids:
            return 0
        marks = ",".join("?" * len(run_ids))
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE agent_schedule_runs SET notified = 1 WHERE run_id IN ({marks})",
                run_ids,
            )
            return cur.rowcount

    def list_runs(self, schedule_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_schedule_runs
                WHERE schedule_id=? ORDER BY planned_at DESC LIMIT ?
                """,
                (schedule_id, max(1, min(limit, 100))),
            ).fetchall()
        return [self._row_to_run(r) for r in rows]

    def list_all_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """跨日程的执行记录，用于「已结束」里的运行流水。

        与 list_history 分开：那边是日程终态（一次性任务跑完归档），
        这边是每一次实际执行的流水——循环日程永远不进归档，但它的失败
        必须能被看见，否则用户只能从卡片上那句摘要猜发生了什么。
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.*, s.title AS schedule_title
                FROM agent_schedule_runs r
                LEFT JOIN agent_schedules s ON s.id = r.schedule_id
                WHERE r.status NOT IN ('queued', 'running')
                ORDER BY COALESCE(r.finished_at, r.planned_at) DESC LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            title = data.pop("schedule_title", None)
            run = self._row_to_run(row)
            run["schedule_title"] = title or ""
            out.append(run)
        return out

    def has_running(self, schedule_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM agent_schedule_runs
                WHERE schedule_id=? AND status IN ('queued','running') LIMIT 1
                """,
                (schedule_id,),
            ).fetchone()
        return row is not None

    def running_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM agent_schedule_runs WHERE status IN ('queued','running')"
            ).fetchone()
        return int(row["n"] if row else 0)

    def set_next_fire(self, schedule_id: str, next_fire_at: float | None,
                      *, status: str | None = None) -> None:
        with self._connect() as conn:
            if status:
                conn.execute(
                    "UPDATE agent_schedules SET next_fire_at=?, status=?, updated_at=? WHERE id=?",
                    (next_fire_at, status, _now(), schedule_id),
                )
            else:
                conn.execute(
                    "UPDATE agent_schedules SET next_fire_at=?, updated_at=? WHERE id=?",
                    (next_fire_at, _now(), schedule_id),
                )

    def advance_occurrence(self, schedule_id: str, *, not_before: float,
                           not_after: float | None, next_fire_at: float | None,
                           status: str | None = None) -> None:
        """循环任务推进到下一次：窗口整体平移，否则第一次之后全会超窗。"""
        with self._connect() as conn:
            if status:
                conn.execute(
                    """
                    UPDATE agent_schedules
                    SET not_before=?, not_after=?, next_fire_at=?, status=?, updated_at=?
                    WHERE id=?
                    """,
                    (not_before, not_after, next_fire_at, status, _now(), schedule_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE agent_schedules
                    SET not_before=?, not_after=?, next_fire_at=?, updated_at=?
                    WHERE id=?
                    """,
                    (not_before, not_after, next_fire_at, _now(), schedule_id),
                )

    def stale_runs(self) -> list[dict[str, Any]]:
        """上次进程退出时残留的 queued/running。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_schedule_runs
                WHERE status IN ('queued','running') ORDER BY planned_at ASC LIMIT 100
                """
            ).fetchall()
        return [self._row_to_run(r) for r in rows]

    def record_conversation(self, schedule_id: str, conversation_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE agent_schedules SET conversation_id=? WHERE id=? AND conversation_id IS NULL",
                (conversation_id, schedule_id),
            )

    def runs_between(self, start: float, end: float, *,
                     limit: int = 500) -> list[dict[str, Any]]:
        """区间内的运行记录，按计划时刻升序——日历按天摆放就用这个顺序。

        与 list_all_runs 的区别只在「按时间窗取」：日历翻到哪个月只能看那个月，
        拉全量再筛会让翻历史越翻越慢。
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.*, s.title AS schedule_title
                FROM agent_schedule_runs r
                LEFT JOIN agent_schedules s ON s.id = r.schedule_id
                WHERE r.planned_at >= ? AND r.planned_at <= ?
                ORDER BY r.planned_at ASC LIMIT ?
                """,
                (start, end, max(1, min(limit, 1000))),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            title = data.pop("schedule_title", None)
            run = self._row_to_run(row)
            run["schedule_title"] = title or ""
            out.append(run)
        return out

    # ---------- 日程对话线程 ----------

    def append_message(self, schedule_id: str, role: str, content: str, *,
                       run_id: str = "", kind: str = "") -> int:
        """把一条消息追加进这条日程自己的对话线程。

        线程跨运行保留：待办确认后、用户在面板里继续问，上下文都取自这里，
        而不是另开一段主智能体对话。
        """
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO agent_schedule_messages"
                " (schedule_id, run_id, role, kind, content, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (schedule_id, run_id or None, role, kind or "", content, _now()),
            )
            return int(cur.lastrowid or 0)

    def list_messages(self, schedule_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """按时间正序取线程（内部倒序取最近 limit 条，避免大线程全量扫）。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_schedule_messages WHERE schedule_id=?"
                " ORDER BY id DESC LIMIT ?",
                (schedule_id, max(1, min(limit, 500))),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    # ---------- 全局开关 ----------

    def get_flag(self, key: str, default: bool = True) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM agent_schedule_state WHERE key=?", (key,)
            ).fetchone()
        if row is None:
            return default
        return str(row["value"]) == "1"

    def set_flag(self, key: str, value: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_schedule_state(key, value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, "1" if value else "0"),
            )

    # ---------- 审计 ----------

    def _event(self, conn: sqlite3.Connection, schedule_id: str, kind: str,
               detail: dict) -> None:
        conn.execute(
            "INSERT INTO agent_schedule_events(schedule_id, kind, detail_json, at) VALUES(?,?,?,?)",
            (schedule_id, kind, _dumps(detail), _now()),
        )

    def list_events(self, schedule_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_schedule_events WHERE schedule_id=? ORDER BY event_id DESC LIMIT ?",
                (schedule_id, max(1, min(limit, 200))),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["detail"] = _loads(item.pop("detail_json", None), {})
            out.append(item)
        return out


_store: AgentScheduleStore | None = None


def get_schedule_store() -> AgentScheduleStore:
    global _store
    if _store is None:
        _store = AgentScheduleStore()
    return _store


def reset_schedule_store() -> None:
    global _store
    _store = None
