"""Host-only ingress for the companion message ledger.

The UI cannot submit sender, channel, task state, or a model origin. Agent
messages are created inside the sidecar by the companion scheduler.
"""

from __future__ import annotations

import os
import secrets
import hashlib
import json
import time

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_goal_conversations import goal_for_conversation, task_parent, is_global_b

from tlb_agent.core.companion_b import get_companion_b_processor
from tlb_agent.core.companion_a import get_companion_a_processor
from tlb_agent.core.companion_messages import CompanionMessageStore, get_companion_message_store
from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
from tlb_agent.core.companion_desires import HOME_CONVERSATION_ID, get_companion_desire_store

router = APIRouter(prefix="/internal/companion", tags=["companion-internal"])


class HostUserMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    content: str
    idempotency_key: str
    project_id: str | None = None
    binding_version: int | None = None


class HostTaskControl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    task_id: str
    project_id: str | None = None
    binding_version: int | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class HostDesireControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str
    action: str


class HostGoalMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: str
    goal_id: str | None = Field(default=None, max_length=128)
    version: int | None = Field(default=None, ge=1)
    statement: str = Field(default="", max_length=4000)
    success_signal: str = Field(default="", max_length=4000)
    project_id: str | None = Field(default=None, max_length=128)
    priority: int = Field(default=0, ge=-10, le=10)
    policy: dict | None = None
    decision_id: str | None = Field(default=None, max_length=128)
    action: str = ""
    note: str = Field(default="", max_length=4000)


class HostRuntimeSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    max_parallel_a_per_goal: int = Field(strict=True, ge=1, le=2147483647)


def goal_state(conversation_id: str = HOME_CONVERSATION_ID) -> dict:
    desires = get_companion_desire_store()
    legacy = desires.state()
    from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
    decisions = GoalDecisionStore(desires.db_path)
    inbox = decisions.snapshot()
    agenda = CompanionGoalStore(desires.db_path).snapshot()
    from tlb_agent.core.companion_goal_status import project
    for goal in agenda["goals"]:
        goal["policy"] = decisions.policies.get(goal["goal_id"])
        # 每个目标的进展水位。现有 execution_state 只描述 focus goal 的等待原因，
        # 这里补的是「每个目标多久没动了」，不重复上面的文案。
        # run_active 传 False：有 inflight_run_id 时 project 会保守视为在跑。
        goal["progress"] = project(goal, goal.get("nodes") or [], run_active=False)
    agenda["decisions"] = inbox
    agenda["pending_decision_count"] = sum(d["status"] == "pending" for d in inbox)
    # 指纹里只放 progress.state，不放 since_progress_seconds：时间一直在流逝，
    # 把秒数放进来会让指纹永远在变，等于没有指纹。
    agenda["revision"] = hashlib.sha256(json.dumps([agenda["revision"], [g["policy"] for g in agenda["goals"]],
                                                     [g["progress"]["state"] for g in agenda["goals"]], inbox],
                                                    sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    active = [g for g in agenda["goals"] if g["status"] == "active"]
    focus = max(active, key=lambda g: g["last_scheduled_at"]) if any(g["last_scheduled_at"] for g in active) else next(
        (g for g in active if g["source"] == "user"), next(g for g in agenda["goals"] if g["goal_id"] == DEFAULT_GOAL_ID))
    agenda["focus_goal_id"] = focus["goal_id"]
    selected = goal_for_conversation(CompanionGoalStore(desires.db_path), conversation_id)
    if selected:
        focus = next(g for g in agenda['goals'] if g['goal_id'] == selected['goal_id'])
    pending = [n for n in focus["nodes"] if n["status"] not in {"completed", "cancelled"}]
    running = next((n for n in pending if n["status"] == "running"), None)
    # 每目标累计成本。先度量再谈预算：界面要能看到「这个目标烧了多少」。
    try:
        from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
        supervisor = get_chat_supervisor()
        focus["cost"] = supervisor.get_store().cost_summary(
            supervisor.companion_run_ids(focus["goal_id"]))
        for goal in agenda["goals"]:
            goal["cost"] = supervisor.get_store().cost_summary(
                supervisor.companion_run_ids(goal["goal_id"]))
    except Exception:  # noqa: BLE001 - 度量缺失不能让目标状态整体不可读
        focus.setdefault("cost", None)
    awaiting = running and running["task_id"]
    with CompanionGoalStore(desires.db_path).connect() as conn:
        has_tasks = conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_tasks'").fetchone()
        task_states = {r['task_id']: r['status'] for r in conn.execute(
            'SELECT t.task_id,t.status FROM companion_tasks t JOIN companion_goal_nodes n ON n.task_id=t.task_id '
            "WHERE n.goal_id=? AND n.phase_id=? AND n.status NOT IN ('completed','cancelled')", (focus['goal_id'], focus['phase_id']))} if has_tasks else {}
    stopping_a = 'pausing' in task_states.values()
    paused_a = 'paused' in task_states.values() or focus['stage'] == 'user_paused'
    pending_evidence = CompanionGoalStore(desires.db_path).observations(focus["observation_seq"]) \
        if "main_runs" in focus["policy"]["sources"] else []
    observing = focus["source"] == "default" and not pending and not pending_evidence \
        and focus["stage"] not in {"running", "awaiting_decision", "policy_blocked", "resource_wait"}
    timed_wait = focus["next_wake_at"] is not None and focus["next_wake_at"] > time.time()
    condition_wait = focus["stage"] in {"wait", "observe"} and not pending_evidence and focus["next_wake_at"] is None
    execution_state = "stopped" if not legacy["enabled"] or focus['status'] != 'active' else \
        "stopping_a" if stopping_a else "paused_a" if paused_a else "waiting_a" if awaiting else \
        "waiting_decision" if focus["stage"] == "awaiting_decision" else \
        "policy_blocked" if focus["stage"] == "policy_blocked" else \
        "waiting_resource" if focus["stage"] == "resource_wait" else \
        "running" if running or focus["stage"] == "running" else \
        "waiting_evidence" if observing else "waiting_condition" if condition_wait else \
        "scheduled" if timed_wait else \
        "waiting_user" if CompanionMessageStore(desires.db_path).has_pending_user_turn() else "ready"
    reason = focus["reason"]
    if focus['status'] == 'paused':
        reason = "该目标已停止自主推进；启用后继续，其他目标不受影响"
    elif not legacy["enabled"]:
        reason = "该目标已停止自主推进"
    elif stopping_a:
        reason = 'A正在停止，等待在途动作回执；B随后核对已有结果'
    elif paused_a:
        reason = focus['reason'] or 'A已暂停；B将核对状态，用户暂停需点击A的“继续”后接续'
    elif awaiting:
        reason = "等待 A 执行和 B 验收"
    elif observing and "main_runs" not in focus["policy"]["sources"]:
        reason = "该目标未开放主智能体运行观察，请在目标管理的行动规则中开启后继续"
    elif observing and not reason:
        reason = "等待主智能体运行证据；后台会检查近期执行记录，新运行结束后自动继续"
    elif execution_state == "waiting_user":
        reason = "B 正在优先处理用户消息；处理结束后自动推进当前目标"
    elif execution_state == "ready":
        reason = "目标尚未开始，等待后台调度首轮分析与工作流程" if focus["cycle_no"] == 0 else "已有可推进工作，等待后台调度"
    elif execution_state == "scheduled":
        reason = "已安排定时检查，到期后自动继续" + (f"；{reason}" if reason else "")
    return {**legacy, "conversation_id": conversation_id, "desire_id": focus["goal_id"], "statement": focus["statement"],
            "enabled": legacy["enabled"] and focus['status'] == 'active',
            "scheduler_enabled": legacy["enabled"],
            "execution_state": execution_state,
            "why_now": "用户设定" if focus["source"] == "user" else "产品默认目标：只根据主智能体真实运行证据推进",
            "success_signal": focus["success_signal"], "source": focus["source"],
            "status": "paused" if execution_state not in {"ready", "running"}
                      else "running" if running or focus["stage"] == "running" else "active",
            "pause_reason": reason,
            "tension": len(pending) / len(focus["nodes"]) if focus["nodes"] else 0,
            "cycle_no": focus["cycle_no"], "waiting_task_id": running["task_id"] if running else None,
            "cost": focus.get("cost"),
            "next_wake_at": focus["next_wake_at"], "updated_at": focus["updated_at"], "goal_agenda": agenda}


def _require_host(token: str | None) -> None:
    expected = os.environ.get("TLB_HOST_TOKEN")
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="host_auth_required")


@router.get("/health")
def companion_health(x_tlb_host_token: str | None = Header(None)) -> dict:
    """供 Host 的外部监督使用：循环心跳 + 每个目标的卡住判定。

    原来的 /companion/goals/status 只给 UI 显示用，没有心跳，Host 无法区分
    「目标在合法等待」和「循环已经不再运行」——循环停摆时所有目标都停在原
    stage 上，看起来全都正常，于是没有人采取任何动作。
    """
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
    return get_companion_autonomy_controller().goal_runtime.health_projection()


@router.post("/wake")
def companion_wake(x_tlb_host_token: str | None = Header(None)) -> dict:
    """幂等地让 B 立刻跑一次 tick。

    供 Host 的外部监督者在「目标卡住但循环还活着」时使用。刻意不带任何业务
    参数：监督者只能催一次调度，不能替目标做决定（改状态、重启、放弃都超出
    它的职责）。重复调用最多多算一轮，不会产生副作用。
    """
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
    controller = get_companion_autonomy_controller()
    controller.wake()
    return {"ok": True, "liveness": controller.liveness()}


@router.get('/settings')
def get_runtime_settings(x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_capacity import settings
    with CompanionGoalStore(get_companion_message_store().db_path).connect() as conn:
        return settings(conn)


@router.post('/settings')
async def set_runtime_settings(body: HostRuntimeSettings, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_capacity import save_settings
    store = get_companion_message_store()
    result = save_settings(CompanionGoalStore(store.db_path), body.max_parallel_a_per_goal)
    from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
    get_companion_autonomy_controller().wake()
    for task_id in store.pending_a_tasks():
        get_companion_a_processor().kick(task_id)
    return result


@router.get("/desire")
def get_desire(conversation_id: str, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    if not is_global_b(conversation_id):
        raise HTTPException(status_code=404, detail="desire_home_only")
    store = get_companion_desire_store()
    try:
        return {"state": goal_state(conversation_id), "events": store.events(limit=100)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/desire/control")
async def control_desire(body: HostDesireControl, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    if body.conversation_id != HOME_CONVERSATION_ID:
        raise HTTPException(status_code=404, detail="desire_home_only")
    try:
        get_companion_desire_store().control(body.action)
        if body.action == 'pause':
            from tlb_agent.core.companion_execution import cancel_goal_runs
            await cancel_goal_runs(get_companion_message_store(), get_chat_supervisor())
        if body.action == "resume":
            from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
            get_companion_autonomy_controller().wake()
            for task_id in get_companion_message_store().pending_a_tasks():
                get_companion_a_processor().kick(task_id)
        return {"state": goal_state()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/goals")
async def mutate_goal(body: HostGoalMutation, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    goals = CompanionGoalStore(get_companion_desire_store().db_path)
    try:
        old_phase = goals.goal(body.goal_id)['phase_id'] if body.operation == 'update' and body.goal_id else None
        if body.operation == "policy":
            from tlb_agent.core.companion_goal_policy import GoalPolicyStore
            if not body.goal_id or body.version is None or body.policy is None:
                raise ValueError("goal_policy_required")
            GoalPolicyStore(goals.db_path).save(body.goal_id, body.version, body.policy)
        elif body.operation == "decision":
            from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
            if not body.decision_id or body.version is None:
                raise ValueError("decision_id_and_version_required")
            GoalDecisionStore(goals.db_path).decide(body.decision_id, body.version, body.action, body.note)
        elif body.operation in {"create", "update"}:
            if body.operation == "update" and not body.goal_id:
                raise ValueError("goal_id_required")
            if body.operation == "create" and body.goal_id:
                raise ValueError("new_goal_id_is_host_assigned")
            goals.save_user(statement=body.statement, success_signal=body.success_signal,
                            project_id=body.project_id, priority=body.priority,
                            goal_id=body.goal_id, version=body.version)
        else:
            if not body.goal_id or body.version is None:
                raise ValueError("goal_id_and_version_required")
            goals.control(body.goal_id, body.version, body.operation)
        if body.operation in {'pause', 'end', 'policy'} or (old_phase and goals.goal(body.goal_id)['phase_id'] != old_phase):
            from tlb_agent.core.companion_execution import cancel_goal_runs
            await cancel_goal_runs(get_companion_message_store(), get_chat_supervisor(), body.goal_id)
        if body.operation in {'resume', 'confirm'}:
            from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
            get_companion_autonomy_controller().wake()
        return {"state": goal_state()}
    except ValueError as exc:
        raise HTTPException(status_code=409 if "conflict" in str(exc) else 400, detail=str(exc)) from exc


@router.post("/messages/user")
async def submit_user_message(
    body: HostUserMessage,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    if body.conversation_id == HOME_CONVERSATION_ID:
        raise HTTPException(status_code=409, detail='legacy_home_readonly')
    try:
        goal_for_conversation(CompanionGoalStore(get_companion_message_store().db_path), body.conversation_id)
        message = get_companion_message_store().append_user(
            conversation_id=body.conversation_id,
            content=body.content,
            idempotency_key=body.idempotency_key,
            project_id=body.project_id,
            binding_version=body.binding_version,
        )
    except ValueError as exc:
        code = str(exc)
        raise HTTPException(
            status_code=409 if code == "idempotency_conflict" else 400,
            detail=code,
        ) from exc
    get_companion_b_processor().kick(body.conversation_id)
    if body.conversation_id.startswith('companion:b:goal:'):
        with get_companion_message_store()._connect() as conn:
            row = conn.execute('SELECT m.rowid,g.phase_id FROM companion_messages m JOIN companion_goal_messages g '
                               'ON g.message_id=m.message_id WHERE m.message_id=?', (message['message_id'],)).fetchone()
        message = {**message, 'seq': row[0], 'phase_id': row[1]}
    return {"message": message}


@router.get("/messages")
def list_messages(
    conversation_id: str,
    thread_id: str,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        store = get_companion_message_store()
        goals = CompanionGoalStore(store.db_path)
        goal = goal_for_conversation(goals, conversation_id)
        if goal and thread_id == f'{conversation_id}:user-b':
            with goals.connect() as conn:
                rows = conn.execute('SELECT m.*,m.rowid AS view_seq,g.phase_id FROM companion_messages m '
                    'JOIN companion_goal_messages g ON g.message_id=m.message_id '
                    "WHERE g.goal_id=? AND m.channel='user_b' AND m.rowid>? ORDER BY m.rowid LIMIT ?",
                    (goal['goal_id'], after_seq, limit)).fetchall()
            return {'messages': [{**dict(r), 'conversation_id': conversation_id, 'seq': r['view_seq']} for r in rows]}
        if goal:
            # Only the exact linked task can expose a legacy task thread.
            if not thread_id.startswith('companion-task:'):
                return {'messages': []}
            conversation_id = task_parent(store, goals, conversation_id, thread_id[len('companion-task:'):])
        messages = get_companion_message_store().messages_after(
            conversation_id, thread_id=thread_id,
            after_seq=after_seq, limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"messages": messages}


@router.get("/messages/a-replies")
def list_a_replies(
    conversation_id: str,
    after_cursor: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        store = get_companion_message_store()
        goals = CompanionGoalStore(store.db_path)
        goal = goal_for_conversation(goals, conversation_id)
        if goal:
            with goals.connect() as conn:
                rows = conn.execute('SELECT m.*,m.rowid AS conversation_seq,g.phase_id FROM companion_messages m '
                    'JOIN companion_goal_messages g ON g.message_id=m.message_id '
                    "WHERE g.goal_id=? AND m.sender='agent_a' AND m.rowid>? ORDER BY m.rowid LIMIT ?",
                    (goal['goal_id'], after_cursor, limit)).fetchall()
            return {'messages': [{**dict(r), 'conversation_id': conversation_id} for r in rows]}
        messages = get_companion_message_store().a_replies_after(
            conversation_id, after_cursor=after_cursor, limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"messages": messages}


@router.get("/tasks")
async def list_tasks(
    conversation_id: str,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    try:
        store = get_companion_message_store()
        goals = CompanionGoalStore(store.db_path)
        goal = goal_for_conversation(goals, conversation_id)
        if goal:
            with goals.connect() as conn:
                rows = conn.execute('SELECT t.*,o.origin,o.desire_id,o.goal_source,l.phase_id FROM companion_tasks t '
                    'JOIN companion_goal_task_links l ON l.task_id=t.task_id '
                    'LEFT JOIN companion_task_origins o ON o.task_id=t.task_id WHERE l.goal_id=? '
                    'ORDER BY t.created_at DESC LIMIT 50', (goal['goal_id'],)).fetchall()
            tasks = [dict(r) for r in rows]
        else:
            tasks = get_companion_message_store().recent_tasks(conversation_id, limit=50)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from tlb_agent.core.companion_titles import task_titles
    return {"tasks": task_titles(store, tasks)}


@router.get("/runs")
def list_runs(
    conversation_id: str,
    lane: str,
    task_id: str | None = None,
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    if lane not in {"a", "b"}:
        raise HTTPException(status_code=400, detail="invalid_companion_lane")
    if lane == "a":
        try:
            store = get_companion_message_store()
            conversation_id = task_parent(store, CompanionGoalStore(store.db_path), conversation_id, task_id)
            store.task_for_conversation(conversation_id, task_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        if lane == 'b':
            goals = CompanionGoalStore(get_companion_message_store().db_path)
            goal = goal_for_conversation(goals, conversation_id)
            if goal:
                supervisor = get_chat_supervisor()
                with goals.connect() as conn:
                    ids = [r[0] for r in conn.execute('SELECT g.run_id FROM companion_goal_runs g JOIN chat_runs r ON r.run_id=g.run_id '
                        "WHERE g.goal_id=? AND r.lane_kind='companion_b' ORDER BY r.created_at DESC LIMIT 50", (goal['goal_id'],))]
                runs = [r for rid in ids if (r := supervisor.get_run(rid))]
                return {'runs': run_trace_metadata(goals, sorted(runs, key=lambda r:r.created_at))}
        runs = get_chat_supervisor().companion_runs(conversation_id, lane, task_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"runs": run_trace_metadata(CompanionGoalStore(get_companion_message_store().db_path), runs)}


def run_trace_metadata(goals, runs):
    from tlb_agent.core.companion_review_trace import revisions
    versions=revisions(goals,[r.run_id for r in runs])
    return [{**r.as_dict(),'review_revision':versions.get(r.run_id,'')} for r in runs]


@router.get("/runs/{run_id}/events")
def list_run_events(
    run_id: str,
    conversation_id: str,
    after_seq: int = Query(0, ge=0),
    x_tlb_host_token: str | None = Header(None),
) -> dict:
    _require_host(x_tlb_host_token)
    run = get_chat_supervisor().get_run(run_id)
    belongs = run is not None and run.conversation_id == conversation_id
    goals = CompanionGoalStore(get_companion_message_store().db_path)
    try:
        goal = goal_for_conversation(goals, conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if goal and run:
        with goals.connect() as conn:
            belongs = conn.execute('SELECT 1 FROM companion_goal_runs WHERE run_id=? AND goal_id=?', (run_id, goal['goal_id'])).fetchone() is not None
        if run.lane_kind == 'companion_a':
            link = goals.task_link(run.task_id)
            belongs = bool(link and link['goal_id'] == goal['goal_id'])
    if run is None or not belongs or run.lane_kind not in {
        "companion_a", "companion_b"
    }:
        raise HTTPException(status_code=404, detail="run_not_found")
    from tlb_agent.core.companion_review_trace import trace
    events=get_chat_supervisor().events_page(run_id,after_seq,200)
    return {"events":events, 'reviews':trace(goals,run_id),
        'has_more':bool(events and events[-1]['seq']<run.last_event_seq)}


@router.post("/tasks/pause")
async def pause_task(body: HostTaskControl, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_companion_message_store()
    try:
        parent = task_parent(store, CompanionGoalStore(store.db_path), body.conversation_id, body.task_id)
        task = store.task_for_conversation(parent, body.task_id)
        if not is_global_b(body.conversation_id) and (task["project_id"], task["binding_version"]) != (body.project_id, body.binding_version):
            raise ValueError("task_scope_mismatch")
        paused = store.pause_task(parent, body.task_id, expected_revision=body.expected_revision)
        for run in get_chat_supervisor().companion_runs(parent, 'a', body.task_id):
            if run.status in {'queued', 'running', 'awaiting_auth'}:
                await get_chat_supervisor().cancel(run.run_id)
        return {"task": paused}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/tasks/resume")
async def resume_task(body: HostTaskControl, x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    store = get_companion_message_store()
    try:
        parent = task_parent(store, CompanionGoalStore(store.db_path), body.conversation_id, body.task_id)
        task = store.task_for_conversation(parent, body.task_id)
        if not is_global_b(body.conversation_id) and (task["project_id"], task["binding_version"]) != (body.project_id, body.binding_version):
            raise ValueError("task_scope_mismatch")
        resumed = store.resume_task(parent, body.task_id, expected_revision=body.expected_revision)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if resumed["status"] == "queued":
        get_companion_a_processor().kick(body.task_id)
    else:
        get_companion_b_processor().kick(parent)
    return {"task": resumed}



class JudgeRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    apply: bool = False
    min_interval: int | None = None


@router.post("/judge/run")
async def run_macro_judge(body: JudgeRunRequest | None = None,
                          x_tlb_host_token: str | None = Header(None)) -> dict:
    """触发一次宏观判定。

    ``apply`` 默认 False：判决书落库，但不执行任何动作。灰测期就该这样跑，
    用真实分布定阈值，而不是先放权再回头看误停率。
    """
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_judge import run_judge

    goals = CompanionGoalStore(get_companion_desire_store().db_path)
    request = body or JudgeRunRequest()
    kwargs = {"apply": request.apply}
    if request.min_interval is not None:
        kwargs["min_interval"] = request.min_interval
    outcome = await run_judge(goals, **kwargs)
    return outcome.model_dump()


@router.get("/judge/reports")
def read_judge_reports(limit: int = Query(20, ge=1, le=100),
                       x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_judge import JudgeStore

    goals = CompanionGoalStore(get_companion_desire_store().db_path)
    return {"reports": JudgeStore(goals).recent(limit=limit)}


@router.get("/judge/actions")
def read_judge_actions(limit: int = Query(20, ge=1, le=100),
                       x_tlb_host_token: str | None = Header(None)) -> dict:
    _require_host(x_tlb_host_token)
    from tlb_agent.core.companion_judge_actions import recent_actions

    goals = CompanionGoalStore(get_companion_desire_store().db_path)
    return {"actions": recent_actions(goals, limit=limit)}
