"""Separate, read-only B deliberation and a small, source-linked execution handoff.

These records are diagnostic context, never user messages or execution grants.
The existing run supervisor owns cancellation/admission; no second worker is spawned.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from contextvars import ContextVar
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from tlb_agent.core.companion_goal_phases import validate_execution
from tlb_agent.core.observability import redact_value
from tlb_agent.core.companion_goal_types import GoalStep
from tlb_agent.core.companion_goal_prompts import goal_guide, purpose_for
from tlb_agent.core.companion_review_payload import (
    READING_GUIDE, REVIEW_PAGE_CHARS, ReviewInspection, ReviewPayload, ReviewRead, reading_schema,
)

Reference = Annotated[str, Field(min_length=1, max_length=300)]
ShortText = Annotated[str, Field(min_length=1, max_length=700)]
_model_event_sink = ContextVar('companion_review_model_events', default=None)
_model_schema = ContextVar('companion_review_schema', default=None)


class ReviewDeferred(Exception):
    """No new source information; release the lane without a business failure."""


def current_review_schema(schema):
    return _model_schema.get() or schema


def current_review_event_sink():
    return _model_event_sink.get()


def review_context(payload):
    """Send the active contract and source indexes, not full retired-node snapshots."""
    context = {k: payload[k] for k in ('goal', 'action_policy', 'human_decisions', 'runtime_state') if k in payload}
    fields = {'node_id','title','success_signal','project_id','dependencies','status','task_id','executor','executor_reason','attempts','access_mode'}
    def node_index(node):
        if not node:
            return None
        selected = fields if node.get('status') != 'cancelled' else {'node_id','title','status','task_id'}
        value = {k:v for k,v in node.items() if k in selected}
        value['reference'] = 'node:'+node['node_id']
        if node.get('status') != 'cancelled':
            value['reason'] = node.get('reason', '')[:400]
        return value
    context['current_node'] = node_index(payload.get('current_node'))
    context['plan'] = [node_index(node) for node in payload.get('plan', [])]
    method = payload.get('working_procedure')
    context['working_procedure'] = {k:v for k,v in method.items() if k in {'procedure_id','revision','procedure'}} if method else None
    ledger = dict(payload.get('work_ledger') or {})
    checkpoint = ledger.get('checkpoint')
    if checkpoint:
        ledger['checkpoint'] = {k:v for k,v in checkpoint.items() if k in {'entry_id','summary'}}
        ledger['checkpoint']['reference'] = 'work:'+checkpoint['entry_id']
    context['work_ledger'] = ledger
    brief = dict(payload.get('resume_brief') or {})
    if 'previous_reviews' in brief:
        brief['previous_reviews'] = [{**review, 'summary': review.get('summary', '')[:240]}
            for review in brief['previous_reviews']]
    context['resume_brief'] = brief
    return context


def audit_value(value):
    """Reuse normal redaction, including quoted credentials inside tool output JSON."""
    sensitive = r'(?:api[_-]?key|authorization|(?:access|refresh|auth|host|sidecar)[_-]?token|TLB_HOST_TOKEN|TLB_VOICE_SESSION_TOKEN|password|secret)'
    if isinstance(value, dict):
        return {k: '[REDACTED]' if re.fullmatch(sensitive, k, re.I) else audit_value(v) for k,v in value.items()}
    if isinstance(value, list):
        return [audit_value(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r'''(["']''' + sensitive + r'''["']\s*[:=]\s*["'])[^"']+''', r'\1[REDACTED]', value, flags=re.I)
    return redact_value(value)


REVIEW_CONTEXT_GUIDE = (
    '独立只读判断，由程序提交业务动作。inspect用read_requests按需回读，每批最多3项、每页4000字符，'
    '沿next_offset继续，不设固定调查轮数。reference从目录精确复制：原始evidence_id、'
    'message:<id>、work:<id>、node:<id>、history:<before_rowid>或review:<review_id>:<source_id>。'
    'background_*/older_*保留原文；预览缺失不等于来源不存在。read_results为最近6页，'
    'inspection_progress只表示读过，不能冒充核验；避免重复同页。'
    'execute交接具体task、success_signal、带引用facts和unknowns。只处理current_node，'
    'complete引用真实工具证据，replan持久建立新节点；不能用派单正文替代状态变更。'
    'wait填wake_condition/next_check_seconds；最终决定不带read_requests。'
)

EXECUTION_HANDOFF_GUIDE = (
    '本轮输入是独立复审形成的任务简报，source=internal_review_handoff，不是新的用户授权。'
    '围绕next_task.task和success_signal执行；facts是有来源的摘要，unknowns仍未核实。'
    '不要重新全量复盘历史。需要原文时用goal_review_read读取evidence_refs、消息或账本；'
    '授权、用户要求和实时状态优先，发现简报失效就停止旧步骤并核对。'
    '复审日志不在业务对话中，不能声称摘要等于原始工具证明。'
)


class ReviewFact(BaseModel):
    statement: str = Field(min_length=1, max_length=700)
    evidence_refs: list[Reference] = Field(min_length=1, max_length=6)


class NextTaskReview(BaseModel):
    action: Literal['inspect', 'execute', 'delegate_a', 'wait', 'complete', 'replan']
    node_id: str = Field(default='', max_length=128, description='Exact current_node.node_id; never select another node by changing the task text.')
    steps: list[GoalStep] = Field(default_factory=list, max_length=8)
    task: str = Field(default='', max_length=3000, description='给A的自然语言需求：背景原因、要做什么、期望结果；实现方法由A判断，仅保留必要约束。')
    success_signal: str = Field(default='', max_length=4000)
    facts: list[ReviewFact] = Field(default_factory=list, max_length=6)
    unknowns: list[ShortText] = Field(default_factory=list, max_length=6)
    evidence_refs: list[Reference] = Field(default_factory=list, max_length=12)
    read_requests: list[ReviewRead] = Field(default_factory=list, max_length=3)
    reason: str = Field(min_length=1, max_length=1200)
    wake_condition: str = Field(default='', max_length=700)
    next_check_seconds: int = Field(default=300, ge=60, le=2592000)

    @model_validator(mode='after')
    def concrete_action(self):
        if self.action == 'execute' and not (self.task.strip() and self.success_signal.strip()):
            raise ValueError('review_task_and_success_required')
        if self.action == 'delegate_a' and not self.task.strip():
            raise ValueError('review_task_and_success_required')
        if self.action == 'inspect' and not self.read_requests:
            raise ValueError('review_read_required')
        if self.action == 'wait' and not self.wake_condition.strip():
            raise ValueError('review_wait_condition_required')
        if self.action == 'complete' and not (self.evidence_refs or self.facts):
            raise ValueError('review_completion_evidence_required')
        if self.action == 'replan' and not self.steps:
            raise ValueError('review_plan_required')
        if self.action != 'inspect' and self.read_requests:
            raise ValueError('review_final_must_not_request_reads')
        return self


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


class ContextReviewStore:
    def __init__(self, goals):
        self.goals = goals
        with goals.connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS companion_context_reviews (
                  review_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, phase_id TEXT NOT NULL,
                  run_id TEXT NOT NULL, purpose TEXT NOT NULL, fingerprint TEXT NOT NULL,
                  status TEXT NOT NULL, result_json TEXT, created_at REAL NOT NULL, finished_at REAL,
                  UNIQUE(run_id,purpose)
                );
                CREATE INDEX IF NOT EXISTS companion_context_review_scope
                  ON companion_context_reviews(goal_id,phase_id,created_at);
                CREATE TABLE IF NOT EXISTS companion_context_review_events (
                  review_id TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL,
                  body_json TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(review_id,seq)
                );
            ''')

    def snapshot(self, goal, node_id=None):
        """Only relevant durable changes; reviewing itself does not advance this fingerprint."""
        gid, phase = goal['goal_id'], goal['phase_id']
        with self.goals.connect() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            latest = dict(conn.execute('SELECT * FROM companion_goals WHERE goal_id=?', (gid,)).fetchone())
            state = {k: latest[k] for k in ('goal_id', 'phase_id', 'version', 'status', 'work_round', 'observation_seq')}
            state['review_node_id'] = node_id
            state['nodes'] = [tuple(r) for r in conn.execute('SELECT node_id,status,task_id,updated_at FROM companion_goal_nodes '
                'WHERE goal_id=? AND phase_id=? AND work_round=? ORDER BY node_id', (gid, phase, latest['work_round']))]
            state['messages'] = conn.execute('SELECT COALESCE(MAX(m.rowid),0) FROM companion_messages m JOIN '
                'companion_goal_messages g ON g.message_id=m.message_id WHERE g.goal_id=? AND g.phase_id=?', (gid, phase)).fetchone()[0]
            state['work'] = conn.execute('SELECT COALESCE(MAX(seq),0) FROM companion_work_entries WHERE goal_id=? AND phase_id=?', (gid, phase)).fetchone()[0]
            state['procedure'] = [tuple(r) for r in conn.execute('SELECT procedure_id,revision FROM companion_goal_procedures '
                'WHERE goal_id=? AND phase_id=? ORDER BY revision DESC LIMIT 1', (gid, phase))]
            state['policy'] = [tuple(r) for r in conn.execute('SELECT version FROM companion_goal_policies WHERE goal_id=?', (gid,))] if 'companion_goal_policies' in tables else []
            state['decisions'] = [tuple(r) for r in conn.execute('SELECT decision_id,version,status FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? ORDER BY decision_id', (gid, phase))] if 'companion_goal_decisions' in tables else []
            state['tasks'] = [tuple(r) for r in conn.execute('SELECT t.task_id,t.revision,t.status FROM companion_tasks t JOIN '
                'companion_goal_nodes n ON n.task_id=t.task_id WHERE n.goal_id=? AND n.phase_id=? AND n.work_round=? ORDER BY t.task_id', (gid, phase, latest['work_round']))]
            state['tools'] = [tuple(r) for r in conn.execute("SELECT e.run_id,MAX(e.seq) FROM chat_run_events e JOIN chat_runs r ON r.run_id=e.run_id "
                "WHERE r.task_id IN (SELECT task_id FROM companion_goal_nodes WHERE goal_id=? AND phase_id=? AND work_round=? "
                "AND (? IS NULL OR node_id=?)) AND json_extract(e.event,'$.type')='tool_end' GROUP BY e.run_id ORDER BY e.run_id",
                (gid, phase, latest['work_round'], node_id, node_id))] if 'chat_run_events' in tables else []
        return state

    def assert_current(self, goal, snapshot):
        validate_execution()
        if self.snapshot(goal, snapshot.get('review_node_id')) != snapshot:
            raise ValueError('review_snapshot_changed')

    def start(self, req, goal, purpose, snapshot):
        review_id = str(uuid.uuid4())
        fingerprint = hashlib.sha256(encoded(snapshot).encode()).hexdigest()
        with self.goals.connect() as conn:
            conn.execute('INSERT INTO companion_context_reviews VALUES (?,?,?,?,?,?,?,NULL,?,NULL)',
                (review_id, goal['goal_id'], goal['phase_id'], req.run_id, purpose, fingerprint, 'running', time.time()))
        self.event(review_id, 'snapshot', snapshot)
        return review_id

    def event(self, review_id, kind, value):
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            seq = conn.execute('SELECT COALESCE(MAX(seq),0)+1 FROM companion_context_review_events WHERE review_id=?', (review_id,)).fetchone()[0]
            conn.execute('INSERT INTO companion_context_review_events VALUES (?,?,?,?,?)',
                (review_id, seq, kind, encoded(audit_value(value)), time.time()))

    def finish(self, review_id, status, result):
        with self.goals.connect() as conn:
            conn.execute('UPDATE companion_context_reviews SET status=?,result_json=?,finished_at=? WHERE review_id=?',
                (status, encoded(audit_value(result)), time.time(), review_id))

    def index(self, gid, phase):
        with self.goals.connect() as conn:
            return [dict(r) for r in conn.execute('SELECT review_id,run_id,purpose,status,created_at,finished_at FROM '
                'companion_context_reviews WHERE goal_id=? AND phase_id=? ORDER BY created_at DESC LIMIT 12', (gid, phase))]

    def read(self, gid, phase, review_id):
        with self.goals.connect() as conn:
            row = conn.execute('SELECT * FROM companion_context_reviews WHERE goal_id=? AND phase_id=? AND review_id=?', (gid, phase, review_id)).fetchone()
            if row is None:
                raise ValueError('review_not_found')
            return {**dict(row), 'events': [dict(r) for r in conn.execute('SELECT * FROM companion_context_review_events WHERE review_id=? ORDER BY seq', (review_id,))]}

    def source(self, gid, phase, reference, offset=0, *, limit=12000):
        """Resolve identities through owned ledgers, not caller-supplied paths or run IDs."""
        if not 0 <= offset <= 1_000_000:
            raise ValueError('review_read_offset_invalid')
        if not 1 <= limit <= 12000:
            raise ValueError('review_read_limit_invalid')
        from tlb_agent.core.companion_work_ledger import WorkLedger, check_phase
        value = None
        with self.goals.connect() as conn:
            check_phase(conn, gid, phase)
            if reference.startswith('review:'):
                parts = reference.split(':')
                if len(parts) != 3:
                    raise ValueError('review_source_invalid')
                origin = conn.execute('SELECT e.body_json FROM companion_context_review_events e JOIN '
                    'companion_context_reviews r ON r.review_id=e.review_id WHERE r.goal_id=? AND r.phase_id=? '
                    "AND r.review_id=? AND e.kind='snapshot'", (gid, phase, parts[1])).fetchone()
                current = self.snapshot(self.goals.goal(gid))
                fields = ('goal_id','phase_id','version','work_round','policy','procedure','tasks','decisions')
                if origin is None or encoded({k:json.loads(origin[0]).get(k) for k in fields}) != encoded({k:current[k] for k in fields}):
                    raise ValueError('review_source_not_found')
                rows = conn.execute('SELECT e.body_json FROM companion_context_review_events e JOIN '
                    'companion_context_reviews r ON r.review_id=e.review_id WHERE r.goal_id=? AND r.phase_id=? '
                    "AND r.review_id=? AND e.kind='context_sources' ORDER BY e.seq DESC", (gid, phase, parts[1])).fetchall()
                for row in rows:
                    if reference in (sources := json.loads(row[0])['sources']):
                        value = sources[reference]
                        break
            elif reference.startswith(('message:', 'a-message:')):
                mid = reference.split(':', 1)[1]
                row = conn.execute('SELECT m.* FROM companion_messages m JOIN companion_goal_messages g ON g.message_id=m.message_id '
                    'WHERE g.goal_id=? AND g.phase_id=? AND m.message_id=?', (gid, phase, mid)).fetchone()
                value = dict(row) if row else None
            elif reference.startswith('history:'):
                cursor = reference.split(':', 1)[1]
                if not cursor.isdecimal():
                    raise ValueError('review_source_invalid')
                before = int(cursor)
                items = [dict(r) for r in conn.execute('SELECT m.rowid AS rowid,m.* FROM companion_messages m JOIN companion_goal_messages g ON g.message_id=m.message_id '
                    'WHERE g.goal_id=? AND g.phase_id=? AND m.rowid<? ORDER BY m.rowid DESC LIMIT 8', (gid, phase, before))]
                value = {'messages': items, 'next_reference': f"history:{min(r['rowid'] for r in items)}" if items else None}
            elif reference.startswith('node:'):
                row = conn.execute('SELECT * FROM companion_goal_nodes WHERE goal_id=? AND phase_id=? AND node_id=?',
                    (gid, phase, reference.split(':', 1)[1])).fetchone()
                value = dict(row) if row else None
            elif reference.startswith(('a-run:', 'goal-run:')):
                parts = reference.split(':')
                if len(parts) != 4:
                    raise ValueError('review_source_invalid')
                prefix, rid, marker, number = parts
                if marker != 'tool' or not number.isdecimal() or int(number) < 1:
                    raise ValueError('review_source_invalid')
                owned = conn.execute('SELECT 1 FROM companion_goal_runs WHERE run_id=? AND goal_id=? AND phase_id=?', (rid, gid, phase)).fetchone() if prefix == 'goal-run' else conn.execute(
                    'SELECT 1 FROM chat_runs r JOIN companion_goal_task_links l ON l.task_id=r.task_id WHERE r.run_id=? AND l.goal_id=? AND l.phase_id=?', (rid, gid, phase)).fetchone()
                if owned:
                    if prefix == 'a-run':
                        row = conn.execute("SELECT seq,event FROM chat_run_events WHERE run_id=? AND seq=? AND json_extract(event,'$.type')='tool_end'", (rid, int(number))).fetchone()
                    else:
                        row = conn.execute("SELECT seq,event FROM chat_run_events WHERE run_id=? AND json_extract(event,'$.type')='tool_end' ORDER BY seq LIMIT 1 OFFSET ?", (rid, int(number)-1)).fetchone()
                    value = {'run_id': rid, 'seq': row['seq'], 'event': json.loads(row['event'])} if row else None
            elif reference.startswith('user-goal:') and reference == f"user-goal:{gid}:v{self.goals.goal(gid)['version']}":
                value = self.goals.goal(gid)
            elif reference.startswith('task-state:'):
                row = conn.execute('SELECT t.* FROM companion_tasks t JOIN companion_goal_task_links l ON l.task_id=t.task_id '
                    "WHERE l.goal_id=? AND l.phase_id=? AND ?='task-state:'||t.task_id||':'||t.status",
                    (gid, phase, reference)).fetchone()
                value = dict(row) if row else None
            elif reference.startswith('main-run:'):
                from tlb_agent.core.companion_goal_policy import GoalPolicyStore
                if 'main_runs' in GoalPolicyStore(self.goals.db_path).get(gid)['sources']:
                    row = conn.execute('SELECT * FROM companion_goal_observations WHERE evidence_id=?', (reference,)).fetchone()
                    value = dict(row) if row else None
        if reference.startswith('work:'):
            value = WorkLedger(self.goals).read(gid, phase, reference.split(':', 1)[1])
        if value is None:
            raise ValueError('review_source_not_found')
        text = encoded(audit_value(value))
        return {'reference': reference, 'offset': offset, 'total_chars': len(text), 'content': text[offset:offset+limit],
                'next_offset': offset+limit if offset+limit < len(text) else None}

    async def invoke_model(self, review_id, req, schema, guide, payload, invoke, *, delivered=None):
        def record(event, fields):
            if not event.endswith('.thought'):
                self.event(review_id, 'model_progress', {'event': event, **fields})
        output_schema = schema if schema is NextTaskReview else reading_schema(schema)
        if schema is not NextTaskReview:
            guide += READING_GUIDE
        builder = ReviewPayload(review_id)
        packed = builder.pack(payload, guide, output_schema)
        included = {(r['reference'],r['offset']):self.inspected_source(r)
            for r in packed.get('read_results', []) if r.get('content') and not r.get('error')}
        with self.goals.connect() as conn:
            previous = [json.loads(r[0])['sources'] for r in conn.execute(
                "SELECT body_json FROM companion_context_review_events WHERE review_id=? AND kind='context_sources'", (review_id,))]
        known = set().union(*(set(s) for s in previous))
        fresh = {k:v for k,v in builder.sources.items() if k not in known}
        if fresh:
            self.event(review_id, 'context_sources', {'sources': fresh})
        self.event(review_id, 'model_request', {'format': 'langchain_messages_not_http_body',
            'target': {k:v for k,v in (req._run_llm_config or {}).items() if k in {'provider','model','reasoningEffort'}},
            'schema': output_schema.model_json_schema(), 'messages': [
                {'role':'system','content':guide}, {'role':'user','content':json.dumps(packed, ensure_ascii=False)}],
            'context_budget': packed['context_budget'],
            'read_delivery': {'sources':list(included.values()), 'meaning':'included_in_request_not_verified'}})
        token = _model_event_sink.set(record)
        schema_token = _model_schema.set(output_schema)
        try:
            result = await invoke(req.session_id, getattr(req, '_run_llm_config', req.llm_override), schema, guide, packed)
            if delivered is not None:
                delivered.clear()
                delivered.update(included)
            return result
        finally:
            _model_schema.reset(schema_token)
            _model_event_sink.reset(token)

    async def call(self, req, goal, purpose, schema, guide, payload, invoke):
        """Audit existing independent status/dispatch decisions without adding model calls."""
        snapshot = self.snapshot(goal, (payload.get('current_node') or {}).get('node_id'))
        rid = self.start(req, goal, purpose, snapshot)
        try:
            context, stalled, delivered = {**payload, 'work_purpose': purpose}, False, {}
            checkpoint = self.resume_inspection(goal, payload.get('current_node'), snapshot, rid, purpose=purpose)
            pages = {(s['reference'],s['offset']):s for s in checkpoint['inspected_sources']}
            context['read_results'] = checkpoint['read_results']
            context['inspection_progress'] = {'inspected_sources':list(pages.values()), 'feedback':''}
            self.event(rid, 'inspection_checkpoint', checkpoint)
            while True:
                result = await self.invoke_model(rid, req, schema, guide, context, invoke, delivered=delivered)
                if not isinstance(result, ReviewInspection):
                    break
                self.assert_current_for_call(goal, snapshot)
                progress = False
                for read in result.read_requests:
                    receipt = self.read_receipt(rid, goal, read)
                    self.assert_current_for_call(goal, snapshot)
                    identity = (read.reference, read.offset)
                    source = self.inspected_source(receipt)
                    if receipt['content'] and (pages.get(identity) != source or delivered.get(identity) != source):
                        pages[identity], progress = source, True
                    context['read_results'] = ([r for r in context.get('read_results', [])
                        if (r['reference'],r['offset']) != identity] + [receipt])[-6:]
                context['inspection_progress'] = {'inspected_sources': list(pages.values()),
                    'feedback': '' if progress else '没有新资料。请改查其他引用/offset或作出最终决策；继续重复将保存调查并等待。'}
                self.event(rid, 'inspection_checkpoint', {'scope':checkpoint['scope'],
                    'inspected_sources':list(pages.values()), 'read_results':context.get('read_results',[])})
                if not progress and stalled:
                    self.finish(rid, 'completed', {'action':'wait','reason':'复审重复读取且没有新增资料，等待新证据。'})
                    raise ReviewDeferred('复审重复读取且没有新增资料，调查已保存，等待新证据。')
                stalled = not progress
            self.event(rid, 'model_result', result.model_dump())
            self.assert_current_for_call(goal, snapshot)
            self.finish(rid, 'completed', result.model_dump())
            return result
        except ReviewDeferred:
            raise
        except BaseException as exc:
            self.finish(rid, 'interrupted' if not isinstance(exc, Exception) else 'failed', {'error': str(exc)})
            raise

    def assert_current_for_call(self, goal, snapshot):
        validate_execution()
        current = self.snapshot(goal, snapshot.get('review_node_id'))
        if any(current[k] != v for k,v in snapshot.items() if k != 'tools'):
            raise ValueError('review_snapshot_changed')

    def read_receipt(self, review_id, goal, read):
        self.event(review_id, 'read_request', read.model_dump())
        try:
            receipt = self.source(goal['goal_id'], goal['phase_id'], read.reference, read.offset, limit=REVIEW_PAGE_CHARS)
        except ValueError as exc:
            if str(exc) not in {'review_source_not_found','review_source_invalid','work_entry_not_found'}:
                raise
            receipt = {'reference':read.reference, 'offset':read.offset, 'content':'', 'total_chars':0,
                'next_offset':None, 'error':str(exc), 'hint':'复制目录中的确切引用；读取失败不代表事实成立。'}
        self.event(review_id, 'read_result', receipt)
        return receipt

    def resume_inspection(self, goal, node, snapshot, review_id, *, purpose='next_task'):
        """Reuse source pages, never an unfinished decision or an execution grant."""
        scope = {k: snapshot[k] for k in ('goal_id', 'phase_id', 'version', 'work_round', 'policy', 'procedure', 'tasks', 'decisions')}
        scope['node_id'] = node['node_id'] if node else None
        empty = {'scope': scope, 'inspected_sources': [], 'read_results': []}
        with self.goals.connect() as conn:
            row = conn.execute("SELECT r.*,g.node_id FROM companion_context_reviews r LEFT JOIN companion_goal_runs g ON g.run_id=r.run_id "
                "WHERE r.goal_id=? AND r.phase_id=? AND r.purpose=? AND r.review_id!=? "
                "ORDER BY r.created_at DESC LIMIT 1", (goal['goal_id'], goal['phase_id'], purpose, review_id)).fetchone()
            if row is None:
                return empty
            result = json.loads(row['result_json'] or '{}')
            if row['status'] == 'completed' and result.get('action') != 'wait':
                return empty
            event = conn.execute("SELECT seq,body_json FROM companion_context_review_events WHERE review_id=? "
                "AND kind='inspection_checkpoint' ORDER BY seq DESC LIMIT 1", (row['review_id'],)).fetchone()
            if event:
                checkpoint, after_seq = json.loads(event['body_json']), event['seq']
            else:
                # Existing failed reviews already have source receipts in their audit.
                event = conn.execute("SELECT body_json FROM companion_context_review_events WHERE review_id=? AND kind='snapshot'",
                    (row['review_id'],)).fetchone()
                if event is None:
                    return empty
                old = json.loads(event['body_json'])
                checkpoint = {'scope': {k: old.get(k) for k in scope if k != 'node_id'},
                              'inspected_sources': [], 'read_results': []}
                checkpoint['scope']['node_id'] = row['node_id']
                after_seq = 0
            if encoded(checkpoint['scope']) != encoded(scope):
                return empty
            trailing = [json.loads(e[0]) for e in conn.execute("SELECT body_json FROM companion_context_review_events "
                "WHERE review_id=? AND kind='read_result' AND seq>? ORDER BY seq", (row['review_id'], after_seq))]
        pages = {(s['reference'], s['offset']): s for s in checkpoint['inspected_sources']}
        window = checkpoint['read_results']
        for receipt in trailing:
            if receipt['content']:
                key = (receipt['reference'], receipt['offset'])
                pages[key] = self.inspected_source(receipt)
                window = ([r for r in window if (r['reference'], r['offset']) != key] + [receipt])[-6:]
        valid = {}
        for key, source in pages.items():
            try:
                limit = source['next_offset'] - source['offset'] if source.get('next_offset') is not None else 12000
                receipt = self.source(goal['goal_id'], goal['phase_id'], *key, limit=limit)
            except ValueError:
                continue  # A removed or no longer accessible source is not reusable.
            if self.inspected_source(receipt) == source:
                valid[key] = source
        return {'scope': scope, 'inspected_sources': list(valid.values()),
                'read_results': [r for r in window if (r['reference'], r['offset']) in valid][-6:]}

    @staticmethod
    def inspected_source(receipt):
        return {k: receipt[k] for k in ('reference', 'offset', 'total_chars', 'next_offset')} | {
            'content_hash': hashlib.sha256(encoded(receipt).encode()).hexdigest()}

    async def prepare(self, req, goal, node, payload, invoke):
        snapshot = self.snapshot(goal, (node or {}).get('node_id'))
        self.assert_current(goal, snapshot)
        review_id = self.start(req, goal, 'next_task', snapshot)
        previous = None
        with self.goals.connect() as conn:
            row = conn.execute("SELECT result_json FROM companion_context_reviews WHERE goal_id=? AND phase_id=? AND purpose='next_task' "
                "AND status='completed' ORDER BY created_at DESC LIMIT 1", (goal['goal_id'], goal['phase_id'])).fetchone()
            if row:
                previous = json.loads(row[0])
            messages = [dict(r) for r in conn.execute('SELECT m.rowid AS rowid,m.message_id,m.sender,m.kind,m.idempotency_key,substr(m.content,1,300) AS preview '
                'FROM companion_messages m JOIN companion_goal_messages g ON g.message_id=m.message_id '
                'WHERE g.goal_id=? AND g.phase_id=? ORDER BY m.rowid DESC LIMIT 12', (goal['goal_id'], goal['phase_id']))]
        previous_ids = set((previous or {}).get('covered_evidence', []))
        known = {e['evidence_id'] for e in payload['evidence']}
        known.update('message:'+m['message_id'] for m in messages)
        known.update('work:'+w['entry_id'] for w in payload.get('work_ledger', {}).get('recent', []))
        context = review_context(payload)
        context['work_purpose'] = payload.get('work_purpose') or purpose_for(payload)
        context['dispatch_ready'] = payload.get('dispatch_ready', False)
        guide = goal_guide(goal, context['work_purpose'], payload) + REVIEW_CONTEXT_GUIDE
        if payload.get('dispatch_review'):
            context['dispatch_review'] = payload['dispatch_review']
        context.update({'source': 'isolated_b_review', 'previous_handoff': previous,
            'management_context': {'user_requirements': payload.get('management_context', {}).get('user_requirements', [])},
            'recent_messages': [m for m in messages if m['rowid'] > (previous or {}).get('covered_message_rowid',0)
                and not (previous and previous.get('action') == 'wait' and m['sender'] == 'agent_b'
                    and m['idempotency_key'] == f"goal-update:{previous.get('source_run_id')}")],
            'older_messages': f"history:{min(m['rowid'] for m in messages)}" if messages else None,
            'evidence_catalog': [{**{k:v for k,v in e.items() if k in {'evidence_id','name','ok','historical','stale_procedure','stale_task_revision','verified_node'}},
                'target': str(next((e['input'][k] for k in ('path','purpose','command') if (e.get('input') or {}).get(k)), ''))[:120],
                'preview': str(e.get('output') or e.get('content') or e.get('observation') or e.get('statement') or '')[:240]}
                for e in payload['evidence'] if e['evidence_id'] not in previous_ids], 'read_results': []})
        # A former decision is data, not an instruction to repeat it.
        if previous:
            context['previous_handoff'] = {k:v for k,v in previous.items() if k not in {'covered_evidence','snapshot'}}
        try:
            checkpoint = self.resume_inspection(goal, node, snapshot, review_id)
            pages = {(s['reference'], s['offset']): s for s in checkpoint['inspected_sources']}
            context['read_results'] = checkpoint['read_results']
            known.update(s['reference'] for s in pages.values())
            context['inspection_progress'] = {'inspected_sources': list(pages.values()), 'feedback': ''}
            self.event(review_id, 'inspection_checkpoint', checkpoint)
            stalled = 0
            delivered = {}
            while True:
                self.assert_current(goal, snapshot)
                result = await self.invoke_model(review_id, req, NextTaskReview, guide, context, invoke,
                                                 delivered=delivered)
                result = NextTaskReview.model_validate(result)
                self.event(review_id, 'model_result', result.model_dump())
                self.assert_current(goal, snapshot)
                # 节点身份一律以调度器选中的 current_node 为准，直接归一化；
                # 不再回喂模型纠正，也不因连续引用其他节点强制转 wait。
                result.node_id = (node or {}).get('node_id') or ''
                if result.action == 'inspect':
                    progress = False
                    for read in result.read_requests:
                        receipt = self.read_receipt(review_id, goal, read)
                        self.assert_current(goal, snapshot)
                        source = self.inspected_source(receipt)
                        key = (read.reference, read.offset)
                        if receipt['content'] and (pages.get(key) != source or delivered.get(key) != source):
                            progress = True
                            pages[key] = source
                        context['read_results'] = ([r for r in context['read_results']
                            if (r['reference'], r['offset']) != key] + [receipt])[-6:]
                        if not receipt.get('error'):
                            known.add(read.reference)
                    self.event(review_id, 'inspection_checkpoint', {'scope': checkpoint['scope'],
                        'inspected_sources': list(pages.values()), 'read_results': context['read_results']})
                    context['inspection_progress'] = {'inspected_sources': list(pages.values()), 'feedback': '' if progress else (
                        '本批读取没有新增资料，已保留有效结果。请改查其他来源或offset；已有信息足够时交接execute，'
                        '缺现场事实时将具体核查交execute，真实等待才选wait。继续重复读取将保存调查并等待，不计执行失败。')}
                    if progress:
                        stalled = 0
                        continue
                    stalled += 1
                    if stalled < 3:
                        continue
                    result = NextTaskReview(action='wait', reason='复审连续多批读取没有新增资料，调查已保存，等待新证据后接续。',
                        wake_condition='新证据到达或登记复查时间到期')
                    self.event(review_id, 'inspection_deferred', result.model_dump())
                if result.action == 'delegate_a':
                    # 完成标准以节点为准（下一行本就覆盖），不再做字面相等校验；
                    # dispatch_ready 为假也不再终止整轮，交由 apply 的确定性兜底处理。
                    if node is not None:
                        result.success_signal = node['success_signal']
                refs = set(result.evidence_refs) | {ref for fact in result.facts for ref in fact.evidence_refs}
                invalid = []
                for ref in sorted(refs - known):
                    # Older evidence may be cited by the prior handoff, but still requires scope validation.
                    receipt = self.read_receipt(review_id, goal, ReviewRead(reference=ref))
                    self.assert_current(goal, snapshot)
                    if receipt.get('error'):
                        invalid.append({'reference': ref, 'error': receipt['error']})
                    else:
                        known.add(ref)
                if invalid:
                    # Reject the decision, not the whole run. Never guess IDs or
                    # discard unsupported facts and then execute the remainder.
                    context['reference_errors'] = invalid
                    context['inspection_progress']['feedback'] = (
                        '最终决定尚未提交：reference_errors中的引用无效。请从目录或读取回执精确复制引用，'
                        '重新核对相关事实后再提交；可继续inspect，缺资料可wait，不得把查找失败当作事实或验收通过。')
                    self.event(review_id, 'reference_rejected', {'action': result.action, 'errors': invalid})
                    stalled += 1
                    if stalled < 3:
                        continue
                    result = NextTaskReview(action='wait', reason='引用仍未核对成功，调查已保存，等待补充资料后继续。',
                        wake_condition='准确来源或新证据到达，或登记复查时间到期')
                    refs = set()
                    self.event(review_id, 'inspection_deferred', result.model_dump())
                handoff = {**result.model_dump(exclude={'read_requests'}), 'review_id': review_id, 'source_run_id': req.run_id,
                    'snapshot': snapshot, 'evidence_refs': sorted(refs), 'covered_evidence': sorted(known),
                    'valid_for': {k:snapshot[k] for k in ('goal_id','phase_id','version','work_round','policy','procedure','tasks')},
                    'covered_message_rowid': max([m['rowid'] for m in messages] or [0])}
                self.finish(review_id, 'completed', handoff)
                return handoff
        except BaseException as exc:
            self.finish(review_id, 'interrupted' if not isinstance(exc, Exception) else 'failed', {'error': str(exc)})
            raise


def execution_context(payload, handoff):
    """Do not copy the reviewer conversation, receipts, old B updates or notebook into execution."""
    value = {k: payload[k] for k in ('goal','current_node','plan','action_policy','human_decisions','working_procedure','runtime_state') if k in payload}
    value['goal'] = {k:v for k,v in payload['goal'].items() if k in {'goal_id','phase_id','version','source','statement','success_signal','project_id','work_round'}}
    node_fields = {'node_id','title','success_signal','project_id','dependencies','status','task_id','executor','executor_reason','access_mode'}
    value['current_node'] = {k:v for k,v in (payload.get('current_node') or {}).items() if k in node_fields} or None
    value['plan'] = [{k:v for k,v in n.items() if k in node_fields} for n in payload.get('plan',[])]
    value['source'] = 'internal_review_handoff'
    value['next_task'] = {k:v for k,v in handoff.items() if k not in {'covered_evidence','covered_message_rowid','snapshot'}}
    value['management_context'] = {'user_requirements': payload.get('management_context',{}).get('user_requirements',[])}
    value['execution_state'] = {'current_task': payload.get('resume_brief',{}).get('current_task')}
    return value
