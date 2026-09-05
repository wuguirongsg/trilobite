from __future__ import annotations

import asyncio
import time
import uuid

from inknote_agent.core import host_client
from inknote_agent.core.settings import AgentSettings

from .models import NoteOperation, NoteOperationStartRequest
from .runner import run_operation
from .store import NoteOperationStore


class NoteOperationService:
    def __init__(self) -> None:
        self._operations: dict[str, NoteOperation] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def _store(self) -> NoteOperationStore:
        return NoteOperationStore(AgentSettings().inknote_vault_path)

    async def _update(self, operation: NoteOperation) -> None:
        self._operations[operation.id] = operation
        self._store().save(operation)

    async def start(self, request: NoteOperationStartRequest) -> NoteOperation:
        now = int(time.time() * 1000)
        operation = NoteOperation(
            id=str(uuid.uuid4()),
            note_id=request.note_id,
            instruction=request.instruction,
            kind=request.kind,
            coverage=request.coverage,
            output_mode=request.output_mode,
            created_at=now,
            updated_at=now,
        )
        await self._update(operation)
        self._tasks[operation.id] = asyncio.create_task(
            run_operation(operation, self._store(), self._update),
            name=f"note-operation:{operation.id}",
        )
        return operation

    def get(self, operation_id: str) -> NoteOperation | None:
        return self._operations.get(operation_id) or self._store().load(operation_id)

    async def cancel(self, operation_id: str) -> NoteOperation | None:
        operation = self.get(operation_id)
        task = self._tasks.get(operation_id)
        if task and not task.done():
            task.cancel()
        elif operation and operation.status in {"queued", "running"}:
            operation.status = "cancelled"
            operation.updated_at = int(time.time() * 1000)
            await self._update(operation)
        return operation

    async def retry(self, operation_id: str) -> NoteOperation | None:
        previous = self.get(operation_id)
        if previous is None:
            return None
        if previous.status not in {"failed", "cancelled", "conflict"}:
            return previous
        return await self.start(NoteOperationStartRequest(
            note_id=previous.note_id,
            instruction=previous.instruction,
            kind=previous.kind,
            coverage=previous.coverage,
            output_mode=previous.output_mode,
        ))

    async def apply(self, operation_id: str) -> NoteOperation | None:
        operation = self.get(operation_id)
        if operation is None or operation.status != "ready_to_apply":
            return operation
        try:
            draft = self._store().load_draft(operation_id)
            await asyncio.to_thread(
                host_client.apply_note_body_draft,
                note_id=operation.note_id,
                expected_revision=operation.source_revision,
                body=draft,
            )
            operation.status = "completed"
            operation.updated_at = int(time.time() * 1000)
            await self._update(operation)
        except Exception as exc:
            operation.status = "conflict" if "conflict" in str(exc).lower() else "failed"
            operation.error = str(exc)
            operation.updated_at = int(time.time() * 1000)
            await self._update(operation)
        return operation


note_operation_service = NoteOperationService()

