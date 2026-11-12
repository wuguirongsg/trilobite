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


def project(goal: dict, nodes: list[dict], run_active: bool, now: float | None = None) -> dict:
    """One goal's observable status. Read-only; callers must not persist the result."""
    now = time.time() if now is None else now
    kind, reason = describe(goal.get('stage', ''))
    progressed = last_progress_at(goal, nodes)
    if kind in LEGAL_WAIT_KINDS:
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
