"""AgentExperience：可检索、可禁用的运行经验（不改权限/源码）。"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any


def _memory_dir(vault_path: str) -> Path:
    from inknote_agent.core.paths import scratch_dir

    _ = vault_path
    root = scratch_dir() / "memory"
    root.mkdir(parents=True, exist_ok=True)
    return root


class AgentExperienceStore:
    def __init__(self, vault_path: str) -> None:
        self._path = _memory_dir(vault_path) / "agent_experience.jsonl"
        self._lock = threading.Lock()

    def add_candidate(
        self,
        *,
        failure_signature: str,
        candidate_rule: str,
        provider: str = "",
        task_type: str = "",
        evidence_run_id: str = "",
        confidence: float = 0.7,
    ) -> dict[str, Any]:
        sig = (failure_signature or "").strip()
        rule = (candidate_rule or "").strip()
        if not sig or not rule:
            raise ValueError("failure_signature 与 candidate_rule 不能为空")
        existing = self.find_by_signature(sig)
        if existing:
            return self._bump(existing["id"], hit=True, evidence_run_id=evidence_run_id)
        now = time.time()
        entry = {
            "id": str(uuid.uuid4()),
            "failure_signature": sig,
            "candidate_rule": rule,
            "provider": provider or "",
            "task_type": task_type or "",
            "status": "candidate",
            "confidence": max(0.0, min(1.0, confidence)),
            "hit_count": 1,
            "success_count": 0,
            "failure_count": 0,
            "created_at": now,
            "last_used_at": now,
            "disabled": False,
            "evidence_run_ids": [evidence_run_id] if evidence_run_id else [],
        }
        with self._lock:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def find_by_signature(self, signature: str) -> dict[str, Any] | None:
        for row in self.list_all(include_disabled=True):
            if row.get("failure_signature") == signature and not row.get("disabled"):
                return row
        return None

    def list_all(self, *, include_disabled: bool = False) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self._lock:
            for line in self._path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not include_disabled and row.get("disabled"):
                    continue
                rows.append(row)
        return rows

    def retrieve(
        self,
        *,
        query: str = "",
        provider: str = "",
        k: int = 5,
    ) -> list[dict[str, Any]]:
        q = (query or "").lower()
        tokens = set(re.findall(r"[a-z0-9_]+", q)) if q else set()
        bigrams = {q[i : i + 2] for i in range(len(q) - 1)} if len(q) >= 2 else set()
        scored: list[tuple[float, dict[str, Any]]] = []
        for row in self.list_all():
            if row.get("status") not in {"candidate", "active", "trusted"}:
                continue
            score = 1.0
            if provider and row.get("provider") and row["provider"] == provider:
                score += 2.0
            text = f"{row.get('failure_signature', '')} {row.get('candidate_rule', '')}".lower()
            if q:
                if q in text:
                    score += 10.0
                else:
                    overlap = len(tokens & set(re.findall(r"[a-z0-9_]+", text)))
                    bi_hit = sum(1 for b in bigrams if b in text)
                    if overlap == 0 and bi_hit == 0 and not provider:
                        continue
                    score += float(overlap) + float(bi_hit)
            status_boost = {"trusted": 3.0, "active": 2.0, "candidate": 1.0}.get(
                str(row.get("status")), 0.0
            )
            score += status_boost
            scored.append((score, row))
        scored.sort(key=lambda x: x[0], reverse=True)
        hits = [r for _, r in scored[: max(1, k)]]
        for h in hits:
            self._bump(h["id"], hit=True)
        return hits

    def format_for_prompt(self, *, query: str = "", provider: str = "", k: int = 5) -> str:
        hits = self.retrieve(query=query, provider=provider, k=k)
        if not hits:
            return ""
        lines = [
            f"- [{h.get('provider') or 'any'}] {h.get('candidate_rule', '')}" for h in hits
        ]
        return "【本次运行相关经验】\n" + "\n".join(lines) + "\n"

    def _bump(
        self,
        entry_id: str,
        *,
        hit: bool = False,
        success: bool = False,
        evidence_run_id: str = "",
    ) -> dict[str, Any]:
        now = time.time()
        updated: dict[str, Any] | None = None
        with self._lock:
            if not self._path.exists():
                return {}
            lines = self._path.read_text(encoding="utf-8").splitlines()
            rebuilt: list[str] = []
            for line in lines:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    rebuilt.append(line)
                    continue
                if row.get("id") == entry_id:
                    if hit:
                        row["hit_count"] = int(row.get("hit_count") or 0) + 1
                        row["last_used_at"] = now
                    if success:
                        row["success_count"] = int(row.get("success_count") or 0) + 1
                    if evidence_run_id:
                        ids = list(row.get("evidence_run_ids") or [])
                        if evidence_run_id not in ids:
                            ids.append(evidence_run_id)
                        row["evidence_run_ids"] = ids[-20:]
                    if int(row.get("success_count") or 0) >= 3:
                        row["status"] = "trusted"
                    elif int(row.get("hit_count") or 0) >= 2:
                        row["status"] = "active"
                    updated = row
                rebuilt.append(json.dumps(row, ensure_ascii=False))
            self._path.write_text(
                "\n".join(rebuilt) + ("\n" if rebuilt else ""), encoding="utf-8"
            )
        return updated or {}
