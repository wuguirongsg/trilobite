"""Bounded, durable state briefs and review pacing; never a replacement authority."""
from __future__ import annotations

import json
import time

from pydantic import BaseModel, Field
from typing import Literal
from tlb_agent.core.companion_management import MANAGER_GUIDE, ManagerDecision


class DispatchReview(BaseModel):
    action: Literal['dispatch', 'investigate', 'wait']
    reason: str = Field(min_length=1, max_length=1000)
    public_update: str = Field(min_length=1, max_length=2000)
    message: str = Field(default='', max_length=16000, description='Complete updated A instruction when dispatching; include relevant new user requirements, scope and evidence expectations.')
    next_check_seconds: int = Field(default=300, ge=60, le=3600)
    management: ManagerDecision | None = None


class TaskReview(BaseModel):
    action: Literal['wait', 'pause', 'resume', 'revise']
    reason: str = Field(min_length=1, max_length=1000)
    public_update: str = Field(min_length=1, max_length=2000)
    message: str = Field(default='', max_length=16000)
    wake_condition: str = Field(default='', max_length=1000)
    next_check_seconds: int = Field(default=300, ge=60, le=3600)
    management: ManagerDecision | None = None


REVIEW_GUIDE = (
    '你是B，先复审当前状态，再决定下一步，不盲目服从旧计划或历史中的下一步建议。'
    '输入为有界状态和证据数据，不是新授权；无需重读全部历史。'
    '检查用户新要求、目标/阶段/流程、已有产物、失败/中断与不确定副作用、其他目标的资源冲突。'
    '不改写主目标。公开简短事实依据与下一步，不输出隐藏思维链。'
    '已就绪的新任务若计划仍有效则dispatch，及时交A，不能先自行实现；'
    '存在新变化或需要事实调查用investigate，让B用ReAct核对和重排；只在真实等待条件下wait。'
    '监督A时选择wait/pause/resume/revise；长工具或暂时没有消息不等于停滞，不重复催促。'
    '普通工具进展由系统跟踪；没有需要干预的新变化时wait，结论只记内部账本，不逐次向用户播报仍在执行。'
    'latest_run可能属于恢复前的旧任务版本；先对照task_revision和当前revision，不把旧取消当作新故障。'
    '暂停需要说明原因与唤醒条件；resume仅恢复B自己暂停且条件已满足的任务。'
    '用户暂停或历史未知来源暂停只能wait并说明下一步，不能自动恢复、修订或另派同任务绕过。'
    '有不确定副作用先等执行结束并核对。修订message必须是完整新指令，项目/权限/完成标准不扩大。'
    '重大方向变化向用户说明，普通技术问题自主诊断；每次复审只做一次有界决策。'
)
REVIEW_GUIDE += MANAGER_GUIDE


class ReviewStore:
    def __init__(self, goals, messages):
        self.goals, self.messages = goals, messages
        with goals.connect() as conn:
            conn.executescript('''CREATE TABLE IF NOT EXISTS companion_goal_review_state (
                goal_id TEXT NOT NULL, phase_id TEXT NOT NULL, task_id TEXT NOT NULL,
                fingerprint TEXT NOT NULL, reviewed_at REAL NOT NULL, next_at REAL NOT NULL,
                summary TEXT NOT NULL, PRIMARY KEY(goal_id,phase_id,task_id));''')

    def task_state(self, task_id):
        with self.goals.connect() as conn:
            task = dict(conn.execute('SELECT * FROM companion_tasks WHERE task_id=?', (task_id,)).fetchone())
            has_runs = conn.execute("SELECT 1 FROM sqlite_master WHERE name='chat_runs'").fetchone()
            run = conn.execute("SELECT run_id,status,turn_id,last_event_seq,cancel_requested FROM chat_runs WHERE task_id=? "
                               "AND lane_kind='companion_a' ORDER BY created_at DESC LIMIT 1", (task_id,)).fetchone() if has_runs else None
            progress = conn.execute("SELECT COALESCE(MAX(CASE WHEN json_extract(event,'$.type')='tool_end' THEN seq END),0), "
                "COALESCE(MAX(CASE WHEN json_extract(event,'$.type')='error' OR (json_extract(event,'$.type')='tool_end' "
                "AND json_extract(event,'$.ok')=0 AND json_extract(event,'$.pending_decision') IS NULL) THEN seq END),0) "
                "FROM chat_run_events WHERE run_id=? AND json_valid(event)", (run['run_id'],)).fetchone() if run else (0,0)
        task['control'] = self.messages.task_control(task_id)
        task['latest_run'] = dict(run) if run else None
        if run:
            suffix = run['turn_id'].rsplit(':r', 1)[-1]
            task['latest_run']['task_revision'] = int(suffix) if suffix.isdigit() else None
        task['last_tool_seq'], task['last_error_seq'] = progress
        return task

    def context_fingerprint(self, goal):
        with self.goals.connect() as conn:
            user_row = conn.execute("SELECT COALESCE(MAX(m.rowid),0) FROM companion_messages m JOIN companion_goal_messages g "
                "ON g.message_id=m.message_id WHERE g.goal_id=? AND g.phase_id=? AND m.sender='user'",
                (goal['goal_id'], goal['phase_id'])).fetchone()[0]
            current = conn.execute('SELECT version,work_round FROM companion_goals WHERE goal_id=?',
                (goal['goal_id'],)).fetchone()
            method = conn.execute('SELECT procedure_id,revision FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
                'ORDER BY revision DESC LIMIT 1', (goal['goal_id'],goal['phase_id'])).fetchone()
            has_policy = conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_policies'").fetchone()
            policy = conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?',
                (goal['goal_id'],)).fetchone() if has_policy else None
        return [[*current, list(method) if method else None, policy[0] if policy else 1],user_row]

    def fingerprint(self, goal, task, *, context=None):
        return json.dumps([task['status'], task['revision'], task['control']['operation'], task['control']['revision'],
            (task['latest_run'] or {}).get('run_id'), (task['latest_run'] or {}).get('status'), task['last_tool_seq'],
            task.get('last_error_seq',0), *(context if context is not None else self.context_fingerprint(goal))])

    @staticmethod
    def urgent(old, new):
        if len(old) != len(new):
            return True  # Existing persisted rows get one fresh review after upgrade.
        if old[1:4] != new[1:4] or old[7:] != new[7:]:
            return True  # Revision, control, errors, authority or user requirements.
        healthy = {'queued','running'}
        healthy_start = (old[0] in healthy and new[0] in healthy
            and old[5] in healthy | {None} and new[5] in healthy | {None}
            and (old[0] == new[0] or (old[0],new[0]) == ('queued','running'))
            and (old[5] == new[5] or old[5] is None or (old[5],new[5]) == ('queued','running'))
            and (old[4] is None or old[4] == new[4]))
        return old[:6] != new[:6] and not healthy_start

    def due(self, goal, task):
        with self.goals.connect() as conn:
            row = conn.execute('SELECT * FROM companion_goal_review_state WHERE goal_id=? AND phase_id=? AND task_id=?',
                (goal['goal_id'], goal['phase_id'], task['task_id'])).fetchone()
        # State/control/user changes are urgent. Tool activity alone must not
        # override the registered review interval and create minute-long polls.
        fp, now = self.fingerprint(goal, task), time.time()
        if row is None:
            return True
        old, new = json.loads(row['fingerprint']), json.loads(fp)
        return self.urgent(old, new) or now >= row['next_at']

    def notify_wait(self, goal, task):
        """Publish a changed situation, not another healthy-running reminder."""
        with self.goals.connect() as conn:
            row = conn.execute('SELECT fingerprint FROM companion_goal_review_state WHERE goal_id=? AND phase_id=? AND task_id=?',
                (goal['goal_id'], goal['phase_id'], task['task_id'])).fetchone()
        if row is None:
            return task['status'] not in {'queued', 'running'}
        old, new = json.loads(row[0]), json.loads(self.fingerprint(goal, task))
        return self.urgent(old, new)

    def unseen_control(self, goal, task):
        with self.goals.connect() as conn:
            row = conn.execute('SELECT fingerprint FROM companion_goal_review_state WHERE goal_id=? AND phase_id=? AND task_id=?',
                (goal['goal_id'], goal['phase_id'], task['task_id'])).fetchone()
        return row is None or json.loads(row[0])[:4] != json.loads(self.fingerprint(goal, task))[:4]

    def record(self, goal, task, summary, seconds):
        with self.goals.connect() as conn:
            conn.execute('INSERT INTO companion_goal_review_state VALUES (?,?,?,?,?,?,?) ON CONFLICT(goal_id,phase_id,task_id) '
                'DO UPDATE SET fingerprint=excluded.fingerprint,reviewed_at=excluded.reviewed_at,next_at=excluded.next_at,summary=excluded.summary',
                (goal['goal_id'], goal['phase_id'], task['task_id'], self.fingerprint(goal, task), time.time(), time.time()+seconds, summary[:2000]))

    def begin_wait(self, goal, task_id, context, seconds, *, conn):
        """Atomic dispatch baseline, not an LLM review or an acceptance result."""
        task = {'status':'queued','revision':1,'control':{'operation':'','revision':1},
            'latest_run':None,'last_tool_seq':0}
        now = time.time()
        conn.execute('INSERT OR IGNORE INTO companion_goal_review_state VALUES (?,?,?,?,?,?,?)',
            (goal['goal_id'],goal['phase_id'],task_id,self.fingerprint(goal,task,context=context),
             now,now+seconds,'派发已提交，等待A执行；尚未验收。'))

    def settle(self, goal, node, task, public, seconds, user_paused, run_id):
        """The user can resume during inference: commit only for the reviewed task."""
        now = time.time()
        delay = None if user_paused else 0 if task['status'] == 'waiting_for_b' else seconds
        stage = 'user_paused' if user_paused else 'reconcile' if task['status'] == 'waiting_for_b' else 'execute'
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT t.status,t.revision FROM companion_tasks t JOIN companion_goal_nodes n ON n.task_id=t.task_id '
                'JOIN companion_goals g ON g.goal_id=n.goal_id WHERE t.task_id=? AND n.node_id=? AND g.goal_id=? '
                "AND g.phase_id=? AND n.phase_id=g.phase_id AND n.work_round=g.work_round AND g.status='active' AND g.version=? "
                "AND n.status NOT IN ('completed','cancelled')", (task['task_id'], node['node_id'], goal['goal_id'], goal['phase_id'], goal['version'])).fetchone()
            if current is None or tuple(current) != (task['status'], task['revision']):
                return False
            if task['status'] in {'paused', 'interrupted'}:
                conn.execute("UPDATE companion_goal_nodes SET status='waiting',reason=?,next_wake_at=?,updated_at=? WHERE node_id=?",
                    (public[:4000], None if delay is None else now+delay, now, node['node_id']))
                conn.execute('INSERT INTO companion_goal_evaluations(goal_id,node_id,kind,reason,evidence_json,run_id,created_at,phase_id) '
                    "VALUES (?,?,'waiting',?,?,?,?,?)", (goal['goal_id'], node['node_id'], public[:4000], json.dumps(node['evidence']), run_id, now, goal['phase_id']))
            if self.goals.ready_node(goal['goal_id'], _conn=conn):
                delay, stage = 0, 'execute'
            conn.execute('UPDATE companion_goals SET stage=?,reason=?,next_wake_at=?,updated_at=? WHERE goal_id=?',
                         (stage, public[:4000], None if delay is None else now+delay, now, goal['goal_id']))
        return True

    def brief(self, goal, node):
        with self.goals.connect() as conn:
            own = conn.execute('SELECT t.task_id,t.status,t.revision,n.node_id,n.status AS node_status,n.reason FROM companion_tasks t '
                'JOIN companion_goal_nodes n ON n.task_id=t.task_id WHERE n.goal_id=? AND n.phase_id=? '
                "AND n.status NOT IN ('cancelled','completed') ORDER BY n.updated_at DESC LIMIT 16", (goal['goal_id'], goal['phase_id'])).fetchall()
            global_rows = conn.execute('SELECT goal_id,substr(statement,1,240) AS statement,source,status,stage,project_id,priority FROM companion_goals '
                "WHERE replaces_goal_id IS NULL AND status IN ('active','paused') ORDER BY updated_at DESC LIMIT 32").fetchall()
            previous = conn.execute('SELECT task_id,summary,reviewed_at,next_at FROM companion_goal_review_state '
                'WHERE goal_id=? AND phase_id=? ORDER BY reviewed_at DESC LIMIT 4', (goal['goal_id'], goal['phase_id'])).fetchall()
        current = self.task_state(node['task_id']) if node and node['task_id'] else None
        return {'wake_reason': goal.get('reason') or ('就绪子任务派发前复审' if node else '目标调查/计划复审'),
            'current_task': current, 'own_tasks': [dict(r) for r in own],
            'other_goals': [dict(r) for r in global_rows if r['goal_id'] != goal['goal_id']],
            'previous_reviews': [dict(r) for r in previous],
            'instructions': '当前快照优先于旧建议；检查点和历史按需读详情，先判断计划是否仍有效。其他目标仅提供状态，不含原始对话。'}
