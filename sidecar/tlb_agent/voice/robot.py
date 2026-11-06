"""Read-only compatibility for the retired robot-owned executor.

No new robot task can be started here. Existing receipts and notifications stay
readable; upgrading never cancels, resumes or resubmits old work.
"""
from __future__ import annotations

import sqlite3
import time

from tlb_agent.core.chat_run_supervisor import ACTIVE_STATUSES, get_chat_supervisor
from .commentary import COMMENTARY_MAX_AGE_MS, split_commentary
from .models import VoiceError


class RobotRuntime:
    def __init__(self, service, supervisor=None):
        self.service = service
        self.supervisor = supervisor or get_chat_supervisor()
        self.path = service.tool_tasks.journal.parent / "robot.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    owner TEXT NOT NULL, request_id TEXT NOT NULL, run_id TEXT NOT NULL UNIQUE,
                    conversation_id TEXT NOT NULL, objective TEXT NOT NULL, created_at REAL NOT NULL,
                    ack_seq INTEGER NOT NULL DEFAULT 0, seen_seq INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(owner, request_id));
            """)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def owner(req):
        # Reopening the microphone or starting a new history segment reattaches
        # to this robot's execution; main and companion windows stay isolated.
        return req.window_id

    def latest(self, req):
        with self.connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE owner=? ORDER BY created_at DESC LIMIT 1",
                             (self.owner(req),)).fetchone()
        return dict(row) if row else None

    def owned(self, req, run_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE owner=? AND run_id=?", (self.owner(req), run_id)).fetchone()
        if row is None:
            raise VoiceError("robot_task_not_found", "任务不属于当前机器人对话", 404)
        return dict(row)

    def events(self, row, after=0):
        return self.supervisor._store.events_after(row["run_id"], after)

    def status(self, row):
        run = self.supervisor.get_run(row["run_id"])
        events = self.events(row)
        tools = [e for e in events if e.get("type") == "tool_end"]
        auth = next((e for e in reversed(events) if e.get("type") == "auth_required"), None)
        return {"run_id": row["run_id"], "objective": row["objective"],
                "status": run.status if run else "interrupted", "error": run.error if run else None,
                "cancel_requested": bool(run and run.cancel_requested),
                "tool_count": len(tools),
                "recent_tools": [{"name": e.get("name"), "ok": e.get("ok"),
                                  "output": str(e.get("output") or "")[-1200:]} for e in tools[-4:]],
                "pending_auth": auth if run and run.status == "awaiting_auth" else None,
                "public_result": "".join(str(e.get("content") or "") for e in events if e.get("type") == "token")[-6000:]}

    @staticmethod
    def notice_id(row, seq):
        return f"robot:{row['run_id']}:{seq}"

    def notifications(self, req):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM tasks WHERE owner=? ORDER BY created_at DESC LIMIT 20", (self.owner(req),)).fetchall()
        result = []
        for item in rows:
            row = dict(item)
            run = self.supervisor.get_run(row["run_id"])
            if run is None:
                continue
            if run.status == "interrupted" and row["ack_seq"] <= run.last_event_seq:
                result.append({"notification_id": self.notice_id(row, run.last_event_seq + 1)})
                continue
            events = self.events(row, max(row["ack_seq"], row["seen_seq"]))
            candidate = None
            for event in events:
                if event.get("type") in {"done", "error", "cancelled"}:
                    candidate = event
                elif event.get("type") == "auth_required" and run.status == "awaiting_auth":
                    candidate = event
                elif event.get("type") == "commentary" and run.status in ACTIVE_STATUSES:
                    if 0 <= time.time() * 1000 - event.get("created_at_ms", 0) <= COMMENTARY_MAX_AGE_MS:
                        candidate = event
            if candidate:
                result.append({"notification_id": self.notice_id(row, candidate["seq"])})
        return result

    def notification(self, req, identity):
        try:
            prefix, run_id, seq = identity.split(":")
            seq = int(seq)
        except (ValueError, TypeError):
            raise VoiceError("invalid_robot_notification", "无效任务通知") from None
        if prefix != "robot":
            raise VoiceError("invalid_robot_notification", "无效任务通知")
        row = self.owned(req, run_id)
        run = self.supervisor.get_run(run_id)
        if run and run.status == "interrupted" and seq == run.last_event_seq + 1 and seq > row["ack_seq"]:
            return "上次任务因服务重启中断，操作未自动重放。可以先核对进度，再决定如何继续。"
        event = next((e for e in self.events(row, seq - 1) if e["seq"] == seq), None)
        if not event or seq <= row["ack_seq"]:
            raise VoiceError("robot_notification_expired", "任务通知已处理", 409)
        kind = event.get("type")
        state = self.status(row)
        if kind == "auth_required":
            if not state["pending_auth"] or state["pending_auth"].get("request_id") != event.get("request_id"):
                raise VoiceError("robot_notification_expired", "待批动作已变化", 409)
            return "这一步需要你的批准：" + str(event.get("detail") or event.get("name"))[:400] + "。是否允许？"
        if kind == "commentary":
            run = self.supervisor.get_run(run_id)
            if run.status not in ACTIVE_STATUSES or not 0 <= time.time() * 1000 - event.get("created_at_ms", 0) <= COMMENTARY_MAX_AGE_MS:
                raise VoiceError("robot_notification_expired", "进度通知已过时", 409)
            return split_commentary(str(event.get("content") or ""))[0]
        if kind in {"done", "error", "cancelled"}:
            return "我的任务状态是" + state["status"] + "。" + (state["public_result"][-600:] or state["error"] or "请查看执行记录。")
        raise VoiceError("invalid_robot_notification", "不是公开任务通知")

    def ack(self, req, identity):
        try:
            prefix, run_id, raw_seq = identity.split(":")
            seq = int(raw_seq)
        except (ValueError, TypeError):
            raise VoiceError("invalid_robot_notification", "无效任务通知") from None
        if prefix != "robot":
            raise VoiceError("invalid_robot_notification", "无效任务通知")
        row = self.owned(req, run_id)
        if seq <= row["ack_seq"]:
            return  # A lost acknowledgement response must be retryable.
        run = self.supervisor.get_run(run_id)
        event = next((e for e in self.events(row, seq - 1) if e["seq"] == seq), None)
        valid = event and event.get("type") in {"commentary", "done", "error", "cancelled", "auth_required"}
        if not valid and not (run and run.status == "interrupted" and seq == run.last_event_seq + 1):
            raise VoiceError("invalid_robot_notification", "不是公开任务通知")
        with self.connect() as db:
            db.execute("UPDATE tasks SET ack_seq=MAX(ack_seq,?) WHERE run_id=? AND owner=?",
                       (seq, run_id, self.owner(req)))
