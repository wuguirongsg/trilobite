from __future__ import annotations

import json
import os
from pathlib import Path

from .models import NoteOperation


def operation_root(vault_path: str) -> Path:
    from inknote_agent.core.paths import scratch_dir

    _ = vault_path
    return scratch_dir() / "note-operations"


class NoteOperationStore:
    """持久化 operation manifest；仅写 agent-scratch，符合单写入者边界。"""

    def __init__(self, vault_path: str) -> None:
        self.root = operation_root(vault_path)

    def operation_dir(self, operation_id: str) -> Path:
        return self.root / operation_id

    def manifest_path(self, operation_id: str) -> Path:
        return self.operation_dir(operation_id) / "manifest.json"

    def draft_path(self, operation_id: str) -> Path:
        return self.operation_dir(operation_id) / "draft.md"

    def save(self, operation: NoteOperation) -> NoteOperation:
        directory = self.operation_dir(operation.id)
        directory.mkdir(parents=True, exist_ok=True)
        target = self.manifest_path(operation.id)
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(operation.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temporary, target)
        return operation

    def load(self, operation_id: str) -> NoteOperation | None:
        path = self.manifest_path(operation_id)
        if not path.exists():
            return None
        return NoteOperation.model_validate_json(path.read_text(encoding="utf-8"))

    def save_draft(self, operation_id: str, body: str) -> Path:
        directory = self.operation_dir(operation_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = self.draft_path(operation_id)
        temporary = target.with_suffix(".md.tmp")
        temporary.write_text(body, encoding="utf-8")
        os.replace(temporary, target)
        return target

    def load_draft(self, operation_id: str) -> str:
        return self.draft_path(operation_id).read_text(encoding="utf-8")

