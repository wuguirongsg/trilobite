"""Read-only projection: what a goal is waiting for, and when it last moved.

Derived entirely from existing columns — no new write paths and no change to the
state machine. The point is to make "alive but stuck" distinguishable from
"legitimately waiting", which the Host currently cannot tell apart because
``/health`` only answers whether the process runs.
"""
from __future__ import annotations

import time

# stage → (kind, 说明)
#
# ``working`` means the goal is supposed to be advancing right now. Every other
# kind is a legitimate wait: reporting those as stalled would make the signal
# useless, because waiting for a human or a long build is normal.
STAGE_WAIT: dict[str, tuple[str, str]] = {
    'plan': ('working', '正在准备流程与任务图'),
    'execute': ('working', '正在执行已批准的步骤'),
    'evaluate': ('working', '正在评估执行结果'),
    'reconcile': ('working', '正在对账工具回执'),
    'running': ('working', '认知轮执行中'),
    'observe': ('evidence', '等待新的主运行证据'),
    'wait': ('scheduled', '等待下次自动检查'),
    'scheduled_wait': ('scheduled', '等待排期窗口'),
    'resource_wait': ('resource', '等待项目写入或其他任务完成'),
    'policy_blocked': ('policy', '行动规则过期或阶段工具预算已用完'),
    'awaiting_decision': ('user_decision', '等待你在目标管理页决定'),
    'user_paused': ('user_paused', '你已暂停这个目标'),
}

LEGAL_WAIT_KINDS = frozenset({
    'evidence', 'scheduled', 'resource', 'policy', 'user_decision', 'user_paused',
})

# 15 minutes of no movement while the goal claims to be working.
STALL_SECONDS = 900


def describe(stage: str) -> tuple[str, str]:
    """Map a stage to (kind, human reason); unknown stages degrade, never raise."""
    return STAGE_WAIT.get(stage, ('unknown', f'未识别的阶段：{stage}'))


def last_progress_at(goal: dict, nodes: list[dict]) -> float:
    """Most recent moment the goal actually moved.

    Deliberately not a heartbeat: only admission (``last_scheduled_at``) and
    node state changes count. A run that is merely alive without touching either
    is not progress, so ``updated_at`` on the goal row is not used — it moves on
    every ``defer`` and would make every wait look like progress.
    """
    values = [goal.get('last_scheduled_at') or 0]
    values.extend(node.get('updated_at') or 0 for node in nodes)
    return float(max(values)) if values else 0.0


# 非 active 的 goal.status：调度器根本不会调度它，因此「没动」不是停滞。
# 之前投影只读 stage、不读 status，于是 status=paused 却停在 stage=reconcile
# 的目标被判成 stalled——而 ``due_goals()`` 只查 status='active'，它连一次
# 调度机会都没有。判官据此反复输出「原地打转」，实际是投影在指控一个已被
# 用户关掉的目标。stage='user_paused' 在写入端从未被设置，所以那条映射没有
# 兜住这种组合。
#
# 'paused' 有两种来源，不能一概而论：
#   - source='user'/'agent'：用户或 B 主动暂停，属于控制态
#   - source='default'：产品默认目标出厂就是 paused（见 companion_goals 建表
#     INSERT 的 'paused'），表示「尚未启用」，不是任何人关掉的
# 两者对 stall 的结论一样（都不该报 stalled），但 kind 要如实区分，否则
# 判官会把「默认目标还没启用」读成「用户不要这个目标」。
CONTROL_STATES: dict[str, tuple[str, str]] = {
    'paused': ('user_paused', '目标已暂停，不参与调度'),
    'ended': ('ended', '目标已结束'),
    'completed': ('ended', '目标已完成'),
}


def _control(goal: dict) -> tuple[str, str] | None:
    control = CONTROL_STATES.get(str(goal.get('status') or ''))
    if control is None:
        return None
    if goal.get('status') == 'paused' and goal.get('source') == 'default':
        return ('not_enabled', '产品默认目标尚未启用，不参与调度')
    return control


def project(goal: dict, nodes: list[dict], run_active: bool, now: float | None = None) -> dict:
    """One goal's observable status. Read-only; callers must not persist the result."""
    now = time.time() if now is None else now
    kind, reason = describe(goal.get('stage', ''))
    progressed = last_progress_at(goal, nodes)
    control = _control(goal)
    if control is not None and not run_active and kind == 'working':
        # 只覆盖「自称在干活」的 stage。控制态优先于 stage 判定，因为判「停滞」
        # 的前提是它本该在推进；而 ``due_goals()`` 只查 status='active'，
        # 暂停目标连一次调度机会都没有。之前投影不读 status，status=paused
        # 却停在 stage=reconcile 的目标被判 stalled，判官据此反复输出
        # 「原地打转」——它在指控一个已经被用户关掉的目标。
        # stage='user_paused' 在写入端从未被设置（pause 只改 status），
        # 所以那条 STAGE_WAIT 映射没有兜住这种组合。
        # 已有合法等待 kind 的保持原样：那比「已暂停」更有信息量，且同样是
        # legal_wait，不影响判官「该动没动」的区分。
        kind, reason = control
        state = 'legal_wait'
    elif kind in LEGAL_WAIT_KINDS:
        state = 'legal_wait'
    elif run_active:
        # A live run owns its own timing. Detecting a stall *inside* a run needs
        # run event timestamps, which this projection deliberately does not read.
        state = 'progressing'
    elif goal.get('inflight_run_id'):
        # Same reasoning when the caller cannot reach the supervisor: an in-flight
        # run must never be reported as stalled just because we did not look it up.
        state = 'progressing'
    elif progressed and now - progressed > STALL_SECONDS:
        state = 'stalled'
    elif progressed:
        state = 'progressing'
    else:
        state = 'alive'
    return {
        'goal_id': goal['goal_id'],
        'statement': (goal.get('statement') or '')[:120],
        'stage': goal.get('stage'),
        'state': state,
        'waiting_for': {'kind': kind, 'reason': reason},
        'last_progress_at': progressed or None,
        'since_progress_seconds': round(now - progressed, 1) if progressed else None,
        'next_wake_at': goal.get('next_wake_at'),
        'inflight_run_id': goal.get('inflight_run_id'),
        'reason': (goal.get('reason') or '')[:400],
    }
