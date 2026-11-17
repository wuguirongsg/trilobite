"""宏观判官：只读外部痕迹，判方向 / 代价 / 细节 / 排序，不参与执行。

三个必须守住的边界（任何一条破了，判官就变成第二个坑）：

1. **输入只装外部痕迹。** B 自己写的 ``reason`` / ``public_update`` 一律不进输入。
   把自我叙述当进展证据，判断就退化成复述 B 的心情——那正是 F3「判官与被判者
   共用同一来源」的翻版，只是换了 prompt。
2. **不判「完成」。** 判据是「有没有跑偏 / 单位代价是否合理 / 是否陷在细节 /
   排序对不对」，与 ``success_signal`` 无关。这既是设计选择也是必要约束：过程型
   目标（如「持续改进 Trilobite」）没有终态，用完成度去判只会永远输出无信息结论。
3. **判官不在执行路径上。** 它只产出判决书，落库后由规则层决定是否执行；
   当前阶段只记录不执行。模型超时、不可用、输出无法解析一律 fail open（记为
   unavailable），绝不因为判官挂了就动目标。

动作分级由代码而非模型决定：模型可以建议「调优先级」，但改 ``statement`` /
``success_signal`` / 宣告完成这三类**永远**不在白名单里——那条红线是终点线的
定义权，给了判官它就能让任何目标「看起来完成了」。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from tlb_agent.core.companion_agenda import build_agenda

# 判官只能提这几类动作。刻意不含改目标定义 / 改验收 / 宣告完成。
ACTION_WHITELIST = frozenset({
    "reprioritize",   # 调优先级（区间受限）
    "throttle",       # 调唤醒间隔
    "pause_goal",     # 暂停某目标（可反悔）
    "request_evidence",  # 要求补证据
    "flag_drift",     # 打上「疑似跑偏」标记
})

# 判官永远不能自己执行的动作，只能提修订给用户。
HUMAN_ONLY = frozenset({
    "edit_statement", "edit_success_signal", "declare_complete", "merge_goals",
})

_TIMEOUT_SECONDS = 45.0
_MIN_INTERVAL = 6 * 3600      # 同一目标两次判决之间的冷却，避免用判决代替进展
_DEFAULT_WINDOW = 7 * 86400   # 事实窗口：一周
# 判官对优先级只能提「增量」，不能提绝对值。真实踩过：它把 -100 的系统默认
# 目标直接设成 10，压过用户目标 priority=1，焦点随之切换——用户设定的排序被
# 产品默认目标顶掉，而动作本身「成功」了，从执行结果上看不出任何异常。
_MAX_PRIORITY_DELTA = 3
# 一个目标最多连续被判几次问题。超过就不再以「还有问题」为由出庭：判官说
# 十次「有问题」不构成解决，重复出庭不能当成进展。
_MAX_REPEAT_FLAGS = 3
# 单仓库 git 取证超时。判官不在主路径上，取证慢一点可以接受，但不能把
# 判定拖成分钟级——超时就标 unavailable，让判官按缺证据处理。
_GIT_TIMEOUT = 3.0
# 单仓库最多看多少条提交。窗口内提交数本身是要报的数字，但 `--name-only`
# 会为每条提交展开文件列表，无限量在大仓库上会爆掉输出。
_GIT_MAX_COMMITS = 200


def _flag_count(goal: dict) -> int:
    try:
        return int(goal.get("recent_flags") or 0)
    except (TypeError, ValueError):
        return 0


def _project_roots(project_ids: list[str]) -> dict[str, Any]:
    """按 project_id 查登记项目目录。只读打开 trilobite.db，绝不写。

    判官要的只是「这个目标在哪个仓库里干活」，不需要工作区激活状态；
    直接读 projects 表比穿 registered_project_root 少一层（那个函数还要求
    传入 vault 且校验包含关系，对判官是多余的约束）。
    """
    ids = [pid for pid in dict.fromkeys(project_ids) if pid]
    if not ids:
        return {}
    try:
        from tlb_agent.core.paths import data_root

        db = Path(data_root()) / "trilobite.db"
        if not db.is_file():
            return {}
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
    except Exception:  # noqa: BLE001 - 登记库不可读就不取证，不影响判决
        return {}
    try:
        rows = conn.execute(
            f"SELECT id, path FROM projects WHERE id IN ({','.join('?' * len(ids))})",
            tuple(ids),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return {}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    return {row[0]: row[1] for row in rows if row[1]}


def _git(root: str, since: float, now: float) -> dict:
    """在给定仓库里取只读取证：提交数、涉及文件数、最后提交时刻。

    刻意**不读提交说明**。B 写的提交信息属于自我叙述，和 ``reason`` 同类；
    判官一旦开始读它，判断就退化成复述 B 的心情。只数事实：
    有几个提交、动了几份文件、最近一次是什么时候。

    命令参数固定、不拼接任何外部输入；用 ``--`` 收尾避免路径被解释成选项。
    超时/非仓库/无 git 一律降级为 unavailable，而不是抛给上层。
    """
    since_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(since))
    try:
        out = subprocess.run(
            ["git", "-C", root, "log", f"--since={since_iso}",
             f"--max-count={_GIT_MAX_COMMITS}", "--name-only",
             "--pretty=format:__C__%H%x09%at", "--"],
            capture_output=True, text=True, timeout=_GIT_TIMEOUT,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},  # 只读：不抢 index 锁
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"root": root, "available": False, "error": type(exc).__name__}
    if out.returncode != 0:
        return {"root": root, "available": False,
                "error": (out.stderr or "git_failed").strip()[:120]}
    commits = 0
    files: set[str] = set()
    last_at = 0.0
    for line in out.stdout.splitlines():
        if line.startswith("__C__"):
            commits += 1
            _, _, stamp = line.partition("\t")
            if stamp.isdigit():
                last_at = max(last_at, float(stamp))
        elif line.strip():
            files.add(line.strip())
    return {
        "root": root,
        "available": True,
        "commits": commits,
        "files": len(files),
        "last_commit_ago_seconds": round(now - last_at) if last_at else None,
        "truncated": commits >= _GIT_MAX_COMMITS,
    }

_SYSTEM = """你是长期自主智能体的方向审查员。你只看外部痕迹，判断这条路线还值不值得继续。

你能看到的只有系统事实：每个目标的声明、优先级、节点结构、成本、停滞状态、计划改写次数，
以及**仓库取证**（近窗口的提交数、涉及文件数、最近提交时间）。
你看不到智能体自己写了什么评价——这是故意的。它说自己「正在推进」不算证据，
但仓库里的提交是真的发生了。**节点取消不等于没干活**：计划重排会把旧节点标记为
取消，代码却在同时向前走。判断「是否陷在细节」必须同时看节点与仓库，只看节点
会把「边干边改计划」误判成「原地打转」。

你要回答四件事，都不是「做完了没有」：

1. 方向：实际产出还在往目标声明的方向走，还是已经偏到别的事情上？
2. 代价：花掉的钱和时间换来了什么？哪个目标在烧钱不办事？
3. 细节：是不是陷在细节里？看三个信号——节点全在一层（没真拆过）、
   计划改写次数远多于完成节点数（反复重排但不前进）、**仓库无提交**。
   若仓库有持续提交而节点大量取消，那是计划在重排，不是原地打转。
4. 排序：现在最该做的确实是当前这个目标吗？有没有更该先做的被压着？

「用户暂停=True」的目标是用户显式停的，不是系统卡住。对它只做分析和提醒，
不要建议暂停（它已经停了）、也不要把它的静止算成故障。

判据必须落在给定的事实上。不要臆测没给你的信息，不要复述目标的自我描述，
不要因为「看起来还在跑」就判没问题——空转看起来也在跑。

每个 verdict 的 evidence_refs 必须引用给定事实里的依据，格式为 <goal_id>#<字段名>，
字段名取 priority / state / cost / nodes / activity / repo 之一。没有可引用依据的判决不要输出。
仓库取证显示「不可用」时，不得把缺失的仓库证据当成「没有提交」。

输出一行 JSON，不要代码围栏：
{"overall":"一句话总体判断","verdicts":[{"goal_id":"...","verdict":"on_track|drifting|over_cost|stuck_in_detail|misranked","severity":"info|warn|critical","reason":"不超过80字，必须引用具体数字","evidence_refs":["<goal_id>#cost"],"action":"reprioritize|throttle|pause_goal|request_evidence|flag_drift|none","action_arg":4}],"cross_goal_note":"跨目标排序建议，没有就留空"}"""


class JudgeVerdict(BaseModel):
    """单目标的判决。``action`` 受白名单约束，``none`` 表示只报告不动手。"""

    model_config = ConfigDict(extra="forbid")

    goal_id: str
    verdict: Literal["on_track", "drifting", "over_cost", "stuck_in_detail", "misranked"]
    severity: Literal["info", "warn", "critical"] = "info"
    reason: str = Field(min_length=1, max_length=400)
    evidence_refs: list[str] = Field(default_factory=list, max_length=8,
                                     description='必须引用 facts 里的 <goal_id>#<字段> 形式依据')
    action: str = "none"
    action_arg: int | None = None


class JudgeReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall: str = Field(min_length=1, max_length=600)
    verdicts: list[JudgeVerdict] = Field(default_factory=list, max_length=12)
    cross_goal_note: str = Field(default="", max_length=600)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_judge_reports (
 report_id TEXT PRIMARY KEY, created_at REAL NOT NULL,
 trigger TEXT NOT NULL, status TEXT NOT NULL,
 facts_json TEXT NOT NULL, report_json TEXT NOT NULL,
 model TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS companion_judge_created ON companion_judge_reports(created_at);
"""


# ---------------------------------------------------------------- 事实装配

def _node_stats(store, goal_ids: list[str], *, since: float) -> dict[str, dict]:
    """节点结构统计：深度分布、状态分布、窗口内完成/取消数。

    这些是「是否陷在细节」的唯一硬信号。刻意不读节点标题——标题是 B 写的，
    读它就等于把自我叙述引回输入。
    """
    out: dict[str, dict] = {gid: {"total": 0, "by_status": {}, "max_depth": 0,
                                  "completed_recent": 0, "cancelled": 0} for gid in goal_ids}
    if not goal_ids:
        return out
    try:
        with store.connect() as conn:
            rows = conn.execute(
                "SELECT goal_id, depth, status, updated_at FROM companion_goal_nodes "
                f"WHERE goal_id IN ({','.join('?' * len(goal_ids))})",
                tuple(goal_ids),
            ).fetchall()
    except Exception:  # noqa: BLE001 - 度量缺失不该让判官整体不可用
        return out
    for row in rows:
        bucket = out.get(row["goal_id"])
        if bucket is None:
            continue
        bucket["total"] += 1
        bucket["by_status"][row["status"]] = bucket["by_status"].get(row["status"], 0) + 1
        bucket["max_depth"] = max(bucket["max_depth"], int(row["depth"] or 0))
        if row["status"] == "completed" and (row["updated_at"] or 0) >= since:
            bucket["completed_recent"] += 1
        if row["status"] == "cancelled":
            bucket["cancelled"] += 1
    return out


def _rewrite_stats(store, goal_ids: list[str], *, since: float) -> dict[str, dict]:
    """计划改写与周期次数。改写多、完成少 = 用重排代替进展。"""
    out: dict[str, dict] = {gid: {"plan_rewrites": 0, "cycles": 0, "pauses": 0} for gid in goal_ids}
    if not goal_ids:
        return out
    try:
        with store.connect() as conn:
            rows = conn.execute(
                "SELECT goal_id, kind, COUNT(*) AS n FROM companion_goal_events "
                f"WHERE goal_id IN ({','.join('?' * len(goal_ids))}) AND created_at>=? "
                "AND kind IN ('planned','cycle_started','pause') GROUP BY goal_id, kind",
                (*goal_ids, since),
            ).fetchall()
    except Exception:  # noqa: BLE001
        return out
    mapping = {"planned": "plan_rewrites", "cycle_started": "cycles", "pause": "pauses"}
    for row in rows:
        key = mapping.get(row["kind"])
        if key and row["goal_id"] in out:
            out[row["goal_id"]][key] = int(row["n"])
    return out


def _flag_history(store, goal_ids: list[str], *, since: float) -> dict[str, int]:
    """每个目标在窗口内被判决过几次（任意 verdict，除 on_track）。

    存在的理由很具体：判官的动作会改变它自己的触发条件。``throttle`` 把 stage
    改成 ``wait``，目标于是从 ``stalled`` 变成 ``legal_wait``；``pause_goal`` 同理。
    若不记住「这个目标刚被判过问题」，闸门下次就会认为它一切正常，判官永远
    看不到自己没解决的问题——判决动作掩盖了判决依据。

    这里只数次数，不读判决文本：读文本等于把判官自己的叙述当成事实来源。
    """
    out: dict[str, int] = {gid: 0 for gid in goal_ids}
    if not goal_ids:
        return out
    try:
        with store.connect() as conn:
            rows = conn.execute(
                "SELECT report_json FROM companion_judge_reports "
                "WHERE created_at>=? AND status='ok' ORDER BY created_at DESC LIMIT 200",
                (since,),
            ).fetchall()
    except Exception:  # noqa: BLE001 - 表还没建时视为没有历史
        return out
    for row in rows:
        try:
            verdicts = json.loads(row["report_json"] or "{}").get("verdicts") or []
        except Exception:  # noqa: BLE001
            continue
        for verdict in verdicts:
            gid = verdict.get("goal_id")
            if gid in out and verdict.get("verdict") != "on_track":
                out[gid] += 1
    return out


def collect_facts(store, *, window_seconds: int = _DEFAULT_WINDOW,
                  now: float | None = None) -> dict:
    """装配判官输入：只有外部痕迹，没有一句自述。

    返回结构直接进模型，因此字段名即语义；不要在这里塞 ``reason`` 之类的字段。
    """
    now = time.time() if now is None else now
    since = now - window_seconds
    goals = [g for g in store.snapshot()["goals"] if g["status"] not in {"ended", "completed"}]
    agenda = build_agenda(store, goals)
    ids = [g["goal_id"] for g in agenda]
    nodes = _node_stats(store, ids, since=since)
    rewrites = _rewrite_stats(store, ids, since=since)
    flagged = _flag_history(store, ids, since=since)
    repo = _repo_evidence(goals, since=since, now=now)

    items = []
    for item in agenda:
        gid = item["goal_id"]
        items.append({
            "goal_id": gid,
            "statement": item["statement"],
            "priority": item["priority"],
            "version": item.get("version"),
            "phase_id": item.get("phase_id"),
            "source": item.get("source"),
            "user_paused": item.get("status") == "paused" and item.get("source") == "user",
            "status": item["status"],
            "state": item["state"],
            "waiting_for": (item.get("waiting_for") or {}).get("kind"),
            "since_progress_seconds": item["since_progress_seconds"],
            "cost": item["cost"],
            "is_current": item["is_current"],
            "nodes": nodes.get(gid, {}),
            "activity": rewrites.get(gid, {}),
            "recent_flags": flagged.get(gid, 0),
            "repo": repo.get(gid, {"available": False, "error": "no_project"}),
        })
    return {
        "collected_at": now,
        "window_seconds": window_seconds,
        "goals": items,
        "evidence_ids": _evidence_ids(items),
    }


def _repo_evidence(agenda: list[dict], *, since: float, now: float) -> dict[str, dict]:
    """每个目标的仓库取证。同一 project 只跑一次 git（多目标共用仓库很常见）。"""
    roots = _project_roots([item.get("project_id") for item in agenda])
    if not roots:
        return {}
    cache: dict[str, dict] = {}
    out: dict[str, dict] = {}
    for item in agenda:
        pid = item.get("project_id")
        root = roots.get(pid) if pid else None
        if not root:
            continue
        if root not in cache:
            cache[root] = _git(root, since, now)
        out[item["goal_id"]] = cache[root]
    return out


def _evidence_ids(items: list[dict]) -> list[str]:
    """判官唯一被允许引用的依据。引用不在这份清单里的一律丢弃。"""
    out = []
    for item in items:
        gid = item["goal_id"]
        for suffix in ("cost", "state", "nodes", "activity", "priority", "repo"):
            out.append(f"{gid}#{suffix}")
    return out


def _render_repo(repo: dict) -> str:
    """仓库取证的渲染。拿不到证据时明确写「不可用」，不写成 0。

    写成 0 会被读成「这个窗口内没有任何提交」——那是一个断言，而实际是
    「我们没看见」。两者对判断的影响完全相反。
    """
    if not repo or not repo.get("available"):
        reason = (repo or {}).get("error") or "unavailable"
        return f"不可用（{reason}）——不作为「没有推进」的证据"
    ago = repo.get("last_commit_ago_seconds")
    ago_text = f"{round(ago / 3600)}小时前" if isinstance(ago, (int, float)) else "未知"
    note = "（已达上限，实际更多）" if repo.get("truncated") else ""
    return (f"提交={repo.get('commits', 0)}{note} 涉及文件={repo.get('files', 0)} "
            f"最近提交={ago_text}")


def render_payload(facts: dict) -> str:
    """把事实渲染成模型输入。保持紧凑：输入越干净，判断越准。"""
    lines = []
    for g in facts["goals"]:
        cost = g["cost"]
        measured = cost.get("measured_runs") or 0
        cost_note = "（未结算，不代表没花钱）" if measured == 0 and cost.get("runs") else ""
        lines.append(
            f"- goal_id={g['goal_id']}\n"
            f"  声明: {g['statement']}\n"
            f"  priority={g['priority']} status={g['status']} state={g['state']} "
            f"waiting_for={g['waiting_for']} 当前焦点={g['is_current']} "
            f"用户暂停={g.get('user_paused')}\n"
            f"  停滞: {g['since_progress_seconds']}秒\n"
            f"  成本: runs={cost.get('runs',0)} 已结算轮={measured} "
            f"model_calls={cost.get('model_calls',0)} "
            f"input_tokens={cost.get('input_tokens',0)} {cost_note}\n"
            f"  节点: 总数={g['nodes'].get('total',0)} 最大深度={g['nodes'].get('max_depth',0)} "
            f"近窗口完成={g['nodes'].get('completed_recent',0)} 已取消={g['nodes'].get('cancelled',0)} "
            f"状态分布={json.dumps(g['nodes'].get('by_status',{}), ensure_ascii=False)}\n"
            f"  活动: 计划改写={g['activity'].get('plan_rewrites',0)} "
            f"周期数={g['activity'].get('cycles',0)} 暂停={g['activity'].get('pauses',0)}\n"
            f"  仓库: {_render_repo(g.get('repo') or {})}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- 触发闸门

def _judgeable(goal: dict) -> bool:
    """这个目标是否处于「本该推进」的状态，即调度器会不会调度它。

    判官只该被「该动没动」触发。``status`` 非 active 的目标连一次调度机会
    都没有（``due_goals()`` 只查 status='active'），对它反复出庭产生的是同一份
    判决书，而判官的动作对它也全是空操作（reprioritize 被护栏挡、throttle 与
    pause_goal 对已暂停目标不生效）。真实表现：TUI 目标暂停后仍累计 7 次
    repeat_flagged，每次都说「原地打转」，而它根本没在跑。

    仍保留在 facts 里供跨目标比较，只是不再作为触发依据。
    """
    return str(goal.get("status") or "") == "active"


def should_judge(facts: dict, *, last_report_at: float | None,
                 now: float | None = None, min_interval: int = _MIN_INTERVAL) -> tuple[bool, str]:
    """规则先筛，只把灰区交给模型。

    空转时最需要判断，也最花钱；每轮都调就是用浪费诊断浪费。明显有推进的
    直接放过，明显合法等待的也放过，只有停滞或高成本零产出才出庭。

    入参是 ``collect_facts`` 的结果而非议程：判定「高成本零产出」要同时看成本
    与节点完成数，而这两者分属不同聚合，议程里只有前者。

    ``recent_flags`` 参与判定，因为判官的动作会改写它自己的触发条件：``throttle``
    把 stage 改成 wait、``pause_goal`` 把状态改成 paused，两者都会让目标从
    ``stalled`` 变成 ``legal_wait``。只看 state 的话，判官一旦动手，下次就再也
    看不到问题——等于自己掩盖自己。近期被判决过仍未自愈的目标，必须再出庭。

    但闸门只看**会被调度**的目标（``_judgeable``）：对不参与调度的目标反复
    出庭，判决书必然是同一份，动作也全是空操作，那不是监督而是噪音。
    """
    now = time.time() if now is None else now
    goals = [g for g in (facts.get("goals") or []) if _judgeable(g)]
    if last_report_at and now - last_report_at < min_interval:
        return False, "cooldown"
    if not goals:
        return False, "no_active_goals"
    # 但也不能无限重判：判官说「还有问题」说十次也解决不了问题。超过上限后
    # 交回确定性路径（stalled / cost_without_progress），或者直接保持沉默，
    # 不把「反复出庭」当成一种进展。
    if any(0 < _flag_count(g) <= _MAX_REPEAT_FLAGS for g in goals):
        return True, "repeat_flagged"
    if all(g.get("state") == "legal_wait" for g in goals):
        return False, "all_legal_wait"
    if any(g.get("state") == "stalled" for g in goals):
        return True, "stalled"
    burned = [
        g for g in goals
        if (g.get("cost") or {}).get("model_calls")
        and not (g.get("nodes") or {}).get("completed_recent")
    ]
    if burned:
        return True, "cost_without_progress"
    return False, "healthy"


# ---------------------------------------------------------------- 模型调用

def _flatten(content: Any) -> str:
    if isinstance(content, list):
        return "".join(
            str(i.get("text") or "") if isinstance(i, dict) else str(i) for i in content
        )
    return str(content or "")


def _parse(text: str) -> JudgeReport | None:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        return JudgeReport.model_validate(json.loads(match.group(0)))
    except Exception:  # noqa: BLE001 - 含 pydantic 校验失败，一律视为无法解析
        return None


def sanitize(report: JudgeReport, facts: dict) -> JudgeReport:
    """丢弃越界引用与非法动作。模型说了不算，白名单说了算。

    - ``evidence_refs`` 里没有一条能在 ``facts.evidence_ids`` 中找到 → 丢掉这条
      verdict：依据不可核实的判决不收，否则判决书无法被复核。
    - 动作不在白名单（含 ``edit_statement`` 等人类专属动作）→ 降为 ``none``，
      只报告不动手。这条不能靠提示词约束，必须由代码兜底。
    """
    allowed = set(facts.get("evidence_ids") or [])
    known_goals = {g["goal_id"] for g in facts.get("goals") or []}
    kept: list[JudgeVerdict] = []
    for verdict in report.verdicts:
        if verdict.goal_id not in known_goals:
            continue
        refs = [r for r in verdict.evidence_refs if r in allowed]
        if not refs:
            continue
        if verdict.action not in ACTION_WHITELIST:
            verdict = verdict.model_copy(update={"action": "none", "action_arg": None})
        if verdict.action == "reprioritize" and verdict.action_arg is not None:
            # 只看增量方向与幅度：绝对取值由动作层按当前值算，避免判官把
            # 一个 -100 的目标直接拉到 10 而越过用户目标（真实发生过）。
            verdict = verdict.model_copy(
                update={"action_arg": max(-_MAX_PRIORITY_DELTA, min(_MAX_PRIORITY_DELTA, verdict.action_arg))}
            )
        kept.append(verdict.model_copy(update={"evidence_refs": refs}))
    return report.model_copy(update={"verdicts": kept})


async def judge(facts: dict, *, session_id: str = "") -> tuple[JudgeReport | None, str, str]:
    """调一次判定。返回 (报告, 状态, 错误)。fail open：拿不到就返回 None。

    无工具、独立上下文：不继承 B 的对话，因此看不见 B 的自我叙述。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    from tlb_agent.core.llm import get_llm

    payload = render_payload(facts)
    try:
        llm = get_llm(session_id=session_id or None)
        response = await asyncio.wait_for(
            llm.ainvoke([SystemMessage(content=_SYSTEM), HumanMessage(content=payload)]),
            timeout=_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        return None, "unavailable", "judge_timeout"
    except Exception as exc:  # noqa: BLE001 - 模型缺失/网络/鉴权
        return None, "unavailable", f"{type(exc).__name__}: {exc}"[:400]

    report = _parse(_flatten(getattr(response, "content", "")))
    if report is None:
        return None, "unparsed", "judge_unparsed"
    return sanitize(report, facts), "ok", ""


# ---------------------------------------------------------------- 落库

class JudgeStore:
    """判决书落库。只读回顾用；执行与否由调用方决定，本类不做任何执行。"""

    def __init__(self, goals):
        self.goals = goals
        with goals.connect() as conn:
            conn.executescript(_SCHEMA)

    def save(self, *, trigger: str, facts: dict, report: JudgeReport | None,
             status: str, model: str = "", error: str = "") -> str:
        report_id = uuid.uuid4().hex
        with self.goals.connect() as conn:
            conn.execute(
                "INSERT INTO companion_judge_reports(report_id,created_at,trigger,status,"
                "facts_json,report_json,model,error) VALUES (?,?,?,?,?,?,?,?)",
                (report_id, time.time(), trigger, status,
                 json.dumps(facts, ensure_ascii=False, default=str),
                 json.dumps(report.model_dump() if report else {}, ensure_ascii=False),
                 model, error),
            )
        return report_id

    def last_report_at(self) -> float | None:
        with self.goals.connect() as conn:
            row = conn.execute(
                "SELECT MAX(created_at) FROM companion_judge_reports WHERE status='ok'"
            ).fetchone()
        return row[0] if row and row[0] else None

    def recent(self, limit: int = 20) -> list[dict]:
        with self.goals.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM companion_judge_reports ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["report"] = json.loads(item.pop("report_json") or "{}")
            item.pop("facts_json", None)  # 事实体积大，列表接口不回传
            out.append(item)
        return out



# ---------------------------------------------------------------- 编排入口

class JudgeOutcome(BaseModel):
    """一次判定的完整结果：出没出庭、判了什么、有没有真的动手。"""

    model_config = ConfigDict(extra="forbid")

    ran: bool = False
    trigger: str = ""
    status: str = "skipped"
    report_id: str = ""
    report: JudgeReport | None = None
    applied: list[dict] = Field(default_factory=list)
    error: str = ""


async def run_judge(store, *, apply: bool = False, session_id: str = "",
                    now: float | None = None,
                    min_interval: int = _MIN_INTERVAL) -> JudgeOutcome:
    """触发闸门 → 装配事实 → 判定 → 落库 →（可选）执行。

    ``apply=False`` 是默认值，也是当前阶段的正确用法：先跑一段时间拿到真实
    分布，再决定阈值。判决书本身已经落库，事后可以复算准确率。

    执行范围只有轻/中级动作，且每一项都走既有公开方法（``set_priority`` 等），
    不直接写 SQL。改声明/改验收/宣告完成永远不在执行范围内——那些只能提修订。
    """
    facts = collect_facts(store, now=now)
    jstore = JudgeStore(store)
    allowed, trigger = should_judge(facts, last_report_at=jstore.last_report_at(),
                                    now=now, min_interval=min_interval)
    if not allowed:
        return JudgeOutcome(ran=False, trigger=trigger, status="skipped")

    report, status, error = await judge(facts, session_id=session_id)
    report_id = jstore.save(trigger=trigger, facts=facts, report=report,
                            status=status, error=error)
    outcome = JudgeOutcome(ran=True, trigger=trigger, status=status,
                           report_id=report_id, report=report, error=error)
    if report is None or not apply:
        return outcome

    from tlb_agent.core.companion_judge_actions import apply_verdicts

    outcome.applied = await apply_verdicts(store, report, facts, report_id=report_id)
    return outcome
