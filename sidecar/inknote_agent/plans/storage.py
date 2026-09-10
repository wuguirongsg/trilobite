from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from inknote_agent.plans.models import (
    PlanArtifact,
    PlanCreateRequest,
    PlanListItem,
    PlanRun,
    PlanStep,
    PlanStepStatusUpdate,
)
from inknote_agent.plans.planner import create_initial_plan


class PlanStore:
    _instance: "PlanStore | None" = None

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or self._default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @classmethod
    def get(cls) -> "PlanStore":
        if cls._instance is None:
            cls._instance = PlanStore()
        return cls._instance

    async def create_plan(self, req: PlanCreateRequest) -> PlanRun:
        plan = await create_initial_plan(req)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO plans (
                    id, title, goal, rationale, mode, status, project_id, chapter_id,
                    context_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.id,
                    plan.title,
                    plan.goal,
                    plan.rationale,
                    plan.mode,
                    plan.status,
                    plan.project_id,
                    plan.chapter_id,
                    json.dumps(plan.context_scope, ensure_ascii=False),
                    plan.created_at,
                    plan.updated_at,
                ),
            )
            conn.executemany(
                """
                INSERT INTO plan_steps (
                    plan_id, id, step_index, title, description, status,
                    artifact_refs_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        plan.id,
                        step.id,
                        step.index,
                        step.title,
                        step.description,
                        step.status,
                        json.dumps(step.artifact_refs, ensure_ascii=False),
                        step.created_at,
                        step.updated_at,
                    )
                    for step in plan.steps
                ],
            )
            self._record_event(conn, plan.id, "plan_created", plan.model_dump())
        return plan

    def create_plan_from_steps(
        self,
        *,
        conversation_id: str | None,
        title: str,
        goal: str,
        rationale: str,
        mode: str,
        steps: list[dict[str, str]],
        project_id: str | None = None,
        chapter_id: str | None = None,
        context_scope: dict | None = None,
    ) -> PlanRun:
        """由 Agent 在对话中自主决定步骤后直接建计划，不经过 planner.py 的强制模板 LLM 调用。"""
        now = int(time.time() * 1000)
        plan = PlanRun(
            title=title or "未命名计划",
            goal=goal,
            rationale=rationale,
            mode=mode if mode in ("research", "plan", "write", "review", "mixed") else "mixed",
            status="ready",
            conversation_id=conversation_id,
            project_id=project_id,
            chapter_id=chapter_id,
            context_scope=context_scope or {},
            steps=[
                PlanStep(
                    index=i + 1,
                    title=s.get("title", f"步骤 {i + 1}"),
                    description=s.get("description", ""),
                    created_at=now,
                    updated_at=now,
                )
                for i, s in enumerate(steps[:8])
            ],
            created_at=now,
            updated_at=now,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO plans (
                    id, title, goal, rationale, mode, status, project_id, chapter_id,
                    conversation_id, context_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.id,
                    plan.title,
                    plan.goal,
                    plan.rationale,
                    plan.mode,
                    plan.status,
                    plan.project_id,
                    plan.chapter_id,
                    plan.conversation_id,
                    json.dumps(plan.context_scope, ensure_ascii=False),
                    plan.created_at,
                    plan.updated_at,
                ),
            )
            conn.executemany(
                """
                INSERT INTO plan_steps (
                    plan_id, id, step_index, title, description, status,
                    artifact_refs_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        plan.id,
                        step.id,
                        step.index,
                        step.title,
                        step.description,
                        step.status,
                        json.dumps(step.artifact_refs, ensure_ascii=False),
                        step.created_at,
                        step.updated_at,
                    )
                    for step in plan.steps
                ],
            )
            self._record_event(conn, plan.id, "plan_created", plan.model_dump())
        return plan

    def replace_steps(
        self,
        plan_id: str,
        steps: list[dict[str, str]],
        *,
        title: str | None = None,
        rationale: str | None = None,
    ) -> PlanRun | None:
        """整体替换计划的步骤列表（Agent 自主判断如何调整），可选顺带更新标题/规划思路。"""
        now = int(time.time() * 1000)
        with self._connect() as conn:
            plan_row = conn.execute("SELECT id, status FROM plans WHERE id = ?", (plan_id,)).fetchone()
            if plan_row is None:
                return None
            conn.execute("DELETE FROM plan_steps WHERE plan_id = ?", (plan_id,))
            conn.executemany(
                """
                INSERT INTO plan_steps (
                    plan_id, id, step_index, title, description, status,
                    artifact_refs_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        plan_id,
                        s.get("id") or str(uuid.uuid4()),
                        i + 1,
                        s.get("title", f"步骤 {i + 1}"),
                        s.get("description", ""),
                        s.get("status", "pending"),
                        "[]",
                        now,
                        now,
                    )
                    for i, s in enumerate(steps[:8])
                ],
            )
            sets = ["updated_at = ?"]
            params: list[Any] = [now]
            if title:
                sets.append("title = ?")
                params.append(title)
            if rationale:
                sets.append("rationale = ?")
                params.append(rationale)
            if plan_row["status"] not in ("cancelled", "completed"):
                sets.append("status = 'ready'")
            params.append(plan_id)
            conn.execute(f"UPDATE plans SET {', '.join(sets)} WHERE id = ?", params)
            self._record_event(conn, plan_id, "plan_steps_replaced", {"step_count": len(steps)})
        return self.get_plan(plan_id)

    def list_plans_by_conversation(self, conversation_id: str, limit: int = 5) -> list[PlanRun]:
        """查找同一对话内已创建的计划（供 Agent 判断"是否已有计划"/"用户指的是哪一个"）。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id FROM plans
                WHERE conversation_id = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (conversation_id, limit),
            ).fetchall()
        return [plan for row in rows if (plan := self.get_plan(row["id"])) is not None]

    def list_plans(self, limit: int = 50) -> list[PlanListItem]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, goal, rationale, mode, status, project_id, chapter_id, created_at, updated_at
                FROM plans
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [PlanListItem(**dict(row)) for row in rows]

    def get_plan(self, plan_id: str) -> PlanRun | None:
        with self._connect() as conn:
            plan_row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
            if plan_row is None:
                return None
            step_rows = conn.execute(
                "SELECT * FROM plan_steps WHERE plan_id = ? ORDER BY step_index ASC",
                (plan_id,),
            ).fetchall()
            artifact_rows = conn.execute(
                "SELECT * FROM plan_artifacts WHERE plan_id = ? ORDER BY created_at ASC",
                (plan_id,),
            ).fetchall()
        return self._hydrate_plan(plan_row, step_rows, artifact_rows)

    def update_step_status(self, plan_id: str, step_id: str, req: PlanStepStatusUpdate) -> PlanRun | None:
        now = int(time.time() * 1000)
        with self._connect() as conn:
            result = conn.execute(
                """
                UPDATE plan_steps
                SET status = ?, updated_at = ?
                WHERE plan_id = ? AND id = ?
                """,
                (req.status, now, plan_id, step_id),
            )
            if result.rowcount == 0:
                return None
            conn.execute("UPDATE plans SET updated_at = ? WHERE id = ?", (now, plan_id))
            self._record_event(conn, plan_id, "step_status_updated", {"step_id": step_id, "status": req.status})
        return self.get_plan(plan_id)

    def get_step(self, plan_id: str, step_id: str) -> PlanStep | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM plan_steps WHERE plan_id = ? AND id = ?",
                (plan_id, step_id),
            ).fetchone()
        if row is None:
            return None
        return PlanStep(
            id=row["id"],
            index=row["step_index"],
            title=row["title"],
            description=row["description"],
            status=row["status"],
            artifact_refs=self._json(row["artifact_refs_json"], []),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def mark_step_status(self, plan_id: str, step_id: str, status: str, payload: dict[str, Any] | None = None) -> None:
        now = int(time.time() * 1000)
        with self._connect() as conn:
            result = conn.execute(
                """
                UPDATE plan_steps
                SET status = ?, updated_at = ?
                WHERE plan_id = ? AND id = ?
                """,
                (status, now, plan_id, step_id),
            )
            if result.rowcount == 0:
                raise ValueError("plan step not found")
            conn.execute("UPDATE plans SET updated_at = ? WHERE id = ?", (now, plan_id))
            step_rows = conn.execute(
                "SELECT status FROM plan_steps WHERE plan_id = ?",
                (plan_id,),
            ).fetchall()
            if step_rows and all(row["status"] in ("completed", "cancelled") for row in step_rows):
                conn.execute(
                    "UPDATE plans SET status = 'completed', updated_at = ? WHERE id = ?",
                    (now, plan_id),
                )
            event_payload = {"step_id": step_id, "status": status}
            if payload:
                event_payload.update(payload)
            self._record_event(conn, plan_id, "step_status_updated", event_payload)

    def start_plan(self, plan_id: str) -> PlanRun | None:
        plan = self.get_plan(plan_id)
        if plan is None:
            return None
        if plan.status == "running":
            return plan
        if plan.status != "ready":
            return None
        now = int(time.time() * 1000)
        with self._connect() as conn:
            conn.execute(
                "UPDATE plans SET status = 'running', updated_at = ? WHERE id = ?",
                (now, plan_id),
            )
            self._record_event(conn, plan_id, "plan_started", {})
        return self.get_plan(plan_id)

    def has_running_plan(self, conversation_id: str) -> bool:
        """独立查询而非复用受 limit 约束的 list_plans_by_conversation，避免旧计划挤出 running 计划。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM plans WHERE conversation_id = ? AND status = 'running' LIMIT 1",
                (conversation_id,),
            ).fetchone()
        return row is not None

    def cancel_plan(self, plan_id: str) -> PlanRun | None:
        """将计划标记为已取消：用户否决计划或改回普通对话时调用，不删除已有步骤/产物。"""
        now = int(time.time() * 1000)
        with self._connect() as conn:
            result = conn.execute(
                "UPDATE plans SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (now, plan_id),
            )
            if result.rowcount == 0:
                return None
            self._record_event(conn, plan_id, "plan_cancelled", {})
        return self.get_plan(plan_id)

    def add_artifact(
        self,
        plan_id: str,
        step_id: str,
        *,
        kind: str,
        title: str,
        content: dict[str, Any],
    ) -> PlanArtifact:
        now = int(time.time() * 1000)
        artifact = PlanArtifact(kind=kind, title=title, content=content, created_at=now)
        with self._connect() as conn:
            step_row = conn.execute(
                "SELECT artifact_refs_json FROM plan_steps WHERE plan_id = ? AND id = ?",
                (plan_id, step_id),
            ).fetchone()
            if step_row is None:
                raise ValueError("plan step not found")
            refs = self._json(step_row["artifact_refs_json"], [])
            refs.append(artifact.id)
            conn.execute(
                """
                INSERT INTO plan_artifacts (plan_id, id, kind, title, content_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    artifact.id,
                    artifact.kind,
                    artifact.title,
                    json.dumps(artifact.content, ensure_ascii=False),
                    artifact.created_at,
                ),
            )
            conn.execute(
                """
                UPDATE plan_steps
                SET artifact_refs_json = ?, updated_at = ?
                WHERE plan_id = ? AND id = ?
                """,
                (json.dumps(refs, ensure_ascii=False), now, plan_id, step_id),
            )
            conn.execute("UPDATE plans SET updated_at = ? WHERE id = ?", (now, plan_id))
            self._record_event(
                conn,
                plan_id,
                "artifact_created",
                {"step_id": step_id, "artifact_id": artifact.id, "kind": artifact.kind, "title": artifact.title},
            )
        return artifact

    def record_event(self, plan_id: str, event_type: str, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            self._record_event(conn, plan_id, event_type, payload)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    rationale TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    project_id TEXT,
                    chapter_id TEXT,
                    conversation_id TEXT,
                    context_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS plan_steps (
                    plan_id TEXT NOT NULL,
                    id TEXT NOT NULL,
                    step_index INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    artifact_refs_json TEXT NOT NULL DEFAULT '[]',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (plan_id, id),
                    FOREIGN KEY (plan_id) REFERENCES plans(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS plan_artifacts (
                    plan_id TEXT NOT NULL,
                    id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    PRIMARY KEY (plan_id, id),
                    FOREIGN KEY (plan_id) REFERENCES plans(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS plan_events (
                    plan_id TEXT NOT NULL,
                    id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY (plan_id) REFERENCES plans(id) ON DELETE CASCADE
                );
                """
            )
            # 迁移：为旧数据库补 rationale / conversation_id 列
            try:
                conn.execute("ALTER TABLE plans ADD COLUMN rationale TEXT NOT NULL DEFAULT ''")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE plans ADD COLUMN conversation_id TEXT")
            except Exception:
                pass
            conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_plans_updated_at ON plans(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_plan_steps_plan_index ON plan_steps(plan_id, step_index);
                CREATE INDEX IF NOT EXISTS idx_plan_events_plan_created ON plan_events(plan_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_plans_conversation_id ON plans(conversation_id);
                """
            )

    def _hydrate_plan(
        self,
        plan_row: sqlite3.Row,
        step_rows: list[sqlite3.Row],
        artifact_rows: list[sqlite3.Row],
    ) -> PlanRun:
        return PlanRun(
            id=plan_row["id"],
            title=plan_row["title"],
            goal=plan_row["goal"],
            rationale=plan_row["rationale"] or "",
            mode=plan_row["mode"],
            status=plan_row["status"],
            project_id=plan_row["project_id"],
            chapter_id=plan_row["chapter_id"],
            conversation_id=plan_row["conversation_id"] if "conversation_id" in plan_row.keys() else None,
            context_scope=self._json(plan_row["context_json"], {}),
            steps=[
                {
                    "id": row["id"],
                    "index": row["step_index"],
                    "title": row["title"],
                    "description": row["description"],
                    "status": row["status"],
                    "artifact_refs": self._json(row["artifact_refs_json"], []),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
                for row in step_rows
            ],
            artifacts=[
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "title": row["title"],
                    "content": self._json(row["content_json"], {}),
                    "created_at": row["created_at"],
                }
                for row in artifact_rows
            ],
            created_at=plan_row["created_at"],
            updated_at=plan_row["updated_at"],
        )

    def _record_event(self, conn: sqlite3.Connection, plan_id: str, event_type: str, payload: dict[str, Any]) -> None:
        now = int(time.time() * 1000)
        conn.execute(
            """
            INSERT INTO plan_events (plan_id, id, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (plan_id, str(uuid.uuid4()), event_type, json.dumps(payload, ensure_ascii=False), now),
        )

    @staticmethod
    def _json(raw: str, fallback: Any) -> Any:
        try:
            return json.loads(raw)
        except Exception:
            return fallback

    @staticmethod
    def _default_db_path() -> Path:
        from inknote_agent.core.paths import scratch_dir

        return scratch_dir() / "plans.db"
