import time

from tlb_agent.core.companion_goal_status import describe, last_progress_at, project


def goal(**extra):
    base = {
        "goal_id": "g1", "statement": "修复工具错误", "stage": "wait", "reason": "",
        "last_scheduled_at": 0.0, "next_wake_at": None, "inflight_run_id": None,
        "updated_at": 0.0,
    }
    base.update(extra)
    return base


def node(**extra):
    base = {"node_id": "n1", "status": "ready", "updated_at": 0.0}
    base.update(extra)
    return base


def test_legal_waits_are_never_reported_as_stalled():
    old = time.time() - 10_000
    for stage in ("awaiting_decision", "user_paused", "policy_blocked",
                  "resource_wait", "wait", "observe", "scheduled_wait"):
        result = project(goal(stage=stage, last_scheduled_at=old), [node(updated_at=old)], run_active=False)
        assert result["state"] == "legal_wait", stage
        assert result["waiting_for"]["kind"] != "working"


def test_working_goal_without_recent_progress_is_stalled():
    old = time.time() - 10_000
    result = project(goal(stage="execute", last_scheduled_at=old), [node(updated_at=old)], run_active=False)
    assert result["state"] == "stalled"
    assert result["waiting_for"]["kind"] == "working"
    assert result["since_progress_seconds"] > 900


def test_recent_node_change_counts_as_progress():
    recent = time.time() - 30
    result = project(goal(stage="execute", last_scheduled_at=recent - 100),
                     [node(updated_at=recent)], run_active=False)
    assert result["state"] == "progressing"


def test_active_run_owns_its_timing():
    old = time.time() - 10_000
    result = project(goal(stage="running", last_scheduled_at=old), [], run_active=True)
    assert result["state"] == "progressing"


def test_unknown_stage_degrades_instead_of_raising():
    result = project(goal(stage="a_stage_from_the_future"), [], run_active=False)
    assert result["waiting_for"]["kind"] == "unknown"
    assert "a_stage_from_the_future" in result["waiting_for"]["reason"]
    assert result["state"] in {"alive", "progressing", "stalled"}


def test_progress_ignores_goal_updated_at():
    # defer() bumps updated_at on every wait; counting it would make every wait
    # look like progress and silence the stall signal entirely.
    result = last_progress_at(goal(updated_at=time.time(), last_scheduled_at=100.0),
                              [node(updated_at=200.0)])
    assert result == 200.0


def test_describe_covers_every_stage_the_runtime_writes():
    for stage in ("plan", "execute", "evaluate", "reconcile", "running", "observe",
                  "wait", "scheduled_wait", "resource_wait", "policy_blocked",
                  "awaiting_decision", "user_paused"):
        kind, reason = describe(stage)
        assert kind != "unknown", stage
        assert reason
