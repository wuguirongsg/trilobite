"""用户长期记忆：JSONL 落盘于 vault/.inknote/agent-scratch/memory/。"""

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


class UserMemoryStore:
    """跨对话用户偏好 / 主题 / 明确要求记住的事实。"""

    def __init__(self, vault_path: str) -> None:
        self._path = _memory_dir(vault_path) / "user_memory.jsonl"
        self._lock = threading.Lock()

    def remember(
        self,
        content: str,
        *,
        kind: str = "preference",
        source: str = "agent",
        confidence: float = 0.8,
    ) -> dict[str, Any]:
        text = (content or "").strip()
        if not text:
            raise ValueError("记忆内容不能为空")
        now = time.time()
        entry = {
            "id": str(uuid.uuid4()),
            "kind": kind or "preference",
            "content": text,
            "source": source,
            "confidence": max(0.0, min(1.0, float(confidence))),
            "created_at": now,
            "last_used_at": now,
            "disabled": False,
        }
        with self._lock:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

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

    def recall(self, query: str, k: int = 5) -> list[dict[str, Any]]:
        """简单检索：子串命中优先，其次中文双字/英文词重叠。"""
        q = (query or "").strip().lower()
        if not q:
            return []
        tokens = set(re.findall(r"[a-z0-9_]+", q))
        bigrams = {q[i : i + 2] for i in range(len(q) - 1)} if len(q) >= 2 else set()
        scored: list[tuple[float, dict[str, Any]]] = []
        for row in self.list_all():
            text = str(row.get("content") or "").lower()
            if not text:
                continue
            if q in text:
                score = 20.0 + len(q)
            else:
                row_tokens = set(re.findall(r"[a-z0-9_]+", text))
                overlap = len(tokens & row_tokens)
                bi_hit = sum(1 for b in bigrams if b in text)
                score = float(overlap) * 2.0 + float(bi_hit)
                if score <= 0:
                    continue
            score *= float(row.get("confidence") or 0.8)
            scored.append((score, row))
        scored.sort(key=lambda x: x[0], reverse=True)
        hits = [row for _, row in scored[: max(1, k)]]
        if hits:
            self._touch(hits)
        return hits

    def _touch(self, rows: list[dict[str, Any]]) -> None:
        ids = {r["id"] for r in rows if r.get("id")}
        if not ids or not self._path.exists():
            return
        now = time.time()
        with self._lock:
            lines = self._path.read_text(encoding="utf-8").splitlines()
            out: list[str] = []
            for line in lines:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    out.append(line)
                    continue
                if row.get("id") in ids:
                    row["last_used_at"] = now
                out.append(json.dumps(row, ensure_ascii=False))
            self._path.write_text("\n".join(out) + ("\n" if out else ""), encoding="utf-8")

    def delete(self, entry_id: str) -> bool:
        """硬删除指定记忆；不存在返回 False。"""
        target = (entry_id or "").strip()
        if not target or not self._path.exists():
            return False
        removed = False
        with self._lock:
            lines = self._path.read_text(encoding="utf-8").splitlines()
            out: list[str] = []
            for line in lines:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    out.append(line)
                    continue
                if row.get("id") == target:
                    removed = True
                    continue
                out.append(json.dumps(row, ensure_ascii=False))
            if removed:
                self._path.write_text(
                    "\n".join(out) + ("\n" if out else ""), encoding="utf-8"
                )
        return removed

    def clear(self) -> int:
        """清空全部用户记忆，返回删除条数。"""
        with self._lock:
            count = 0
            if self._path.exists():
                for line in self._path.read_text(encoding="utf-8").splitlines():
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        json.loads(raw)
                        count += 1
                    except json.JSONDecodeError:
                        continue
            self._path.write_text("", encoding="utf-8")
            return count

    def format_for_prompt(self, query: str, k: int = 5) -> str:
        hits = self.recall(query, k=k)
        if not hits:
            return ""
        bullets = "\n".join(f"- [{h.get('kind', 'note')}] {h.get('content', '')}" for h in hits)
        return f"【用户相关记忆】\n{bullets}\n"
