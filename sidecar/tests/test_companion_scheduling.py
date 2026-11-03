import asyncio
from concurrent.futures import ThreadPoolExecutor

from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore, HOME_CONVERSATION_ID
from tlb_agent.core.companion_goals import CompanionGoalStore, DEFAULT_GOAL_ID
from tlb_agent.core.companion_messages import CompanionMessageStore


def controller(path):
    ctrl = CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))
    default = ctrl.goal_runtime.store.goal(DEFAULT_GOAL_ID)
    if default['status'] == 'paused':
        ctrl.goal_runtime.store.control(DEFAULT_GOAL_ID, default['version'], 'resume')
    return ctrl


def observe(store):
    store.observe(evidence_id='main-run:one', run_id='one', conversation_id='main', project_id=None,
                  payload={'failed_tools': [{'tool': 'read_file', 'error': 'missing'}]})


def install_cycle(monkeypatch, ctrl, seen):
    async def cycle(goal, node, observations):
        run_id = f'test-run:{len(seen)}'
        seen.append(goal['goal_id'])
        ctrl.goal_runtime.store.begin(goal['goal_id'], goal['version'], None, run_id,
                                       scheduling_reason=goal.get('schedule_reason'))
        ctrl.goal_runtime.store.defer(goal['goal_id'], '仍有可执行工作', delay=0, stage='execute')
    monkeypatch.setattr(ctrl.goal_runtime, 'submit_cycle', cycle)


def test_b_three_user_turns_then_default_persists_across_restart(monkeypatch, tmp_path):
    path = tmp_path / 'runs.db'
    ctrl = controller(path); store = ctrl.goal_runtime.store
    users = [store.save_user(start_enabled=True, statement=f'user {i}', success_signal='verified') for i in range(2)]
    observe(store)
    seen = []; install_cycle(monkeypatch, ctrl, seen)
    for _ in range(3): asyncio.run(ctrl.tick())
    assert all(x != DEFAULT_GOAL_ID for x in seen) and len(set(seen)) == 2
    assert store.snapshot()['scheduling']['lanes']['b']['user_streak'] == 3
    ctrl = controller(path); ctrl.goal_runtime.store.recover(); install_cycle(monkeypatch, ctrl, seen)
    for _ in range(13): asyncio.run(ctrl.tick())
    assert [i for i, x in enumerate(seen) if x == DEFAULT_GOAL_ID] == [3, 7, 11, 15]
    totals = store.snapshot()['scheduling']['lanes']['b']['totals']
    assert totals['user']['admissions'] == 12 and totals['default']['admissions'] == 4
    assert all(u['goal_id'] in seen for u in users)


def test_old_failed_user_turn_does_not_starve_new_goal_or_default(monkeypatch, tmp_path):
    from tlb_agent.core.chat_run_supervisor import ChatRunSupervisor, ChatRunRecord
    ctrl = controller(tmp_path / 'runs.db'); store = ctrl.goal_runtime.store
    goal = store.save_user(start_enabled=True, statement='实现终端界面', success_signal='终端可运行')
    observe(store)
    old = ctrl.messages.append_user(conversation_id='companion:b:old', content='旧任务',
        idempotency_key='old', project_id=None, binding_version=None)
    supervisor = ChatRunSupervisor(store.db_path)
    supervisor._store.create_run(ChatRunRecord('old-failed', old['conversation_id'], f"b:{old['message_id']}",
        'failed', 1, lane_kind='companion_b', lane_id=old['conversation_id'], error='invalid_task_transition'))
    assert not ctrl.messages.has_pending_user_turn()
    seen = []; install_cycle(monkeypatch, ctrl, seen)
    for _ in range(4): asyncio.run(ctrl.tick())
    assert seen == [goal['goal_id']] * 3 + [DEFAULT_GOAL_ID]
    # Retain the original failed receipt for audit/recovery; never delete it.
    assert ctrl.messages.next_b_message(old['conversation_id'])['message_id'] == old['message_id']
    fresh = ctrl.messages.append_user(conversation_id=old['conversation_id'], content='新要求',
        idempotency_key='new', project_id=None, binding_version=None)
    assert ctrl.messages.has_pending_user_turn()
    asyncio.run(ctrl.tick())
    assert len(seen) == 4
    ctrl.messages.finish_agent_turn(fresh, recipient='agent_b')
    asyncio.run(ctrl.tick())
    assert len(seen) == 5


def test_b_borrows_empty_share_without_idle_calls_or_accumulating_debt(monkeypatch, tmp_path):
    ctrl = controller(tmp_path / 'runs.db'); store = ctrl.goal_runtime.store
    seen = []; install_cycle(monkeypatch, ctrl, seen)
    asyncio.run(ctrl.tick()); assert seen == []
    user = store.save_user(start_enabled=True, statement='only user', success_signal='verified')
    for _ in range(8): asyncio.run(ctrl.tick())
    assert seen == [user['goal_id']] * 8
    assert store.snapshot()['scheduling']['lanes']['b']['user_streak'] == 0
    observe(store)
    for _ in range(4): asyncio.run(ctrl.tick())
    assert seen[-4:] == [user['goal_id']] * 3 + [DEFAULT_GOAL_ID]
    store.control(user['goal_id'], user['version'], 'pause')
    for _ in range(3): asyncio.run(ctrl.tick())
    assert seen[-3:] == [DEFAULT_GOAL_ID] * 3


def test_wait_compensation_serves_low_priority_despite_continuous_new_high_priority(monkeypatch, tmp_path):
    ctrl = controller(tmp_path / 'runs.db'); store = ctrl.goal_runtime.store
    low = store.save_user(start_enabled=True, statement='low', success_signal='verified', priority=-10)
    seen = []; install_cycle(monkeypatch, ctrl, seen)
    for i in range(45):
        high = store.save_user(start_enabled=True, statement=f'urgent {i}', success_signal='verified', priority=10)
        asyncio.run(ctrl.tick())
        store.control(high['goal_id'], 1, 'end')
        if low['goal_id'] in seen: break
    assert seen[0] != low['goal_id']
    assert low['goal_id'] in seen and seen.index(low['goal_id']) <= 40


def test_busy_b_admission_and_pending_user_control_do_not_spend_quota(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from tlb_agent.core import companion_goal_runtime, host_client
    ctrl = controller(tmp_path / 'runs.db'); store = ctrl.goal_runtime.store
    store.save_user(start_enabled=True, statement='user', success_signal='verified'); observe(store)
    monkeypatch.setattr(host_client, 'ensure_companion_goal_conversation', lambda *args: {})
    monkeypatch.setattr(host_client, 'get_companion_project_scope', lambda _: {'binding': None})
    async def busy(*a, **kw): return SimpleNamespace(kind='busy')
    monkeypatch.setattr(companion_goal_runtime, 'get_chat_supervisor', lambda: SimpleNamespace(start_companion_lane=busy))
    for _ in range(5): asyncio.run(ctrl.tick())
    assert store.snapshot()['scheduling']['lanes']['b']['dispatch_seq'] == 0
    ctrl.messages.append_user(conversation_id=HOME_CONVERSATION_ID, content='停止一下，先回答我的问题',
                              idempotency_key='user-control', project_id=None, binding_version=None)
    async def forbidden(*a): raise AssertionError('user inbox takes next slot')
    monkeypatch.setattr(ctrl.goal_runtime, 'submit_cycle', forbidden)
    asyncio.run(ctrl.tick())
    assert store.snapshot()['scheduling']['lanes']['b']['dispatch_seq'] == 0


def test_waiting_budget_cooldown_and_project_locks_are_excluded_before_b_ranking(monkeypatch, tmp_path):
    from tlb_agent.core.companion_goal_policy import GoalPolicyStore
    ctrl = controller(tmp_path / 'runs.db'); store = ctrl.goal_runtime.store
    roots = [store.save_user(start_enabled=True, statement=s, success_signal='verified', project_id='p1' if s == 'locked' else None)
             for s in ['decision', 'budget', 'cooldown', 'locked']]
    policies = GoalPolicyStore(store.db_path)
    p = policies.get(roots[1]['goal_id']); v = p.pop('version')
    policies.save(roots[1]['goal_id'], v, {**p, 'max_tool_calls': 1})
    with store.connect() as conn:
        conn.execute("UPDATE companion_goals SET stage='awaiting_decision' WHERE goal_id=?", (roots[0]['goal_id'],))
        conn.execute('INSERT INTO companion_goal_action_usage VALUES (?,?,?,?,?)', ('spent', roots[1]['goal_id'], roots[1]['phase_id'], 2, 1))
        conn.execute('UPDATE companion_goals SET next_wake_at=99999999999 WHERE goal_id=?', (roots[2]['goal_id'],))
        conn.execute('INSERT INTO companion_goal_write_leases VALUES (?,?,?,?,?)', ('p1', 'lease', 'other', 'phase', 1))
    observe(store); seen = []; install_cycle(monkeypatch, ctrl, seen)
    for _ in range(4): asyncio.run(ctrl.tick())
    assert seen == [DEFAULT_GOAL_ID] * 4
    assert store.snapshot()['scheduling']['lanes']['b']['user_streak'] == 0
    assert store.goal(roots[3]['goal_id'])['stage'] == 'resource_wait'
    with store.connect() as conn: conn.execute('DELETE FROM companion_goal_write_leases')
    asyncio.run(ctrl.tick())
    assert seen[-1] == roots[3]['goal_id']
    ctrl.desires.control('pause'); asyncio.run(ctrl.tick())
    assert len(seen) == 5


def enqueue(store, messages, goal, number, project):
    tid = f'task-{goal["goal_id"]}-{number}'
    evidence = {'main-run:one'} if goal['source'] == 'default' else set()
    issues = [{'title': 'tool error', 'category': 'system', 'rationale': 'real evidence',
               'verification': 'reproduce', 'evidence_ids': list(evidence)}] if evidence else []
    nodes = store.add_plan(goal['goal_id'], goal['version'], [{'key': tid, 'title': tid, 'success_signal': 'verified',
                            'project_id': project, 'evidence_ids': list(evidence)}], issues, 'plan', evidence)
    node = next(n for n in nodes if n['title'] == tid)
    messages.create_task(task_id=tid, conversation_id=HOME_CONVERSATION_ID, objective=tid, success_signal='verified',
        project_id=project, binding_version=1, origin='desire', desire_id=goal['goal_id'], goal_source=goal['source'])
    store.begin(goal['goal_id'], goal['version'], node['node_id'])
    store.link_task(goal, node['node_id'], tid)
    messages.append_agent(conversation_id=HOME_CONVERSATION_ID, task_id=tid, channel='a_b', sender='agent_b',
                          kind='task', content='execute', idempotency_key=tid)
    return tid


def claim_any(messages):
    # Worker wake order is intentionally opposite to insertion order.
    for tid in reversed(messages.pending_a_tasks()):
        if task := messages.claim_a_task(tid): return task
    return None


def complete(store, messages, task):
    messages.set_task_status(HOME_CONVERSATION_ID, task['task_id'], 'completed', allowed=('running',))
    node = store.task_link(task['task_id'])
    store.finish_node(node['node_id'], 'completed', 'verified', [])
    messages.finish_a_dispatch(task['schedule_receipt_id'], 'completed', run_id='fixture-run', tool_calls=2)


def test_a_fair_claims_under_sustained_load_survive_restart_and_record_costs(tmp_path):
    path = tmp_path / 'runs.db'; ctrl = controller(path); store = ctrl.goal_runtime.store; messages = ctrl.messages
    observe(store)
    users = [store.save_user(start_enabled=True, statement=f'user {i}', success_signal='verified') for i in range(2)]
    default = store.goal(DEFAULT_GOAL_ID)
    goals = users + [default]
    for i, goal in enumerate(goals): enqueue(store, messages, goal, 0, f'p{i}')
    sources = []
    for n in range(16):
        if n == 3:
            messages = CompanionMessageStore(path)
            messages.mark_interrupted_tasks()
        task = claim_any(messages); assert task is not None
        sources.append(task['goal_source'])
        complete(store, messages, task)
        goal = next(g for g in goals if g['goal_id'] == task['desire_id'])
        enqueue(store, messages, goal, n + 1, f'p{goals.index(goal)}')
    assert sources == ['user', 'user', 'user', 'default'] * 4
    stats = store.snapshot()['scheduling']['lanes']['a']['totals']
    assert stats['user']['admissions'] == 12 and stats['default']['admissions'] == 4
    assert stats['default']['tool_calls'] == 8 and stats['user']['tool_calls'] == 24


def test_a_busy_retry_is_idempotent_and_atomic_capacity_and_project_mutex_hold(tmp_path):
    ctrl = controller(tmp_path / 'runs.db'); store, messages = ctrl.goal_runtime.store, ctrl.messages
    users = [store.save_user(start_enabled=True, statement=f'user {i}', success_signal='verified') for i in range(4)]
    first_id = enqueue(store, messages, users[0], 0, 'p0')
    first = messages.claim_a_task(first_id); assert first
    messages.set_task_status(HOME_CONVERSATION_ID, first_id, 'queued', allowed=('running',))
    messages.finish_a_dispatch(first['schedule_receipt_id'], 'interrupted')
    # Same trigger/revision can be retried without spending another service turn.
    retry = messages.claim_a_task(first_id); assert retry
    assert retry['schedule_receipt_id'] == first['schedule_receipt_id']
    assert store.snapshot()['scheduling']['lanes']['a']['dispatch_seq'] == 1
    complete(store, messages, retry)
    assert store.snapshot()['scheduling']['lanes']['a']['totals']['user']['tool_calls'] == 2
    for i, goal in enumerate(users[1:], 1): enqueue(store, messages, goal, 0, f'p{i // 2}')
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: claim_any(CompanionMessageStore(store.db_path)), range(4)))
    claimed = [r for r in results if r]
    assert len(claimed) == 2 and len({t['project_id'] for t in claimed}) == 2
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM companion_tasks WHERE status='running'").fetchone()[0] == 2


def test_a_does_not_spend_slots_on_decisions_expired_policy_or_b_write_lease(tmp_path):
    from tlb_agent.core.companion_goal_policy import GoalPolicyStore
    ctrl = controller(tmp_path / 'runs.db'); store, messages = ctrl.goal_runtime.store, ctrl.messages
    users = [store.save_user(start_enabled=True, statement=f'user {i}', success_signal='verified') for i in range(3)]
    tids = [enqueue(store, messages, g, 0, f'p{i}') for i, g in enumerate(users)]
    policies = GoalPolicyStore(store.db_path)
    p = policies.get(users[1]['goal_id']); version = p.pop('version')
    policies.save(users[1]['goal_id'], version, {**p, 'expires_at': 99999999999})
    with store.connect() as conn:
        conn.execute("UPDATE companion_goals SET stage='awaiting_decision' WHERE goal_id=?", (users[0]['goal_id'],))
        conn.execute("UPDATE companion_goal_policies SET policy_json=json_set(policy_json,'$.expires_at',1) WHERE goal_id=?", (users[1]['goal_id'],))
        conn.execute('INSERT INTO companion_goal_write_leases VALUES (?,?,?,?,?)', ('p2', 'b-write', 'other', 'phase', 1))
    assert claim_any(messages) is None
    assert store.snapshot()['scheduling']['lanes']['a']['dispatch_seq'] == 0
    with store.connect() as conn: conn.execute('DELETE FROM companion_goal_write_leases')
    assert messages.claim_a_task(tids[2])['task_id'] == tids[2]
