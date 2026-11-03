"""Shared goal contracts. No scheduler, persistence or model calls."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from tlb_agent.core.companion_management import ManagerDecision


class GoalStep(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=2000)
    success_signal: str = Field(min_length=1, max_length=2000)
    project_id: str | None = Field(default=None, max_length=128)
    parent_id: str | None = Field(default=None, max_length=128)
    depends_on: list[str] = Field(default_factory=list, max_length=8)
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)
    executor: Literal['a', 'b'] = Field(default='a', description='A executes concrete tasks; B may own investigation or small direct work with a reason.')
    executor_reason: str = Field(default='', max_length=1000)
    access_mode: Literal['exclusive', 'read_only'] = Field(default='exclusive',
        description='read_only restricts tools to safe file/project/web reads; no shell, Python, browser/device, mutation or nested agents. Shared workspace tasks can overlap only in this mode.')

    @model_validator(mode='after')
    def explain_executor(self):
        if self.executor == 'b' and not self.executor_reason.strip():
            raise ValueError('b_executor_reason_required')
        return self


class GoalIssue(BaseModel):
    title: str = Field(min_length=1, max_length=1000)
    category: str = Field(min_length=1, max_length=64, description='Goal-specific issue category; system improvement uses system/environment/model/user')
    rationale: str = Field(min_length=1, max_length=2000)
    verification: str = Field(min_length=1, max_length=2000)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)
    expected_improvement: str = Field(default="", max_length=2000)


class GoalCycleDecision(BaseModel):
    action: Literal["plan", "delegate_a", "complete", "replan", "wait", "continue"]
    reason: str = Field(min_length=1, max_length=2000)
    public_update: str = Field(min_length=1, max_length=4000)
    steps: list[GoalStep] = Field(default_factory=list, max_length=8)
    issues: list[GoalIssue] = Field(default_factory=list, max_length=8)
    evidence_refs: list[str] = Field(default_factory=list, max_length=12)
    project_id: str | None = Field(default=None, max_length=128)
    message_a: str = Field(default="", max_length=16000)
    recovery_verified: bool = False
    retry_reason: str = Field(default='', max_length=1000, description='Only for a failed/blocked prior A attempt after current tools reconciled effects; not a way to bypass pending acceptance or user pauses.')
    next_check_seconds: int | None = Field(default=None, ge=60, le=2592000)
    reuse_description: str = Field(default='', max_length=1000, description='Only on whole-goal/round completion: when this verified method is useful for other goals, describe its applicability')
    management: ManagerDecision | None = None

    @model_validator(mode="after")
    def action_fields(self):
        if self.action in {"plan", "replan"} and not self.steps:
            raise ValueError("goal_plan_required")
        if self.action == "delegate_a" and not self.message_a.strip():
            raise ValueError("goal_task_message_required")
        if self.action == "complete" and not self.evidence_refs:
            raise ValueError("goal_completion_evidence_required")
        return self


class ProcedurePlanReview(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    public_update: str = Field(min_length=1, max_length=4000)
    steps: list[GoalStep] = Field(default_factory=list, max_length=8)
    issues: list[GoalIssue] = Field(default_factory=list, max_length=8)
    retire_node_ids: list[str] = Field(default_factory=list, max_length=16)
    revalidate_node_ids: list[str] = Field(default_factory=list, max_length=16)
