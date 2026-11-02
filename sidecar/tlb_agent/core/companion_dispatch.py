"""A run-local message channel; durable tasks remain in the existing B/A ledger."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from tlb_agent.core.companion_goal_phases import current_execution, validate_execution


@dataclass
class DispatchChannel:
    goal_id: str
    phase_id: str
    node_id: str
    run_id: str
    db_path: Path
    send: Callable[..., Awaitable[dict]]
    receipt: dict | None = None
    arguments: tuple | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    async def post(self, message: str, project_id: str | None, recovery_verified: bool, retry_reason: str = '') -> dict:
        validate_execution()
        scope = current_execution()
        if scope is None or scope.task_id or (scope.goal_id, scope.phase_id, scope.node_id, scope.run_id) != (
                self.goal_id, self.phase_id, self.node_id, self.run_id) or Path(scope.db_path).resolve() != self.db_path.resolve():
            raise ValueError('goal_dispatch_scope_required')
        arguments = (message, project_id, recovery_verified, retry_reason)
        async with self._lock:
            validate_execution()
            if self.receipt is not None:
                if self.arguments != arguments:
                    raise ValueError('goal_round_already_handed_off')
                return self.receipt
            receipt = await self.send(message, project_id, recovery_verified, retry_reason) if retry_reason else await self.send(message, project_id, recovery_verified)
            self.arguments, self.receipt = arguments, receipt
            return receipt


_channel: ContextVar[DispatchChannel | None] = ContextVar('companion_dispatch_channel', default=None)


def current_dispatch() -> DispatchChannel | None:
    return _channel.get()


@contextmanager
def bind_dispatch(channel: DispatchChannel | None):
    token = _channel.set(channel)
    try:
        yield
    finally:
        _channel.reset(token)
