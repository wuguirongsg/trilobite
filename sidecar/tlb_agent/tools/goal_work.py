"""Tools bound to B's trusted goal context; no model-selected goal/database."""
from __future__ import annotations

import json
from typing import Literal

from langchain_core.tools import tool

from tlb_agent.core.companion_goal_conversations import PREFIX, conversation_id, speech_phase, speech_database
from tlb_agent.core.companion_goal_phases import current_execution, validate_execution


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

    @tool
    def goal_work_ledger(operation: Literal['list', 'read', 'append', 'checkpoint'],
                         summary: str = '', data: dict | None = None, request_key: str = '',
                         entry_id: str = '', expected_revision: int = 0, after: int = 0, query: str = '') -> str:
        """Manage this goal's notebook: list/search index, read details, append notes,
        or atomically checkpoint progress. Choose useful content/markers yourself.
        append/checkpoint require a stable request_key and summary; checkpoint uses
        the current checkpoint_revision. Records are authored notes, not tool proof.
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

    return [goal_work_ledger]
