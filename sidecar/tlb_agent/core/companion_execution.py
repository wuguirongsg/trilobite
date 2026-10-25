"""Frozen A task controls and ownership of tools during stop/revision."""
from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TaskExecution:
    db_path: Path
    conversation_id: str
    task_id: str
    revision: int
    run_id: str


_task: ContextVar[TaskExecution | None] = ContextVar('companion_task_execution', default=None)
_event_sink: ContextVar[object | None] = ContextVar('companion_control_event_sink', default=None)


def bind_control_event_sink(sink):
    return _event_sink.set(sink)


def reset_control_event_sink(token):
    _event_sink.reset(token)


class ToolCompletedAfterStop(asyncio.CancelledError):
    """Cancellation propagated only after a synchronous action returned."""
    effect_completed = True


@contextmanager
def bind_task_execution(scope: TaskExecution):
    token = _task.set(scope)
    try:
        yield
    finally:
        _task.reset(token)


def validate_task_execution():
    scope = _task.get()
    if scope:
        with sqlite3.connect(scope.db_path) as conn:
            row = conn.execute('SELECT status,revision FROM companion_tasks WHERE task_id=? AND conversation_id=?',
                (scope.task_id, scope.conversation_id)).fetchone()
        if row is None or row[0] != 'running' or row[1] != scope.revision:
            raise ValueError('companion_task_control_changed')


async def invoke_owned_tool(tool, args):
    """Do not leave an uncancellable synchronous tool detached from its run.

    Async tools retain their own cooperative subprocess/network cleanup. A lost
    async receipt is explicitly unknown; it is never proof that nothing happened.
    """
    from tlb_agent.core.companion_goal_phases import current_execution, validate_execution
    scope = _task.get() or current_execution()
    validate_execution()
    if scope is None:
        return await tool.ainvoke(args)

    def record(output, ok, outcome):
        from tlb_agent.core.chat_run_supervisor import ChatRunStore
        event = {'type': 'tool_end', 'name': tool.name,
                 'output': str(output)[:8000], 'ok': ok, 'control_reconciliation': outcome}
        sink = _event_sink.get()
        if sink:
            sink(event)
        else:
            ChatRunStore(scope.db_path).append_event(scope.run_id, event)

    from langchain_core.tools import BaseTool
    synchronous = (callable(getattr(tool, 'func', None)) and getattr(tool, 'coroutine', None) is None) or (
        isinstance(tool, BaseTool) and type(tool)._arun is BaseTool._arun)
    if not synchronous:
        try:
            return await tool.ainvoke(args)
        except asyncio.CancelledError:
            record('执行已请求停止；该异步工具可能已有副作用，恢复前核对实际环境和执行记录。', False, 'unknown')
            raise

    def invoke():
        # The executor thread may start after a stop or approval revocation.
        validate_execution()
        return tool.invoke(args)

    pending = asyncio.create_task(asyncio.to_thread(invoke))
    cancelled = False
    while not pending.done():
        try:
            await asyncio.shield(pending)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            if not cancelled:
                raise
    if cancelled:
        error = pending.exception()
        record(str(error) if error else pending.result(), not bool(error),
            'failed_after_stop' if error else 'completed_after_stop')
        if error is None:
            raise ToolCompletedAfterStop
        raise asyncio.CancelledError
    return pending.result()


async def cancel_goal_runs(messages, supervisor, goal_id: str | None = None):
    """Cancel only autonomous goal runs; leave the user's B conversation usable."""
    with messages._connect() as conn:
        rows = conn.execute("SELECT r.run_id FROM chat_runs r "
            'LEFT JOIN companion_goal_task_links l ON l.task_id=r.task_id '
            'LEFT JOIN companion_goal_runs g ON g.run_id=r.run_id '
            "WHERE r.status IN ('queued','running','awaiting_auth') AND "
            "((r.lane_kind='companion_a' AND l.task_id IS NOT NULL) OR "
            "(r.lane_kind='companion_b' AND r.turn_id LIKE 'b-goal:%')) " +
            ('AND COALESCE(l.goal_id,g.goal_id)=?' if goal_id else ''),
            (goal_id,) if goal_id else ()).fetchall()
    for row in rows:
        await supervisor.cancel(row['run_id'])
