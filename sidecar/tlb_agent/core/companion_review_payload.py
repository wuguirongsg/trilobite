"""DEPRECATED — no production caller since 2026-11-04 (B 共用 ReAct).

The independent structured review loop this module packed inputs for was removed
when B moved onto ``research_agent.run_chat``
(see docs/testing/2026-11-04-companion-shared-react.md). Nothing in
``tlb_agent`` imports this module any more; only its own tests still do.

Kept rather than deleted: removing a source file is destructive, and the
packing strategy here may be worth reusing if 认知输入膨胀 reappears on the
shared ReAct path. **Do not assume review inputs are still compressed by this
code** — B's context is now assembled by ``research_agent``, and whether the
original bloat problem persists there has not been re-assessed.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache

from pydantic import BaseModel, Field, create_model, model_validator

from tlb_agent.core.context_usage import estimate_prompt_tokens

REVIEW_INPUT_TOKENS = 16_000  # Estimated input target, not a model context-window claim.
REVIEW_PAGE_CHARS = 4000


class ReviewRead(BaseModel):
    reference: str = Field(min_length=1, max_length=300)
    offset: int = Field(default=0, ge=0, le=1_000_000)


class ReviewInspection(BaseModel):
    read_requests: list[ReviewRead] = Field(min_length=1, max_length=3)


class _ReviewResponse(BaseModel):
    read_requests: list[ReviewRead] = Field(default_factory=list, max_length=3)
    decision: BaseModel | None = None

    @model_validator(mode='after')
    def one_operation(self):
        if bool(self.read_requests) == (self.decision is not None):
            raise ValueError('review_requires_reads_or_decision')
        return self


@lru_cache(maxsize=16)
def reading_schema(schema):
    return create_model(schema.__name__ + 'Response', __base__=_ReviewResponse,
                        decision=(schema | None, None))


READING_GUIDE = (
    '输入已按预算装配，preview/output摘要和旧结论都不是新的事实或授权。'
    '需要原文时返回read_requests（每批最多三项reference/offset），decision=null；'
    '已足够判断时read_requests=[]并在decision返回最终结果。读取不执行业务工具、不派单。'
    'reference和next_offset必须从目录/回执精确复制，截短不等于原文缺失。'
    '不必读完目录，不复述历史日志；只核对当前决策需要的事实。'
    '较早目录在older_*引用中，不能因窗口中没有就当作不存在；验收引用原始evidence_id，不把preview或review读取当作执行成功。'
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), default=str)


class ReviewPayload:
    def __init__(self, review_id):
        self.review_id, self.sources = review_id, {}

    def reference(self, path, value):
        digest = hashlib.sha256((path + '\n' + _json(value)).encode()).hexdigest()[:24]
        ref = f'review:{self.review_id}:{digest}'
        self.sources[ref] = value
        return ref

    def preview(self, path, value, limit=240):
        text = value if isinstance(value, str) else _json(value)
        return {'reference': self.reference(path, value), 'preview': text[:limit],
                'total_chars': len(text), 'truncated': len(text) > limit}

    def node(self, node, *, current=False):
        if not node:
            return None
        fields = {'node_id','title','status','task_id','project_id','dependencies','executor'}
        if current:
            fields |= {'success_signal','executor_reason','attempts'}
        value = {k:v for k,v in node.items() if k in fields}
        value['reference'] = 'node:' + node['node_id']
        if current:
            value['reason'] = node.get('reason', '')[:400]
        return value

    def evidence(self, field, items, limit):
        values = []
        for i, item in enumerate(items):
            value = {k:v for k,v in item.items() if k in {
                'evidence_id','name','ok','historical','stale_procedure','stale_task_revision','verified_node'}}
            value.update(self.preview(f'{field}/{i}', item, limit=limit))
            content = item.get('output', item.get('content', item.get('observation', item.get('statement', ''))))
            value['output'] = (content if isinstance(content, str) else _json(content))[:limit]
            value['preview'] = value.pop('output')
            raw_input = item.get('input') or {}
            value['target'] = str(next((raw_input[k] for k in ('path','purpose','command') if raw_input.get(k)), ''))[:100]
            values.append(value)
        return values

    def pack(self, payload, guide, schema):
        # Only explicitly historical/diagnostic fields are shortened. Authority,
        # current acceptance, user requirements and unfamiliar fields survive.
        value = dict(payload)
        purpose = value.get('work_purpose')
        if purpose:
            for key in ('goal_conversation', 'procedure_templates'):
                if value.get(key) and (key != 'procedure_templates' or purpose not in {'plan', 'procedure', 'procedure_plan'}):
                    value['background_' + key] = self.preview(key, value.pop(key), 0)
            if value.get('goal'):
                goal = dict(value['goal'])
                historical = {k: goal.pop(k) for k in (
                    'created_at', 'updated_at', 'cycle_no', 'last_scheduled_at', 'last_run_id',
                    'schedule_reason', 'schedule_priority', 'schedule_bucket', 'schedule_source') if k in goal}
                if historical:
                    value['goal_history'] = self.preview('goal/history', historical, 0)
                value['goal'] = goal
            if purpose in {'dispatch', 'task_status', 'acceptance', 'execute', 'decision', 'decision_correction', 'reconcile'}:
                current = value.get('current_node') or {}
                needed = {current.get('node_id'), *current.get('dependencies', [])}
                plan = value.get('plan', [])
                selected = [n for n in plan if n['node_id'] in needed or n['status'] in {'running', 'evaluating'}]
                if len(selected) != len(plan):
                    value['background_plan'] = self.preview('plan/full', plan, 0)
                    value['plan'] = selected
            if value.get('resume_brief'):
                brief = dict(value['resume_brief'])
                for key in ('other_goals', 'previous_reviews'):
                    if brief.get(key):
                        brief['background_' + key] = self.preview('resume_brief/' + key, brief.pop(key), 0)
                value['resume_brief'] = brief
        if 'current_node' in value:
            value['current_node'] = self.node(value['current_node'], current=True)
        if 'plan' in value:
            value['plan'] = [self.node(n) for n in value['plan']]
        if value.get('working_procedure'):
            value['working_procedure'] = {k:v for k,v in value['working_procedure'].items()
                if k in {'procedure_id','revision','procedure'}}
        if value.get('work_ledger'):
            ledger = dict(value['work_ledger'])
            if ledger.get('checkpoint'):
                checkpoint = ledger['checkpoint']
                ledger['checkpoint'] = {k:v for k,v in checkpoint.items() if k in {'entry_id','summary'}}
                ledger['checkpoint']['reference'] = 'work:' + checkpoint['entry_id']
            if ledger.get('recent'):
                ledger['recent'] = [{**{k:v for k,v in item.items() if k != 'summary'},
                    'summary':item.get('summary','')[:160], 'reference':'work:'+item['entry_id']}
                    for item in ledger['recent']]
            value['work_ledger'] = ledger
        if value.get('management_context'):
            management = value['management_context']
            value['management_context'] = {'user_requirements': management.get('user_requirements', []),
                'history': self.preview('management_context', {k:v for k,v in management.items() if k != 'user_requirements'})}
        if value.get('resume_brief'):
            brief = dict(value['resume_brief'])
            for key in ('previous_reviews', 'own_tasks', 'other_goals'):
                if key in brief:
                    brief[key] = [self.preview(f'resume_brief/{key}/{i}', x, 160) for i,x in enumerate(brief[key])]
            value['resume_brief'] = brief
        if 'goal_conversation' in value:
            value['goal_conversation'] = [{**{k:v for k,v in m.items() if k != 'content'},
                **self.preview(f'goal_conversation/{i}', m, 120)} for i,m in enumerate(value['goal_conversation'])]
        for key in ('previous_handoff', 'review_handoff'):
            if value.get(key):
                handoff = value[key]
                value[key] = {k:v for k,v in handoff.items() if k in {
                    'action','task','success_signal','facts','unknowns','evidence_refs','valid_for','wake_condition','next_check_seconds'}}
                value[key]['reason'] = handoff.get('reason','')[:400]
                value[key]['history'] = self.preview(key, handoff, 240)
        if value.get('react_report'):
            value['react_report'] = self.preview('react_report', value['react_report'], 600)
        for key, limit in [('evidence',160), ('current_tools',400), ('evidence_catalog',80)]:
            if key in value:
                if key == 'evidence_catalog':
                    value[key] = [{**item, 'preview': item.get('preview','')[:limit]} for item in value[key]]
                else:
                    value[key] = self.evidence(key, value[key], limit)

        def tokens():
            return estimate_prompt_tokens([guide, _json(value), schema.model_json_schema()])

        # Requested originals outrank historical indexes. The caller already
        # bounds this window to six pages; reading and immediately evicting them
        # makes the model request the same unseen originals indefinitely.
        target = REVIEW_INPUT_TOKENS - 256  # Leave space for the budget receipt itself.
        for key in ('evidence','current_tools','evidence_catalog'):
            if tokens() <= target:
                break
            for item in value.get(key, []):
                item['preview'] = item.get('preview','')[:40]
        value.pop('omitted_read_pages', None)
        if value.get('inspection_progress'):
            progress = dict(value['inspection_progress'])
            inspected = progress.get('inspected_sources', [])
            if len(inspected) > 16:
                progress['older_sources'] = self.preview('inspection_progress/catalog', inspected, 0)
                progress['inspected_sources'] = inspected[-16:]
            value['inspection_progress'] = progress
        for key, keep in [('goal_conversation',2), ('plan',2), ('evidence',4), ('evidence_catalog',4), ('current_tools',2)]:
            items = list(value.get(key, []))
            if len(items) <= keep or tokens() <= target:
                continue
            # Spill a catalog, never silently drop a source or its identity.
            value['older_' + key] = self.preview(key + '/catalog', list(items), 0)
            value[key] = items
            while len(items) > keep and tokens() > target:
                items.pop(0)
        for key in ('previous_handoff', 'review_handoff'):
            if value.get(key) and tokens() > target:
                handoff = value[key]
                value[key] = {k:v for k,v in handoff.items() if k in {'action','valid_for','history'}}
        # This is a soft input target. If current authority plus the bounded
        # requested pages alone exceed it, report that instead of hiding facts.
        measured = tokens()
        value['context_budget'] = {'estimated_input_tokens': measured, 'target_tokens': REVIEW_INPUT_TOKENS,
            'source': 'estimate', 'over_target': measured > REVIEW_INPUT_TOKENS,
            'instructions': '当前契约/权限/用户要求不截断；原文按reference/offset读取，历史预览不能作为验收证明。'}
        return value
