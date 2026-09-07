"""应用动作协议：与 Rust Host schema 对齐的请求、回执和脱敏快照。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictCamelModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


AppActionOrigin = Literal["user_delegated", "agent", "autonomy", "system"]
VisibilityPolicy = Literal["silent", "suggest", "foreground"]
ActionStatus = Literal[
    "accepted",
    "completed",
    "rejected",
    "needs_user",
    "expired",
    "failed",
]
ReceiptCode = Literal[
    "ok",
    "policy_denied",
    "invalid_args",
    "stale_context",
    "dirty_document",
    "not_found",
    "user_confirmation_required",
    "timeout",
    "internal_error",
]


class AppAction(StrictCamelModel):
    schema_version: int = Field(alias="schemaVersion")
    id: str
    action_type: str = Field(alias="actionType")
    args: dict[str, Any] = Field(default_factory=dict)
    origin: AppActionOrigin
    reason: str
    session_id: str | None = Field(default=None, alias="sessionId")
    run_id: str | None = Field(default=None, alias="runId")
    parent_run_id: str | None = Field(default=None, alias="parentRunId")
    goal_id: str | None = Field(default=None, alias="goalId")
    project_id: str | None = Field(default=None, alias="projectId")
    idempotency_key: str = Field(alias="idempotencyKey")
    visibility: VisibilityPolicy
    created_at: str = Field(alias="createdAt")
    expires_at: str = Field(alias="expiresAt")


class AppActionReceipt(StrictCamelModel):
    action_id: str = Field(alias="actionId")
    status: ActionStatus
    code: ReceiptCode
    summary: str
    result: dict[str, Any] | None = None
    executed_at: str | None = Field(default=None, alias="executedAt")
    audit_event_id: str = Field(alias="auditEventId")


class ActiveProjectSnapshot(StrictCamelModel):
    id: str
    title: str


class RuntimeSnapshot(StrictCamelModel):
    host_online: bool = Field(alias="hostOnline")
    sidecar_online: bool = Field(alias="sidecarOnline")


class UiSnapshot(StrictCamelModel):
    bridge_connected: bool = Field(alias="bridgeConnected")
    view: str | None = None
    current_file: str | None = Field(default=None, alias="currentFile")
    pending_unsaved_decision: bool | None = Field(
        default=None, alias="pendingUnsavedDecision"
    )
    settings_tab: str | None = Field(default=None, alias="settingsTab")


class AppStateSnapshot(StrictCamelModel):
    schema_version: int = Field(alias="schemaVersion")
    captured_at: str = Field(alias="capturedAt")
    active_project: ActiveProjectSnapshot = Field(alias="activeProject")
    runtime: RuntimeSnapshot
    ui: UiSnapshot
    supported_actions: list[str] = Field(alias="supportedActions")


def is_terminal_receipt(receipt: AppActionReceipt) -> bool:
    return receipt.status != "accepted"
