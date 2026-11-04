"""B's goal tools for the ordinary ReAct engine. No model loop lives here."""
from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.tools import tool

from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
from tlb_agent.core.companion_goal_types import GoalCycleDecision, GoalIssue, GoalStep
from tlb_agent.core.companion_review_context import audit_value, review_context

_turn = ContextVar('companion_goal_turn', default=None)


def current_goal_turn():
    return _turn.get()


@dataclass
class GoalTurn:
    runtime: object
    req: object
    goal: dict
    node: dict | None
    observations: list
    payload: dict
    tools: list = field(default_factory=list)
    receipt: dict | None = None

    def check(self, *, reading=False):
        validate_execution()
        scope = current_execution()
        if scope is None or scope.task_id or (scope.goal_id, scope.phase_id, scope.run_id) != (
                self.goal['goal_id'], self.goal['phase_id'], self.req.run_id):
            raise ValueError('autonomous_b_execution_required')
        if self.receipt:
            raise ValueError('goal_turn_already_committed')
        if not reading and self.payload.get('_input_user_rowid',0)!=self.runtime.reviews.context_fingerprint(self.goal)[1]:
            raise ValueError('goal_context_changed: 用goal_status重新核对用户新要求后继续。')

    def context(self):
        value = review_context(self.payload)
        value['source'] = 'b_goal_react'
        value['goal'] = {k:v for k,v in self.goal.items() if k in {
            'goal_id','phase_id','version','statement','success_signal','source','project_id','work_round','stage','reason'}}
        value['evidence_catalog'] = [{k:v for k,v in e.items() if k in {
            'evidence_id','name','ok','historical','stale_procedure','stale_task_revision','verified_node'}} |
            {'preview':str(e.get('output') or e.get('content') or e.get('observation') or e.get('statement') or e.get('criterion_assessment') or '')[:300]}
            for e in self.payload.get('evidence', [])[-24:]]
        from tlb_agent.core.companion_goal_transitions import next_task_context
        value['next_task'] = next_task_context(self.runtime, self.goal)
        if value['next_task'].get('stale') and value.get('work_ledger',{}).get('checkpoint'):
            value['work_ledger']['checkpoint'] = {'summary':'旧接续说明已失效，请按当前状态判断。'}
        return value

    def evidence(self, references):
        known = {e['evidence_id'] for e in self.payload.get('evidence', []) + self.tools}
        for ref in set(references) - known:
            self.runtime.context_reviews.source(self.goal['goal_id'], self.goal['phase_id'], ref)
            self.payload.setdefault('evidence', []).append(self.runtime.reviewed_reference(self.goal, ref))


@contextmanager
def bind_goal_turn(turn):
    token = _turn.set(turn)
    try:
        yield
    finally:
        _turn.reset(token)


def build_companion_goal_tools(session_id):
    turn = _turn.get()
    scope = current_execution()
    if turn is None or turn.req.session_id != session_id or scope is None or scope.task_id:
        return []

    @tool
    def goal_status(operation: Literal['current','list'] = 'current', after: int = 0) -> str:
        """Read goal/task state. current refreshes this goal and evidence catalog;
        list pages other goals' metadata for coordination, never grants their tools.
        Original results are available through companion_run_read/goal_review_read.
        """
        turn.check(reading=True)
        if after < 0:
            raise ValueError('invalid_goal_page')
        if operation == 'list':
            with turn.runtime.store.connect() as conn:
                rows = conn.execute('SELECT goal_id,source,substr(statement,1,300) AS statement,status,stage,'
                    'project_id,next_wake_at FROM companion_goals ORDER BY created_at,goal_id LIMIT 20 OFFSET ?', (after,)).fetchall()
            value = {'goals':[dict(r) for r in rows], 'next_after':after+len(rows) if len(rows)==20 else None}
        else:
            turn.goal = turn.runtime.store.goal(turn.goal['goal_id'])
            if turn.node:
                turn.node = next(n for n in turn.runtime.store.nodes(turn.goal['goal_id']) if n['node_id']==turn.node['node_id'])
            turn.payload = turn.runtime.context_payload(turn.goal, turn.node, turn.observations)
            turn.payload['_input_user_rowid'] = turn.runtime.reviews.context_fingerprint(turn.goal)[1]
            value = turn.context()
        return json.dumps(audit_value(value), ensure_ascii=False)

    @tool
    def companion_run_read(run_id: str = '', after_seq: int = 0, event_seq: int = 0, offset: int = 0) -> str:
        """Inspect this goal phase's A/B public runs. Empty run_id lists recent runs.
        Read event pages with after_seq; event_seq reads one full event in 12000-char
        pages with offset. Includes tool inputs/results, public replies and errors;
        excludes reasoning. A run from another goal/phase cannot be read.
        """
        turn.check(reading=True)
        if min(after_seq,event_seq,offset)<0 or offset>1_000_000:
            raise ValueError('invalid_run_page')
        gid,phase = turn.goal['goal_id'],turn.goal['phase_id']
        owned = ('(r.run_id IN (SELECT run_id FROM companion_goal_runs WHERE goal_id=? AND phase_id=?) '
                 'OR r.task_id IN (SELECT task_id FROM companion_goal_task_links WHERE goal_id=? AND phase_id=?))')
        with turn.runtime.store.connect() as conn:
            if not run_id:
                rows = conn.execute('SELECT r.run_id,r.task_id,r.lane_kind,r.status,r.created_at,r.last_event_seq FROM chat_runs r WHERE '+
                    owned+' ORDER BY r.created_at DESC LIMIT 20',(gid,phase,gid,phase)).fetchall()
                return json.dumps({'runs':[dict(r) for r in rows]},ensure_ascii=False)
            row = conn.execute('SELECT r.run_id FROM chat_runs r WHERE r.run_id=? AND '+owned,
                               (run_id,gid,phase,gid,phase)).fetchone()
            if row is None:
                raise ValueError('task_scope_mismatch')
            public = ('tool_start','tool_end','token','error','done','cancelled','auth_required','project_selection_required')
            query = 'SELECT seq,event FROM chat_run_events WHERE run_id=? AND json_extract(event,\'$.type\') IN ('+','.join('?' for _ in public)+')'
            rows = conn.execute(query+(' AND seq=?' if event_seq else ' AND seq>? ORDER BY seq LIMIT 10'),
                                (run_id,*public,event_seq or after_seq)).fetchall()
        if event_seq:
            if not rows:
                raise ValueError('run_event_not_found')
            text = json.dumps(audit_value(json.loads(rows[0]['event'])),ensure_ascii=False)
            return json.dumps({'run_id':run_id,'seq':event_seq,'content':text[offset:offset+12000],
                'next_offset':offset+12000 if offset+12000<len(text) else None,'total_chars':len(text)},ensure_ascii=False)
        events = []
        for row in rows:
            event = audit_value(json.loads(row['event']))
            text = json.dumps(event,ensure_ascii=False)
            events.append({'seq':row['seq'],'type':event['type'],'name':event.get('name'),
                           'content':text[:1600],'truncated':len(text)>1600})
        return json.dumps({'run_id':run_id,'events':events,'next_after_seq':rows[-1]['seq'] if rows else after_seq},ensure_ascii=False)

    @tool
    async def goal_plan(steps: list[GoalStep], reason: str, issues: list[GoalIssue] | None = None,
                        replace_current: bool = False, retire_node_ids: list[str] | None = None,
                        revalidate_node_ids: list[str] | None = None) -> str:
        """Persist the goal plan or reconcile it after a workflow change. Usually
        assign work to A; B may own direct work. Dependencies order real work.
        Preserve valid completed nodes. Call alone; this commits and ends this turn.
        Empty steps can acknowledge a workflow review without changing tasks.
        """
        turn.check()
        if turn.runtime.user_paused_task(turn.goal,turn.node):
            raise ValueError('user_paused_task_requires_explicit_resume')
        refs = [ref for item in steps for ref in item.evidence_ids]
        refs += [ref for issue in issues or [] for ref in issue.evidence_ids]
        turn.evidence(refs)
        method = turn.runtime.procedures.current(turn.goal['goal_id'],turn.goal['phase_id'])
        nodes = turn.runtime.store.add_plan(turn.goal['goal_id'],turn.goal['version'],
            [s.model_dump() for s in steps],[i.model_dump() for i in issues or []],reason,
            {e['evidence_id'] for e in turn.payload.get('evidence',[])+turn.tools},
            replace_node_id=turn.node['node_id'] if replace_current and turn.node else None,
            procedure_id=method['procedure_id'] if method else None,
            retire_node_ids=tuple(retire_node_ids or []),revalidate_node_ids=tuple(revalidate_node_ids or []))
        current = next((n for n in turn.runtime.store.nodes(turn.goal['goal_id'])
                        if turn.node and n['node_id']==turn.node['node_id']),None)
        if current and current['status']=='running' and not current.get('task_id') and not replace_current:
            turn.runtime.store.finish_node(turn.node['node_id'],'ready',reason,[])
        turn.runtime.store.defer(turn.goal['goal_id'],reason,phase_id=turn.goal['phase_id'],delay=0,stage='execute')
        turn.receipt = {'action':'plan','message':reason,'nodes':[n['node_id'] for n in nodes]}
        return json.dumps(turn.receipt,ensure_ascii=False)

    @tool
    async def goal_finish(action: Literal['complete','wait','continue'], reason: str,
                          evidence_refs: list[str] | None = None, next_task: str = '',
                          next_check_seconds: int | None = None) -> str:
        """Commit verified completion, wait, or continue this goal. next_task is an
        optional short request to yourself on the next wake, not new user authority.
        Save it only when crossing turns; ordinary work can continue in this ReAct.
        wait defaults to 300 seconds; continue wakes the next turn. Completion needs
        actual successful evidence IDs. Call alone; a successful commit ends this turn.
        """
        turn.check()
        refs = evidence_refs or []
        turn.evidence(refs)
        decision = GoalCycleDecision(action=action,reason=reason,public_update=reason,evidence_refs=refs,
                                    next_check_seconds=next_check_seconds or (300 if action=='wait' else None))
        payload = {**turn.payload,'current_tools':turn.tools,
                   'observed_seq':max([o['seq'] for o in turn.observations]+[turn.goal['observation_seq']])}
        if action!='complete':
            from tlb_agent.core.companion_goal_transitions import commit_continuation
            receipt = commit_continuation(turn.runtime,turn.req,turn.goal,turn.node,payload,decision,next_task)
        else:
            await turn.runtime.apply(turn.req,turn.goal,turn.node,turn.observations,payload,decision)
            current = turn.runtime.store.goal(turn.goal['goal_id'])
            node = next((n for n in turn.runtime.store.nodes(turn.goal['goal_id']) if turn.node and n['node_id']==turn.node['node_id']),None)
            if current['status']!='completed' and (not node or node['status']!='completed') and current['work_round']==turn.goal['work_round']:
                return json.dumps({'accepted':False,'reason':current['reason'] or '尚缺完成证据，请继续核对。'},ensure_ascii=False)
            receipt = {'action':'complete'}
        turn.receipt = {**receipt,'action':action,'message':reason}
        return json.dumps(turn.receipt,ensure_ascii=False)

    return [goal_status,companion_run_read,goal_plan,goal_finish]
