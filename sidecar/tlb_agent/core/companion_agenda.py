"""宏观视野投影：给 B 的目标议程补上判断「方向 / 代价 / 排序」所需的外部痕迹。

只读。这是「开视野」而不是「下放权限」：它只让 B 看见全局面貌，
不改任何写入路径、不改状态机、不新增工具，也不放开「不能改别的目标」这条约束。

字段选择的硬规矩：只装外部痕迹。
``priority`` 来自目标行，``state`` 来自 ``companion_goal_status.project`` 的
既有口径（legal_wait 与 stalled 必须区分），``cost`` 来自 run 结算列。
B 自己写的 ``reason`` / ``public_update`` 不在这里派生任何东西——一旦把自我
叙述当成进展证据，判断就会退化成复述。
"""
from __future__ import annotations

from typing import Any

from tlb_agent.core.companion_goal_status import project

# 传给模型的字段。刻意不含 history/版本等内部结构，避免议程变成状态转储。
AGENDA_FIELDS = (
    "goal_id", "phase_id", "source", "statement", "success_signal",
    "status", "stage", "reason", "cycle_no", "priority",
    "next_wake_at", "last_scheduled_at", "inflight_run_id", "version",
)

_EMPTY_COST = {
    "runs": 0, "model_calls": 0, "input_tokens": 0,
    "output_tokens": 0, "measured_runs": 0,
}


def goal_costs(store, goal_ids: list[str]) -> dict[str, dict[str, int]]:
    """一次聚合多个目标的累计代价，避免每个目标单独查一遍。

    ``measured_runs`` 是有关键成本列的 run 数：没有结算的 run 会被计入 ``runs``
    但不计入平均口径，调用方据此区分「没花钱」和「不知道花了多少」。
    """
    ids = [gid for gid in dict.fromkeys(goal_ids) if gid]
    if not ids:
        return {}
    try:
        with store.connect() as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='companion_goal_runs'"
            ).fetchone():
                return {}
            rows = conn.execute(
                "SELECT g.goal_id AS goal_id, COUNT(*) AS runs, "
                "  COALESCE(SUM(c.model_calls),0) AS model_calls, "
                "  COALESCE(SUM(c.input_tokens),0) AS input_tokens, "
                "  COALESCE(SUM(c.output_tokens),0) AS output_tokens, "
                "  COUNT(c.model_calls) AS measured_runs "
                "FROM companion_goal_runs g JOIN chat_runs c ON c.run_id=g.run_id "
                f"WHERE g.goal_id IN ({','.join('?' * len(ids))}) GROUP BY g.goal_id",
                tuple(ids),
            ).fetchall()
    except Exception:  # noqa: BLE001 - 度量缺失不应让上下文装配整体失败
        return {}
    return {
        row["goal_id"]: {
            "runs": int(row["runs"]),
            "model_calls": int(row["model_calls"]),
            "input_tokens": int(row["input_tokens"]),
            "output_tokens": int(row["output_tokens"]),
            "measured_runs": int(row["measured_runs"]),
        }
        for row in rows
    }


def _goal_nodes(store, goals: list[dict]) -> dict[str, list[dict]]:
    """批量取每个目标当前 phase/round 的节点。

    按 ``nodes()`` 的既有过滤口径（phase_id + work_round）在内存里筛，
    而不是每个目标一条查询——议程每次唤醒都要装配，N 次往返不值。
    """
    scope = {
        g["goal_id"]: (g.get("phase_id"), g.get("work_round"))
        for g in goals if g.get("goal_id")
    }
    out: dict[str, list[dict]] = {gid: [] for gid in scope}
    if not scope:
        return out
    try:
        with store.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM companion_goal_nodes "
                f"WHERE goal_id IN ({','.join('?' * len(scope))})",
                tuple(scope),
            ).fetchall()
    except Exception:  # noqa: BLE001 - 同上，视野缺失降级为空节点集
        return out
    for row in rows:
        item = dict(row)
        if (item.get("phase_id"), item.get("work_round")) == scope.get(item.get("goal_id")):
            out[item["goal_id"]].append(item)
    return out


def build_agenda(store, goals: list[dict], *, current_goal_id: str | None = None) -> list[dict]:
    """把目标行投影成议程条目：既有字段 + 优先级 + 卡住判定 + 累计代价。

    ``goals`` 必须已是调度顺序（``snapshot()`` 的 ``priority DESC``），
    这里不再重排，以免和调度器产生第二套排序口径。
    """
    if not goals:
        return []
    costs = goal_costs(store, [g["goal_id"] for g in goals])
    nodes = _goal_nodes(store, goals)
    agenda: list[dict] = []
    for goal in goals:
        status = project(goal, nodes.get(goal["goal_id"]) or [],
                         bool(goal.get("inflight_run_id")))
        item: dict[str, Any] = {key: goal.get(key) for key in AGENDA_FIELDS}
        item["state"] = status["state"]
        item["waiting_for"] = status["waiting_for"]
        item["since_progress_seconds"] = status["since_progress_seconds"]
        item["cost"] = costs.get(goal["goal_id"], dict(_EMPTY_COST))
        item["is_current"] = goal["goal_id"] == current_goal_id
        agenda.append(item)
    return agenda


def pick_focus(agenda: list[dict]) -> dict | None:
    """选这一轮该关注哪个目标。

    优先 active 中优先级最高者；同优先级取 ``last_scheduled_at`` 更早的
    （等得最久，更该轮到）。没有 active 时退化为**优先级最高**的未结束目标。

    刻意不依赖传入顺序：旧实现用 ``agenda[-1]`` 兜底，而议程是按
    ``priority DESC`` 排的，末项恰好是**最低**优先级——两个目标都暂停时
    焦点会落到系统默认目标（priority -100）上。同样的错不该换个位置再犯一次。
    """
    if not agenda:
        return None

    def rank(goal: dict) -> tuple[int, float]:
        return (int(goal.get("priority") or 0), -float(goal.get("last_scheduled_at") or 0))

    active = [g for g in agenda if g.get("status") == "active"]
    return max(active or agenda, key=rank)
