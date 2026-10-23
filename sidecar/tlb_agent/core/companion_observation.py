"""Bounded, public main-agent evidence for B's fixed improvement goal."""
from __future__ import annotations

import re
import json
import time
from collections import Counter

from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.models import ChatRequest

_SECRET = re.compile(
    r"(?i)(?:bearer\s+\S+|(?:sk-|sk_)[a-z0-9_-]{12,}|"
    r"(?:api[_ -]?key|token|password|secret|authorization|密码|密钥)[\"']?\s*[=:：]\s*[\"']?[^\s,;，；\"']+)"
)


def public_excerpt(text: str, limit: int = 2000) -> str:
    return _SECRET.sub("[凭据已隐藏]", str(text))[:limit]


def import_recent_main_runs(store: CompanionGoalStore) -> int:
    """Bootstrap from recent execution metadata, then follow a durable cursor.

    Legacy runs did not persist the request's privacy/mode flags. Copy only
    status and tool counts/failure flags, never messages, thoughts, arguments,
    outputs or auth events. Full source/document reading remains a separate path.
    """
    with store.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"chat_runs", "chat_run_events"}.issubset(tables):
            return 0
        conn.execute("CREATE TABLE IF NOT EXISTS companion_main_run_cursor ("
                     "source TEXT PRIMARY KEY, finished_at REAL NOT NULL, run_id TEXT NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS companion_main_run_scan ON chat_runs(finished_at,run_id) "
                     "WHERE lane_kind='chat'")
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute("SELECT finished_at,run_id FROM companion_main_run_cursor WHERE source='run_metadata'").fetchone()
        now = time.time()
        # First enable: at most 16 runs from the last seven days. Later ticks
        # follow completion order, including runs which finished while stopped.
        after, after_id = (cursor[0], cursor[1]) if cursor else (now - 7 * 86400, "")
        order = "ASC" if cursor else "DESC"
        runs = conn.execute(
            "SELECT run_id,conversation_id,status,finished_at FROM chat_runs WHERE lane_kind='chat' "
            "AND conversation_id NOT LIKE 'companion:%' AND finished_at<=? "
            "AND (finished_at>? OR (finished_at=? AND run_id>?)) "
            "AND status IN ('completed','failed','cancelled','interrupted') "
            f"ORDER BY finished_at {order},run_id {order} LIMIT 16", (now, after, after, after_id)).fetchall()
        if not cursor:
            runs = list(reversed(runs))
        inserted = 0
        for run in runs:
            counts = conn.execute(
                "SELECT substr(json_extract(event,'$.name'),1,100) AS name,COUNT(*) AS total,"
                "SUM(json_extract(event,'$.ok')=0) AS failures FROM chat_run_events "
                "WHERE run_id=? AND json_valid(event) AND json_extract(event,'$.type')='tool_end' "
                "GROUP BY name ORDER BY total DESC,name LIMIT 20", (run["run_id"],)).fetchall()
            tools = {r["name"] or "tool": r["total"] for r in counts}
            payload = {"source_kind": "historical_run_metadata", "context_available": False,
                       "finished_at": run["finished_at"], "status": run["status"],
                       "tool_counts": tools, "repeated_tools": {k: v for k, v in tools.items() if v >= 3},
                       "failed_tools": [{"tool": r["name"] or "tool", "count": r["failures"],
                                         "error": "历史工具失败标记；未读取输入输出，原因尚待核实"}
                                        for r in counts if r["failures"]][:8]}
            inserted += conn.execute(
                "INSERT OR IGNORE INTO companion_goal_observations(evidence_id,run_id,conversation_id,"
                "project_id,payload_json,created_at) VALUES (?,?,?,NULL,?,?)",
                (f"main-run:{run['run_id']}", run["run_id"], run["conversation_id"],
                 json.dumps(payload, ensure_ascii=False), now)).rowcount
        if runs:
            after, after_id = runs[-1]["finished_at"], runs[-1]["run_id"]
        conn.execute("INSERT INTO companion_main_run_cursor VALUES ('run_metadata',?,?) "
                     "ON CONFLICT(source) DO UPDATE SET finished_at=excluded.finished_at,run_id=excluded.run_id",
                     (after, after_id))
        return inserted


class MainRunObservation:
    def __init__(self, req: ChatRequest):
        self.req = req
        self.enabled = req.origin == "user" and not req.session_id.startswith("companion:") \
            and not req.browser_readonly and not req.browser_operate
        self.tools: Counter[str] = Counter()
        self.failures: list[dict] = []
        self.reply = ""
        latest = next((m for m in reversed(req.messages) if m.role == "user"), None)
        self.user_message = public_excerpt(latest.content if latest else "") if self.enabled else ""

    def event(self, event: dict) -> None:
        if not self.enabled:
            return
        if event.get("type") == "tool_end":
            name = str(event.get("name") or "tool")[:100]
            self.tools[name] += 1
            if event.get("ok") is False and len(self.failures) < 8:
                # Never copy tool inputs, auth payloads or credential-tool output.
                sensitive = any(word in name.lower() for word in ("auth", "credential", "keychain", "secret", "login"))
                self.failures.append({"tool": name, "error": "认证工具失败（未采集内容）" if sensitive
                                      else public_excerpt(event.get("output") or "工具失败", 500)})
        elif event.get("type") == "token":
            self.reply = (self.reply + str(event.get("content") or ""))[-2500:]

    def save(self, store: CompanionGoalStore, status: str, error: str | None) -> None:
        if not self.enabled:
            return
        store.observe(evidence_id=f"main-run:{self.req.run_id}", run_id=self.req.run_id,
                      conversation_id=self.req.session_id, project_id=self.req.project_id,
                      payload={"user_message": self.user_message,
                               "assistant_reply": public_excerpt(self.reply), "status": status,
                               "error": public_excerpt(error or "", 500), "failed_tools": self.failures,
                               "tool_counts": dict(self.tools.most_common(20)),
                               "repeated_tools": {k: v for k, v in self.tools.most_common(20) if v >= 3}})
