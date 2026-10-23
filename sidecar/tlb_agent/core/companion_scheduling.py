"""Durable, work-conserving 3:1 admission for B cycles and A task turns.

Callers filter actual readiness first. Ranking never spends a service turn;
recording admission shares the caller's transaction and is receipt-idempotent.
The ratio is over admissions, never a claim about tokens or wall-clock shares.
"""
from __future__ import annotations

import time

USER_WEIGHT = 3
AGING_EVERY = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_schedule_state (
 lane TEXT PRIMARY KEY, dispatch_seq INTEGER NOT NULL DEFAULT 0,
 user_streak INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS companion_schedule_ready (
 lane TEXT NOT NULL, bucket TEXT NOT NULL, source TEXT NOT NULL,
 priority INTEGER NOT NULL, ready_since INTEGER, last_served INTEGER NOT NULL DEFAULT 0,
 service_count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(lane,bucket)
);
CREATE TABLE IF NOT EXISTS companion_schedule_dispatches (
 receipt_id TEXT PRIMARY KEY, lane TEXT NOT NULL, dispatch_seq INTEGER NOT NULL,
 bucket TEXT NOT NULL, source TEXT NOT NULL, phase_id TEXT,
 priority INTEGER NOT NULL, effective_priority INTEGER NOT NULL, wait_turns INTEGER NOT NULL,
 reason TEXT NOT NULL, started_at REAL NOT NULL, finished_at REAL,
 status TEXT NOT NULL DEFAULT 'admitted', run_id TEXT, tool_calls INTEGER NOT NULL DEFAULT 0,
 elapsed_seconds REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS companion_schedule_lane_seq ON companion_schedule_dispatches(lane,dispatch_seq);
"""


def rank(conn, lane: str, candidates: list[dict]) -> list[dict]:
    """Update ready ages, then choose a group and order goals within it."""
    conn.execute("INSERT OR IGNORE INTO companion_schedule_state(lane) VALUES (?)", (lane,))
    state = conn.execute("SELECT * FROM companion_schedule_state WHERE lane=?", (lane,)).fetchone()
    seq = state['dispatch_seq']
    by_bucket = {c['schedule_bucket']: c for c in candidates}
    for bucket, c in by_bucket.items():
        conn.execute("INSERT INTO companion_schedule_ready(lane,bucket,source,priority,ready_since) VALUES (?,?,?,?,?) "
                     "ON CONFLICT(lane,bucket) DO UPDATE SET source=excluded.source,priority=excluded.priority,"
                     "ready_since=COALESCE(companion_schedule_ready.ready_since,excluded.ready_since)",
                     (lane, bucket, c['schedule_source'], c['schedule_priority'], seq))
    for row in conn.execute("SELECT bucket FROM companion_schedule_ready WHERE lane=? AND ready_since IS NOT NULL", (lane,)).fetchall():
        if row['bucket'] not in by_bucket:
            conn.execute("UPDATE companion_schedule_ready SET ready_since=NULL WHERE lane=? AND bucket=?", (lane, row['bucket']))
    ready = {r['bucket']: r for r in conn.execute("SELECT * FROM companion_schedule_ready WHERE lane=?", (lane,))}
    sources = {c['schedule_source'] for c in candidates}
    preferred = 'default' if sources == {'default'} or (len(sources) == 2 and state['user_streak'] >= USER_WEIGHT) else 'user'
    reason = '另一组无可执行工作，借用空闲份额' if len(sources) < 2 else \
        '系统默认目标最低服务机会' if preferred == 'default' else '用户组优先，结合优先级与等待轮数选择'
    def key(c):
        row = ready[c['schedule_bucket']]
        waited = seq - row['ready_since']
        return (c['schedule_source'] != preferred, -(c['schedule_priority'] + waited // AGING_EVERY),
                row['last_served'], c.get('created_at', 0), c['schedule_bucket'])
    return [{**c, 'schedule_reason': reason} for c in sorted(candidates, key=key)]


def admit(conn, lane: str, candidate: dict, receipt_id: str, *, phase_id=None, run_id=None) -> None:
    if conn.execute("SELECT 1 FROM companion_schedule_dispatches WHERE receipt_id=?", (receipt_id,)).fetchone():
        return
    state = conn.execute("SELECT * FROM companion_schedule_state WHERE lane=?", (lane,)).fetchone()
    if state is None:
        rank(conn, lane, [candidate])
        state = conn.execute("SELECT * FROM companion_schedule_state WHERE lane=?", (lane,)).fetchone()
    ready = conn.execute("SELECT * FROM companion_schedule_ready WHERE lane=? AND bucket=?", (lane, candidate['schedule_bucket'])).fetchone()
    waited = state['dispatch_seq'] - ready['ready_since'] if ready and ready['ready_since'] is not None else 0
    seq = state['dispatch_seq'] + 1
    sources = {r[0] for r in conn.execute("SELECT DISTINCT source FROM companion_schedule_ready WHERE lane=? AND ready_since IS NOT NULL", (lane,))}
    streak = min(USER_WEIGHT, state['user_streak'] + 1) if candidate['schedule_source'] == 'user' and len(sources) == 2 else 0
    conn.execute("UPDATE companion_schedule_state SET dispatch_seq=?,user_streak=? WHERE lane=?", (seq, streak, lane))
    conn.execute("INSERT INTO companion_schedule_ready(lane,bucket,source,priority,ready_since,last_served,service_count) "
                 "VALUES (?,?,?,?,?,?,1) ON CONFLICT(lane,bucket) DO UPDATE SET ready_since=excluded.ready_since,"
                 "last_served=excluded.last_served,service_count=service_count+1",
                 (lane, candidate['schedule_bucket'], candidate['schedule_source'], candidate['schedule_priority'], seq, seq))
    conn.execute("INSERT INTO companion_schedule_dispatches(receipt_id,lane,dispatch_seq,bucket,source,phase_id,"
                 "priority,effective_priority,wait_turns,reason,started_at,run_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (receipt_id, lane, seq, candidate['schedule_bucket'], candidate['schedule_source'], phase_id,
                  candidate['schedule_priority'], candidate['schedule_priority'] + waited // AGING_EVERY, waited,
                  candidate.get('schedule_reason', '直接接纳执行'), time.time(), run_id))


def finish(conn, receipt_id: str, status: str, *, run_id=None, tool_calls=0) -> None:
    # A can yield its claim while its model lane is busy. A later real run for
    # that same receipt fills in costs without charging another admission.
    conn.execute("UPDATE companion_schedule_dispatches SET status=?,finished_at=?,elapsed_seconds=MAX(0,?-started_at),"
                 "tool_calls=?,run_id=COALESCE(?,run_id) WHERE receipt_id=? AND (finished_at IS NULL "
                 "OR (status='interrupted' AND run_id IS NULL AND ? IS NOT NULL))",
                 (status, time.time(), time.time(), tool_calls, run_id, receipt_id, run_id))


def recover(conn, lane: str) -> None:
    conn.execute("UPDATE companion_schedule_dispatches SET status='interrupted',finished_at=? "
                 "WHERE lane=? AND finished_at IS NULL", (time.time(), lane))


def snapshot(conn) -> dict:
    lanes = {}
    for lane in ('b', 'a'):
        row = conn.execute("SELECT * FROM companion_schedule_state WHERE lane=?", (lane,)).fetchone()
        state = dict(row) if row else {'dispatch_seq': 0, 'user_streak': 0}
        totals = {r['source']: dict(r) for r in conn.execute(
            "SELECT source,COUNT(*) AS admissions,SUM(tool_calls) AS tool_calls,SUM(elapsed_seconds) AS elapsed_seconds "
            "FROM companion_schedule_dispatches WHERE lane=? GROUP BY source", (lane,))}
        last = conn.execute("SELECT * FROM companion_schedule_dispatches WHERE lane=? ORDER BY dispatch_seq DESC LIMIT 1", (lane,)).fetchone()
        lanes[lane] = {**state, 'next_group_when_both_ready': 'default' if state['user_streak'] >= USER_WEIGHT else 'user',
                       'totals': totals, 'last_dispatch': dict(last) if last else None}
    return {'user_weight': USER_WEIGHT, 'default_weight': 1, 'aging_every': AGING_EVERY, 'lanes': lanes}


def budget_available(conn, goal_id: str, phase_id: str) -> bool:
    """A admission must honor the same explicit policy budget as B selection."""
    import json
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    policy = None
    if 'companion_goal_policies' in tables:
        row = conn.execute("SELECT policy_json FROM companion_goal_policies WHERE goal_id=?", (goal_id,)).fetchone()
        policy = json.loads(row[0]) if row else None
    policy = policy or {'expires_at': None, 'max_tool_calls': 500}
    if policy['expires_at'] and policy['expires_at'] <= time.time():
        return False
    used = conn.execute("SELECT COUNT(*) FROM companion_goal_action_usage WHERE goal_id=? AND phase_id=?", (goal_id, phase_id)).fetchone()[0] \
        if 'companion_goal_action_usage' in tables else 0
    return used < policy['max_tool_calls']
