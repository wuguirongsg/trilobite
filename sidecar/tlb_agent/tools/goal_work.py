"""Tools bound to B's trusted goal context; no model-selected goal/database."""
from __future__ import annotations

import json
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field, create_model, field_validator, model_validator

from tlb_agent.core.companion_goal_conversations import PREFIX, conversation_id, speech_phase, speech_database
from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
from tlb_agent.core.companion_procedures import GoalProcedure, PROCEDURE_REASON_MAX_CHARS
from tlb_agent.core.companion_work_ledger import WORK_SUMMARY_MAX_CHARS, WORK_REQUEST_KEY_MAX_CHARS, validate_work_summary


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
    # Ordinary /chat must remain usable while an older sidecar is hot-loading
    # a new tool module. Only goal conversations require the new proposal type.
    from tlb_agent.core.companion_goal_decisions import ChangeProposal
    change_args = create_model('GoalChangeProposalArgs',
        operation=(Literal['list', 'read', 'submit', 'create'], Field(description='list requires no other fields; create opens an empty draft when nothing is pending; read requires decision_id; submit also requires exact expected_version and full proposal.')),
        decision_id=(str, ''), expected_version=(int, Field(default=0, ge=0)),
        proposal=(ChangeProposal | None, Field(default=None, description='submit requires full concrete brief; source candidates require existing targeted_tests before user review.')))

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

    @tool(args_schema=change_args)
    def goal_change_proposal(operation: Literal['list', 'read', 'submit', 'create'], decision_id: str = '',
                             expected_version: int = 0, proposal: dict | None = None) -> str:
        """Prepare concrete human decisions for this goal. list/read captured
        draft actions first. `create` opens a draft when there is nothing to
        fill yet — use it instead of guessing a decision_id. submit requires
        decision_id, exact expected_version from read and a complete proposal
        (problem, evidence references, concrete change, benefit, verification,
        rollback, title; targeted_tests are existing test file paths). Host alone
        determines action/base/execution capability; a created draft can never be
        approved for execution. Missing facts must be investigated before
        submission. A plan agreement permits only isolated preparation; it never
        authorizes live edits or restart.
        """
        from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
        store, gid, phase, run_id, node_id = goal_scope(session_id)
        decisions = GoalDecisionStore(store.db_path)
        if operation == 'list':
            found = decisions.for_goal(gid, phase)
            # 返回形状恒定是对象，不随空/非空变化：同一个工具两次调用给模型
            # 两种结构，模型只能靠猜。空列表还必须给出可执行的下一步——
            # 真实故障：B 拿到 [] 后依次用 ''、以及自编的 decision_id 去
            # read/submit，三次全 not_found，最后放弃。
            if not found:
                return json.dumps({
                    'decisions': [],
                    'next': '当前没有待补全的提案。若你想主动提出变更，调用 '
                            'goal_change_proposal(operation="create") 开启一条草稿，'
                            '再用 read 取回 decision_id 与 version 后 submit。'
                            '不要自行编造 decision_id。',
                }, ensure_ascii=False)
            return json.dumps({
                'decisions': found,
                'next': '用 read 取回某条 decision_id 的当前 version，再用 submit 补全 '
                        'proposal（problem/evidence/change/benefit/verification/rollback）。',
            }, ensure_ascii=False)
        elif operation == 'create':
            value = decisions.draft(gid, phase, node_id=node_id, run_id=run_id or '',
                                    reason='B 主动发起的变更提案')
        else:
            value = decisions.read(gid, phase, decision_id)
            if operation == 'submit':
                if proposal is None or expected_version < 1:
                    raise ValueError('proposal_and_current_version_required: 先read，再提交完整proposal')
                value = decisions.submit(gid, phase, decision_id, expected_version, proposal)
        return json.dumps(value, ensure_ascii=False)

    @tool
    def goal_review_read(operation: Literal['list', 'audit', 'source'], review_id: str = '',
                         reference: str = '', offset: int = 0) -> str:
        """Read this goal phase's isolated review audit or the original evidence cited
        by a task handoff. list returns review IDs; audit requires review_id;
        source accepts a cited a-run/goal-run tool reference, node:<node_id>, message:<message_id>,
        work:<entry_id>, review:<review_id>:<source_id> or history:<before_rowid>. Results are paged at 12000
        characters; use next_offset for the rest. Read-only, never a completion
        proof or a new grant. Cannot read another goal/phase or arbitrary paths.
        """
        from tlb_agent.core.companion_review_context import ContextReviewStore, encoded
        store, gid, phase, _, _ = goal_scope(session_id)
        reviews = ContextReviewStore(store)
        if not 0 <= offset <= 1_000_000:
            raise ValueError('review_read_offset_invalid')
        if operation == 'list':
            value = reviews.index(gid, phase)
        elif operation == 'source':
            value = reviews.source(gid, phase, reference, offset)
        else:
            text = encoded(reviews.read(gid, phase, review_id))
            value = {'review_id': review_id, 'offset': offset, 'content': text[offset:offset+12000],
                     'total_chars': len(text), 'next_offset': offset+12000 if offset+12000 < len(text) else None}
        return json.dumps(value, ensure_ascii=False)

    @tool
    def goal_source_variant(operation: Literal['prepare', 'read', 'retry', 'apply', 'rollback'], decision_id: str) -> str:
        """Host-owned isolated source candidate for an agreed concrete plan.
        prepare requires a plan_accepted decision and existing targeted_tests;
        starts background parent/candidate evaluations and returns immediately.
        read polls the same plan/application decision. Wait for a later goal
        round rather than busy polling. A validated candidate creates a separate
        application decision. retry permits at most two further isolated attempts
        of the unchanged agreed plan after diagnosing a preparation failure;
        it never retries application or an uncertain live write. Earlier evidence stays.
        apply uses that approved application decision ID.
        A write_file proposal may create one new source file. Each candidate
        covers one file and still needs a separate application decision.
        An older agreed plan may retain preparation.available=false from an
        older Host; prepare rechecks current capabilities and the exact plan.
        rollback restores the parent file (or removes the newly created file), within the same
        approved scope and only if no later edit exists. Never activates,
        publishes, restarts or modifies Host/supervisor/tests/credentials.
        """
        from tlb_agent.core import host_client
        store, gid, phase, _, _ = goal_scope(session_id)
        if operation == 'read':
            # User progress questions need no autonomous run or mutation grant.
            # This is the Host's persisted result, filtered by trusted speech scope.
            from tlb_agent.core.companion_goal_decisions import GoalDecisionStore
            decision = next((d for d in GoalDecisionStore(store.db_path).snapshot()
                if d['goal_id'] == gid and d['phase_id'] == phase and d['decision_id'] == decision_id), None)
            if not decision or 'source_variant' not in decision:
                raise ValueError('source_variant_not_found: 先读取该目标的提案列表，使用对应方案或应用决定ID')
            return json.dumps(decision['source_variant'], ensure_ascii=False)
        execution = current_execution()
        if not execution or execution.task_id:
            raise ValueError('autonomous_b_execution_required: 由该目标的自主B轮次准备或应用候选')
        if any(getattr(execution, k) is None for k in ('goal_version', 'control_version')):
            raise ValueError('source_execution_versions_required')
        value = host_client.companion_source_variant(dict(operation=operation, decision_id=decision_id,
            goal_id=execution.goal_id, phase_id=execution.phase_id, policy_version=execution.policy_version,
            goal_version=execution.goal_version, control_version=execution.control_version))
        # Large source snapshots stay in the Host manifest; the model sees the diff and results.
        return json.dumps({k: v for k, v in value.items() if k not in {'before', 'after'}}, ensure_ascii=False)

    from tlb_agent.tools.companion_goal import build_companion_goal_tools
    return [goal_work_ledger, goal_procedure, goal_change_proposal, goal_source_variant, goal_review_read] + build_companion_goal_tools(session_id)
