"""Durable B goals, evidence, bounded plans and evaluations.

Root authority is held by the user (or a fixed product default). B may only
propose roots and evolve their plans. This ledger never grants workspace access.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

from tlb_agent.core import companion_goal_phases as phases
from tlb_agent.core import companion_scheduling as scheduling

DEFAULT_GOAL_ID = "companion:system-improvement"
# 优先级的合法取值域。产品默认目标长期用 -100（最低），任何更窄的校验都会
# 让它连「恢复原值」都做不到。
PRIORITY_MIN, PRIORITY_MAX = -100, 100
DEFAULT_STATEMENT = "基于主智能体真实对话与执行中暴露的问题，持续改进 Trilobite。"
DEFAULT_SUCCESS = "每个改进都有运行证据、明确问题、可复现验证和结果评估；无新证据时保持观察。"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_goals (
 goal_id TEXT PRIMARY KEY, source TEXT NOT NULL, statement TEXT NOT NULL,
 success_signal TEXT NOT NULL, project_id TEXT, priority INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
 stage TEXT NOT NULL DEFAULT 'plan', reason TEXT NOT NULL DEFAULT '',
 observation_seq INTEGER NOT NULL DEFAULT 0, cycle_no INTEGER NOT NULL DEFAULT 0,
 next_wake_at REAL, last_scheduled_at REAL NOT NULL DEFAULT 0,
 source_message_id TEXT UNIQUE, replaces_goal_id TEXT, replaces_version INTEGER,
 last_run_id TEXT,
 inflight_run_id TEXT,
 failures INTEGER NOT NULL DEFAULT 0,
 created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_nodes (
 node_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES companion_goals(goal_id),
 goal_version INTEGER NOT NULL, parent_id TEXT, depth INTEGER NOT NULL,
 title TEXT NOT NULL, success_signal TEXT NOT NULL, project_id TEXT,
 dependencies_json TEXT NOT NULL, evidence_json TEXT NOT NULL,
 signature TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ready',
 reason TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0,
 next_wake_at REAL, task_id TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
 UNIQUE(goal_id, signature)
);
CREATE TABLE IF NOT EXISTS companion_goal_observations (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, evidence_id TEXT UNIQUE NOT NULL,
 run_id TEXT NOT NULL, conversation_id TEXT NOT NULL, project_id TEXT,
 payload_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_issues (
 issue_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES companion_goals(goal_id),
 title TEXT NOT NULL, category TEXT NOT NULL, rationale TEXT NOT NULL,
 evidence_json TEXT NOT NULL, verification TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_evaluations (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, goal_id TEXT NOT NULL, node_id TEXT,
 kind TEXT NOT NULL, reason TEXT NOT NULL, evidence_json TEXT NOT NULL,
 run_id TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_task_links (
 task_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, node_id TEXT NOT NULL,
 goal_version INTEGER NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, goal_id TEXT NOT NULL,
 kind TEXT NOT NULL, detail_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_migrations (
 name TEXT PRIMARY KEY, applied_at REAL NOT NULL
);
"""


def _text(value: str, limit: int = 4000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("invalid_goal_text")
    return value.strip()


def _signature(text: str) -> str:
    return hashlib.sha256(re.sub(r"\W+", "", text).casefold().encode()).hexdigest()


def _lineage(title: str, success_signal: str) -> str:
    """方案指纹：只由「要做什么 + 什么算完成」决定，跨相位与重排稳定。

    刻意不含 phase_id / work_round / goal_version：那三者一变就换了身份，
    而这正是要跨过的东西。也不含 project_id——同一件事换项目做，仍然是
    同一个方案尝试，失败历史应当继承。
    """
    return hashlib.sha256(
        re.sub(r"\W+", "", f"{title}\n{success_signal}").casefold().encode()
    ).hexdigest()


def _carried_failures(conn, goal_id: str, lineage: str) -> int:
    """同一条方案线此前累计消耗掉的业务失败次数（跨相位、跨重排）。

    只数 attempts 的最大值而不是求和：重排会把一个失败节点拆成两个更细的
    节点，求和会把「一次失败」记成两次，让预算比设计更快耗尽。取最大值
    表达的是「这条路线最深走到第几次失败」，与单个节点的 attempts 语义一致。
    """
    row = conn.execute(
        "SELECT MAX(attempts) AS n FROM companion_goal_nodes WHERE goal_id=? AND lineage=?",
        (goal_id, lineage),
    ).fetchone()
    return int((row["n"] if row is not None else 0) or 0)


class CompanionGoalStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            conn.executescript(scheduling.SCHEMA)
            from tlb_agent.core.companion_capacity import SCHEMA as capacity_schema
            conn.executescript(capacity_schema)
            if "last_run_id" not in {row[1] for row in conn.execute("PRAGMA table_info(companion_goals)")}:
                conn.execute("ALTER TABLE companion_goals ADD COLUMN last_run_id TEXT")
            if "failures" not in {row[1] for row in conn.execute("PRAGMA table_info(companion_goals)")}:
                conn.execute("ALTER TABLE companion_goals ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")
            # Distinct from last_run_id: that one feeds evidence assembly and must
            # keep pointing at the most recent run even after it finished.
            if "inflight_run_id" not in {row[1] for row in conn.execute("PRAGMA table_info(companion_goals)")}:
                conn.execute("ALTER TABLE companion_goals ADD COLUMN inflight_run_id TEXT")
            conn.execute('BEGIN IMMEDIATE')
            columns = {row[1] for row in conn.execute("PRAGMA table_info(companion_goal_nodes)")}
            if 'executor' not in columns:
                conn.execute("ALTER TABLE companion_goal_nodes ADD COLUMN executor TEXT NOT NULL DEFAULT 'a'")
            if 'executor_reason' not in columns:
                conn.execute("ALTER TABLE companion_goal_nodes ADD COLUMN executor_reason TEXT NOT NULL DEFAULT ''")
            if 'access_mode' not in columns:
                conn.execute("ALTER TABLE companion_goal_nodes ADD COLUMN access_mode TEXT NOT NULL DEFAULT 'exclusive'")
            # lineage：方案指纹，跨相位与重排稳定。老行留空（NULL），
            # 由 backfill 按 title+success_signal 补齐，否则它们的失败历史
            # 永远无法被新节点继承。
            if 'lineage' not in columns:
                conn.execute("ALTER TABLE companion_goal_nodes ADD COLUMN lineage TEXT NOT NULL DEFAULT ''")
            if 'lineage' not in columns or conn.execute(
                    "SELECT 1 FROM companion_goal_nodes WHERE lineage='' LIMIT 1").fetchone():
                for row in conn.execute("SELECT node_id,title,success_signal FROM companion_goal_nodes WHERE lineage=''").fetchall():
                    conn.execute("UPDATE companion_goal_nodes SET lineage=? WHERE node_id=?",
                                 (_lineage(row["title"], row["success_signal"]), row["node_id"]))
                conn.execute("CREATE INDEX IF NOT EXISTS companion_goal_nodes_lineage "
                             "ON companion_goal_nodes(goal_id,lineage)")
            conn.commit()
            now = time.time()
            conn.execute("INSERT OR IGNORE INTO companion_goals(goal_id,source,statement,success_signal,"
                         "status,priority,stage,reason,created_at,updated_at) VALUES (?,'default',?,?,'paused',-100,"
                         "'observe','等待主智能体真实运行证据',?,?)",
                         (DEFAULT_GOAL_ID, DEFAULT_STATEMENT, DEFAULT_SUCCESS, now, now))
            phases.migrate(conn)
            from tlb_agent.core.companion_work_ledger import migrate as migrate_work
            migrate_work(conn)
            from tlb_agent.core.companion_procedures import migrate as migrate_procedures
            migrate_procedures(conn)
            from tlb_agent.core.companion_goal_conversations import migrate
            migrate(conn)
            conn.commit()
            # An old global switch is not consent to enable each goal. Preserve
            # history and checkpoints, but require one explicit start per goal.
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM companion_goal_migrations WHERE name='per_goal_activation'").fetchone():
                for row in conn.execute("SELECT goal_id,version FROM companion_goals WHERE status='active'").fetchall():
                    self._set_control(conn, row['goal_id'], row['version'], 'paused')
                    self.event(conn, row['goal_id'], 'per_goal_activation', {'reason': '请单独启用该目标'})
                conn.execute("INSERT INTO companion_goal_migrations VALUES ('per_goal_activation',?)", (now,))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def event(conn, goal_id, kind, detail):
        conn.execute("INSERT INTO companion_goal_events(goal_id,kind,detail_json,created_at) VALUES (?,?,?,?)",
                     (goal_id, kind, json.dumps(detail, ensure_ascii=False), time.time()))

    def goal(self, goal_id: str) -> dict:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM companion_goals WHERE goal_id=?", (goal_id,)).fetchone()
        if row is None:
            raise ValueError("goal_not_found")
        return dict(row)

    def save_user(self, *, statement: str, success_signal: str, project_id: str | None = None,
                  priority: int = 0, goal_id: str | None = None, version: int | None = None,
                  proposal_message_id: str | None = None, start_enabled: bool = False) -> dict:
        statement, success_signal = _text(statement), _text(success_signal)
        if not -10 <= priority <= 10:
            raise ValueError("invalid_goal_priority")
        if project_id is not None and (not project_id.strip() or len(project_id) > 128):
            raise ValueError("invalid_goal_project")
        now = time.time()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if proposal_message_id:
                prior = conn.execute("SELECT goal_id FROM companion_goals WHERE source_message_id=?",
                                     (proposal_message_id,)).fetchone()
                if prior:
                    return self.goal(prior[0])
            if goal_id:
                old = conn.execute("SELECT * FROM companion_goals WHERE goal_id=?", (goal_id,)).fetchone()
                if old is None or old["source"] != "user":
                    raise ValueError("user_goal_required")
                if old["status"] in {"ended", "completed"}:
                    raise ValueError("goal_is_terminal")
                if old["version"] != version:
                    raise ValueError("goal_version_conflict")
            if proposal_message_id or not goal_id:
                if conn.execute("SELECT COUNT(*) FROM companion_goals WHERE source='user' AND status "
                                "IN ('proposed','active','paused')").fetchone()[0] >= 32:
                    raise ValueError("goal_limit_reached")
                new_id = str(uuid.uuid4())
                conn.execute("INSERT INTO companion_goals(goal_id,source,statement,success_signal,project_id,"
                             "priority,status,source_message_id,replaces_goal_id,replaces_version,created_at,updated_at) "
                             "VALUES (?,'user',?,?,?,?,?,?,?,?,?,?)",
                             (new_id, statement, success_signal, project_id, priority,
                              "proposed" if proposal_message_id else "active" if start_enabled else "paused", proposal_message_id,
                              goal_id, version, now, now))
                goal_id = new_id
                phase_id = phases.create(conn, goal_id, "新目标")
                conn.execute("UPDATE companion_goals SET phase_id=? WHERE goal_id=?", (phase_id, goal_id))
            else:
                changed = (old["statement"], old["success_signal"], old["project_id"]) != (statement, success_signal, project_id)
                if changed:
                    phases.archive(conn, old["phase_id"], "目标内容已修订")
                    phase_id = phases.create(conn, goal_id, "目标内容已修订，重新规划")
                    conn.execute("UPDATE companion_goals SET phase_id=?,last_run_id=NULL,cycle_no=0,work_round=0,failures=0,"
                                 "stage='plan',reason='',next_wake_at=NULL WHERE goal_id=?", (phase_id, goal_id))
                conn.execute("UPDATE companion_goals SET statement=?,success_signal=?,project_id=?,priority=?,"
                             "version=version+1,updated_at=? WHERE goal_id=?",
                             (statement, success_signal, project_id, priority, now, goal_id))
                if changed:
                    conn.execute("UPDATE companion_goal_nodes SET status='cancelled',reason='用户修订了主目标，旧验收仅作历史',"
                                 "updated_at=? WHERE goal_id=?", (now, goal_id))
                else:
                    conn.execute("UPDATE companion_goal_nodes SET goal_version=? WHERE goal_id=?", (version + 1, goal_id))
                    conn.execute("UPDATE companion_goal_task_links SET goal_version=? WHERE goal_id=?", (version + 1, goal_id))
            self.event(conn, goal_id, "proposed" if proposal_message_id else "user_saved", {"version": version})
        return self.goal(goal_id)

    def set_priority(self, goal_id: str, priority: int, reason: str, *,
                     expected_version: int | None = None) -> dict:
        """只改调度优先级，不动声明、不动计划、不归档 phase。

        刻意不复用 ``save_user``：那条路径在内容变化时会归档 phase 并取消全部
        节点，用来改一个排序权重等于拿重锤砸钉子。这里只更新 priority 与
        version（version 必须递增，否则在途 run 的版本门会认错目标）。

        取值范围 ``-100..100``：产品默认目标长期使用 -100，任何更窄的校验都会
        让它连「恢复原值」都做不到（真实踩过）。
        """
        try:
            value = int(priority)
        except (TypeError, ValueError):
            raise ValueError("invalid_priority") from None
        if not PRIORITY_MIN <= value <= PRIORITY_MAX:
            raise ValueError("priority_out_of_range")
        now = time.time()
        with self.connect() as conn:
            if expected_version is None:
                changed = conn.execute(
                    "UPDATE companion_goals SET priority=?,version=version+1,updated_at=? "
                    "WHERE goal_id=? AND status NOT IN ('ended','completed')",
                    (value, now, goal_id),
                ).rowcount
            else:
                changed = conn.execute(
                    "UPDATE companion_goals SET priority=?,version=version+1,updated_at=? "
                    "WHERE goal_id=? AND version=? AND status NOT IN ('ended','completed')",
                    (value, now, goal_id, int(expected_version)),
                ).rowcount
            if changed != 1:
                raise ValueError("goal_version_conflict")
            row = conn.execute("SELECT version FROM companion_goals WHERE goal_id=?",
                               (goal_id,)).fetchone()
            self.event(conn, goal_id, "priority_changed",
                       {"priority": value, "version": row[0], "reason": reason[:400]})
        return self.goal(goal_id)

    @staticmethod
    def _set_control(conn, goal_id: str, version: int, status: str) -> None:
        changed = conn.execute("UPDATE companion_goals SET status=?,version=version+1,next_wake_at=NULL,"
                               "reason='',updated_at=? WHERE goal_id=? AND version=?",
                               (status, time.time(), goal_id, version)).rowcount
        if changed != 1:
            raise ValueError("goal_version_conflict")
        conn.execute("UPDATE companion_goal_nodes SET goal_version=? WHERE goal_id=? AND status!='cancelled'",
                     (version + 1, goal_id))
        conn.execute("UPDATE companion_goal_task_links SET goal_version=? WHERE goal_id=?", (version + 1, goal_id))

    def control(self, goal_id: str, version: int, action: str) -> dict:
        if action not in {"confirm", "pause", "resume", "end"}:
            raise ValueError("invalid_goal_control")
        goal = self.goal(goal_id)
        if (goal["source"] != "user" and action not in {'pause', 'resume'}) or goal["version"] != version:
            raise ValueError("goal_version_conflict")
        if goal["status"] in {"ended", "completed"}:
            raise ValueError("goal_is_terminal")
        if action == "confirm" and goal["status"] != "proposed":
            raise ValueError("goal_not_proposed")
        if action != "confirm" and goal["status"] == "proposed" and action != "end":
            raise ValueError("goal_confirmation_required")
        if action == "confirm" and goal["replaces_goal_id"]:
            target = self.save_user(statement=goal["statement"], success_signal=goal["success_signal"],
                                    project_id=goal["project_id"], priority=goal["priority"],
                                    goal_id=goal["replaces_goal_id"], version=goal["replaces_version"])
            self.control(goal_id, version, "end")
            return target
        status = {"confirm": "active", "resume": "active", "pause": "paused", "end": "ended"}[action]
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._set_control(conn, goal_id, version, status)
            if status == 'active' and conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_desire_state'").fetchone():
                legacy = conn.execute("SELECT enabled FROM companion_desire_state WHERE conversation_id='companion:b:home'").fetchone()
                if legacy and not legacy['enabled']:
                    # Reopening the legacy runtime gate must not revive any
                    # other goal stopped by an old client/global control.
                    for row in conn.execute("SELECT goal_id,version FROM companion_goals WHERE status='active' AND goal_id!=?", (goal_id,)).fetchall():
                        self._set_control(conn, row['goal_id'], row['version'], 'paused')
                        self.event(conn, row['goal_id'], 'pause', {'reason': '保留此前的全局停止'})
                    conn.execute("UPDATE companion_desire_state SET enabled=1,control_version=control_version+1,updated_at=? "
                                 "WHERE conversation_id='companion:b:home'", (time.time(),))
            if action == "end":
                phases.archive(conn, goal["phase_id"], "用户结束目标")
            # Content and phase stay intact; the route cancels owned B/A runs.
            if action == "resume":
                conn.execute("UPDATE companion_goal_nodes SET status='evaluating',attempts=0,next_wake_at=NULL,"
                             "reason='用户恢复，先核对已有结果' WHERE goal_id=? AND status='waiting'", (goal_id,))
            self.event(conn, goal_id, action, {"version": version + 1})
        return self.goal(goal_id)

    def observe(self, *, evidence_id: str, run_id: str, conversation_id: str,
                project_id: str | None, payload: dict) -> None:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if payload.get("source_kind") != "historical_run_metadata":
                # A live observer may finish just after the metadata scanner.
                # Keep the evidence ID, but give richer evidence a new sequence
                # so even a goal which consumed the metadata can review it.
                conn.execute("DELETE FROM companion_goal_observations WHERE evidence_id=? "
                             "AND json_extract(payload_json,'$.source_kind')='historical_run_metadata'", (evidence_id,))
            conn.execute("INSERT OR IGNORE INTO companion_goal_observations(evidence_id,run_id,conversation_id,"
                         "project_id,payload_json,created_at) VALUES (?,?,?,?,?,?)",
                         (evidence_id, run_id, conversation_id, project_id, json.dumps(payload, ensure_ascii=False), time.time()))

    def observations(self, after_seq: int = 0) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM companion_goal_observations WHERE seq>? ORDER BY seq LIMIT 16",
                                (after_seq,)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload_json"])} for row in rows]

    def referenced_observations(self, goal_id: str) -> list[dict]:
        with self.connect() as conn:
            refs = set()
            for row in conn.execute("SELECT evidence_json FROM companion_goal_issues WHERE goal_id=? AND phase_id=?", (goal_id, self.goal(goal_id)["phase_id"])):
                refs.update(json.loads(row[0]))
            if not refs:
                return []
            refs = sorted(refs)[:32]
            rows = conn.execute("SELECT * FROM companion_goal_observations WHERE evidence_id IN (" +
                                ",".join("?" for _ in refs) + ") ORDER BY seq", refs).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload_json"])} for row in rows]

    def carried_failures(self, goal_id: str, lineage: str) -> int:
        """同一条方案线上此前的失败次数（跨相位、跨重排）。

        B 需要「这条路已经试过几次」才能判断要不要换方案；signature 含
        phase_id 与 work_round，重排后新节点本是全新的，靠谱系把历史接回来。
        """
        with self.connect() as conn:
            return _carried_failures(conn, goal_id, lineage)

    def nodes(self, goal_id: str, *, include_history: bool = False, _conn=None) -> list[dict]:
        with (nullcontext(_conn) if _conn is not None else self.connect()) as conn:
            goal = conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (goal_id,)).fetchone()
            if goal is None:
                raise ValueError('goal_not_found')
            rows = conn.execute("SELECT * FROM companion_goal_nodes WHERE goal_id=? " +
                                ("" if include_history else "AND phase_id=? AND work_round=? ") + "ORDER BY created_at,rowid",
                                (goal_id,) if include_history else (goal_id, goal['phase_id'], goal['work_round'])).fetchall()
        return [{**dict(row), "dependencies": json.loads(row["dependencies_json"]),
                 "evidence": json.loads(row["evidence_json"])} for row in rows]

    def record_issues(self, goal_id: str, issues: list[dict], evidence_ids: set[str], *, phase_id: str | None = None, _conn=None) -> None:
        with (nullcontext(_conn) if _conn is not None else self.connect()) as conn:
            if not conn.in_transaction:
                conn.execute('BEGIN IMMEDIATE')
            goal = conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (goal_id,)).fetchone()
            if goal is None or goal['phase_id'] != (phase_id or goal['phase_id']):
                raise ValueError('goal_phase_inactive')
            for issue in issues:
                refs = issue.get("evidence_ids") or []
                if not refs or not set(refs) <= evidence_ids:
                    raise ValueError("issue_evidence_invalid")
                if goal["source"] == "default" and not all(ref.startswith("main-run:") for ref in refs):
                    raise ValueError("default_issue_requires_main_run")
                _text(issue['category'], 64)
                self._issue(conn, goal_id, issue)

    @staticmethod
    def _issue(conn, goal_id: str, issue: dict) -> None:
        phase_id = conn.execute("SELECT phase_id FROM companion_goals WHERE goal_id=?", (goal_id,)).fetchone()[0]
        issue_id = _signature(phase_id + issue["title"])
        prior = conn.execute("SELECT evidence_json FROM companion_goal_issues WHERE issue_id=?", (issue_id,)).fetchone()
        refs = sorted(set(issue["evidence_ids"]) | set(json.loads(prior[0]) if prior else []))[-32:]
        rationale = _text(issue["rationale"])
        if issue.get("expected_improvement"):
            rationale += "\n预期改善：" + _text(issue["expected_improvement"])
        conn.execute("INSERT INTO companion_goal_issues(issue_id,goal_id,title,category,rationale,evidence_json,verification,created_at,phase_id) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(issue_id) DO UPDATE SET "
                     "category=excluded.category,rationale=excluded.rationale,evidence_json=excluded.evidence_json,"
                     "verification=excluded.verification",
                     (issue_id, goal_id, _text(issue["title"]), issue["category"], rationale,
                      json.dumps(refs), _text(issue["verification"]), time.time(), phase_id))

    def add_plan(self, goal_id: str, version: int, steps: list[dict], issues: list[dict], reason: str,
                 evidence_ids: set[str], replace_node_id: str | None = None, *,
                 procedure_id: str | None = None, retire_node_ids: tuple = (), revalidate_node_ids: tuple = ()) -> list[dict]:
        if not (0 if procedure_id else 1) <= len(steps) <= 8:
            raise ValueError("invalid_plan_size")
        goal = self.goal(goal_id)
        if goal["version"] != version or goal["status"] != "active":
            raise ValueError("goal_version_conflict")
        if goal["source"] == "default" and not issues and (not procedure_id or steps):
            raise ValueError("default_plan_requires_observed_issue")
        now = time.time()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT version,status FROM companion_goals WHERE goal_id=?", (goal_id,)).fetchone()
            if tuple(current) != (version, "active"):
                raise ValueError("goal_version_conflict")
            existing = {n["node_id"]: n for n in self.nodes(goal_id)}
            retired = set(retire_node_ids)
            revalidated = set(revalidate_node_ids)
            if procedure_id:
                current_method = conn.execute('SELECT procedure_id FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? ORDER BY revision DESC LIMIT 1',
                                              (goal_id, goal['phase_id'])).fetchone()
                if current_method is None or current_method[0] != procedure_id:
                    raise ValueError('goal_procedure_changed')
                if retired & revalidated or not (retired | revalidated) <= set(existing):
                    raise ValueError('plan_review_node_invalid')
                for nid in retired | revalidated:
                    node = existing[nid]
                    if (nid in revalidated and node['status'] != 'completed') or (nid in retired and node['status'] in {'completed', 'cancelled'}):
                        raise ValueError('plan_review_node_state_invalid')
                    if node['task_id']:
                        task = conn.execute('SELECT status FROM companion_tasks WHERE task_id=?', (node['task_id'],)).fetchone()
                        if task and task[0] in {'queued', 'running', 'pausing', 'paused', 'interrupted', 'awaiting_auth'}:
                            raise ValueError('plan_review_task_not_settled')
                    status = 'evaluating' if nid in revalidated else 'cancelled'
                    conn.execute('UPDATE companion_goal_nodes SET status=?,reason=?,next_wake_at=NULL,updated_at=? WHERE node_id=?',
                                 (status, _text(reason), now, nid))
                    node['status'] = status
            elif retired or revalidated:
                raise ValueError('plan_review_procedure_required')
            if replace_node_id and replace_node_id not in existing:
                raise ValueError("replacement_node_invalid")
            original_ids = set(existing)
            active_count = sum(n["status"] not in {"completed", "cancelled"} and n["node_id"] != replace_node_id for n in existing.values())
            for issue in issues:
                refs = issue.get("evidence_ids") or []
                if not refs or not set(refs) <= evidence_ids:
                    raise ValueError("issue_evidence_invalid")
                if goal["source"] == "default" and not all(ref.startswith("main-run:") for ref in refs):
                    raise ValueError("default_issue_requires_main_run")
                category = issue.get("category")
                _text(category, 64)
                if goal["source"] == "default" and category != "system":
                    raise ValueError("default_issue_not_system_defect")
                self._issue(conn, goal_id, issue)
            aliases: dict[str, str] = {}
            for step in steps:
                access_mode = step.get('access_mode', 'exclusive')
                if access_mode not in {'read_only', 'exclusive'}:
                    raise ValueError('invalid_task_access_mode')
                executor = step.get('executor', 'a')
                executor_reason = step.get('executor_reason', '')
                if executor not in {'a', 'b'} or not isinstance(executor_reason, str) or len(executor_reason) > 1000:
                    raise ValueError('invalid_node_executor')
                key = step["key"]
                if key in aliases or key in existing:
                    raise ValueError("duplicate_plan_key")
                refs = step.get("evidence_ids") or []
                if goal["project_id"] and step.get("project_id") and step["project_id"] != goal["project_id"]:
                    raise ValueError("goal_project_scope_mismatch")
                if not set(refs) <= evidence_ids:
                    raise ValueError("plan_evidence_invalid")
                parent = step.get("parent_id")
                parent = aliases.get(parent, parent)
                dependencies = [aliases.get(dep, dep) for dep in step.get("depends_on", [])]
                if parent in retired or any(dep in retired for dep in dependencies):
                    raise ValueError('plan_review_dependency_retired')
                if (parent and parent not in existing) or any(dep not in existing for dep in dependencies):
                    raise ValueError("plan_dependency_invalid")
                depth = existing[parent]["depth"] + 1 if parent else 1
                if depth > 3:
                    raise ValueError("plan_depth_limit")
                # signature 是节点在**本相位本轮工作**内的身份，含 phase_id 与
                # work_round，所以重排后重建的同类节点会拿到新 signature、attempts
                # 从 0 开始。这是对的（它确实是新节点），但会导致「同一方案反复
                # 失败」看不见：真实库有三个节点 1/2/2 次失败，原因都是同一对
                # 「goal_phase_inactive 中断 + goal_project_write_busy 拒绝」。
                #
                # lineage 是**方案指纹**：只由目标 + 标题 + 成功信号决定，不含
                # phase_id / work_round / version。同一方案无论被重排多少次都落在
                # 同一条 lineage 上，历史失败次数可以跨重排累加，B 才有机会看到
                # 「这条路已经试过 N 次」而不是第三次仍以为是第一次。
                signature = _signature(goal["phase_id"] + str(goal['work_round']) + step["title"] + step["success_signal"])
                lineage = _lineage(step["title"], step["success_signal"])
                carried = _carried_failures(conn, goal_id, lineage)
                duplicate = next((n for n in existing.values() if n["signature"] == signature and n["status"] != "cancelled"), None)
                if duplicate:
                    aliases[key] = duplicate["node_id"]
                    continue
                if active_count >= 16:
                    raise ValueError("active_branch_limit")
                active_count += 1
                # A cancelled plan may be recreated after a user content revision.
                signature = _signature(signature + str(version)) if any(n["signature"] == signature for n in existing.values()) else signature
                node_id = str(uuid.uuid4())
                conn.execute("INSERT INTO companion_goal_nodes(node_id,goal_id,goal_version,parent_id,depth,"
                             "title,success_signal,project_id,dependencies_json,evidence_json,signature,created_at,updated_at,phase_id,work_round,executor,executor_reason,access_mode,lineage,attempts) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (node_id, goal_id, version, parent, depth, _text(step["title"]),
                              _text(step["success_signal"]), step.get("project_id") or goal["project_id"],
                              json.dumps(dependencies), json.dumps(refs), signature, now, now, goal["phase_id"], goal['work_round'], executor, executor_reason, access_mode, lineage, carried))
                aliases[key] = node_id
                existing[node_id] = {"node_id": node_id, "depth": depth, "signature": signature, "status": "ready"}
            replacements_of = retired | ({replace_node_id} if replace_node_id else set())
            if replacements_of:
                replacements = set(aliases.values()) - {replace_node_id}
                for row in conn.execute("SELECT node_id,dependencies_json FROM companion_goal_nodes WHERE goal_id=? AND phase_id=?", (goal_id, goal["phase_id"])).fetchall():
                    deps = set(json.loads(row["dependencies_json"]))
                    if deps & replacements_of:
                        deps -= replacements_of
                        if row["node_id"] in original_ids:
                            deps.update(replacements)
                        conn.execute("UPDATE companion_goal_nodes SET dependencies_json=? WHERE node_id=?",
                                     (json.dumps(sorted(deps)), row["node_id"]))
                graph = {r["node_id"]: json.loads(r["dependencies_json"]) for r in conn.execute(
                    "SELECT node_id,dependencies_json FROM companion_goal_nodes WHERE goal_id=? AND phase_id=?", (goal_id, goal["phase_id"]))}
                visited, visiting = set(), set()
                def visit(key):
                    if key in visiting:
                        raise ValueError("plan_dependency_cycle")
                    if key in visited:
                        return
                    visiting.add(key)
                    for dep in graph[key]:
                        visit(dep)
                    visiting.remove(key); visited.add(key)
                for key in graph:
                    visit(key)
            conn.execute("UPDATE companion_goals SET stage='execute',reason=?,updated_at=? WHERE goal_id=?",
                         (_text(reason), now, goal_id))
            self.event(conn, goal_id, "planned", {"nodes": list(aliases.values()), "reason": reason})
            if procedure_id:
                conn.execute('UPDATE companion_goal_procedures SET plan_reviewed_at=? WHERE procedure_id=?', (now, procedure_id))
                self.event(conn, goal_id, 'procedure_plan_reviewed', {'procedure_id': procedure_id,
                    'retired': sorted(retired), 'revalidated': sorted(revalidated), 'nodes': list(aliases.values())})
        return self.nodes(goal_id)

    def due_goals(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM companion_goals WHERE status='active' AND "
                                "(next_wake_at IS NULL OR next_wake_at<=?) "
                                "ORDER BY source='default',priority DESC,last_scheduled_at,created_at",
                                (time.time(),)).fetchall()
        return [dict(row) for row in rows]

    def ready_node(self, goal_id: str, *, _conn=None) -> dict | None:
        return next(iter(self.ready_nodes(goal_id, _conn=_conn)), None)

    def ready_nodes(self, goal_id: str, *, _conn=None) -> list[dict]:
        """B reviews one branch per turn; independent A workers may overlap."""
        from tlb_agent.core.companion_capacity import goal_capacity, resource_conflict
        with (nullcontext(_conn) if _conn is not None else self.connect()) as conn:
            nodes = self.nodes(goal_id, _conn=conn)
            slots = goal_capacity(conn, goal_id)['dispatch_slots']
            active = [dict(r) for r in conn.execute("SELECT project_id,access_mode FROM companion_tasks "
                "WHERE status IN ('queued','running','pausing','awaiting_auth')")] if conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='companion_tasks'").fetchone() else []
            active += [dict(r) for r in conn.execute("SELECT n.project_id,n.access_mode FROM companion_goal_nodes n "
                "JOIN companion_goals g ON g.goal_id=n.goal_id WHERE n.status='running' AND n.task_id IS NULL "
                "AND n.phase_id=g.phase_id AND n.work_round=g.work_round AND g.status='active'")]
        done = {n["node_id"] for n in nodes if n["status"] == "completed"}
        ready = []
        for node in nodes:
            if not set(node['dependencies']) <= done:
                continue
            if not node['task_id'] and node.get('executor', 'a') == 'a' and slots == 0:
                continue
            if not node['task_id'] and any(resource_conflict(node, task) for task in active):
                continue
            if node["status"] in {"ready", "evaluating"} and set(node["dependencies"]) <= done:
                ready.append(node)
            if node["status"] == "waiting" and node["next_wake_at"] and node["next_wake_at"] <= time.time():
                ready.append(node)
        return sorted(ready, key=lambda n: n['status'] != 'evaluating')

    def rank_ready(self, goals: list[dict]) -> list[dict]:
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            return scheduling.rank(conn, 'b', [{**g, 'schedule_bucket': g['goal_id'],
                'schedule_source': g['source'], 'schedule_priority': g['priority']} for g in goals])

    def begin(self, goal_id: str, version: int, node_id: str | None, run_id: str | None = None,
              scheduling_reason: str | None = None, review_only: bool = False) -> dict:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("UPDATE companion_goals SET cycle_no=cycle_no+1,last_scheduled_at=?,updated_at=?,"
                            "last_run_id=COALESCE(?,last_run_id),stage='running' "
                            "WHERE goal_id=? AND status='active' AND version=?",
                            (time.time(), time.time(), run_id, goal_id, version)).rowcount != 1:
                raise ValueError("goal_version_conflict")
            if node_id and not review_only:
                if conn.execute("UPDATE companion_goal_nodes SET status='running',updated_at=? WHERE node_id=? "
                                "AND goal_id=? AND status IN ('ready','evaluating','waiting')",
                                (time.time(), node_id, goal_id)).rowcount != 1:
                    raise ValueError("node_not_ready")
            phase_id = conn.execute("SELECT phase_id FROM companion_goals WHERE goal_id=?", (goal_id,)).fetchone()[0]
            if run_id:
                conn.execute("INSERT OR IGNORE INTO companion_goal_runs VALUES (?,?,?,?)", (run_id, goal_id, phase_id, node_id))
                goal = conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (goal_id,)).fetchone()
                scheduling.admit(conn, 'b', {'schedule_bucket': goal_id, 'schedule_source': goal['source'],
                    'schedule_priority': goal['priority'], 'schedule_reason': scheduling_reason or '直接接纳执行'},
                    run_id, phase_id=phase_id, run_id=run_id)
            self.event(conn, goal_id, "cycle_started", {"node_id": node_id, "phase_id": phase_id})
        return self.goal(goal_id)

    def note_pending_run(self, goal_id: str, version: int, run_id: str) -> bool:
        """Record an admitted run before it starts executing.

        The scheduler submits a cognitive cycle and returns immediately, so the
        goal must already carry its in-flight run id — otherwise the next tick
        would admit a second cycle for the same goal while the first is queued.
        Returns False when the goal already carries a different in-flight run.
        """
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT inflight_run_id FROM companion_goals WHERE goal_id=? AND version=?",
                               (goal_id, version)).fetchone()
            if row is None:
                return False
            current = row["inflight_run_id"]
            if current and current != run_id:
                return False
            if current == run_id:
                return True
            return conn.execute("UPDATE companion_goals SET inflight_run_id=?, updated_at=? "
                                "WHERE goal_id=? AND version=? AND (inflight_run_id IS NULL OR inflight_run_id=?)",
                                (run_id, time.time(), goal_id, version, run_id)).rowcount == 1

    def clear_pending_run(self, goal_id: str, run_id: str | None = None) -> bool:
        """Release the in-flight marker once the run reached a terminal status."""
        with self.connect() as conn:
            sql = "UPDATE companion_goals SET inflight_run_id=NULL, updated_at=? WHERE goal_id=? AND inflight_run_id IS NOT NULL"
            args: list = [time.time(), goal_id]
            if run_id:
                sql += " AND inflight_run_id=?"
                args.append(run_id)
            return conn.execute(sql, args).rowcount == 1

    def goal_rows(self) -> list[dict]:
        """只取目标行，不装配 nodes。

        ``snapshot()`` 会为每个目标装配节点，任一目标的节点表异常就让整份快照失败。
        收尾循环必须能逐个目标容错，所以这里只取行，节点由各目标自己去查。
        """
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM companion_goals ORDER BY source='default',priority DESC,created_at")]

    def goals_with_pending_run(self) -> list[dict]:
        """Active goals still pointing at a run; used to settle runs the tick did not await."""
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM companion_goals WHERE inflight_run_id IS NOT NULL AND status='active'")]

    def active_goals(self) -> list[dict]:
        """Every active goal regardless of due time; read-only projections need all of them."""
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM companion_goals WHERE status='active' ORDER BY priority DESC, created_at")]

    def defer(self, goal_id: str, reason: str, *, delay: float | None = None,
              observation_seq: int | None = None, stage: str = "wait", phase_id: str | None = None, _conn=None) -> None:
        with (nullcontext(_conn) if _conn is not None else self.connect()) as conn:
            conn.execute("UPDATE companion_goals SET stage=?,reason=?,next_wake_at=?,"
                         "observation_seq=COALESCE(?,observation_seq),updated_at=? WHERE goal_id=? AND (? IS NULL OR phase_id=?)",
                         (stage, reason[:4000], time.time() + delay if delay is not None else None,
                          observation_seq, time.time(), goal_id, phase_id, phase_id))

    def finish_node(self, node_id: str, kind: str, reason: str, refs: list[str], *, run_id: str | None = None,
                    delay: float | None = None, failure: bool = False, procedure_id: str | None = None, _conn=None) -> None:
        if kind not in {"ready", "waiting", "awaiting_decision", "evaluating", "completed", "cancelled"}:
            raise ValueError("invalid_node_outcome")
        with (nullcontext(_conn) if _conn is not None else self.connect()) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            node = conn.execute("SELECT * FROM companion_goal_nodes WHERE node_id=?", (node_id,)).fetchone()
            if node is None:
                raise ValueError("node_not_found")
            # User edits win over a model response from the old contract.
            current = conn.execute("SELECT phase_id,status,work_round FROM companion_goals WHERE goal_id=?", (node["goal_id"],)).fetchone()
            if node["status"] == "cancelled" or current["phase_id"] != node["phase_id"] or current["status"] in {"ended", "completed"} \
                    or current['work_round'] != node['work_round']:
                return
            conn.execute("UPDATE companion_goal_nodes SET status=?,reason=?,evidence_json=?,"
                         "attempts=attempts+?,next_wake_at=?,updated_at=? WHERE node_id=?",
                         (kind, reason[:4000], json.dumps(refs), int(failure),
                          time.time() + delay if delay is not None else None, time.time(), node_id))
            conn.execute("INSERT INTO companion_goal_evaluations(goal_id,node_id,kind,reason,evidence_json,run_id,"
                         "created_at,phase_id,procedure_id) VALUES (?,?,?,?,?,?,?,?,?)",
                         (node["goal_id"], node_id, kind, reason[:4000], json.dumps(refs), run_id, time.time(), node["phase_id"], procedure_id))

    def link_task(self, goal: dict, node_id: str, task_id: str, *, _conn=None) -> None:
        from contextlib import nullcontext
        with (nullcontext(_conn) if _conn is not None else self.connect()) as conn:
            procedure = conn.execute('SELECT procedure_id FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
                                     'ORDER BY revision DESC LIMIT 1', (goal['goal_id'], goal['phase_id'])).fetchone()
            conn.execute("INSERT OR IGNORE INTO companion_goal_task_links(task_id,goal_id,node_id,goal_version,created_at,phase_id,procedure_id) VALUES (?,?,?,?,?,?,?)",
                         (task_id, goal["goal_id"], node_id, goal["version"], time.time(), goal["phase_id"], procedure[0] if procedure else None))
            conn.execute("UPDATE companion_goal_nodes SET task_id=?,executor='a',reason='等待 A 执行和 B 验收',updated_at=? "
                         "WHERE node_id=? AND status='running'", (task_id, time.time(), node_id))

    def task_link(self, task_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM companion_goal_task_links WHERE task_id=?", (task_id,)).fetchone()
        return dict(row) if row else None

    def task_is_current(self, task_id: str) -> bool:
        link = self.task_link(task_id)
        if link is None:
            return True
        goal = self.goal(link["goal_id"])
        with self.connect() as conn:
            node = conn.execute('SELECT work_round FROM companion_goal_nodes WHERE node_id=?', (link['node_id'],)).fetchone()
        return goal["phase_id"] == link["phase_id"] and goal["status"] not in {"completed", "ended"} \
            and node is not None and node[0] == goal['work_round']

    def archive_completed(self, goal_id: str) -> None:
        with self.connect() as conn:
            phases.archive(conn, self.goal(goal_id)["phase_id"], "目标已验收")

    def recover(self) -> None:
        with self.connect() as conn:
            scheduling.recover(conn, 'b')
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_tasks'").fetchone():
                # An interrupted publication may leave a grant/task without its
                # matching node link or durable B instruction. Never execute it.
                conn.execute("UPDATE companion_tasks SET status='blocked' WHERE status='queued' AND task_id IN "
                             "(SELECT t.task_id FROM companion_tasks t JOIN companion_task_origins o ON o.task_id=t.task_id "
                             "WHERE o.goal_source!='' AND (NOT EXISTS(SELECT 1 FROM companion_goal_task_links l WHERE l.task_id=t.task_id) "
                             "OR NOT EXISTS(SELECT 1 FROM companion_messages m WHERE m.task_id=t.task_id AND m.sender='agent_b')))" )
            # Reconciliation checks the durable A/run ledger before taking action.
            conn.execute("UPDATE companion_goal_nodes SET status='evaluating',reason='进程重启，先核对已有工具结果',"
                         "updated_at=? WHERE status='running' AND task_id IS NULL", (time.time(),))
            conn.execute("UPDATE companion_goals SET stage='reconcile',reason='上轮中断，先对账已有工具结果',"
                         "next_wake_at=NULL,updated_at=? WHERE stage='running'", (time.time(),))

    def snapshot(self) -> dict:
        with self.connect() as conn:
            from tlb_agent.core.companion_goal_conversations import ensure_mappings
            ensure_mappings(conn)
            goals = [dict(r) for r in conn.execute("SELECT * FROM companion_goals ORDER BY source='default',"
                                                  "priority DESC,created_at")]
            evaluations = [dict(r) for r in conn.execute("SELECT * FROM companion_goal_evaluations ORDER BY seq DESC LIMIT 50")]
            issues = [dict(r) for r in conn.execute("SELECT * FROM companion_goal_issues ORDER BY created_at DESC LIMIT 50")]
            observations = conn.execute("SELECT COUNT(*) FROM companion_goal_observations").fetchone()[0]
            schedule = scheduling.snapshot(conn)
            from tlb_agent.core.companion_capacity import settings, goal_capacity
            capacity_settings = settings(conn)
            capacities = {g['goal_id']: goal_capacity(conn, g['goal_id']) for g in goals}
            queue = {"running": 0, "queued": 0}
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_tasks'").fetchone():
                queue["running"] = conn.execute("SELECT COUNT(*) FROM companion_tasks WHERE status IN ('running','pausing','awaiting_auth')").fetchone()[0]
                queue["queued"] = conn.execute("SELECT COUNT(*) FROM companion_tasks WHERE status='queued'").fetchone()[0]
        for goal in goals:
            goal['a_capacity'] = capacities[goal['goal_id']]
            with self.connect() as conn:
                row = conn.execute('SELECT conversation_id FROM companion_goal_conversations WHERE goal_id=?', (goal['goal_id'],)).fetchone()
            goal['conversation_id'] = row[0] if row else None
            goal["nodes"] = self.nodes(goal["goal_id"])
            with self.connect() as conn:
                goal["phase_history"] = [{**dict(row), "snapshot": json.loads(row["snapshot_json"])} for row in conn.execute(
                    "SELECT * FROM companion_goal_phases WHERE goal_id=? AND status='archived' ORDER BY revision DESC LIMIT 20", (goal["goal_id"],))]
                for phase in goal["phase_history"]:
                    phase.pop("snapshot_json", None)
        current_phases = {g["phase_id"] for g in goals}
        evaluations = [e for e in evaluations if e["phase_id"] in current_phases]
        issues = [i for i in issues if i["phase_id"] in current_phases]
        for issue in issues:
            issue["evidence_refs"] = json.loads(issue["evidence_json"])
        return {"goals": goals, "evaluations": evaluations, "issues": issues,
                "observation_count": observations, "a_concurrency_limit": capacity_settings['max_parallel_a_per_goal'],
                "a_concurrency_scope": 'per_goal', "queue": queue, "scheduling": schedule,
                "revision": _signature(json.dumps([goals, evaluations, issues, observations, queue, schedule, capacity_settings], sort_keys=True))}
