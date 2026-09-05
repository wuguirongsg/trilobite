from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


OperationKind = Literal["analyze", "transform"]
OperationStatus = Literal[
    "queued", "running", "ready_to_apply", "completed", "failed",
    "cancelled", "conflict",
]
Coverage = Literal["auto", "whole", "targeted"]
OutputMode = Literal["replace", "append"]


class NoteOperationStartRequest(BaseModel):
    note_id: str
    instruction: str = Field(min_length=1, max_length=20_000)
    kind: OperationKind
    coverage: Coverage = "auto"
    output_mode: OutputMode = "replace"


class NoteOperation(BaseModel):
    id: str
    note_id: str
    instruction: str
    kind: OperationKind
    coverage: Coverage
    output_mode: OutputMode
    status: OperationStatus = "queued"
    source_revision: str = ""
    source_chars: int = 0
    strategy: Literal["one_shot", "structured_chunks"] = "one_shot"
    total_units: int = 0
    completed_units: int = 0
    result: str = ""
    draft_path: str = ""
    error: str = ""
    created_at: int
    updated_at: int
    metadata: dict = Field(default_factory=dict)
