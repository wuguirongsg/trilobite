"""AgentExperience：可检索、可禁用的运行经验（不改权限/源码）。"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any


def _memory_dir(vault_path: str) -> Path:
    from tlb_agent.core.paths import scratch_dir

    _ = vault_path
    # 环境变量覆盖只为测试隔离：AgentExperienceStore 忽略入参 vault_path，
    # 一律写进当前项目的 scratch。写测试时若直接构造 store，会把假数据写进
    # 真实经验库（我这次就把 succ/fail 和 hit 写脏了，只能手工回滚）。
    override = os.environ.get("TLB_EXPERIENCE_DIR", "").strip()
    if override:
        root = Path(override)
    else:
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

    def record_outcome(
        self,
        *,
        applied: set[str],
        violated: set[str],
        evidence_run_id: str = "",
    ) -> dict[str, int]:
        """按「前提成立且未被触发」回填经验成败。

        这是 hit_count 之外真正缺失的那一环。真实数据：4 条经验共被注入
        3719 次，success_count 与 failure_count 全是 0——注入次数只说明
        它被放进了提示词，完全不说明它有没有用。所以 status 只能靠 hit
        升到 active，永远到不了 trusted。

        判定口径（刻意保守）：
        - ``violated`` 里的签名记 failure：前提成立且还是被违反了，
          这条规则没能拦住。
        - ``applied - violated`` 记 success：前提成立、规则在场、没有违反。
          这仍然不等于因果证明（可能是模型本来就不会犯），但比「注入即计入」
          有信息量，且能随轮次累积成可比较的分布。
        - 前提不成立的那些轮次**不投票**（既不算成功也不算失败）。
        """
        now = time.time()
        seen: dict[str, int] = {"success": 0, "failure": 0}
        if not applied and not violated:
            return seen
        targets = {s: ("failure" if s in violated else "success") for s in (applied | violated)}
        with self._lock:
            if not self._path.exists():
                return seen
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
                outcome = targets.get(row.get("failure_signature") or "")
                if outcome:
                    key = f"{outcome}_count"
                    row[key] = int(row.get(key) or 0) + 1
                    if evidence_run_id:
                        ids = list(row.get("evidence_run_ids") or [])
                        if evidence_run_id not in ids:
                            ids.append(evidence_run_id)
                        row["evidence_run_ids"] = ids[-20:]
                    # 与 _bump 同一套升格规则，避免两处判定不一致。
                    # 顺序要紧：先判「拦不住」再判「有效」。否则 trusted 一旦
                    # 拿到就再也降不下来——实测 3 次成功后连续 4 次失败，
                    # 因为 `success>=3` 分支先命中，状态仍是 trusted。
                    success_n = int(row.get("success_count") or 0)
                    failure_n = int(row.get("failure_count") or 0)
                    if failure_n >= 3 and failure_n > success_n:
                        # 反复拦不住的经验要退回去重写，而不是继续假装有效。
                        row["status"] = "candidate"
                    elif success_n >= 3:
                        row["status"] = "trusted"
                    elif int(row.get("hit_count") or 0) >= 2:
                        row["status"] = "active"
                    seen[outcome] += 1
                rebuilt.append(json.dumps(row, ensure_ascii=False))
            self._path.write_text(
                "\n".join(rebuilt) + ("\n" if rebuilt else ""), encoding="utf-8"
            )
        return seen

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
