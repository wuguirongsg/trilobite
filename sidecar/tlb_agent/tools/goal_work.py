"""Tools bound to B's trusted goal context; no model-selected goal/database."""
from __future__ import annotations

import json
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator, model_validator

from tlb_agent.core.companion_goal_conversations import PREFIX, conversation_id, speech_phase, speech_database
from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
from tlb_agent.core.companion_procedures import GoalProcedure, PROCEDURE_REASON_MAX_CHARS
from tlb_agent.core.companion_work_ledger import WORK_SUMMARY_MAX_CHARS, WORK_REQUEST_KEY_MAX_CHARS, validate_work_summary
from tlb_agent.core.companion_goal_decisions import ChangeProposal


class GoalWorkLedgerArgs(BaseModel):
    operation: Literal['list', 'read', 'append', 'checkpoint'] = Field(description=
        'list: optional after/query; read: entry_id required; append/checkpoint: summary, data, request_key required. '
        'checkpoint also uses the current context.checkpoint_revision as expected_revision (0 only before the first checkpoint).')
    summary: str = Field(default='', max_length=WORK_SUMMARY_MAX_CHARS,
        description='append/checkpoint REQUIRED non-empty short summary, at most 400 characters. Put full details in data, never discard them.')
    data: dict | None = Field(default=None, description='append/checkpoint REQUIRED JSON object with full details, source markers or next steps; maximum 24000 serialized characters.')
    request_key: str = Field(default='', max_length=WORK_REQUEST_KEY_MAX_CHARS,
        description='append/checkpoint REQUIRED non-empty stable key for this write; reuse for retries, use a new key for a new write.')
    entry_id: str = Field(default='', description='read REQUIRED: entry_id from list.')
    expected_revision: int = Field(default=0, ge=0, strict=True,
        description='checkpoint: use context.checkpoint_revision from list. This is the ledger checkpoint version, not the goal or procedure version.')
    after: int = Field(default=0, ge=0, description='list: next_after from the previous page, or 0 for the first page.')
    query: str = Field(default='', max_length=200, description='list: optional search text.')

    @field_validator('summary', mode='before')
    @classmethod
    def explain_summary_limit(cls, value):
        if isinstance(value, str) and len(value) > WORK_SUMMARY_MAX_CHARS:
            validate_work_summary(value)
        return value

    @model_validator(mode='after')
    def require_operation_fields(self):
        if self.operation in {'append', 'checkpoint'}:
            validate_work_summary(self.summary)
            if self.data is None:
                raise ValueError('work_data_required: append/checkpoint 必须填写 data 对象。')
            if not self.request_key.strip():
                raise ValueError('work_request_key_required: append/checkpoint 必须填写非空 request_key；同一次重试保持相同 key。')
        elif self.operation == 'read' and not self.entry_id.strip():
            raise ValueError('work_entry_id_required: read 必须填写 entry_id；先 list 获取条目索引。')
        return self


class GoalProcedureArgs(BaseModel):
    operation: Literal['read', 'save', 'templates', 'template', 'share'] = Field(description=
        'read/templates: no other fields required; template: template_id required; '
        'save: procedure, reason, request_key required; share: reason required. For save/share first read the current revision.')
    procedure: GoalProcedure | None = Field(default=None,
        description='save REQUIRED complete workflow object with all required fields, including actions. Other operations may omit it.')
    expected_revision: int = Field(default=0, ge=0, strict=True,
        description='save/share: exact revision returned by read, or 0 only when read found no procedure. Do not guess; not a goal/checkpoint version.')
    reason: str = Field(default='', max_length=PROCEDURE_REASON_MAX_CHARS,
        description='save/share REQUIRED non-empty text: save explains why creating/revising this workflow (max2000); share describes applicability (max1000).')
    request_key: str = Field(default='', max_length=WORK_REQUEST_KEY_MAX_CHARS,
        description='save REQUIRED non-empty stable key for this publication (max160); reuse unchanged on retry, new key for new revisions.')
    template_id: str = Field(default='', description='template REQUIRED: ID returned by templates.')

    @model_validator(mode='after')
    def require_operation_fields(self):
        if self.operation in {'save', 'share'} and not self.reason.strip():
            raise ValueError('procedure_reason_required: save/share 必须填写非空 reason；说明保存或分享原因后重试，不要因本错误修改 expected_revision。')
        if self.operation == 'save':
            if self.procedure is None:
                raise ValueError('procedure_body_required: save 必须填写完整 procedure（包括 actions）；先 read 获取现有流程后修订。')
            if not self.request_key.strip():
                raise ValueError('procedure_request_key_required: save 必须填写非空 request_key；同一次重试保持相同 key。')
        elif self.operation == 'template' and not self.template_id.strip():
            raise ValueError('procedure_template_id_required: template 必须填写 template_id；先 templates 获取目录。')
        elif self.operation == 'share' and len(self.reason) > 1000:
            raise ValueError('template_description_too_long: share 的 reason 最多1000字符；请简述适用性。')
        return self


def goal_scope(session_id):
    validate_execution()
    execution = current_execution()
    if execution and not execution.task_id:
        goal_id, phase_id, db_path = execution.goal_id, execution.phase_id, execution.db_path
        run_id, node_id = execution.run_id, execution.node_id
    elif speech_phase() and speech_database():
        goal_id, phase_id = speech_phase()
        db_path = speech_database()
        run_id, node_id = None, None
    else:
        raise ValueError('b_goal_context_required')
    if session_id != conversation_id(goal_id):
        raise ValueError('goal_scope_mismatch')
    from tlb_agent.core.companion_goals import CompanionGoalStore
    return CompanionGoalStore(db_path), goal_id, phase_id, run_id, node_id


def build_goal_work_tools(session_id):
    if not session_id or not session_id.startswith(PREFIX) or (current_execution() and current_execution().task_id):
        return []

    @tool(args_schema=GoalWorkLedgerArgs)
    def goal_work_ledger(operation: Literal['list', 'read', 'append', 'checkpoint'],
                         summary: str = '', data: dict | None = None, request_key: str = '',
                         entry_id: str = '', expected_revision: int = 0, after: int = 0, query: str = '') -> str:
        """Manage this goal's notebook: list/search index, read details, append notes,
        or atomically checkpoint progress. Choose useful content/markers yourself.
        append/checkpoint require summary (1-400 chars), data (full details) and a
        stable request_key (1-160 chars). Never put the full report in summary.
        For checkpoint first list and use context.checkpoint_revision; on conflict
        reread instead of guessing. Records are authored notes, not tool proof.
        """
        from tlb_agent.core.companion_work_ledger import WorkLedger
        store, gid, phase, run_id, node_id = goal_scope(session_id)
        ledger = WorkLedger(store)
        if operation == 'list':
            value = {**ledger.index(gid, phase, after=after, query=query), 'context': ledger.context(gid, phase)}
        elif operation == 'read':
            value = ledger.read(gid, phase, entry_id)
        else:
            value = ledger.append(gid, phase, summary=summary, data=data, request_key=request_key,
                run_id=run_id, node_id=node_id, checkpoint_revision=expected_revision if operation == 'checkpoint' else None)
        return json.dumps(value, ensure_ascii=False)

    @tool(args_schema=GoalProcedureArgs)
    def goal_procedure(operation: Literal['read', 'save', 'templates', 'template', 'share'], procedure: GoalProcedure | None = None,
                       expected_revision: int = 0, reason: str = '', request_key: str = '', template_id: str = '') -> str:
        """Read or revise this goal's skill-like workflow and announce changes to the user.
        templates lists reusable methods; template reads one by template_id;
        share publishes a verified method as a reusable template (reason describes
        applicability, expected_revision selects current version). save REQUIRES
        reason (non-empty save/revision rationale), stable request_key and complete
        procedure: title, approach,
        information_sources[], actions[], deliverables[], verification, mode
        (once/periodic/continuous), interval_seconds (>=60); expected_revision is
        the version returned by read (0 only if no procedure exists). Missing reason
        is not a version conflict. Does not change goal or permissions.
        """
        from tlb_agent.core.companion_procedures import ProcedureStore
        from tlb_agent.core.companion_messages import CompanionMessageStore
        store, gid, phase, run_id, _ = goal_scope(session_id)
        procedures = ProcedureStore(store)
        if operation == 'read':
            value = procedures.current(gid, phase)
        elif operation == 'templates':
            value = procedures.templates()
        elif operation == 'template':
            value = procedures.template(template_id)
        elif operation == 'share':
            value = procedures.share(gid, phase, expected_revision, reason)
        else:
            value = procedures.publish(gid, phase, procedure, expected_revision=expected_revision,
                reason=reason, request_key=request_key, run_id=run_id)
            procedures.announce_pending(CompanionMessageStore(store.db_path))
        return json.dumps(value, ensure_ascii=False)

    @tool
    def goal_change_proposal(operation: Literal['list', 'read', 'submit'], decision_id: str = '',
                             expected_version: int = 0, proposal: ChangeProposal | None = None) -> str:
        """Prepare concrete human decisions for this goal. list/read captured
        draft actions first. submit requires decision_id, exact expected_version
        from read and a complete proposal (problem, evidence references, concrete
        change, benefit, verification, rollback, title; targeted_tests are existing
        test file paths). Host alone determines action/base/execution capability.
        Missing facts must be investigated before submission. A plan agreement
        permits only isolated preparation; it never authorizes live edits or restart.
        """
        from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
        store, gid, phase, _, _ = goal_scope(session_id)
        decisions = GoalDecisionStore(store.db_path)
        if operation == 'list':
            value = decisions.for_goal(gid, phase)
        else:
            value = next((d for d in decisions.for_goal(gid, phase) if d['decision_id'] == decision_id), None)
            if value is None:
                raise ValueError('goal_decision_not_found')
            if operation == 'submit':
                if proposal is None or expected_version < 1:
                    raise ValueError('proposal_and_current_version_required: 先read，再提交完整proposal')
                value = decisions.submit(gid, phase, decision_id, expected_version, proposal)
        return json.dumps(value, ensure_ascii=False)

    return [goal_work_ledger, goal_procedure, goal_change_proposal]
