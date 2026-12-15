"""Independent task watches and a bounded, acknowledged observation UI mailbox."""
from __future__ import annotations

import sqlite3
import time
import uuid
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class WatchTask(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str = Field(default="", max_length=128)
    minutes: int = Field(default=120, ge=1, le=1440)


class StartObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: Literal["window", "display", "camera"] = "window"
    minutes: Literal[5, 30, 120] = 30
    condition: str = Field(default="", max_length=300)


class MonitorReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    monitor_id: str = Field(default="", max_length=128)


class Monitoring:
    def __init__(self, root: Path):
        self.path = root / "voice-monitors.db"
        root.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS watches
                (id TEXT PRIMARY KEY, run_id TEXT UNIQUE, conversation_id TEXT,
                 expires REAL, state TEXT, text TEXT DEFAULT '', acknowledged INTEGER DEFAULT 0)""")
        self.visual = {"state": "stopped", "source": None, "changes": [], "observed_at": 0}
        self.command = None

    def db(self):
        return sqlite3.connect(self.path)

    def watch(self, args, supervisor):
        if not args["run_id"]:
            return {"ok": True, "state": "select_run", "candidates": [
                {"run_id": run.run_id, "conversation_id": run.conversation_id, "status": run.status}
                for run in supervisor.active_runs()][:32],
                "message": "核对用户所指的会话，再用明确 run_id 订阅，不能随焦点切换目标。"}
        run = supervisor.get_run(args["run_id"])
        if run is None:
            return {"ok": False, "error": "run_not_found"}
        if run.status not in {"queued", "running"}:
            return {"ok": False, "error": "run_already_ended", "status": run.status,
                    "message": "这次运行已经结束，请核对最终结果，不创建新的完成承诺。"}
        with self.db() as db:
            old = db.execute("SELECT id,state FROM watches WHERE run_id=?", (run.run_id,)).fetchone()
            if old:
                return {"ok": True, "monitor_id": old[0], "state": old[1], "run_id": run.run_id}
            identity = "watch-" + str(uuid.uuid4())
            db.execute("INSERT INTO watches(id,run_id,conversation_id,expires,state) VALUES(?,?,?,?,?)",
                       (identity, run.run_id, run.conversation_id, time.time() + args["minutes"] * 60, "watching"))
        return {"ok": True, "monitor_id": identity, "run_id": run.run_id,
                "conversation_id": run.conversation_id, "state": "watching",
                "message": "已绑定这一次运行；完成、失败或取消分别通知。订阅独立于麦克风，重启后可继续核对。"}

    def notices(self, supervisor):
        with self.db() as db:
            rows = db.execute("SELECT id,run_id,expires FROM watches WHERE state='watching'").fetchall()
            for identity, run_id, expiry in rows:
                run = supervisor.get_run(run_id)
                state = run.status if run else "missing"
                if state in {"completed", "failed", "cancelled"}:
                    text = {"completed": "关注的这次任务运行已完成，请查看最终回复和验收结果。",
                            "failed": "关注的这次任务运行失败，请查看错误。",
                            "cancelled": "关注的这次任务运行已取消，未确认开发完成。"}[state]
                elif time.time() >= expiry:
                    state, text = "expired", "任务关注已到期，尚未确认完成。"
                else:
                    continue
                db.execute("UPDATE watches SET state=?,text=? WHERE id=? AND state='watching'", (state, text, identity))
            return [{"notification_id": row[0], "text": row[1], "state": row[2], "run_id": row[3]}
                    for row in db.execute("SELECT id,text,state,run_id FROM watches WHERE acknowledged=0 AND state NOT IN ('watching','stopped') LIMIT 8")]

    def ack(self, identity):
        with self.db() as db:
            db.execute("UPDATE watches SET acknowledged=1 WHERE id=?", (identity,))

    def list(self):
        with self.db() as db:
            watches = [dict(zip(("monitor_id", "run_id", "conversation_id", "state"), row))
                       for row in db.execute("SELECT id,run_id,conversation_id,state FROM watches ORDER BY rowid DESC LIMIT 32")]
        visual = self.visual if time.time() - self.visual["observed_at"] < 10 else {"state": "unavailable"}
        return {"ok": True, "task_watches": watches, "visual": visual, "command": self.command}

    def enqueue(self, action, args):
        if action != "stop" and self.command and self.command["expires"] > time.time():
            return {"ok": False, "error": "observation_request_pending", "request_id": self.command["id"]}
        self.command = {"id": str(uuid.uuid4()), "action": action, **args, "expires": time.time() + 30}
        return {"ok": True, "state": "needs_user" if action == "start" else "pending",
                "request_id": self.command["id"],
                "message": "请求已发送到伙伴观察页。开始仍需选择来源并确认分析范围，尚未开始采集。" if action == "start"
                           else "已请求停止，需查询实际状态确认。"}

    def stop(self, identity):
        if identity:
            with self.db() as db:
                changed = db.execute("UPDATE watches SET state='stopped',acknowledged=1 WHERE id=?", (identity,)).rowcount
            return {"ok": bool(changed), "state": "stopped" if changed else "not_found"}
        return self.enqueue("stop", {})
