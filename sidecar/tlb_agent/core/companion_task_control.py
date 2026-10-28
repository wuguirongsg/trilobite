"""B's scoped controls reuse the same durable task revisions as the Host UI."""
from __future__ import annotations

from tlb_agent.core.companion_goal_phases import validate_execution


async def control_a_task(messages, scope, task_id, revision, operation, reason, wake_condition=''):
    validate_execution()
    if scope is None or scope.task_id:
        raise ValueError('b_control_scope_required')
    from pathlib import Path
    if Path(scope.db_path).resolve() != messages.db_path.resolve():
        raise ValueError('task_scope_mismatch')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError('invalid_control_reason')
    with messages._connect() as conn:
        row = conn.execute('SELECT t.conversation_id FROM companion_tasks t JOIN companion_goal_task_links l ON l.task_id=t.task_id '
                           'WHERE t.task_id=? AND l.goal_id=? AND l.phase_id=?',
                           (task_id, scope.goal_id, scope.phase_id)).fetchone()
    if row is None:
        raise ValueError('task_scope_mismatch')
    parent = row[0]
    if operation == 'pause':
        task = messages.pause_task(parent, task_id, actor='b', reason=reason, wake_condition=wake_condition,
                                   expected_revision=revision, scope=scope)
        from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
        supervisor = get_chat_supervisor()
        for run in supervisor.companion_runs(parent, 'a', task_id):
            if run.status in {'queued', 'running', 'awaiting_auth'}:
                await supervisor.cancel(run.run_id)
    elif operation == 'resume':
        task = messages.resume_task(parent, task_id, actor='b', expected_revision=revision, scope=scope)
        validate_execution()
        if task['status'] == 'queued':
            from tlb_agent.core.companion_a import get_companion_a_processor
            get_companion_a_processor().kick(task_id)
        else:
            from tlb_agent.core.companion_b import get_companion_b_processor
            get_companion_b_processor().kick(parent)
    else:
        raise ValueError('invalid_task_control')
    return {'task_id': task_id, 'revision': task['revision'], 'status': task['status'],
            'control': messages.task_control(task_id),
            'message': '暂停来源已记录；恢复前先核对已有结果，用户暂停须由用户明确继续。'}
