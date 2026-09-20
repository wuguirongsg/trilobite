#!/usr/bin/env python3
"""退役提案通道的存量清理（REQ-23）。

背景：项目空间由「人主导 + 提案审批」转为「Agent 主导 + 直接落库」。
change_proposals 表中的 pending 记录需清理，避免悬挂。

处理规则：
- 操作目标状态为新枚举（done）：应用（UPDATE 实体状态），提案标记 applied。
- 操作目标状态为旧枚举（review/reviewing/in_progress/planned/accepted/rejected）：
  目标状态已废弃，提案标记 void（作废），不写实体。

默认 dry-run，--apply 才真正写入（自动备份 db）。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

DB = Path.home() / ".trilobite-dev" / "trilobite.db"

# 新枚举中可安全应用的 done 目标
VALID_DONE = "done"
# 已废弃的旧状态值（状态瘦身后不存在）
RETIRED_STATUSES = {
    "review", "reviewing", "in_progress", "planned", "accepted", "rejected",
    "backlog", "analyzing", "in_analysis", "in_review",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def classify(ops: list[dict]) -> tuple[list[dict], list[dict]]:
    """返回 (可应用的 done 操作, 需作废的操作)。"""
    applicable, retired = [], []
    for op in ops:
        kind = op.get("kind", "")
        status = (op.get("patch") or {}).get("status", "")
        if kind.endswith(".update_status") and status == VALID_DONE:
            applicable.append(op)
        else:
            retired.append(op)
    return applicable, retired


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写入（默认 dry-run）")
    args = ap.parse_args()

    if not DB.exists():
        print(f"DB not found: {DB}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, operations, reason FROM change_proposals WHERE status='pending' ORDER BY created_at"
    ).fetchall()

    total_applicable, total_retired = 0, 0
    plan = []
    for r in rows:
        ops = json.loads(r["operations"])
        applicable, retired = classify(ops)
        plan.append((r["id"], applicable, retired))
        total_applicable += len(applicable)
        total_retired += len(retired)

    print(f"pending 提案数: {len(rows)}")
    print(f"可应用操作(done): {total_applicable}")
    print(f"作废操作(旧枚举): {total_retired}")
    for pid, app, ret in plan:
        print(f"  {pid}: apply={len(app)} void={len(ret)}")

    if not args.apply:
        print("\n[dry-run] 未写入。加 --apply 执行。")
        return 0

    backup = DB.with_name(f"trilobite.db.bak-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(DB, backup)
    print(f"\n已备份: {backup}")

    ts = now_iso()
    applied_entities, voided = 0, 0
    for pid, applicable, retired in plan:
        for op in applicable:
            kind = op["kind"]
            tid = op.get("targetId") or op.get("target_id")
            if not tid:
                continue
            table = "requirements" if kind.startswith("requirement") else "tasks"
            conn.execute(
                f"UPDATE {table} SET status=?1, updated_at=?2 WHERE id=?3",
                (VALID_DONE, ts, tid),
            )
            applied_entities += 1
        # 全部可应用则 applied，否则 void（含旧枚举则整体作废更安全）
        new_status = "applied" if not retired else "void"
        conn.execute(
            "UPDATE change_proposals SET status=?1, decided_at=?2 WHERE id=?3",
            (new_status, ts, pid),
        )
        if new_status == "void":
            voided += 1
    conn.commit()

    print(f"已应用实体状态更新: {applied_entities}")
    print(f"标记作废的提案: {voided}")
    left = conn.execute(
        "SELECT COUNT(*) FROM change_proposals WHERE status='pending'"
    ).fetchone()[0]
    print(f"剩余 pending: {left}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
