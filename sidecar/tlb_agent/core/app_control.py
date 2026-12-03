"""应用动作协议：与 Rust Host schema 对齐的请求、回执和脱敏快照。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictCamelModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


AppActionOrigin = Literal["user_delegated", "agent", "system"]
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
    # 与 UI `ReceiptCode` 同源：v2 动作（document.control 等）会产出这些码。
    # 少登记一个，整份回执就校验失败，语音侧只能报成「状态 unknown」——
    # 表现就是"翻页断了"，实际动作已经执行完并给了明确原因。
    "unsupported",
    "not_ready",
    "revision_conflict",
    "busy",
    "user_interrupted",
    "partial_failure",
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
    workspace_project_id: str | None = Field(default=None, alias="workspaceProjectId")
    pending_unsaved_decision: bool | None = Field(
        default=None, alias="pendingUnsavedDecision"
    )
    settings_tab: str | None = Field(default=None, alias="settingsTab")
    # 与 Host `UiSnapshot` 同源：界面目标导航上线后新增了这三项。模型是
    # extra="forbid"，少一个字段整份快照就校验失败——get_app_state 会连带
    # 语音/机器人的 open_workspace_file（要读 workspaceProjectId）一起报错。
    active_project_id: str | None = Field(default=None, alias="activeProjectId")
    active_project_tab: str | None = Field(default=None, alias="activeProjectTab")
    gallery_section: str | None = Field(default=None, alias="gallerySection")


class AppStateSnapshot(StrictCamelModel):
    schema_version: int = Field(alias="schemaVersion")
    captured_at: str = Field(alias="capturedAt")
    active_project: ActiveProjectSnapshot = Field(alias="activeProject")
    runtime: RuntimeSnapshot
    ui: UiSnapshot
    supported_actions: list[str] = Field(alias="supportedActions")


class LlmProfileSnapshot(StrictCamelModel):
    model: str
    base_url: str | None = Field(default=None, alias="baseUrl")
    reasoning_effort: str = Field(alias="reasoningEffort")
    max_output_tokens: int | None = Field(default=None, alias="maxOutputTokens")
    temperature: float | None = None
    context_window_tokens: int | None = Field(default=None, alias="contextWindowTokens")
    api_key_configured: bool = Field(alias="apiKeyConfigured")


class LlmConfigSnapshot(StrictCamelModel):
    active_provider: str = Field(alias="activeProvider")
    active_model: str = Field(alias="activeModel")
    base_url: str | None = Field(default=None, alias="baseUrl")
    api_key_configured: bool = Field(alias="apiKeyConfigured")
    reasoning_effort: str = Field(alias="reasoningEffort")
    profiles: dict[str, LlmProfileSnapshot] = Field(default_factory=dict)


class GitConfigSnapshot(StrictCamelModel):
    remote: str
    branch: str
    commit_message_template: str = Field(alias="commitMessageTemplate")
    ssh_key_configured: bool = Field(alias="sshKeyConfigured")
    is_git_repo: bool = Field(alias="isGitRepo")


class SearchConfigSnapshot(StrictCamelModel):
    primary_engine: str = Field(alias="primaryEngine")
    google_cse_id_configured: bool = Field(alias="googleCseIdConfigured")
    duckduckgo_available: bool = Field(alias="duckduckgoAvailable")
    providers_configured: dict[str, bool] = Field(
        default_factory=dict, alias="providersConfigured"
    )


class EnvironmentConfigSnapshot(StrictCamelModel):
    workspace_path: str = Field(alias="workspacePath")
    app_data_dir: str = Field(alias="appDataDir")
    project_id: str = Field(alias="projectId")
    language: str
    theme: str


class VisionConfigSnapshot(StrictCamelModel):
    enabled: bool
    provider: str
    model: str
    base_url: str | None = Field(default=None, alias="baseUrl")
    api_key_configured: bool = Field(alias="apiKeyConfigured")


class ImageGenConfigSnapshot(StrictCamelModel):
    provider: str
    model: str
    size: str
    quality: str
    api_key_configured: bool = Field(alias="apiKeyConfigured")


class FeaturesConfigSnapshot(StrictCamelModel):
    science_enabled: bool = Field(alias="scienceEnabled")
    solvers_enabled: bool = Field(alias="solversEnabled")
    max_tool_rounds: int = Field(alias="maxToolRounds")
    reflection_before_save: bool = Field(alias="reflectionBeforeSave")
    vision: VisionConfigSnapshot
    image_generation: ImageGenConfigSnapshot = Field(alias="imageGeneration")


class AppConfigSnapshot(StrictCamelModel):
    schema_version: int = Field(alias="schemaVersion")
    captured_at: str = Field(alias="capturedAt")
    llm: LlmConfigSnapshot
    git: GitConfigSnapshot
    search: SearchConfigSnapshot
    environment: EnvironmentConfigSnapshot
    features: FeaturesConfigSnapshot


def is_terminal_receipt(receipt: AppActionReceipt) -> bool:
    return receipt.status != "accepted"
