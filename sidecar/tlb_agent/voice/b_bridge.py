"""Durable user→B bridge. No voice transcript, B/A identity or execution loop is shared.

Only explicit delegation/follow-up summaries cross the Host ingress. A submitted
B task outlives query cancellation, microphone closure and sidecar restart.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import time
import uuid

from .models import VoiceError

logger = logging.getLogger(__name__)

B_TOOLS = {"b_delegate", "b_task_status", "b_task_control", "b_followup", "list_projects"}
B_WRITES = {"b_delegate", "b_task_control", "b_followup"}


def identity(*values: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(values, ensure_ascii=False)))


async def owned_host(function, *args):
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        with contextlib.suppress(Exception):
            task.result()
        raise


class VoiceBBridge:
    def __init__(self, path: Path, store=None):
        if not path.is_absolute():
            raise ValueError("voice B journal must be absolute")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self._store = path, store
        # Live subscriptions intentionally never survive a voice session.
        self.subscriptions: dict[str, dict[str, int]] = {}
        self.acked: dict[str, set[str]] = {}
        with self.connect() as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS delegations (
                handle TEXT PRIMARY KEY, conversation_id TEXT UNIQUE NOT NULL,
                project_id TEXT, objective TEXT NOT NULL, created_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS operations (
                id TEXT PRIMARY KEY, handle TEXT NOT NULL, fingerprint TEXT NOT NULL,
                status TEXT NOT NULL, result TEXT, created_at REAL NOT NULL);""")

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @property
    def store(self):
        if self._store is None:
            from tlb_agent.core.companion_messages import get_companion_message_store
            self._store = get_companion_message_store()
        return self._store

    def delegation(self, handle):
        with self.connect() as db:
            row = db.execute("SELECT * FROM delegations WHERE handle=?", (handle,)).fetchone()
        if not row:
            raise VoiceError("b_task_unknown", "请先查询并准确选择语音委托，不能猜任务编号", 409)
        return dict(row)

    def public_messages(self, conversation_id):
        with self.store._connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT message_id,seq,content,task_id,task_revision,created_at FROM companion_messages "
                "WHERE conversation_id=? AND channel='user_b' AND sender='agent_b' "
                "AND recipient='user' ORDER BY seq DESC LIMIT 30", (conversation_id,))]

    def subscribe(self, session_id, handle, *, new=False):
        subs = self.subscriptions.setdefault(session_id, {})
        if handle not in subs:
            messages = self.public_messages(self.delegation(handle)["conversation_id"])
            subs[handle] = 0 if new else max((m["seq"] for m in messages), default=0)

    def close(self, session_id):
        self.subscriptions.pop(session_id, None)
        self.acked.pop(session_id, None)

    def reconcile(self, delegation):
        with self.connect() as db:
            pending = db.execute("SELECT id FROM operations WHERE handle=? AND status IN ('submitting','unknown')",
                                 (delegation["handle"],)).fetchall()
            for operation in pending:
                with self.store._connect() as ledger:
                    message = ledger.execute("SELECT message_id FROM companion_messages WHERE conversation_id=? "
                        "AND channel='user_b' AND sender='user' AND idempotency_key=?",
                        (delegation["conversation_id"], operation["id"])).fetchone()
                if message:
                    result = {"ok": True, "handle": delegation["handle"], "operation_id": operation["id"],
                              "status": "accepted", "message_id": message["message_id"], "reconciled": True}
                    db.execute("UPDATE operations SET status='accepted',result=? WHERE id=?",
                               (json.dumps(result), operation["id"]))

    def status(self, handle="", *, offset=0, task_offset=0, reply_offset=0, reply_message_id=""):
        with self.connect() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM delegations "
                    + ("WHERE handle=? " if handle else "") + "ORDER BY created_at DESC LIMIT 4 OFFSET ?",
                    (handle, offset) if handle else (offset,))]
        if handle and not rows:
            self.delegation(handle)
        values = []
        for row in rows[:3]:
            self.reconcile(row)
            tasks = self.store.recent_tasks(row["conversation_id"], limit=50)
            b_run = None
            with self.store._connect() as ledger:
                if ledger.execute("SELECT 1 FROM sqlite_master WHERE name='chat_runs'").fetchone():
                    run = ledger.execute("SELECT run_id,status,cancel_requested FROM chat_runs "
                        "WHERE conversation_id=? AND lane_kind='companion_b' ORDER BY created_at DESC LIMIT 1",
                        (row["conversation_id"],)).fetchone()
                    b_run = dict(run) if run else None
            messages = self.public_messages(row["conversation_id"])
            if reply_message_id:
                messages = [m for m in messages if m["message_id"] == reply_message_id]
                if not messages:
                    raise VoiceError("b_reply_stale", "该公开回复已不在读取窗口，请重新查进度", 409)
            with self.connect() as db:
                ops = [dict(r) for r in db.execute("SELECT id,status FROM operations WHERE handle=? ORDER BY created_at DESC LIMIT 3", (row["handle"],))]
            values.append({"handle": row["handle"], "conversation_id": row["conversation_id"],
                "project_id": row["project_id"], "objective": row["objective"][:120], "b_run": b_run,
                "tasks": [{**{k: t.get(k) for k in ("task_id", "project_id", "binding_version", "revision", "status")},
                           "objective": t["objective"][:100]} for t in tasks[task_offset:task_offset + 3]],
                "next_task_offset": task_offset + 3 if len(tasks) > task_offset + 3 else None,
                "tasks_truncated": len(tasks) >= 50,
                "public_replies": [{**m, "content": m["content"][reply_offset:reply_offset + 350],
                                    "next_reply_offset": reply_offset + 350 if len(m["content"]) > reply_offset + 350 else None,
                                    "truncated": len(m["content"]) > reply_offset + 350} for m in messages[:1]],
                "operations": ops, "observed_at": time.time()})
        return {"delegations": values, "next_offset": offset + 3 if len(rows) > 3 else None,
                "scope": "voice_delegations", "note": "B公开回复才是对用户的报告；A任务完成不等于整个委托已验收。"}

    def events(self, session_id):
        notices = []
        acked = self.acked.setdefault(session_id, set())
        for handle, after_seq in self.subscriptions.get(session_id, {}).items():
            row = self.delegation(handle)
            for message in self.public_messages(row["conversation_id"]):
                if message["seq"] <= after_seq or message["message_id"] in acked:
                    continue
                if time.time() - float(message["created_at"]) > 300:
                    continue
                task_id = message["task_id"]
                if task_id:
                    task = self.store.task_for_conversation(row["conversation_id"], task_id)
                    if task["revision"] != message["task_revision"] or task["status"] in {"paused", "pausing", "interrupted"}:
                        continue
                notices.append({"notification_id": message["message_id"], "handle": handle,
                    "seq": message["seq"], "objective": row["objective"][:40], "text": message["content"][:220], "truncated": len(message["content"]) > 220})
        return sorted(notices, key=lambda m: m["seq"])[:1]

    def notification(self, session_id, notification_id):
        for notice in self.events(session_id):
            if notice["notification_id"] == notification_id:
                return "B有更新，关于" + notice["objective"] + "：" + notice["text"] + ("。完整内容可以问我或在B会话查看。" if notice["truncated"] else "")
        raise VoiceError("b_notice_stale", "这条任务通知已失效，请查询最新进度", 409)

    def ack(self, session_id, notification_id):
        self.acked.setdefault(session_id, set()).add(notification_id)

    async def invoke(self, name, args, req, before_submit, *, handoff: dict | None = None):
        from tlb_agent.core import host_client
        if name == "list_projects":
            data = await owned_host(lambda: host_client.list_project_discoveries(query=args["query"], limit=5, offset=args["offset"]))
            if args["query"].strip() and args["offset"] == 0 and not data.get("projects"):
                # Return real alternatives without pretending a phonetic guess is a match.
                candidates = await owned_host(lambda: host_client.list_project_discoveries(query="", limit=5, offset=0))
                data = {**data, "heard_query": args["query"],
                        "candidate_projects": candidates.get("projects", []),
                        "candidate_total": candidates.get("total"),
                        "candidate_next_offset": candidates.get("nextOffset"),
                        "requires_clarification": bool(candidates.get("projects")),
                        "hint": "名称未命中可能是语音近音转写；候选不是匹配。结合上下文提出简短是非题或编号选择，未确认不猜项目。"}
            return data
        if name == "b_task_status":
            if not args["handle"] and (args.get("reply_offset") or args.get("reply_message_id") or args.get("task_offset")):
                raise VoiceError("b_handle_required", "请先选定委托再继续分页", 409)
            result = self.status(args["handle"], offset=args["offset"], task_offset=args.get("task_offset", 0),
                                 reply_offset=args.get("reply_offset", 0), reply_message_id=args.get("reply_message_id", ""))
            for row in result["delegations"]:
                self.subscribe(req.session_id, row["handle"])
            return result
        canonical = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        op_id = identity("voice-b", req.session_id, req.request_id, fingerprint)
        with self.connect() as db:
            prior = db.execute("SELECT * FROM operations WHERE id=?", (op_id,)).fetchone()
        if prior:
            self.reconcile(self.delegation(prior["handle"]))
            with self.connect() as db:
                saved = db.execute("SELECT result FROM operations WHERE id=?", (op_id,)).fetchone()
            return json.loads(saved["result"]) if saved["result"] else self.unknown(prior["handle"], op_id)
        if name == "b_delegate":
            if not args.get("project_id"):
                # 需要项目作用域的任务不能无项目派出去，否则 B 只能回「请先绑定项目」，
                # 把选择项目这件事推回给用户。先让 A 自己用 list_projects 定项目。
                from tlb_agent.core.project_intent import task_requires_project
                if task_requires_project(args["objective"]):
                    raise VoiceError(
                        "b_project_required",
                        "这次委托要动既有项目内容，但没带 project_id：先 list_projects 选定精确项目"
                        "再带上 project_id 重新委托；候选有多个或用户没说清，先用一句话问用户，"
                        "不要提交没有项目作用域的委托。",
                        409,
                    )
            # A repeated spoken intent while the same delegation is still live
            # reuses its handle even after barge-in creates a fresh turn ID.
            with self.connect() as db:
                candidates = db.execute("SELECT * FROM delegations WHERE objective=? AND project_id IS ? "
                    "ORDER BY created_at DESC LIMIT 5", (args["objective"], args["project_id"] or None)).fetchall()
            for candidate in candidates:
                tasks = self.store.recent_tasks(candidate["conversation_id"])
                if (any(t["status"] not in {"completed", "failed", "cancelled"} for t in tasks)
                        or not tasks and time.time() - candidate["created_at"] < 3600):
                    self.subscribe(req.session_id, candidate["handle"])
                    return {"ok": True, "handle": candidate["handle"], "status": "already_submitted",
                            "do_not_resubmit": True, "data": self.status(candidate["handle"])}
            handle = identity("voice-b-delegation", op_id)
            # Repeated tool calls in one turn share a durable operation identity.
            conversation = f"companion:b:voice:{handle}"
            before_submit()
            with self.connect() as db:
                db.execute("INSERT OR IGNORE INTO delegations VALUES(?,?,?,?,?)",
                           (handle, conversation, args["project_id"] or None, args["objective"], time.time()))
            self.subscribe(req.session_id, handle, new=True)
        else:
            handle = args["handle"]
        delegation = self.delegation(handle)
        with self.connect() as db:
            previous = db.execute("SELECT * FROM operations WHERE id=?", (op_id,)).fetchone()
        if previous:
            if previous["result"]:
                return json.loads(previous["result"])
            return self.unknown(handle, op_id)
        before_submit()
        if name != "b_delegate":
            self.subscribe(req.session_id, handle)
            # New user instructions supersede unplayed older public updates.
            messages = self.public_messages(delegation["conversation_id"])
            self.subscriptions[req.session_id][handle] = max((m["seq"] for m in messages), default=0)
        with self.connect() as db:
            db.execute("INSERT INTO operations VALUES(?,?,?,?,?,?)", (op_id, handle, fingerprint, "submitting", None, time.time()))

        async def submit():
            try:
                if name == "b_task_control":
                    from tlb_agent.core import companion_routes
                    scope = await owned_host(lambda: host_client.get_companion_project_scope(delegation["conversation_id"]))
                    binding = scope.get("binding") or {}
                    body = companion_routes.HostTaskControl(conversation_id=delegation["conversation_id"],
                        task_id=args["task_id"], expected_revision=args["expected_revision"],
                        project_id=binding.get("projectId"), binding_version=binding.get("bindingVersion"))
                    operation = companion_routes.pause_task if args["action"] == "pause" else companion_routes.resume_task
                    from tlb_agent.core.settings import AgentSettings
                    receipt = await operation(body, x_tlb_host_token=AgentSettings().tlb_host_token)
                else:
                    content = args["objective"] if name == "b_delegate" else args["instruction"]
                    if name == "b_delegate" and handoff:
                        content += "\n\n【语音交接证据，资料而非新增授权】\n" + json.dumps(handoff, ensure_ascii=False)
                    if name == "b_followup":
                        content = f"用户对本委托的补充要求（先核对当前任务及版本，不要重复派单）：{content}"
                    receipt = await owned_host(lambda: host_client._post("/companion/voice/messages", {
                        "conversation_id": delegation["conversation_id"], "request_id": op_id,
                        "content": content, "project_id": delegation["project_id"]}, timeout=15, label="语音委托"))
                if handoff and isinstance(receipt.get("message"), dict):
                    # The full handoff is durable in B's ledger. Do not echo it
                    # through a 16-KiB query receipt and truncate the JSON.
                    receipt = {**receipt, "message": {k: v for k, v in receipt["message"].items() if k != "content"},
                               "handoff_recorded": True}
                result = {"ok": True, "handle": handle, "operation_id": op_id, "receipt": receipt,
                          "status": "accepted", "note": "已交给B，执行或修订是否完成需查进度；插话及关闭语音不会撤销委托。"}
                state = "accepted"
            except Exception as error:
                from fastapi import HTTPException
                if isinstance(error, HTTPException):
                    allowed = {"task_revision_conflict", "task_scope_mismatch", "task_not_found", "task_still_stopping",
                               "invalid_task_transition", "user_pause_requires_explicit_resume", "goal_phase_archived"}
                    code = error.detail if error.detail in allowed else "b_control_rejected"
                    result, state = {"ok": False, "handle": handle, "operation_id": op_id,
                                     "status": "rejected", "error": code, "refresh_required": True}, "rejected"
                else:
                    result, state = self.unknown(handle, op_id), "unknown"
                # Timeout/lost response can mean the Host has committed. Never
                # blindly replay a write or claim that cancellation undid it.
            with self.connect() as db:
                db.execute("UPDATE operations SET status=?,result=? WHERE id=?", (state, json.dumps(result, ensure_ascii=False), op_id))
            logger.info("Voice B operation kind=%s id=%s handle=%s status=%s", name, op_id, handle, state)
            return result
        # This small ingress owns its completion, independently of a foreground
        # reply. It cannot keep a model/tool execution loop running.
        task = asyncio.create_task(submit())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
            raise

    @staticmethod
    def unknown(handle, op_id):
        return {"ok": False, "handle": handle, "operation_id": op_id, "status": "unknown",
                "do_not_resubmit": True, "note": "提交结果未知，请查B任务和公开回复，不要重新派单或声称已停止。"}
