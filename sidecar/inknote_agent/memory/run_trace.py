"""结构化 RunTrace：写入 agent-scratch/run-traces/。"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any


class RunTraceRecorder:
    def __init__(self, vault_path: str, *, conversation_id: str = "") -> None:
        self.run_id = str(uuid.uuid4())
        self.conversation_id = conversation_id or ""
        self.provider = ""
        self.model = ""
        self.context: dict[str, Any] = {}
        self.rounds: list[dict[str, Any]] = []
        self.final_answer = ""
        self.violations: list[str] = []
        self._dir = (
            Path(vault_path or ".") / ".inknote" / "agent-scratch" / "run-traces"
        )
        self._dir.mkdir(parents=True, exist_ok=True)
        self.created_at = time.time()

    def set_meta(self, *, provider: str, model: str, context: dict[str, Any] | None = None) -> None:
        self.provider = provider
        self.model = model
        if context:
            self.context = context

    def add_round(
        self,
        *,
        narration: str = "",
        tool_calls: list[str] | None = None,
        tool_results_summary: list[str] | None = None,
    ) -> None:
        self.rounds.append(
            {
                "narration": (narration or "")[:500],
                "tool_calls": list(tool_calls or []),
                "tool_results": [str(x)[:200] for x in (tool_results_summary or [])],
            }
        )

    def add_violations(self, codes: list[str]) -> None:
        for c in codes:
            if c and c not in self.violations:
                self.violations.append(c)

    def finalize(self, final_answer: str = "") -> Path:
        self.final_answer = (final_answer or "")[:2000]
        payload = {
            "run_id": self.run_id,
            "conversation_id": self.conversation_id,
            "provider": self.provider,
            "model": self.model,
            "context": self.context,
            "rounds": self.rounds,
            "final_answer": self.final_answer,
            "violations": self.violations,
            "created_at": self.created_at,
            "finished_at": time.time(),
        }
        path = self._dir / f"{self.run_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
