"""Historical review audit and scoped original-source reads. No model loop.

The shared ReAct engine uses these readers without replaying old deliberations.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid

from tlb_agent.core.companion_goal_phases import validate_execution
from tlb_agent.core.observability import redact_value


def review_context(payload):
    """Send the active contract and source indexes, not full retired-node snapshots."""
    context = {k: payload[k] for k in ('goal', 'action_policy', 'human_decisions', 'runtime_state', 'management_context') if k in payload}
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


    def assert_current_for_call(self, goal, snapshot):
        validate_execution()
        current = self.snapshot(goal, snapshot.get('review_node_id'))
        if any(current[k] != v for k,v in snapshot.items() if k != 'tools'):
            raise ValueError('review_snapshot_changed')
