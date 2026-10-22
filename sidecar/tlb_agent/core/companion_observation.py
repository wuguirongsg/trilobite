"""Bounded, public main-agent evidence for B's fixed improvement goal."""
from __future__ import annotations

import re
from collections import Counter

from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.models import ChatRequest

_SECRET = re.compile(
    r"(?i)(?:bearer\s+\S+|(?:sk-|sk_)[a-z0-9_-]{12,}|"
    r"(?:api[_ -]?key|token|password|secret|authorization|密码|密钥)[\"']?\s*[=:：]\s*[\"']?[^\s,;，；\"']+)"
)


def public_excerpt(text: str, limit: int = 2000) -> str:
    return _SECRET.sub("[凭据已隐藏]", str(text))[:limit]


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
