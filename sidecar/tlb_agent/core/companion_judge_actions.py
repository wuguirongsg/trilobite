"""把判决书落成动作。刻意做得窄：只做可反悔的轻/中级动作。

这里是最容易被后续开发悄悄放宽的文件，所以把边界写成不变量：

- **只读判决，不读模型自然语言。** 动作名与参数已由 ``sanitize`` 过白名单与
  区间钳制；本模块不再解析理由，也不据理由做事。
- **改声明 / 改验收 / 宣告完成永远不在此列。** 那三件事是终点线的定义权，
  只允许提修订给用户，见 ``HUMAN_ONLY``。
- **每一步都留痕。** 动作先落 ``companion_judge_actions`` 再执行；执行失败也
  记录，保证「判官动过什么」可回查、可回退。
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from tlb_agent.core.companion_judge import HUMAN_ONLY, JudgeReport

_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_judge_actions (
 action_id TEXT PRIMARY KEY, report_id TEXT NOT NULL, goal_id TEXT NOT NULL,
 action TEXT NOT NULL, payload_json TEXT NOT NULL,
 status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS companion_judge_actions_created ON companion_judge_actions(created_at);
"""

# 需要用户确认的动作，永远不自动执行；列在这里是为了让「为什么没做」可解释。
_PENDING_APPROVAL = frozenset(HUMAN_ONLY)


def _record(store, report_id: str, goal_id: str, action: str, payload: dict,
            status: str, detail: str = "") -> dict:
    action_id = uuid.uuid4().hex
    with store.connect() as conn:
        conn.executescript(_SCHEMA)
        conn.execute(
            "INSERT INTO companion_judge_actions(action_id,report_id,goal_id,action,"
            "payload_json,status,detail,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (action_id, report_id, goal_id, action,
             json.dumps(payload, ensure_ascii=False, default=str),
             status, detail[:800], time.time()),
        )
    return {"action_id": action_id, "goal_id": goal_id, "action": action,
            "status": status, "detail": detail[:800]}


async def apply_verdicts(store, report: JudgeReport, facts: dict, *,
                         report_id: str = "") -> list[dict]:
    """执行判决里的可执行动作。返回每条动作的执行结果。

    ``flag_drift`` 与 ``request_evidence`` 只写事件与账本，不改目标状态；
    ``pause_goal`` 用既有 ``control`` 走版本门；``reprioritize`` 走新加的窄方法。
    """
    goals = {g["goal_id"]: g for g in facts.get("goals") or []}
    out: list[dict] = []
    for verdict in report.verdicts:
        if verdict.action == "none":
            continue
        goal = goals.get(verdict.goal_id)
        if goal is None:
            out.append(_record(store, report_id, verdict.goal_id, verdict.action,
                               {}, "skipped", "目标不在本次事实范围内"))
            continue
        if verdict.action in _PENDING_APPROVAL:
            out.append(_record(store, report_id, verdict.goal_id, verdict.action,
                               {"reason": verdict.reason}, "pending_approval",
                               "改目标定义需用户确认，判官不自行动手"))
            continue
        try:
            out.append(_dispatch(store, report_id, verdict, goal))
        except Exception as exc:  # noqa: BLE001 - 单个动作失败不该中断其余动作
            out.append(_record(store, report_id, verdict.goal_id, verdict.action,
                               {"reason": verdict.reason}, "failed",
                               f"{type(exc).__name__}: {exc}"))
    return out


def _dispatch(store, report_id: str, verdict, goal: dict) -> dict:
    action = verdict.action
    payload = {"reason": verdict.reason, "evidence": verdict.evidence_refs,
               "arg": verdict.action_arg}

    if action == "reprioritize":
        if verdict.action_arg is None:
            return _record(store, report_id, verdict.goal_id, action, payload,
                           "skipped", "缺少优先级调整量")
        if goal.get("source") == "default":
            # 产品默认目标的排序是产品决定，不属于判官权限。真实踩过：把它从
            # -100 提到 10，直接压过用户目标，焦点随之偏走。
            return _record(store, report_id, verdict.goal_id, action, payload,
                           "skipped", "产品默认目标的优先级不由判官调整")
        return _reprioritize(store, report_id, verdict, goal, payload)

    if action == "pause_goal":
        if goal.get("user_paused"):
            # 用户显式暂停的目标不归判官管：再 pause 一次只会把「用户停的」
            # 和「判官停的」混成一回事，之后没人说得清是谁停的、该由谁恢复。
            return _record(store, report_id, verdict.goal_id, action, payload,
                           "skipped", "该目标已由用户暂停，判官不改动用户决定")
        if goal.get("version") is None:
            # 版本缺失时宁可不动：没有版本门就无法防止覆盖用户的新改动
            return _record(store, report_id, verdict.goal_id, action, payload,
                           "skipped", "缺少目标版本，无法走版本门")
        store.control(verdict.goal_id, goal["version"], "pause")
        return _record(store, report_id, verdict.goal_id, action, payload, "applied")

    if action == "throttle":
        if goal.get("user_paused"):
            # 与 pause_goal 同理：用户暂停的目标其节奏由用户决定，判官改它的
            # 唤醒间隔会把 user_paused 的语义冲淡（真实踩过：把 stalled 改成
            # wait，目标从「该动没动」变成「合法等待」，问题被自己的动作盖掉了）。
            return _record(store, report_id, verdict.goal_id, action, payload,
                           "skipped", "该目标已由用户暂停，判官不改动用户决定")
        # 只延长下次唤醒，不改阶段；周期单位秒，钳在 5 分钟到 6 小时
        seconds = max(300, min(21600, (verdict.action_arg or 1800)))
        store.defer(verdict.goal_id, f"judge:降速 {verdict.reason}", delay=seconds,
                    phase_id=goal.get("phase_id"))
        return _record(store, report_id, verdict.goal_id, action,
                       {**payload, "seconds": seconds}, "applied")

    if action in {"flag_drift", "request_evidence"}:
        with store.connect() as conn:
            store.event(conn, verdict.goal_id, f"judge_{action}",
                        {"reason": verdict.reason, "evidence": verdict.evidence_refs})
        return _record(store, report_id, verdict.goal_id, action, payload, "applied")

    return _record(store, report_id, verdict.goal_id, action, payload,
                   "skipped", f"未实现的动作：{action}")


def recent_actions(store, limit: int = 20) -> list[dict]:
    with store.connect() as conn:
        conn.executescript(_SCHEMA)
        rows = conn.execute(
            "SELECT * FROM companion_judge_actions ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
        out.append(item)
    return out



def _reprioritize(store, report_id: str, verdict, goal: dict, payload: dict) -> dict:
    """按增量调整优先级，并守住两条不会体现在日志里的红线。

    一、**只能提量、不能提绝对值。** 判官看不到别的目标的真实分布，给它写死
    绝对值的能力，它就会把 -100 拉到 10。
    二、**不能越过用户目标。** 用户设的排序是用户的决定，判官最多在用户目标
    之间重排，不能把产品默认目标或系统目标顶到用户目标之上。
    """
    current = int(goal.get("priority") or 0)
    delta = int(verdict.action_arg or 0)
    target = current + delta

    if verdict.action_arg is not None and delta > 0 and goal.get("source") != "user":
        user_top = _top_user_priority(store)
        if user_top is not None and target > user_top:
            return _record(store, report_id, verdict.goal_id, "reprioritize", payload,
                           "skipped", f"不得越过用户目标优先级 {user_top}")

    from tlb_agent.core.companion_goals import PRIORITY_MAX, PRIORITY_MIN
    target = max(PRIORITY_MIN, min(PRIORITY_MAX, target))
    store.set_priority(verdict.goal_id, target, f"judge:{verdict.reason}",
                       expected_version=goal.get("version"))
    return _record(store, report_id, verdict.goal_id, "reprioritize",
                   {**payload, "from": current, "to": target}, "applied")


def _top_user_priority(store) -> int | None:
    with store.connect() as conn:
        row = conn.execute(
            "SELECT MAX(priority) FROM companion_goals "
            "WHERE source='user' AND status NOT IN ('ended','completed')"
        ).fetchone()
    return row[0] if row and row[0] is not None else None
