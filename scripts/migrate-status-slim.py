#!/usr/bin/env python3
"""REQ-STATUS-SLIM 一次性状态迁移脚本。

把项目空间的需求/任务状态从旧枚举收敛到新枚举：

  需求：planned | in_progress | analyzing -> ready
        accepted | rejected | reviewing    -> done
        其余未知值                          -> draft
  任务：backlog | need_material            -> todo
        review | need_rewrite | need_review -> in_progress
        其余未知值                          -> todo

特性：
- 默认 dry-run（只统计不写库）。
- --apply 时才真正写入，且写入前自动备份 db。
- 幂等：重复执行不会产生额外变更。

用法：
  python scripts/migrate-status-slim.py                 # dry-run
  python scripts/migrate-status-slim.py --apply         # 备份 + 执行
  python scripts/migrate-status-slim.py --db <path>     # 指定 db 路径
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime

REQ_MAP = {
    "planned": "ready",
    "in_progress": "ready",
    "analyzing": "ready",
    "accepted": "done",
    "rejected": "done",
    "reviewing": "done",
}
REQ_VALID = {"draft", "ready", "done"}

TASK_MAP = {
    "backlog": "todo",
    "need_material": "todo",
    "review": "in_progress",
    "need_rewrite": "in_progress",
    "need_review": "in_progress",
}
TASK_VALID = {"todo", "in_progress", "done"}

DEFAULT_DB = os.path.expanduser("~/.trilobite-dev/trilobite.db")


def plan_changes(conn: sqlite3.Connection) -> list[tuple[str, str, str, int]]:
    """返回 [(表, 旧值, 新值, 条数)]。"""
    out: list[tuple[str, str, str, int]] = []
    for table, mapping, valid in (
        ("requirements", REQ_MAP, REQ_VALID),
        ("tasks", TASK_MAP, TASK_VALID),
    ):
        rows = conn.execute(
            f"SELECT status, COUNT(*) FROM {table} GROUP BY status"
        ).fetchall()
        for status, count in rows:
            if status in valid:
                continue
            target = mapping.get(status, "draft" if table == "requirements" else "todo")
            out.append((table, status, target, count))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--apply", action="store_true", help="真正写入（默认 dry-run）")
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(f"[错误] 找不到数据库: {args.db}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(args.db)
    try:
        changes = plan_changes(conn)
        if not changes:
            print("没有需要迁移的数据（所有状态已是新枚举）。")
            return 0

        total = sum(c for _, _, _, c in changes)
        print(f"拟迁移 {total} 条：")
        for table, old, new, count in changes:
            print(f"  {table}: {old!r} -> {new!r}  ({count} 条)")

        if not args.apply:
            print("\n[dry-run] 未写库。加 --apply 执行（会自动备份）。")
            return 0

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = f"{args.db}.bak-{stamp}"
        shutil.copy2(args.db, backup)
        print(f"\n已备份到: {backup}")

        for table, old, new, _ in changes:
            conn.execute(
                f"UPDATE {table} SET status=?1 WHERE status=?2", (new, old)
            )
        conn.commit()
        print("迁移完成。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
