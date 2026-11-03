"""Evidence → bounded plan → independent A execution → B evaluation."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import aclosing
from tlb_agent.core.companion_goal_types import GoalStep, GoalIssue, GoalCycleDecision, ProcedurePlanReview

from tlb_agent.core import host_client
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_goal_conversations import conversation_id as goal_conversation
from tlb_agent.core.chat_observer import observe_chat
from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
from tlb_agent.core.models import ChatMessage, ChatRequest
from tlb_agent.core.companion_goal_phases import GoalExecution, bind_execution
from tlb_agent.core.companion_goal_policy import file_execution_guide
from tlb_agent.core.companion_procedures import ProcedureStore, GoalProcedure, PREPARATION_GUIDE
from tlb_agent.core.companion_management import management_context, routine_wait
from tlb_agent.core.companion_goal_prompts import GOAL_GUIDE, DECISION_GUIDE, goal_guide, purpose_for


logger = logging.getLogger(__name__)


def _evidence_output(output):
    text = str(output or '')
    return text if len(text) <= 1500 else text[:300] + '\n…\n' + text[-1190:]


def _tool_receipts(events):
    inputs, receipts, ambiguous = {}, [], set()
    for event in events:
        name = event.get('name')
        if event.get('type') == 'tool_start':
            pending = inputs.setdefault(name, [])
            if pending:
                ambiguous.add(name)
            pending.append(event.get('input', {}))
        elif event.get('type') == 'tool_end':
            pending = inputs.get(name, [])
            raw_input = pending.pop(0) if pending else {}
            if name in ambiguous:
                raw_input = {}
            if not pending:
                ambiguous.discard(name)
            receipts.append({**event, 'input': {k: str(v)[:1200] for k, v in raw_input.items()
                if k in {'command', 'purpose', 'path', 'mode', 'expected_hash'}} if isinstance(raw_input, dict) else {}})
    return receipts


class CompanionGoalRuntime:
    def __init__(self, controller):
        self.controller = controller
        self.store = CompanionGoalStore(controller.messages.db_path)
        self.procedures = ProcedureStore(self.store)
        from tlb_agent.core.companion_review import ReviewStore
        self.reviews = ReviewStore(self.store, controller.messages)
        from tlb_agent.core.companion_review_context import ContextReviewStore
        self.context_reviews = ContextReviewStore(self.store)
        self._settle_tasks: set[asyncio.Task] = set()

    def task(self, task_id: str) -> dict:
        with self.store.connect() as conn:
            row = conn.execute('SELECT conversation_id FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone()
        if row is None:
            raise ValueError('task_not_found')
        return self.controller.messages.task_for_conversation(row[0], task_id)

    def user_paused_task(self, goal, current_node=None):
        for node in self.store.nodes(goal['goal_id']):
            if current_node and node['node_id'] != current_node['node_id']:
                continue
            if node['task_id'] and node['status'] not in {'completed', 'cancelled'}:
                task = self.task(node['task_id'])
                control = self.controller.messages.task_control(node['task_id'])
                if task['status'] in {'paused', 'pausing', 'interrupted'} and control['operation'] == 'pause' and control['actor'] != 'b':
                    return task
        return None

    async def review_task(self, req, goal, node, payload, task):
        from tlb_agent.core.companion_autonomy import _structured
        from tlb_agent.core.companion_review import TaskReview
        from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
        self.store.begin(goal['goal_id'], goal['version'], node['node_id'], req.run_id,
                         scheduling_reason=goal.get('schedule_reason'), review_only=node['status'] == 'running')
        review = await self.context_reviews.call(req, goal, 'task_status', TaskReview, goal_guide(goal, 'task_status', payload), payload, _structured)
        validate_execution()
        if not isinstance(review, TaskReview):
            raise ValueError('invalid_task_review')
        latest = self.reviews.task_state(task['task_id'])
        if (latest['revision'], latest['status']) != (task['revision'], task['status']):
            # A or the user changed the task during inference. Reconcile next tick.
            self.store.defer(goal['goal_id'], '复审期间A状态变化，重新核对', phase_id=goal['phase_id'], delay=0, stage='reconcile')
            yield {'type': 'done'}
            return
        user_paused = self.user_paused_task(goal, node) is not None
        public = review.public_update
        expected_revision = task['revision']
        if user_paused:
            public = 'A 已由你暂停，本轮未恢复执行。\n复审意见：' + review.reason + '\n下一步：点击 A 的“继续”，B 将先核对已有结果再接续。'
        elif review.action in {'pause', 'resume'}:
            from tlb_agent.core.companion_task_control import control_a_task
            controlled = await control_a_task(self.controller.messages, current_execution(), task['task_id'], task['revision'],
                                             review.action, review.reason, review.wake_condition)
            expected_revision = controlled['revision']
        elif review.action == 'revise':
            if not review.message.strip():
                raise ValueError('task_revision_message_required')
            from tlb_agent.tools.companion_tasks import build_companion_task_tools
            tool = next(t for t in build_companion_task_tools(req.session_id) if t.name == 'companion_task_revise')
            revised = await tool.ainvoke({'task_id': task['task_id'], 'expected_revision': task['revision'],
                'message': review.message, 'request_key': f'review:{req.run_id}'})
            expected_revision = json.loads(revised)['revision']
        validate_execution()
        latest = self.reviews.task_state(task['task_id'])
        if latest['revision'] != expected_revision or ((review.action == 'wait' or user_paused) and latest['status'] != task['status']):
            yield {'type': 'done'}
            return
        if not self.reviews.settle(goal, node, latest, public, review.next_check_seconds, user_paused, req.run_id):
            yield {'type': 'done'}
            return
        notify = user_paused or review.action != 'wait' or self.reviews.notify_wait(goal, latest)
        self.reviews.record(goal, latest, public, review.next_check_seconds)
        from tlb_agent.core.companion_work_ledger import WorkLedger
        WorkLedger(self.store).append(goal['goal_id'], goal['phase_id'], summary='状态复审：' + review.reason[:300],
            data={'task_id': task['task_id'], 'task_revision': latest['revision'], 'task_status': latest['status'],
                  'management': review.management.model_dump() if review.management and not user_paused else {
                      'category': 'user_paused', 'topic': '用户暂停A', 'basis': '最新任务控制来源为user，操作为pause',
                      'decision': '保持用户暂停，未恢复执行', 'next_step': '等待用户点击A继续',
                      'boundary': 'none', 'question': '', 'waiting_for': 'user'} if user_paused else None,
                  'pause_control': latest['control'], 'suggested_next_step': public,
                  'waiting_for': '用户明确继续' if user_paused else review.wake_condition,
                  'next_check_seconds': None if user_paused else review.next_check_seconds},
            request_key=f'review:{req.run_id}', run_id=req.run_id, node_id=node['node_id'], system=True)
        if notify:
            self.controller.messages.append_agent(conversation_id=req.session_id, task_id=None,
                channel='user_b', sender='agent_b', kind='goal_update', content=public,
                idempotency_key=f'goal-review:{req.run_id}')
            yield {'type': 'token', 'content': public}
        yield {'type': 'companion_goal_cycle', 'goal_id': goal['goal_id'], 'node_id': node['node_id'], 'action': 'review_a'}
        yield {'type': 'done'}

    def dispatch_channel(self, req, goal, node, observations, payload, tools):
        from tlb_agent.core.companion_dispatch import DispatchChannel
        if node is None or self.procedures.current(goal['goal_id'], goal['phase_id']) is None:
            return None

        async def send(message, project_id, recovery_verified, retry_reason=''):
            from tlb_agent.core.companion_goal_phases import validate_execution
            from tlb_agent.core.companion_goal_policy import GoalPolicyStore
            validate_execution()
            if self.procedures.needs_plan_review(goal):
                raise ValueError('goal_plan_review_required')
            if self.store.goal(goal['goal_id'])['stage'] == 'awaiting_decision':
                from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
                from tlb_agent.core.companion_goal_policy import GoalActionPending
                waiting = GoalDecisionStore(self.store.db_path).waiting_for_goal(goal['goal_id'], goal['phase_id'])
                if waiting:
                    raise GoalActionPending(waiting[0])
            policy = GoalPolicyStore(self.store.db_path).get(goal['goal_id'])
            pid = host_client.normalize_project_id(project_id or node['project_id'] or goal['project_id'])
            if policy['expires_at'] and policy['expires_at'] <= time.time():
                raise ValueError('goal_policy_expired')
            if policy['project_ids'] and pid not in policy['project_ids']:
                raise ValueError('goal_project_not_allowed')
            if node['task_id'] and self.task(node['task_id'])['status'] in {'queued', 'running', 'pausing', 'awaiting_auth'}:
                raise ValueError('goal_task_already_active: 先查询进展；调整现有任务用companion_task_revise')
            decision = GoalCycleDecision(action='delegate_a', reason='B已明确子任务，及时投递A执行',
                public_update=f"已向 A 投递任务：{node['title']}。A 独立执行后由 B 核验，你可以继续与 B 对话。",
                project_id=pid, message_a=message, recovery_verified=recovery_verified, retry_reason=retry_reason)
            await self.apply(req, goal, node, observations, {**payload, 'current_tools': tools}, decision)
            validate_execution()
            with self.store.connect() as conn:
                task = conn.execute('SELECT task_id FROM companion_goal_nodes WHERE node_id=? AND phase_id=?',
                                    (node['node_id'], goal['phase_id'])).fetchone()
                message_row = conn.execute("SELECT message_id FROM companion_messages WHERE task_id=? AND sender='agent_b' "
                    "AND channel='a_b' ORDER BY seq DESC LIMIT 1", (task[0] if task else None,)).fetchone()
            if not task or not task[0] or not message_row:
                raise ValueError('goal_dispatch_not_committed')
            return {'task_id': task[0], 'message_id': message_row[0], 'node_id': node['node_id'],
                    'status': self.task(task[0])['status'], 'message': decision.public_update,
                    'waiting_for_result': False}

        return DispatchChannel(goal['goal_id'], goal['phase_id'], node['node_id'], req.run_id, self.store.db_path, send)

    @staticmethod
    def ready_for_dispatch(goal, node, payload):
        # 只拦会真实重复派发的事实：节点不存在、已有任务、已结束、执行者不是 A。
        # 节点状态（ready/waiting 之外）、调度阶段标记、说明文字里的「副作用」都不再作为禁派理由。
        if not node or node.get('executor', 'a') != 'a' or node['task_id']:
            return False
        if node['status'] in {'completed', 'cancelled'}:
            return False
        from tlb_agent.agents.research_agent import _a_task_requires_project
        return bool(node['project_id'] or goal['project_id']) or not _a_task_requires_project(node['title'], node['success_signal'])

    def reconcile(self) -> None:
        for goal in self.store.snapshot()["goals"]:
            # The B owner may be reviewing a completed A task. Rewriting its
            # node to evaluating during the await invalidates its own snapshot.
            # Real A/task/control changes still invalidate through their ledgers.
            if goal.get('inflight_run_id') and self._run_in_flight(goal['inflight_run_id']):
                continue
            for node in goal["nodes"]:
                if not node['task_id'] or node['status'] in {'completed', 'cancelled', 'awaiting_decision'}:
                    continue
                task = self.task(node["task_id"])
                if node['status'] != 'running' and (task['status'] != 'paused' or not self.reviews.unseen_control(goal, self.reviews.task_state(task['task_id']))):
                    continue
                if task['status'] == 'pausing':
                    self.store.defer(goal['goal_id'], 'A正在停止，等待在途动作回执后由B核对',
                                     phase_id=goal['phase_id'], delay=5, stage='reconcile')
                    continue
                if task['status'] in {'queued', 'running', 'awaiting_auth'} and goal['status'] == 'active':
                    state = self.reviews.task_state(task['task_id'])
                    if self.reviews.due(goal, state):
                        self.store.defer(goal['goal_id'], 'A状态或进展变化，B复审当前计划',
                                         phase_id=goal['phase_id'], delay=0, stage='execute')
                    continue
                if task["status"] in {"completed", "blocked", "interrupted", "waiting_for_user", "paused", "waiting_for_b"}:
                    failed = task["status"] in {"blocked", "interrupted"}
                    # 连续失败不再转人工等待：降频后继续诊断，只有 B 显式放弃才停。
                    reason = f"A 状态 {task['status']}，等待 B 核验与诊断"
                    self.store.finish_node(node["node_id"], "evaluating", reason,
                                           [f"task-state:{task['task_id']}:{task['status']}"], failure=failed)
                    delay = min(120 * 2 ** min(node["attempts"], 4), 1800) if failed else 0
                    self.store.defer(goal['goal_id'], reason, phase_id=goal['phase_id'], delay=delay,
                                     stage='reconcile' if task['status'] in {'paused', 'waiting_for_b', 'interrupted'} else 'evaluate')

    async def tick(self) -> None:
        from tlb_agent.core.companion_action_receipts import reconcile_receipts
        await reconcile_receipts(self.store.db_path)
        from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
        GoalDecisionStore(self.store.db_path).refresh()
        self.reconcile()
        self.settle_finished_runs()
        if not self.controller.desires.state()["enabled"]:
            return
        self.procedures.announce_pending(self.controller.messages)
        from tlb_agent.core.companion_a import get_companion_a_processor
        for task_id in self.controller.messages.pending_a_tasks():
            get_companion_a_processor().kick(task_id)
        from tlb_agent.core.companion_goals import DEFAULT_GOAL_ID
        from tlb_agent.core.companion_goal_policy import GoalPolicyStore
        default = self.store.goal(DEFAULT_GOAL_ID)
        default_policy = GoalPolicyStore(self.store.db_path).get(DEFAULT_GOAL_ID)
        if default["status"] == "active" and "main_runs" in default_policy["sources"] \
                and (not default_policy["expires_at"] or default_policy["expires_at"] > time.time()):
            from tlb_agent.core.companion_observation import import_recent_main_runs
            await asyncio.to_thread(import_recent_main_runs, self.store)
        candidates = []
        work = {}
        with self.store.connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            locked = {r[0] for r in conn.execute('SELECT project_id FROM companion_goal_write_leases')} \
                if 'companion_goal_write_leases' in tables else set()
            active_tasks = [dict(r) for r in conn.execute("SELECT project_id,access_mode FROM companion_tasks WHERE status IN ('running','pausing','awaiting_auth')")]
        for goal in self.store.due_goals():
            if goal["stage"] == 'awaiting_decision':
                continue
            if goal.get("inflight_run_id") and self._run_in_flight(goal["inflight_run_id"]):
                continue
            nodes = self.store.nodes(goal["goal_id"])
            node = self.store.ready_node(goal["goal_id"])
            running = next((n for n in nodes if n['status'] == 'running' and n['task_id']
                            and self.reviews.due(goal, self.reviews.task_state(n['task_id']))), None)
            monitoring = False
            if node is None and running:
                task = self.reviews.task_state(running['task_id'])
                if task['status'] not in {'queued', 'running', 'awaiting_auth'} or not self.reviews.due(goal, task):
                    continue
                node, monitoring = running, True
            if goal['stage'] == 'user_paused' and node is None:
                continue
            from tlb_agent.core.companion_goal_policy import GoalPolicyStore
            policy = GoalPolicyStore(self.store.db_path).get(goal["goal_id"])
            with self.store.connect() as conn:
                used = conn.execute('SELECT COUNT(*) FROM companion_goal_action_usage WHERE goal_id=? AND phase_id=?', (goal["goal_id"], goal["phase_id"])).fetchone()[0]
            if (policy["expires_at"] and policy["expires_at"] <= time.time()) or used >= policy["max_tool_calls"]:
                # 预算/规则到期不冻结目标：降频推进并提示可续期，避免目标从此卡死。
                self.store.defer(goal["goal_id"], "行动规则已过期或阶段工具预算已用完，已降频推进；可在目标管理续期",
                                 phase_id=goal["phase_id"], delay=900, stage="execute")
                continue
            observations = self.store.observations(goal["observation_seq"]) if "main_runs" in policy["sources"] else []
            if node is None and not self.procedures.needs_plan_review(goal) and any(n["status"] not in {"completed", "cancelled"} for n in nodes):
                if observations:
                    # A new real observation permits a fresh diagnostic budget.
                    for waiting in nodes:
                        if waiting["status"] == "waiting":
                            self.store.finish_node(waiting["node_id"], "evaluating", "收到新的主 Agent 运行证据", waiting["evidence"])
                            with self.store.connect() as conn:
                                conn.execute("UPDATE companion_goal_nodes SET attempts=0 WHERE node_id=?", (waiting["node_id"],))
                    node = self.store.ready_node(goal["goal_id"])
                if node is None:
                    continue
            if node is None and goal["stage"] in {"wait", "observe"} and not observations and goal['next_wake_at'] is None:
                continue
            if goal["source"] == "default" and node is None and not observations:
                continue
            project = (node or {}).get('project_id') or goal['project_id']
            from tlb_agent.core.companion_capacity import resource_conflict
            conflict = project and (project in locked or any(resource_conflict(
                {'project_id': project, 'access_mode': (node or {}).get('access_mode', 'exclusive')}, t) for t in active_tasks))
            if not monitoring and not (node or {}).get('task_id') and conflict:
                if goal['stage'] != 'resource_wait':
                    self.store.defer(goal['goal_id'], '等待当前项目的其他任务或写入完成，随后自动继续',
                                     phase_id=goal['phase_id'], stage='resource_wait')
                continue
            candidates.append(goal)
            work[goal['goal_id']] = (node, observations)
        ranked = self.store.rank_ready(candidates)
        # Human messages take the next B slot, including a paused/waiting goal.
        if self.controller.messages.has_pending_user_turn():
            return
        for goal in ranked[:1]:
            node, observations = work[goal['goal_id']]
            await self.submit_cycle(goal, node, observations)
            return  # One B cognitive cycle per timer tick. User chat has its own inbox.

    def evidence(self, goal: dict, node: dict | None, observations: list[dict]) -> list[dict]:
        from tlb_agent.core.companion_goal_policy import GoalPolicyStore
        allowed_main = "main_runs" in GoalPolicyStore(self.store.db_path).get(goal["goal_id"])["sources"]
        observations = observations if allowed_main else []
        referenced = self.store.referenced_observations(goal["goal_id"]) if allowed_main else []
        observations = list({o["evidence_id"]: o for o in referenced + observations}.values())[-16:]
        items = [{"evidence_id": o["evidence_id"], "run_id": o["run_id"],
                  "conversation_id": o["conversation_id"], "project_id": o["project_id"],
                  "created_at": o["created_at"], "observation": o["payload"]} for o in observations]
        if goal["source"] == "user":
            items.append({"evidence_id": f"user-goal:{goal['goal_id']}:v{goal['version']}",
                          "statement": goal["statement"], "success_signal": goal["success_signal"]})
        run_ids = [goal['last_run_id']] if goal.get('last_run_id') else []
        with self.store.connect() as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='chat_run_events'").fetchone():
                # Monitoring runs have no tool receipts. Keep recent B evidence
                # available instead of replacing it with an empty latest turn.
                rows = conn.execute("SELECT r.run_id FROM companion_goal_runs r JOIN chat_runs c ON c.run_id=r.run_id "
                    "WHERE r.goal_id=? AND r.phase_id=? AND c.lane_kind='companion_b' AND EXISTS "
                    "(SELECT 1 FROM chat_run_events e WHERE e.run_id=r.run_id AND json_valid(e.event) "
                    "AND json_extract(e.event,'$.type')='tool_end') ORDER BY r.rowid DESC LIMIT 3",
                    (goal['goal_id'], goal['phase_id'])).fetchall()
                run_ids = list(dict.fromkeys([r[0] for r in reversed(rows)] + run_ids))
        previous = []
        for rid in run_ids:
            for ordinal, event in enumerate(_tool_receipts(get_chat_supervisor().events_after(rid)), 1):
                previous.append({"evidence_id": f"goal-run:{rid}:tool:{ordinal}",
                    'historical': rid != goal.get('last_run_id'), 'input': event['input'],
                    'instructions': '历史回执先核对相关文件/环境版本；不代表新改动已经验证。',
                    "ok": event.get("ok") is not False, "name": event.get("name"),
                    "output": _evidence_output(event.get("output"))})
        items.extend(previous[-24:])
        for child in self.store.nodes(goal["goal_id"]):
            # Preserve existing tool references for the root's final review.
            for ref in child["evidence"]:
                if ref.startswith(("a-run:", "goal-run:")) and child["status"] == "completed":
                    items.append({"evidence_id": ref, "verified_node": child["node_id"],
                                  "criterion_assessment": child["reason"]})
        if node and node["task_id"]:
            task = self.task(node["task_id"])
            from tlb_agent.core.companion_procedures import task_procedure_current
            with self.store.connect() as conn:
                stale_procedure = not task_procedure_current(conn, node['task_id'])
            items.append({"evidence_id": f"task-state:{task['task_id']}:{task['status']}", "task": task,
                          'stale_procedure': stale_procedure, 'instructions': '旧流程结果需按当前方法重新核验' if stale_procedure else ''})
            for msg in self.controller.messages.messages_after(task["conversation_id"],
                                                               thread_id=f"companion-task:{node['task_id']}", limit=100)[-12:]:
                if msg["sender"] == "agent_a":
                    items.append({"evidence_id": f"a-message:{msg['message_id']}", "kind": msg["kind"], "content": msg["content"][:5000]})
            for run in reversed(get_chat_supervisor().companion_runs(task["conversation_id"], "a", node["task_id"])[:3]):
                events = get_chat_supervisor().events_after(run.run_id)
                # Filter before bounding: final response tokens must not evict
                # the actual validation receipts from B's evidence window.
                suffix = str(getattr(run, 'turn_id', '')).rsplit(':r', 1)[-1]
                stale_revision = suffix.isdigit() and int(suffix) != task['revision']
                for event in _tool_receipts(events)[-32:]:
                    items.append({"evidence_id": f"a-run:{run.run_id}:tool:{event['seq']}",
                                  'stale_procedure': stale_procedure,
                                  'stale_task_revision': stale_revision, 'input': event['input'],
                                  "ok": event.get("ok") is not False, "name": event.get("name"),
                                  "output": _evidence_output(event.get("output"))})
        return items[-80:]

    def context_payload(self, goal, node, observations):
        from tlb_agent.core.companion_goal_state import read_state, summary
        state = read_state(self.store, goal['goal_id'])
        if any(state['goal'][k] != goal[k] for k in ('version', 'phase_id', 'work_round')):
            raise ValueError('goal_control_changed')
        goal = state['goal']
        if node:
            node = next((n for n in state['nodes'] if n['node_id'] == node['node_id']), None)
            if node is None:
                raise ValueError('goal_control_changed')
        from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
        decisions = GoalDecisionStore(self.store.db_path)
        from tlb_agent.core.companion_work_ledger import WorkLedger
        return {"source": "b_goal_runtime", "goal": goal, "current_node": node, 'runtime_state': summary(state),
                   "work_ledger": WorkLedger(self.store).context(goal['goal_id'], goal['phase_id']),
                   "management_context": management_context(self.store, goal),
                   "working_procedure": self.procedures.current(goal['goal_id'], goal['phase_id']),
                   "procedure_templates": self.procedures.templates(),
                   "action_policy": decisions.policies.get(goal["goal_id"]),
                   "human_decisions": decisions.for_goal(goal["goal_id"], goal["phase_id"]),
                   "plan": state['nodes'], "evidence": self.evidence(goal, node, observations),
                   "resume_brief": self.reviews.brief(goal, node),
                   "goal_conversation": [{"source": m['sender'], "kind": m['kind'], "task_id": m['task_id'],
                                          "content": m['content'][:2500], "message_id": m['message_id']}
                                         for m in self.controller.messages.goal_context(goal['goal_id'], goal['phase_id'])]}

    def reviewed_reference(self, goal, reference):
        """Restore proof metadata for an explicitly reread A receipt outside the short catalog."""
        item = {'evidence_id': reference, 'source': 'review_reference'}
        if not reference.startswith('a-run:'):
            return item
        parts = reference.split(':')
        if len(parts) != 4 or parts[2] != 'tool' or not parts[3].isdecimal():
            return item
        with self.store.connect() as conn:
            row = conn.execute('SELECT e.event,r.turn_id,t.revision,n.work_round,l.task_id FROM chat_run_events e '
                'JOIN chat_runs r ON r.run_id=e.run_id JOIN companion_tasks t ON t.task_id=r.task_id '
                'JOIN companion_goal_task_links l ON l.task_id=t.task_id JOIN companion_goal_nodes n ON n.node_id=l.node_id '
                'WHERE e.run_id=? AND e.seq=? AND l.goal_id=? AND l.phase_id=?',
                (parts[1], int(parts[3]), goal['goal_id'], goal['phase_id'])).fetchone()
            if row is None:
                return item
            from tlb_agent.core.companion_procedures import task_procedure_current
            stale_method = not task_procedure_current(conn, row['task_id'])
        event = json.loads(row['event'])
        revision = row['turn_id'].rsplit(':r', 1)[-1]
        if event.get('type') == 'tool_end':
            item.update(name=event.get('name'), ok=event.get('ok') is not False,
                stale_procedure=stale_method,
                stale_task_revision=not revision.isdigit() or int(revision) != row['revision'],
                historical=row['work_round'] != goal['work_round'])
        return item

    async def cycle(self, goal: dict, node: dict | None, observations: list[dict]) -> None:
        """Submit a cognitive cycle and wait for it (direct callers and tests)."""
        run_id = await self.submit_cycle(goal, node, observations)
        if run_id is None:
            return
        try:
            finished = await get_chat_supervisor().wait_for_run(run_id)
        finally:
            self.store.clear_pending_run(goal["goal_id"], run_id)
        if finished is None or finished.status != "completed":
            self.fail(goal, node, "B 轮次失败或中断，下一轮先检查工具记录", run_id=run_id)

    async def submit_cycle(self, goal: dict, node: dict | None, observations: list[dict]) -> str | None:
        """Submit a cognitive cycle without waiting; the tick settles it afterwards.

        Waiting here is what starved the timer: a 20-minute cognitive cycle held
        the only wake consumer, so every other goal's due check and every A
        receipt sat until it finished. The tick now submits and returns, and
        either the run watcher or the next tick settles the outcome.
        """
        cid = goal_conversation(goal['goal_id'])
        await asyncio.to_thread(host_client.ensure_companion_goal_conversation, goal['goal_id'], goal['statement'])
        scope_data = await asyncio.to_thread(host_client.get_companion_project_scope, cid)
        binding = scope_data.get("binding") or {}
        scope = (binding.get("projectId"), binding.get("bindingVersion"))
        payload = self.context_payload(goal, node, observations)
        run_id = str(uuid.uuid4())
        # Claim the in-flight slot before admitting the run. The claim is atomic,
        # so two ticks cannot both create a run for the same goal; admitting
        # first and refusing the loser would leave an orphan run executing.
        if not self.store.note_pending_run(goal["goal_id"], goal["version"], run_id):
            return None
        req = ChatRequest(session_id=cid, run_id=run_id,
                          turn_id=f"b-goal:{goal['goal_id']}:{goal['version']}:{goal['cycle_no'] + 1}",
                          messages=[ChatMessage(role="user", content=json.dumps(payload, ensure_ascii=False))],
                          plugin_prompts=[goal_guide(goal, purpose_for(payload), payload), file_execution_guide(goal, payload['action_policy'])])
        req._companion_control_version = self.controller.desires.state()['control_version']
        if payload['working_procedure'] is None:
            req.plugin_prompts.append(PREPARATION_GUIDE)
        try:
            result = await get_chat_supervisor().start_companion_lane(
                req, role="b", expected_scope=scope,
                runner=lambda active: self.run_reviewed_cycle(active, goal, node, observations, payload))
        except BaseException:
            self.store.clear_pending_run(goal["goal_id"], run_id)
            raise
        if result.kind == "busy":
            self.store.clear_pending_run(goal["goal_id"], run_id)
            return None
        if result.run is None:
            self.store.clear_pending_run(goal["goal_id"], run_id)
            raise RuntimeError("goal_run_not_created")
        self._watch_run(run_id)
        return run_id

    def _watch_run(self, run_id: str) -> None:
        """Wake the tick as soon as this run ends, instead of waiting inside it."""
        task = asyncio.create_task(self._settle_when_done(run_id))
        self._settle_tasks.add(task)
        task.add_done_callback(self._settle_tasks.discard)

    async def _settle_when_done(self, run_id: str) -> None:
        try:
            await get_chat_supervisor().wait_for_run(run_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("goal run watcher failed: %s", run_id)
        finally:
            # Waking unconditionally is the point: settlement reads the run's
            # stored status, so a lost watcher only costs one tick of delay.
            self.controller.wake()

    def _run_in_flight(self, run_id: str) -> bool:
        from tlb_agent.core.chat_run_supervisor import ACTIVE_STATUSES
        record = get_chat_supervisor().get_run(run_id)
        return record is not None and record.status in ACTIVE_STATUSES

    def settle_finished_runs(self) -> None:
        """Close out runs that ended while no tick was awaiting them.

        Covers both paths: the watcher woke the tick, and a restart where the
        watcher task is gone but ``last_run_id`` survives in the goal row.
        """
        from tlb_agent.core.chat_run_supervisor import ACTIVE_STATUSES
        supervisor = get_chat_supervisor()
        for goal in self.store.goals_with_pending_run():
            run_id = goal.get("inflight_run_id")
            record = supervisor.get_run(run_id) if run_id else None
            if record is not None and record.status in ACTIVE_STATUSES:
                continue
            if not self.store.clear_pending_run(goal["goal_id"], run_id):
                continue
            if record is not None and record.status == "completed":
                # The run already decided what comes next (defer / finish_node).
                # Re-scheduling here would overwrite the wait it just set and
                # re-run the goal immediately, so only release the marker.
                current = self.store.goal(goal["goal_id"])
                if current["stage"] == "running" and current.get("next_wake_at") is None:
                    self.store.defer(goal["goal_id"], "B 轮次已完成，进入下一步",
                                     phase_id=goal["phase_id"], delay=0)
                continue
            with self.store.connect() as conn:
                owner = conn.execute('SELECT node_id FROM companion_goal_runs WHERE run_id=?', (run_id,)).fetchone()
            node = next((n for n in self.store.nodes(goal['goal_id']) if owner and n['node_id'] == owner[0]), None)
            self.fail(goal, node, "B 轮次失败或中断，下一轮先检查工具记录", run_id=run_id)

    def status_projection(self) -> dict:
        """Read-only: what each active goal waits for and when it last moved.

        Deliberately does not write anything, so it is safe to call from a Host
        probe or the UI on a timer.
        """
        from tlb_agent.core.companion_goal_status import project
        from tlb_agent.core.companion_goal_state import read_state, summary
        goals = []
        for goal in self.store.active_goals():
            state = read_state(self.store, goal['goal_id'])
            goal = state['goal']
            run_id = goal.get("inflight_run_id")
            run_active = bool(run_id) and self._run_in_flight(run_id)
            goals.append({**project(goal, state['nodes'], run_active), 'runtime_state': summary(state)})
        return {"goals": goals, "generated_at": time.time()}

    def fail(self, goal: dict, node: dict | None, reason: str, run_id: str | None = None) -> None:
        if self.store.goal(goal["goal_id"])["phase_id"] != goal["phase_id"]:
            return
        attempts = (node["attempts"] if node else goal.get("failures", 0)) + 1
        delay = min(60 * 2 ** min(attempts, 4), 900) if attempts < 3 else None
        reason += f"；第 {attempts} 次失败，{int(delay)} 秒后重新诊断" if delay is not None else "；已达自动重试预算，等待新证据或用户恢复"
        if node:
            self.store.finish_node(node["node_id"], "waiting", reason, node["evidence"],
                                   failure=True, delay=delay, run_id=run_id)
        else:
            with self.store.connect() as conn:
                conn.execute("UPDATE companion_goals SET failures=? WHERE goal_id=?", (attempts, goal["goal_id"]))
        observations = self.store.observations(goal["observation_seq"])
        self.store.defer(goal["goal_id"], reason, phase_id=goal["phase_id"], delay=delay,
                         observation_seq=max([o["seq"] for o in observations] + [goal["observation_seq"]]))
        from tlb_agent.core.companion_work_ledger import WorkLedger
        WorkLedger(self.store).append(goal['goal_id'], goal['phase_id'], summary='执行未完成，待诊断：' + reason[:260],
            data={'outcome': 'failed_or_interrupted', 'reason': reason, 'attempt': attempts,
                  'next_wake_at': self.store.goal(goal['goal_id'])['next_wake_at']},
            request_key=f'failure:{run_id or uuid.uuid4()}:{attempts}', run_id=run_id,
            node_id=node['node_id'] if node else None, system=True)

    async def run_reviewed_cycle(self, req, goal, node, observations, payload):
        """The production scheduler separates review from business ReAct history."""
        req._isolated_goal_review = True
        # Admission may have waited while the user or A changed the conversation.
        latest = self.store.goal(goal['goal_id'])
        if (latest['version'], latest['phase_id']) == (goal['version'], goal['phase_id']):
            goal = latest
            if node:
                node = next((n for n in self.store.nodes(goal['goal_id']) if n['node_id'] == node['node_id']), node)
            payload = self.context_payload(goal, node, observations)
            req.plugin_prompts = [goal_guide(goal, purpose_for(payload), payload), file_execution_guide(goal, payload['action_policy'])]
            if payload['working_procedure'] is None:
                req.plugin_prompts.append(PREPARATION_GUIDE)
        async for event in self.run_cycle(req, goal, node, observations, payload):
            yield event

    async def run_cycle(self, req, goal, node, observations, payload):
        from tlb_agent.core.companion_goal_policy import GoalPolicyStore
        policy_version = GoalPolicyStore(self.store.db_path).get(goal["goal_id"])["version"]
        procedure = self.procedures.current(goal['goal_id'], goal['phase_id'])
        scope = GoalExecution(self.store.db_path, goal["goal_id"], goal["phase_id"], req.run_id,
                              node["node_id"] if node else None, policy_version=policy_version,
                              procedure_id=procedure['procedure_id'] if procedure else None,
                              goal_version=goal['version'], control_version=getattr(req, '_companion_control_version', None))
        with bind_execution(scope):
            from tlb_agent.core.companion_goal_policy import GoalActionPending
            from tlb_agent.core.companion_review_context import ReviewDeferred
            outcome, tool_count = 'interrupted', 0
            try:
                from tlb_agent.core.companion_goal_phases import validate_execution
                validate_execution()
                async for event in self._run_cycle(req, goal, node, observations, payload):
                    if event.get('type') == 'tool_end' and not event.get('pending_decision'):
                        tool_count += 1
                    if event.get('type') == 'done':
                        outcome = 'completed'
                    yield event
            except ReviewDeferred as deferred:
                outcome = 'completed'
                from tlb_agent.core.companion_goal_phases import validate_execution
                validate_execution()
                if node and not node.get('task_id'):
                    self.store.finish_node(node['node_id'], 'waiting', str(deferred), node['evidence'], delay=300)
                self.store.defer(goal['goal_id'], str(deferred), phase_id=goal['phase_id'], delay=300, stage='wait')
                yield {'type':'done'}
            except GoalActionPending as pending:
                outcome = 'waiting_decision'
                unsupported = not pending.decision['action'].get('supported')
                message = "具体变更方案已保存，请到目标管理审阅；同意方案后准备隔离候选，应用修改另行批准。" if unsupported else "本轮需要你决定，已保存到目标管理页的‘待你决定’。等待期间释放执行槽。"
                yield {"type": "companion_decision_required", "decision_id": pending.decision["decision_id"],
                       "message": message}
                self.controller.messages.append_agent(conversation_id=req.session_id, task_id=None,
                    channel="user_b", sender="agent_b", kind="goal_update", content=message,
                    idempotency_key=f"goal-pending:{pending.decision['decision_id']}")
                yield {"type": "done"}
            except ValueError as exc:
                if str(exc) not in {"goal_phase_inactive", "goal_autonomy_stopped", "goal_policy_changed", "goal_procedure_changed", "goal_control_changed", "review_snapshot_changed"}:
                    outcome = 'failed'
                    raise
                outcome = 'stopped'
                latest = self.store.goal(goal["goal_id"])
                if latest["phase_id"] == goal["phase_id"]:
                    if node:
                        current = next((n for n in self.store.nodes(goal['goal_id']) if n['node_id'] == node['node_id']), None)
                        if current and current['status'] not in {'completed', 'cancelled'}:
                            self.store.finish_node(node["node_id"], "evaluating", "执行条件变化，恢复前先核对结果", current['evidence'])
                    self.store.defer(goal["goal_id"], "执行条件变化，等待下一轮核对", phase_id=goal["phase_id"], delay=0, stage="reconcile")
                yield {"type": "goal_execution_stopped", "reason": str(exc)}
                yield {"type": "done"}
            except Exception:
                outcome = 'failed'
                raise
            finally:
                from tlb_agent.core import companion_scheduling
                with self.store.connect() as conn:
                    companion_scheduling.finish(conn, req.run_id, outcome, tool_calls=tool_count)

    async def _run_cycle(self, req: ChatRequest, goal: dict, node: dict | None,
                        observations: list[dict], payload: dict):
        from tlb_agent.core.companion_autonomy import _structured
        if not self.controller.desires.state()["enabled"]:
            yield {"type": "done"}
            return
        payload = {**payload, 'resume_brief': payload.get('resume_brief') or self.reviews.brief(goal, node)}
        payload['management_context'] = payload.get('management_context') or management_context(self.store, goal)
        task = self.reviews.task_state(node['task_id']) if node and node['task_id'] else None
        if task and task['status'] == 'pausing':
            self.store.defer(goal['goal_id'], 'A正在停止，等待在途动作回执后复审', phase_id=goal['phase_id'], delay=5, stage='reconcile')
            yield {'type': 'done'}
            return
        if task and (task['status'] in {'queued', 'running', 'awaiting_auth', 'paused'} or self.user_paused_task(goal, node)):
            async for event in self.review_task(req, goal, node, payload, task):
                yield event
            return
        if self.procedures.needs_plan_review(goal):
            method = self.procedures.current(goal['goal_id'], goal['phase_id'])
            self.store.begin(goal['goal_id'], goal['version'], None, req.run_id,
                             scheduling_reason=goal.get('schedule_reason'), review_only=True)
            review = await self.context_reviews.call(req, goal, 'procedure_plan', ProcedurePlanReview,
                goal_guide(goal, 'procedure_plan', payload),
                {**payload, 'plan': self.store.nodes(goal['goal_id']), 'working_procedure': method}, _structured)
            from tlb_agent.core.companion_goal_phases import validate_execution
            validate_execution()
            if not isinstance(review, ProcedurePlanReview):
                raise ValueError('invalid_procedure_plan_review')
            if self.user_paused_task(goal, node):
                raise ValueError('user_paused_task_requires_explicit_resume')
            valid = {e['evidence_id'] for e in payload['evidence']}
            self.store.add_plan(goal['goal_id'], goal['version'], [s.model_dump() for s in review.steps],
                [i.model_dump() for i in review.issues], review.reason, valid, procedure_id=method['procedure_id'],
                retire_node_ids=tuple(review.retire_node_ids), revalidate_node_ids=tuple(review.revalidate_node_ids))
            from tlb_agent.core.companion_work_ledger import WorkLedger
            WorkLedger(self.store).append(goal['goal_id'], goal['phase_id'], summary='流程与任务图复审：' + review.reason[:300],
                data=review.model_dump(), request_key=f'plan-review:{req.run_id}', run_id=req.run_id, system=True)
            self.controller.messages.append_agent(conversation_id=req.session_id, task_id=None, channel='user_b',
                sender='agent_b', kind='goal_update', content=review.public_update, idempotency_key=f'plan-review:{req.run_id}')
            self.store.defer(goal['goal_id'], review.reason, phase_id=goal['phase_id'], stage='execute', delay=0)
            yield {'type': 'token', 'content': review.public_update}
            yield {'type': 'done'}
            return
        ready = self.ready_for_dispatch(goal, node, payload)
        goal = self.store.begin(goal["goal_id"], goal["version"], node["node_id"] if node else None, req.run_id,
                                scheduling_reason=goal.get('schedule_reason'))
        # Goal conversations are registered before admission; no legacy home binding is inherited.
        report: list[str] = []
        tools: list[dict] = []
        completed = False
        channel = self.dispatch_channel(req, goal, node, observations, payload, tools)
        if channel and ready and not req._isolated_goal_review:
            from tlb_agent.core.companion_review import DispatchReview, REVIEW_GUIDE
            review = await self.context_reviews.call(req, goal, 'dispatch', DispatchReview, REVIEW_GUIDE, payload, _structured)
            from tlb_agent.core.companion_goal_phases import validate_execution
            validate_execution()
            if not isinstance(review, DispatchReview):
                raise ValueError('invalid_dispatch_review')
            payload['dispatch_review'] = review.model_dump()
            if routine_wait(review):
                review.action = 'investigate'
                review.public_update = '本轮决定：' + review.management.decision + '\n先核查执行条件，再落实计划并交A。'
                payload['management_correction'] = '已选普通方案，转入核查和落实，不等待用户确认实现细节。'
                req.plugin_prompts.append('你已选择授权内方案，不再等待用户批准普通细节。请依据已有事实落实计划并及时交A。')
            if review.management:
                from tlb_agent.core.companion_work_ledger import WorkLedger
                WorkLedger(self.store).append(goal['goal_id'], goal['phase_id'],
                    summary='派发复审决定：' + review.management.topic[:300],
                    data={'dispatch_review': payload['dispatch_review'], 'effective_action': review.action,
                          'correction': payload.get('management_correction')},
                    request_key=f'dispatch-review:{req.run_id}', run_id=req.run_id, node_id=node['node_id'], system=True)
            self.controller.messages.append_agent(conversation_id=req.session_id, task_id=None,
                channel='user_b', sender='agent_b', kind='goal_update', content=review.public_update,
                idempotency_key=f'goal-review:{req.run_id}')
            yield {'type': 'token', 'content': review.public_update + '\n\n'}
            if review.action == 'wait':
                self.store.finish_node(node['node_id'], 'waiting', review.reason, node['evidence'], run_id=req.run_id,
                                       delay=review.next_check_seconds)
                self.store.defer(goal['goal_id'], review.reason, phase_id=goal['phase_id'], delay=review.next_check_seconds)
                yield {'type': 'done'}
                return
            if review.action == 'investigate':
                if not req._isolated_goal_review:
                    req.plugin_prompts.append('派发前复审要求先调查/调整：' + review.reason)
                ready = False
        if channel and ready and not req._isolated_goal_review:
            try:
                await channel.post(review.message.strip() or f"主目标：{goal['statement']}\n\n本次子任务：{node['title']}\n"
                    f"完成标准：{node['success_signal']}\n\n请独立执行，报告实际产物、工具证据、验证结果和未完成项。"
                    "遵守任务项目作用域及已保存工作流程。完成后发回结果，由B验收；不要自称主目标已完成。",
                    node['project_id'] or goal['project_id'], False)
            except (ValueError, RuntimeError) as exc:
                from tlb_agent.core.companion_goal_phases import validate_execution
                validate_execution()
                req.plugin_prompts.append(f"本轮提前派发尚未完成：{exc}。先调查原因，确认项目/已有回执后用companion_task_dispatch投递，避免重复实现。")
            else:
                yield {'type': 'token', 'content': channel.receipt['message']}
                yield {'type': 'companion_goal_cycle', 'goal_id': goal['goal_id'], 'node_id': node['node_id'], 'action': 'delegate_a'}
                yield {'type': 'done'}
                return
        if not req._isolated_goal_review:
            if node is None:
                req.plugin_prompts.append('本轮职责：调查和拆解。形成计划及验收标准后结束本轮，执行步骤默认交A，不先实现整个目标。')
            elif node.get('executor') == 'b':
                req.plugin_prompts.append('本轮由B直接处理，已记录理由：' + node.get('executor_reason', ''))
            else:
                req.plugin_prompts.append('本轮职责：补齐调查/恢复核对并及时派发，或核验A结果。可执行的新工作用companion_task_dispatch单独投递；旧流程未明确角色时仍采用B调度、A执行、B验收。')
        if req._isolated_goal_review:
            payload = {**payload, 'dispatch_ready': bool(channel and ready)}
            payload['work_purpose'] = purpose_for(payload)
            req.plugin_prompts = [goal_guide(goal, payload['work_purpose'], payload), file_execution_guide(goal, payload['action_policy'])]
            if payload.get('working_procedure') is None:
                req.plugin_prompts.append(PREPARATION_GUIDE)
            from tlb_agent.core.companion_review_context import execution_context, EXECUTION_HANDOFF_GUIDE
            handoff = await self.context_reviews.prepare(req, goal, node, payload, _structured)
            self.context_reviews.assert_current(goal, handoff['snapshot'])
            if self.user_paused_task(goal, node):
                raise ValueError('review_snapshot_changed')
            known = {e['evidence_id'] for e in payload['evidence']}
            payload = {**payload, 'review_handoff': {k:v for k,v in handoff.items()
                if k not in {'snapshot', 'covered_evidence', 'covered_message_rowid'}},
                'evidence': payload['evidence'] + [self.reviewed_reference(goal, ref)
                    for ref in handoff['evidence_refs'] if ref not in known]}
            dispatch_failed = False
            if handoff['action'] == 'delegate_a' and not (ready and channel):
                # 派发条件不成立：不调模型、不终止整轮，按确定性规则推迟后继续。
                # reason 细分到具体卡点，便于 B 下一轮直接处理，不用来回猜。
                if node is None:
                    block = '当前没有可执行节点，先拆解再派发'
                elif channel is None:
                    block = '节点缺少工作流程/派发通道，先登记流程再派发'
                elif node.get('task_id'):
                    block = f"节点已有任务 {node['task_id']}，先验收或复用，不建新任务"
                elif node.get('status') in {'completed', 'cancelled'}:
                    block = f"节点已是 {node['status']} 态，无需派发"
                elif node.get('executor', 'a') != 'a':
                    block = '节点执行者是 B，不派 A'
                else:
                    block = '派发通道未就绪，先核对状态再推进'
                self.store.defer(goal['goal_id'], block,
                                 phase_id=goal['phase_id'], delay=60, stage='execute')
                yield {'type': 'companion_goal_cycle', 'goal_id': goal['goal_id'],
                       'node_id': node['node_id'] if node else None, 'action': 'delegate_a'}
                yield {'type': 'done'}
                return
            if handoff['action'] == 'delegate_a':
                self.context_reviews.assert_current(goal, handoff['snapshot'])
                try:
                    await channel.post(
                        f"本次节点：{node['title']}\n完成标准：{node['success_signal']}\n\n{handoff['task']}",
                        node['project_id'] or goal['project_id'], False)
                except (ValueError, RuntimeError) as exc:
                    from tlb_agent.core.companion_goal_phases import validate_execution
                    validate_execution()
                    dispatch_failed = True
                    handoff = {**handoff, 'action': 'execute',
                        'task': f'先核对本次派发错误与已有回执，避免重复派发：{exc}\n原任务：' + handoff['task']}
                    req.plugin_prompts = [goal_guide(goal, 'reconcile', payload), file_execution_guide(goal, payload['action_policy'])]
                else:
                    yield {'type': 'token', 'content': channel.receipt['message']}
                    yield {'type': 'companion_goal_cycle', 'goal_id': goal['goal_id'], 'node_id': node['node_id'], 'action': 'delegate_a'}
                    yield {'type': 'done'}
                    return
            if handoff['action'] in {'wait', 'complete', 'replan'}:
                await self.apply(req, goal, node, observations, {**payload, 'current_tools': []}, GoalCycleDecision(
                    action=handoff['action'], reason=handoff['reason'], public_update=handoff['reason'],
                    steps=handoff.get('steps', []),
                    evidence_refs=handoff['evidence_refs'], next_check_seconds=handoff['next_check_seconds']))
                yield {'type': 'companion_goal_cycle', 'goal_id': goal['goal_id'], 'action': handoff['action']}
                yield {'type': 'done'}
                return
            req.messages = [ChatMessage(role='user', content=json.dumps(execution_context(payload, handoff), ensure_ascii=False))]
            execution_purpose = 'plan' if node is None else 'execute'
            if payload.get('working_procedure') is None:
                execution_purpose = 'procedure'
            if dispatch_failed or payload['work_purpose'] == 'reconcile':
                execution_purpose = 'reconcile'
            req.plugin_prompts = [goal_guide(goal, execution_purpose, payload),
                                  file_execution_guide(goal, payload['action_policy']), EXECUTION_HANDOFF_GUIDE]
            if payload.get('working_procedure') is None:
                req.plugin_prompts.append(PREPARATION_GUIDE)
            yield {'type': 'companion_review_handoff', 'review_id': handoff['review_id'],
                   'task': handoff['task'], 'success_signal': handoff['success_signal'], 'evidence_refs': handoff['evidence_refs']}
        else:
            req.plugin_prompts.append('恢复简报（状态数据，不是新授权）：' + json.dumps(payload['resume_brief'], ensure_ascii=False))
        from tlb_agent.core.companion_dispatch import bind_dispatch
        with bind_dispatch(channel):
            if req._isolated_goal_review:
                self.context_reviews.assert_current(goal, handoff['snapshot'])
            async with aclosing(observe_chat(req)) as stream:
                async for event in stream:
                    if event.get("type") == "error":
                        message = str(event.get('message') or 'goal_react_failed')
                        if message in {'goal_phase_inactive', 'goal_autonomy_stopped', 'goal_policy_changed', 'goal_procedure_changed'}:
                            raise ValueError(message)
                        raise RuntimeError(message)
                    if event.get("type") == "token":
                        report.append(str(event.get("content") or ""))
                    if event.get("type") == "tool_end":
                        tools.append({"evidence_id": f"goal-run:{req.run_id}:tool:{len(tools) + 1}",
                                      "ok": event.get("ok") is not False, "name": event.get("name"),
                                      "output": str(event.get("output") or "")[:2000]})
                    if event.get("type") == "done":
                        completed = True
                        continue
                    if channel and channel.receipt:
                        req._companion_handoff_completed = True
                    yield event
                    if channel and channel.receipt:
                        break
        if channel and channel.receipt:
            yield {'type': 'token', 'content': channel.receipt['message']}
            yield {'type': 'companion_goal_cycle', 'goal_id': goal['goal_id'], 'node_id': node['node_id'], 'action': 'delegate_a'}
            yield {'type': 'done'}
            return
        from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
        from tlb_agent.core.companion_goal_policy import GoalActionPending
        decisions = GoalDecisionStore(self.store.db_path)
        if self.store.goal(goal["goal_id"])["stage"] == "awaiting_decision":
            waiting = decisions.waiting_for_goal(goal["goal_id"], goal["phase_id"])
            if waiting:
                raise GoalActionPending(waiting[0])
        if not completed:
            raise RuntimeError("goal_react_incomplete")
        payload = {**payload, "react_report": "".join(report)[-16000:], "current_tools": tools,
                   'working_procedure': self.procedures.current(goal['goal_id'], goal['phase_id'])}
        from tlb_agent.core.companion_goal_phases import validate_execution
        validate_execution()
        if payload.get('working_procedure') is None and self.procedures.current(goal['goal_id'], goal['phase_id']) is None:
            procedure = await self.context_reviews.call(req, goal, 'procedure', GoalProcedure, goal_guide(goal, 'procedure', payload), payload, _structured)
            validate_execution()
            if not isinstance(procedure, GoalProcedure):
                raise ValueError('invalid_goal_procedure')
            self.procedures.publish(goal['goal_id'], goal['phase_id'], procedure.model_dump(), expected_revision=0,
                reason='根据目标与本轮调查形成初版工作流程', request_key=f'prepare:{req.run_id}', run_id=req.run_id)
            self.procedures.announce_pending(self.controller.messages)
            if node:
                self.store.finish_node(node['node_id'], 'ready', '流程已形成，下一轮核对任务计划', [], run_id=req.run_id)
            self.store.defer(goal['goal_id'], '工作流程已告知，准备按流程推进', phase_id=goal['phase_id'], delay=0, stage='plan')
            yield {'type': 'companion_goal_procedure', 'goal_id': goal['goal_id']}
            yield {'type': 'done'}
            return
        decision = await self.context_reviews.call(req, goal, 'decision', GoalCycleDecision, goal_guide(goal, 'decision', payload), payload, _structured)
        validate_execution()
        if not isinstance(decision, GoalCycleDecision):
            raise ValueError("invalid_goal_decision")
        if routine_wait(decision) and not decision.next_check_seconds:
            # One bounded correction, never an automatic grant or blind dispatch.
            decision = await self.context_reviews.call(req, goal, 'decision_correction', GoalCycleDecision, goal_guide(goal, 'decision', payload),
                {**payload, 'management_correction': '已自主决定的普通方案需要落实为计划/派发/核验，不能等用户再决定。',
                 'previous_decision': decision.model_dump()}, _structured)
            validate_execution()
            if not isinstance(decision, GoalCycleDecision) or (routine_wait(decision) and not decision.next_check_seconds):
                raise ValueError('manager_decision_requires_execution')
        latest = self.store.goal(goal["goal_id"])
        if not self.controller.desires.state()["enabled"] or latest["status"] != "active" or latest["version"] != goal["version"]:
            if node:
                self.store.finish_node(node["node_id"], "evaluating", "用户停止或修订，保留本轮结果待核对", [], run_id=req.run_id)
            yield {"type": "done"}
            return
        try:
            await self.apply(req, goal, node, observations, payload, decision)
        except (ValueError, RuntimeError) as exc:
            if str(exc) in {'goal_phase_inactive', 'goal_autonomy_stopped', 'goal_policy_changed', 'goal_procedure_changed', 'goal_control_changed', 'review_snapshot_changed'}:
                raise
            self.fail(goal, node, f"本轮计划/派发失败，需 B 诊断：{exc}", req.run_id)
            self.controller.messages.append_agent(conversation_id=req.session_id, task_id=None,
                channel="user_b", sender="agent_b", kind="goal_failure", content=f"本轮未完成：{exc}。已进入有界诊断。",
                idempotency_key=f"goal-failure:{req.run_id}")
        yield {"type": "companion_goal_cycle", "goal_id": goal["goal_id"],
               "node_id": node["node_id"] if node else None, "action": decision.action}
        yield {"type": "done"}

    async def apply(self, req, goal, node, observations, payload, decision):
        if decision.action in {'delegate_a', 'complete'} and self.procedures.needs_plan_review(goal):
            raise ValueError('goal_plan_review_required')
        if routine_wait(decision) and not decision.next_check_seconds:
            # B 给出明确复查时间的等待属于自主计划，不再判为无效。
            raise ValueError('manager_decision_requires_execution')
        public_update = decision.public_update
        if decision.action in {'plan', 'replan', 'delegate_a', 'continue'} and self.user_paused_task(goal, node):
            raise ValueError('user_paused_task_requires_explicit_resume')
        shared_template = None
        if decision.reuse_description and (decision.action != 'complete' or node is not None):
            raise ValueError('template_requires_whole_round_completion')
        evidence = payload["evidence"] + payload["current_tools"]
        valid = {e["evidence_id"] for e in evidence}
        if not set(decision.evidence_refs) <= valid:
            raise ValueError("evaluation_evidence_invalid")
        administration = {'goal_work_ledger', 'goal_review_read', 'goal_procedure', 'get_current_time', 'companion_task_status',
                          'companion_task_control', 'companion_task_dispatch', 'companion_task_revise'}
        success = {e["evidence_id"] for e in evidence if not e.get('stale_procedure') and not e.get('stale_task_revision') and not e.get('historical') and
                   ((e.get("ok") is True and e.get('name') not in administration) or e.get("verified_node"))}
        procedure = self.procedures.current(goal['goal_id'], goal['phase_id'])
        method = procedure['procedure'] if procedure else {'mode': 'once', 'interval_seconds': 3600}
        procedure_id = procedure['procedure_id'] if procedure else None
        observed_seq = max([o["seq"] for o in observations] + [goal["observation_seq"]])
        delay = 900 if goal["cycle_no"] % 6 == 0 else 60
        if node and decision.action in {'complete', 'wait', 'continue'}:
            if decision.action == 'complete' and not set(decision.evidence_refs) & success:
                # 保留完成证据线：不标完成，也不终止整轮，按本轮收尾继续。
                reason = 'completion_requires_successful_tool_evidence：本轮缺少可核验的成功工具证据，暂不标完成'
                self.store.finish_node(node['node_id'], 'ready', reason, [], run_id=req.run_id)
                self.store.defer(goal['goal_id'], reason, phase_id=goal['phase_id'], delay=0,
                                 observation_seq=observed_seq, stage='execute')
                return
            # continue 无新工具不再判失败：正常推进本来就可能没调工具。
            from tlb_agent.core.companion_goal_transitions import commit_node_result
            commit_node_result(self.store, self.controller.messages, req, goal, node,
                               {**payload, 'observed_seq': observed_seq}, decision, procedure)
            return
        if decision.action in {"plan", "replan"}:
            self.store.add_plan(goal["goal_id"], goal["version"], [s.model_dump() for s in decision.steps],
                                [i.model_dump() for i in decision.issues], decision.reason, valid,
                                replace_node_id=node["node_id"] if node else None)
            if node:
                self.store.finish_node(node["node_id"], "cancelled", decision.reason, decision.evidence_refs, run_id=req.run_id)
            self.store.defer(goal["goal_id"], decision.reason, phase_id=goal["phase_id"], delay=0, observation_seq=observed_seq, stage="execute")
        elif decision.action == "complete":
            if not set(decision.evidence_refs) & success:
                raise ValueError("completion_requires_successful_tool_evidence")
            if any(n["status"] not in {"completed", "cancelled"} for n in self.store.nodes(goal["goal_id"])):
                # 还有未完成节点：本轮不标完成，目标继续推进。
                self.store.defer(goal["goal_id"], "仍有未完成节点，本轮不标完成，继续推进",
                                 phase_id=goal["phase_id"], delay=0, observation_seq=observed_seq, stage="execute")
                return
            recurring = method['mode'] != 'once' or goal['source'] == 'default'
            if recurring:
                public_update += f"\n\n本轮已完成，目标保持启用；约 {decision.next_check_seconds or method['interval_seconds']} 秒后检查下一轮。"
                with self.store.connect() as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    if conn.execute("UPDATE companion_goals SET work_round=work_round+1,stage='scheduled_wait',"
                        "reason=?,next_wake_at=?,updated_at=? WHERE goal_id=? AND phase_id=? AND status='active' AND version=?",
                        (decision.reason, time.time() + (decision.next_check_seconds or method['interval_seconds']),
                         time.time(), goal['goal_id'], goal['phase_id'], goal['version'])).rowcount != 1:
                        raise ValueError('goal_version_conflict')
                    conn.execute('INSERT INTO companion_goal_evaluations(goal_id,kind,reason,evidence_json,run_id,created_at,phase_id,procedure_id) '
                        "VALUES (?,'cycle_completed',?,?,?,?,?,?)", (goal['goal_id'], decision.reason,
                        json.dumps(decision.evidence_refs), req.run_id, time.time(), goal['phase_id'], procedure_id))
                    self.store.event(conn, goal['goal_id'], 'cycle_completed', {'work_round': goal['work_round'], 'procedure_id': procedure_id})
            elif goal["source"] == "user":
                with self.store.connect() as conn:
                    if conn.execute("UPDATE companion_goals SET status='completed',reason=?,updated_at=? "
                                    "WHERE goal_id=? AND status='active' AND version=?",
                                    (decision.reason, time.time(), goal["goal_id"], goal["version"])).rowcount != 1:
                        raise ValueError("goal_version_conflict")
                    self.store.event(conn, goal["goal_id"], "verified_complete", {"reason": decision.reason, "evidence": decision.evidence_refs})
                    conn.execute('INSERT INTO companion_goal_evaluations(goal_id,kind,reason,evidence_json,run_id,created_at,phase_id,procedure_id) '
                        "VALUES (?,'verified_complete',?,?,?,?,?,?)", (goal['goal_id'], decision.reason,
                        json.dumps(decision.evidence_refs), req.run_id, time.time(), goal['phase_id'], procedure_id))
            if not recurring and goal["source"] == "user":
                self.store.archive_completed(goal["goal_id"])
            if not recurring:
                self.store.defer(goal["goal_id"], decision.reason, phase_id=goal["phase_id"], observation_seq=observed_seq, stage="observe")
            else:
                with self.store.connect() as conn:
                    conn.execute('UPDATE companion_goals SET observation_seq=? WHERE goal_id=? AND phase_id=?',
                                 (observed_seq, goal['goal_id'], goal['phase_id']))
        elif decision.action == "delegate_a":
            # Freeze the context B actually decided on before the Host await.
            # A user message arriving during scope issuance must still wake B.
            dispatch_context = self.reviews.context_fingerprint(goal)
            if node is None:
                # 没有可执行节点时先按计划拆解，不终止整轮。
                self.store.defer(goal["goal_id"], "当前没有可执行节点，先按计划拆解后再派发",
                                 phase_id=goal["phase_id"], delay=0, observation_seq=observed_seq, stage="execute")
                return
            from tlb_agent.core.companion_goal_policy import GoalPolicyStore
            dispatch_policy = GoalPolicyStore(self.store.db_path).get(goal['goal_id'])
            pid = host_client.normalize_project_id(decision.project_id or node["project_id"])
            if node["project_id"] and pid != node["project_id"]:
                raise ValueError("node_project_required_or_mismatch")
            if pid is None:
                from tlb_agent.agents.research_agent import _a_task_requires_project
                if _a_task_requires_project(node['title'], node['success_signal']):
                    raise ValueError('node_project_required_or_mismatch')
            previous = self.task(node["task_id"]) if node["task_id"] else None
            # 诊断凭据不再绑定「本轮」必须有成功工具：上一轮的诊断不因跨轮失效。
            verified_retry = bool(decision.retry_reason.strip()) and decision.recovery_verified
            if previous and previous['status'] == 'completed' and not verified_retry:
                # 已交回结果：先把节点转验收态，不重复派 A。
                self.store.finish_node(node["node_id"], 'evaluating', 'A已交回结果，先验收再决定下一步', [], run_id=req.run_id)
                self.store.defer(goal["goal_id"], 'A已交回结果，先验收', phase_id=goal['phase_id'], delay=0, observation_seq=observed_seq, stage='execute')
                return
            if previous and previous['status'] in {'queued', 'running', 'pausing', 'awaiting_auth', 'paused'}:
                # 已有在途任务：等待其回报，不建立替代任务。
                self.store.defer(goal["goal_id"], f'已有在途任务 {previous["task_id"]}，等待其回报后继续',
                                 phase_id=goal['phase_id'], delay=60, observation_seq=observed_seq, stage='execute')
                return
            retrying = previous and previous['status'] in {'blocked', 'interrupted', 'completed'}
            if retrying and not verified_retry:
                raise ValueError('goal_retry_requires_diagnosis: 填写retry_reason和recovery_verified后即可重试。')
            # 中断/副作用的文本匹配不再禁派：真实失败已由 retrying 分支按诊断凭据处理。
            with self.store.connect() as conn:
                from tlb_agent.core.companion_procedures import task_procedure_current
                previous_current = not previous or task_procedure_current(conn, previous['task_id'])
            continuing = previous and previous_current and previous["status"] == "waiting_for_user" and self.controller.messages.latest_a_kind(
                previous['conversation_id'], previous["task_id"]) in {"progress", "question"}
            budget_exhausted = bool(continuing and self.controller.messages.count_a_turns(previous["task_id"]) >= 6)
            if continuing and previous["project_id"] != pid:
                raise ValueError("task_project_mismatch_or_dialogue_budget_exhausted")
            if budget_exhausted:
                # A 对话轮数用尽：不再续聊，另建新任务继续推进，不中断目标。
                continuing = False
            if previous and not continuing and not retrying and not budget_exhausted:
                # 已有任务未验收：转验收态，不隐式建立另一任务。
                self.store.finish_node(node["node_id"], 'evaluating', '先验收或修订已有任务', [], run_id=req.run_id)
                self.store.defer(goal["goal_id"], '先验收或修订已有任务', phase_id=goal['phase_id'], delay=0, observation_seq=observed_seq, stage='execute')
                return
            if continuing:
                task_id = previous["task_id"]
                grant = {"projectId": previous["project_id"], "version": previous["binding_version"]}
            else:
                identity = f"{goal['goal_id']}:{goal['phase_id']}:{goal['work_round']}:{node['node_id']}:{procedure_id}"
                if previous:
                    identity += f":after:{previous['task_id']}:r{previous['revision']}"
                task_id = f"companion-task:{uuid.uuid5(uuid.NAMESPACE_URL, identity).hex}"
                grant = await asyncio.to_thread(host_client.issue_companion_task_scope, req.session_id, task_id, pid) if pid else {'projectId': None, 'version': None}
            from tlb_agent.core.companion_goal_phases import validate_execution
            validate_execution()
            # Stop may occur while the Host grant is being issued.
            latest = self.store.goal(goal["goal_id"])
            if not self.controller.desires.state()["enabled"] or latest["status"] != "active" or latest["version"] != goal["version"]:
                self.store.finish_node(node["node_id"], "evaluating", "用户停止或目标变化，未派发 A", [], run_id=req.run_id)
                return
            parent = previous['conversation_id'] if continuing else req.session_id
            # Task contract, node pointer and instruction are one durable effect.
            # Recheck after the Host grant await, under the same write lock.
            with self.controller.messages._connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                live_goal = conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (goal['goal_id'],)).fetchone()
                live_node = conn.execute('SELECT * FROM companion_goal_nodes WHERE node_id=?', (node['node_id'],)).fetchone()
                live_method = conn.execute('SELECT procedure_id FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
                    'ORDER BY revision DESC LIMIT 1', (goal['goal_id'], goal['phase_id'])).fetchone()
                live_policy = conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?', (goal['goal_id'],)).fetchone()
                live_control = conn.execute("SELECT enabled,control_version FROM companion_desire_state WHERE conversation_id='companion:b:home'").fetchone()
                if (live_goal['status'] != 'active' or live_goal['version'] != goal['version']
                        or live_goal['phase_id'] != goal['phase_id'] or live_goal['work_round'] != goal['work_round']
                        or live_node['status'] != 'running' or live_node['task_id'] != node['task_id']
                        or live_node['goal_id'] != goal['goal_id'] or live_node['work_round'] != goal['work_round']
                        or live_node['project_id'] != node['project_id']
                        or live_node['phase_id'] != goal['phase_id'] or live_node['title'] != node['title']
                        or live_node['success_signal'] != node['success_signal']
                        or live_node['access_mode'] != node.get('access_mode', 'exclusive')
                        or (live_method[0] if live_method else None) != procedure_id
                        or (live_policy[0] if live_policy else 1) != payload.get('action_policy', dispatch_policy)['version']
                        or (live_control and (not live_control[0] or (getattr(req, '_companion_control_version', None) is not None
                            and live_control[1] != req._companion_control_version)))):
                    raise ValueError('goal_control_changed')
                if previous:
                    live_task = conn.execute('SELECT status,revision FROM companion_tasks WHERE task_id=?', (previous['task_id'],)).fetchone()
                    if (live_task['status'], live_task['revision']) != (previous['status'], previous['revision']):
                        raise ValueError('goal_task_changed_before_dispatch')
                if not continuing:
                    if previous and previous['status'] == 'completed':
                        conn.execute('INSERT INTO companion_goal_evaluations(goal_id,node_id,kind,reason,evidence_json,run_id,'
                            'created_at,phase_id,procedure_id) VALUES (?,?,?,?,?,?,?,?,?)',
                            (goal['goal_id'], node['node_id'], 'acceptance_rejected', decision.retry_reason,
                             json.dumps([t['evidence_id'] for t in payload['current_tools'] if t.get('name') not in administration]),
                             req.run_id, time.time(), goal['phase_id'], procedure_id))
                    self.controller.messages.create_task(task_id=task_id, conversation_id=req.session_id,
                        objective=node['title'], success_signal=node['success_signal'], project_id=grant['projectId'],
                        binding_version=grant['version'], origin='desire', desire_id=goal['goal_id'],
                        goal_source=goal['source'], access_mode=node.get('access_mode', 'exclusive'), _conn=conn)
                    attempt = conn.execute('SELECT COALESCE(MAX(attempt),0)+1 FROM companion_task_attempts '
                        'WHERE node_id=? AND work_round=?', (node['node_id'], goal['work_round'])).fetchone()[0]
                    # Legacy attempts have links but no attempt metadata yet.
                    attempt = max(attempt, conn.execute('SELECT COUNT(*)+1 FROM companion_goal_task_links WHERE node_id=?',
                        (node['node_id'],)).fetchone()[0])
                    conn.execute('INSERT INTO companion_task_attempts VALUES (?,?,?,?,?,?)',
                        (task_id, node['node_id'], goal['work_round'], attempt,
                         previous['task_id'] if previous else None, decision.retry_reason))
                self.store.link_task(goal, node['node_id'], task_id, _conn=conn)
                self.controller.messages.append_agent(conversation_id=parent, task_id=task_id,
                    channel='a_b', sender='agent_b', kind='task', content=decision.message_a,
                    idempotency_key=f'goal:{req.run_id}' if continuing else f'goal-task:{task_id}:r1', _conn=conn)
                if not continuing:
                    self.reviews.begin_wait(goal,task_id,dispatch_context,decision.next_check_seconds or 300,conn=conn)
                if continuing:
                    conn.execute("UPDATE companion_tasks SET status='queued' WHERE task_id=? AND status='waiting_for_user'", (task_id,))
            from tlb_agent.core.companion_a import get_companion_a_processor
            get_companion_a_processor().kick(task_id)
            more_ready = self.store.ready_node(goal['goal_id'])
            self.store.defer(goal["goal_id"], "A已接收任务；B可继续安排独立分支并逐项验收", phase_id=goal["phase_id"],
                             delay=0 if more_ready else delay, stage="execute")
        elif decision.action == "continue":
            # 无新工具也放行：记一条进展并按计划继续，不再整轮失败。
            self.store.defer(goal["goal_id"], decision.reason, phase_id=goal["phase_id"], delay=0, stage="execute")
        else:
            self.store.record_issues(goal["goal_id"], [i.model_dump() for i in decision.issues], valid, phase_id=goal['phase_id'])
            wake = decision.next_check_seconds or (method['interval_seconds'] if method['mode'] != 'once' and goal['source'] == 'user' else None)
            available = self.store.ready_node(goal['goal_id'])
            self.store.defer(goal["goal_id"], decision.reason, phase_id=goal["phase_id"], observation_seq=observed_seq,
                             delay=0 if available and (not node or available['node_id'] != node['node_id']) else wake)
        from tlb_agent.core.companion_work_ledger import WorkLedger
        if decision.reuse_description and procedure:
            try:
                shared_template = self.procedures.share(goal['goal_id'], goal['phase_id'], procedure['revision'], decision.reuse_description)['template_id']
            except ValueError as exc:
                # A rejected/stale template must not turn a completed business
                # delivery into a failed job or revive a terminal goal.
                with self.store.connect() as conn:
                    self.store.event(conn, goal['goal_id'], 'template_not_shared', {'reason': str(exc)})
        WorkLedger(self.store).append(goal['goal_id'], goal['phase_id'], summary=f"本轮处理：{decision.action} · {decision.reason[:260]}",
            data={'action': decision.action, 'reason': decision.reason, 'public_update': decision.public_update,
                  'management': decision.management.model_dump() if decision.management else None,
                  'dispatch_review': payload.get('dispatch_review'),
                  'evidence_refs': decision.evidence_refs, 'procedure_id': procedure_id,
                  'tool_receipt_refs': [t['evidence_id'] for t in payload['current_tools']],
                  'shared_template_id': shared_template,
                  'next_wake_at': self.store.goal(goal['goal_id'])['next_wake_at']},
            request_key=f'cycle:{req.run_id}', run_id=req.run_id, node_id=node['node_id'] if node else None, system=True)
        self.controller.messages.append_agent(conversation_id=req.session_id, task_id=None,
            channel="user_b", sender="agent_b", kind="goal_update", content=public_update,
            idempotency_key=f"goal-update:{req.run_id}")
        with self.store.connect() as conn:
            conn.execute("UPDATE companion_goals SET failures=0 WHERE goal_id=?", (goal["goal_id"],))
