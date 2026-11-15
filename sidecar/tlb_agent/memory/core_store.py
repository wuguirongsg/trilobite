"""Core memory 常驻层：两份 Markdown + 日级归档（REQ-165）。

设计约束：

- **与事件账本解耦**：这里只读写磁盘文件，不 import event_store，也不读事件表。
  事件账本是主动感知的原料，不是上下文来源（REQ-166），避免碎片回流。
- **硬预算**：core 写超了抛 ``CoreMemoryOverBudget``，不静默截断。
  Hermes 的做法同样是报错让 Agent 自己整合——静默压缩会悄悄丢条目，
  而「悄悄丢」恰恰是记忆最不该有的行为。
- **日级按天一个文件**：同一天重复写是覆盖而不是追加，保证归纳任务幂等。

预算口径：字符数。中文 1 字约 0.6~1 token，2200+1100 字符大致落在
1500~2500 token，与「1000~2000 token 左右」的目标一致；``estimate_tokens``
只用于界面显示与提示，真实计费以模型侧为准。
"""

from __future__ import annotations

import json
import math
import re
import threading
from datetime import datetime
from pathlib import Path

CORE_KINDS: tuple[str, ...] = ("memory", "user")
CORE_FILES: dict[str, str] = {"memory": "memory.md", "user": "user.md"}
CORE_BUDGETS: dict[str, int] = {"memory": 2200, "user": 1100}

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def estimate_tokens(text: str) -> int:
    """粗估 token 数：中日韩按 0.8 token/字，其余按 0.3 token/字符。"""
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    other = len(text) - cjk
    return max(1, math.ceil(cjk * 0.8 + other * 0.3))


def normalize_day(day: str) -> str:
    """校验并归一化 ``YYYY-MM-DD``；非法格式直接抛错，不做猜测。"""
    return datetime.strptime((day or "").strip(), "%Y-%m-%d").strftime("%Y-%m-%d")


class CoreMemoryOverBudget(ValueError):
    """core 写入超出预算。调用方应整合后重试，而不是截断。"""

    code = "core_memory_over_budget"

    def __init__(self, kind: str, chars: int, budget: int) -> None:
        self.kind = kind
        self.chars = chars
        self.budget = budget
        super().__init__(
            f"{CORE_FILES.get(kind, kind)} 超出预算 {chars}/{budget} 字符，"
            "请先整合或删除旧条目再写入（不会静默截断）。"
        )


class CoreMemoryStore:
    """数据根下 ``memory/`` 的读写入口。所有路径都限制在数据根内。"""

    def __init__(self, root: Path | None = None) -> None:
        if root is None:
            from tlb_agent.core.paths import data_root

            root = data_root()
        self.root = Path(root).resolve()
        self.dir = (self.root / "memory").resolve()
        self.daily_dir = self.dir / "daily"
        self._lock = threading.RLock()
        if not self.dir.is_relative_to(self.root):
            raise ValueError("memory_storage_outside_data_root")

    # ---------------- core ----------------

    def path(self, kind: str) -> Path:
        if kind not in CORE_FILES:
            raise ValueError(f"unknown_core_kind:{kind}")
        return self.dir / CORE_FILES[kind]

    def read(self, kind: str) -> dict:
        target = self.path(kind)
        text = ""
        if target.exists():
            text = target.read_text(encoding="utf-8")
        budget = CORE_BUDGETS[kind]
        chars = len(text)
        return {
            "kind": kind,
            "file": CORE_FILES[kind],
            "text": text,
            "chars": chars,
            "budget": budget,
            "remaining": budget - chars,
            "tokens": estimate_tokens(text),
            "over_budget": chars > budget,
        }

    def write(self, kind: str, text: str) -> dict:
        """整文件写入；超预算抛 ``CoreMemoryOverBudget`` 且不落盘。"""
        budget = CORE_BUDGETS[kind]
        normalized = (text or "").replace("\r\n", "\n")
        chars = len(normalized)
        if chars > budget:
            raise CoreMemoryOverBudget(kind, chars, budget)
        with self._lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            target = self.path(kind)
            tmp = target.with_suffix(".md.tmp")
            tmp.write_text(normalized, encoding="utf-8")
            tmp.replace(target)
        return self.read(kind)

    def render(self, *, budget_chars: int | None = None) -> str:
        """渲染注入用常驻文本；两块都为空时返回空串（宁可没有背景）。

        ``budget_chars`` 为小档位准备：按整块/整段截断而不是切字符，
        且用户偏好优先——语音、tiny 这类窄预算场景里，偏好比历史经验更该留下。
        """
        blocks = [self.read(kind)["text"].strip() for kind in ("user", "memory")]
        blocks = [block for block in blocks if block]
        if not blocks:
            return ""
        if not budget_chars or budget_chars <= 0:
            return "\n\n".join(blocks)
        kept: list[str] = []
        used = 0
        for block in blocks:
            if used + len(block) <= budget_chars:
                kept.append(block)
                used += len(block) + 2
                continue
            remain = budget_chars - used
            if remain > 40:
                kept.append(block[:remain].rstrip() + "…")
            break
        return "\n\n".join(kept)

    def status(self) -> dict:
        days = self.list_days()
        return {
            "dir": str(self.dir),
            "core": [self.read(kind) for kind in CORE_KINDS],
            "daily_count": len(days),
            "latest_day": days[0] if days else None,
            "pending_promote": len(self.read_pending()),
        }

    # ---------------- promote 待整合队列 ----------------

    def pending_path(self) -> Path:
        return self.dir / "pending_promote.jsonl"

    def read_pending(self) -> list[dict]:
        """读取因 core 预算已满而暂存的条目；文件不存在即空队列。"""
        target = self.pending_path()
        if not target.exists():
            return []
        items: list[dict] = []
        try:
            lines = target.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines:
            payload_text = line.strip()
            if not payload_text:
                continue
            try:
                payload = json.loads(payload_text)
            except json.JSONDecodeError:
                continue  # 坏行不该拖垮整支队列
            if not isinstance(payload, dict):
                continue
            text = str(payload.get("text") or "").strip()
            if not text:
                continue
            kind = payload.get("kind") if payload.get("kind") in CORE_KINDS else "memory"
            items.append({"kind": kind, "text": text, "day": payload.get("day")})
        return items

    def write_pending(self, items: list[dict]) -> int:
        """整队重写（回灌后移除已落地条目）；空队列删除文件。"""
        target = self.pending_path()
        cleaned: list[dict] = []
        for item in items or []:
            text = str((item or {}).get("text") or "").strip()
            if not text:
                continue
            kind = item.get("kind") if item.get("kind") in CORE_KINDS else "memory"
            cleaned.append({"kind": kind, "text": text, "day": item.get("day")})
        with self._lock:
            if not cleaned:
                try:
                    target.unlink()
                except FileNotFoundError:
                    pass
                return 0
            self.dir.mkdir(parents=True, exist_ok=True)
            body = "\n".join(
                json.dumps(item, ensure_ascii=False) for item in cleaned
            )
            tmp = target.with_suffix(".jsonl.tmp")
            tmp.write_text(body + "\n", encoding="utf-8")
            tmp.replace(target)
        return len(cleaned)

    def append_pending(self, items: list[dict]) -> int:
        """追加待整合条目；相同 (kind, text) 不重复入队，返回新增条数。"""
        incoming: list[dict] = []
        for item in items or []:
            text = str((item or {}).get("text") or "").strip()
            if not text:
                continue
            kind = item.get("kind") if item.get("kind") in CORE_KINDS else "memory"
            incoming.append({"kind": kind, "text": text, "day": item.get("day")})
        if not incoming:
            return 0
        with self._lock:
            existing = self.read_pending()
            seen = {(item["kind"], item["text"]) for item in existing}
            merged = list(existing)
            for item in incoming:
                key = (item["kind"], item["text"])
                if key in seen:
                    continue
                seen.add(key)
                merged.append(item)
            self.write_pending(merged)
            return len(merged) - len(existing)

    # ---------------- daily ----------------

    def day_path(self, day: str) -> Path:
        return self.daily_dir / f"{normalize_day(day)}.md"

    def write_day(self, day: str, text: str) -> dict:
        """写某一天的归档。同一天重复写是覆盖，保证归纳任务可重跑。"""
        target = self.day_path(day)
        normalized = (text or "").replace("\r\n", "\n")
        with self._lock:
            self.daily_dir.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".md.tmp")
            tmp.write_text(normalized, encoding="utf-8")
            tmp.replace(target)
        return {
            "day": normalize_day(day),
            "chars": len(normalized),
            "tokens": estimate_tokens(normalized),
        }

    def read_day(self, day: str) -> str | None:
        target = self.day_path(day)
        if not target.exists():
            return None
        return target.read_text(encoding="utf-8")

    def list_days(self) -> list[str]:
        if not self.daily_dir.exists():
            return []
        days: list[str] = []
        for path in self.daily_dir.glob("*.md"):
            try:
                days.append(normalize_day(path.stem))
            except ValueError:
                continue
        return sorted(days, reverse=True)


_INSTANCE: CoreMemoryStore | None = None
_INSTANCE_LOCK = threading.Lock()


def get_store(root: Path | None = None) -> CoreMemoryStore:
    """进程内单例；传 root 时返回独立实例（测试用）。"""
    global _INSTANCE
    if root is not None:
        return CoreMemoryStore(root)
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = CoreMemoryStore()
        return _INSTANCE


def reset_store() -> None:
    global _INSTANCE
    with _INSTANCE_LOCK:
        _INSTANCE = None
