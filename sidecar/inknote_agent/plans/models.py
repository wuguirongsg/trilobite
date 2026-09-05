from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field


PlanMode = Literal["research", "plan", "write", "review", "mixed"]
PlanStatus = Literal["draft", "ready", "running", "paused", "completed", "cancelled", "failed"]
PlanStepStatus = Literal["pending", "in_progress", "waiting_review", "completed", "blocked", "cancelled"]
PlanArtifactKind = Literal["outline", "draft", "review", "research", "note_patch", "task_update"]


class PlanStep(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    index: int
    title: str
    description: str = ""
    status: PlanStepStatus = "pending"
    artifact_refs: list[str] = Field(default_factory=list)
    created_at: int
    updated_at: int


class PlanArtifact(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    kind: PlanArtifactKind
    title: str
    content: dict[str, Any] = Field(default_factory=dict)
    created_at: int


class PlanRun(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str
    goal: str
    rationale: str = ""   # LLM 对规划思路的简短说明
    mode: PlanMode = "mixed"
    status: PlanStatus = "draft"
    project_id: str | None = None
    chapter_id: str | None = None
    conversation_id: str | None = None   # 关联的对话 session_id，用于同一对话内查找/推进已有计划
    context_scope: dict[str, Any] = Field(default_factory=dict)
    steps: list[PlanStep] = Field(default_factory=list)
    artifacts: list[PlanArtifact] = Field(default_factory=list)
    created_at: int
    updated_at: int


class PlanCreateRequest(BaseModel):
    goal: str
    mode: PlanMode | None = None   # None = backend infers from goal
    title: str | None = None       # None = backend generates from goal
    project_id: str | None = None
    chapter_id: str | None = None
    context_scope: dict[str, Any] = Field(default_factory=dict)


class PlanStepStatusUpdate(BaseModel):
    status: PlanStepStatus


class PlanStepRunRequest(BaseModel):
    instruction: str = ""
    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))


class PlanRunRequest(BaseModel):
    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))


class PlanListItem(BaseModel):
    id: str
    title: str
    goal: str
    rationale: str = ""
    mode: PlanMode
    status: PlanStatus
    project_id: str | None = None
    chapter_id: str | None = None
    created_at: int
    updated_at: int
