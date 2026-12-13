//! 受监督的应用内动作协议与持久化回执。
//!
//! 本模块只定义 Host 侧不可绕过的边界。React Action Bridge 在后续迭代中
//! 消费 `accepted` 动作并回写终态；入队本身永远不等于执行完成。

use std::collections::HashMap;
use std::path::{Component, Path};
use std::sync::{Arc, Mutex};

use axum::extract::{Path as AxumPath, State};
use axum::http::StatusCode;
use axum::Json;
use chrono::{DateTime, Duration, SecondsFormat, Utc};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use tauri::{Emitter, Manager, State as TauriState};
use uuid::Uuid;

use crate::host_api::HostState;
use crate::state::AppState;

const SCHEMA_VERSION: u8 = 1;
/// 动作协议的最新版本。`SCHEMA_VERSION` 表示状态快照版本，两者独立演进。
const PROTOCOL_SCHEMA_VERSION: u8 = 2;
const MAX_ACTION_TTL_MINUTES: i64 = 15;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub enum ActionRisk {
    L0,
    L1,
    L2,
    L3,
}

#[derive(Debug, Clone, Copy)]
struct ActionDescriptor {
    risk: ActionRisk,
    validate_args: fn(&Map<String, Value>) -> Result<(), &'static str>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AppActionOrigin {
    UserDelegated,
    Agent,
    Autonomy,
    System,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VisibilityPolicy {
    Silent,
    Suggest,
    Foreground,
}

/// `deny_unknown_fields` is intentional: a caller cannot smuggle in a
/// model-selected `riskLevel`. Risk is always recomputed from the registry.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct AppAction {
    pub schema_version: u8,
    pub id: String,
    pub action_type: String,
    pub args: Map<String, Value>,
    pub origin: AppActionOrigin,
    pub reason: String,
    pub session_id: Option<String>,
    pub run_id: Option<String>,
    pub parent_run_id: Option<String>,
    pub goal_id: Option<String>,
    pub project_id: Option<String>,
    pub idempotency_key: String,
    pub visibility: VisibilityPolicy,
    pub created_at: String,
    pub expires_at: String,
}

/// v2 的显式目标。v2 只在 `target.projectId` 上表达项目，
/// 顶层不再接受重复的 `projectId`（`deny_unknown_fields` 会直接拒绝）。
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ActionTarget {
    pub ui_instance_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub project_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub document_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub conversation_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub settings_section: Option<String>,
}

/// 执行前置条件。某维度缺省表示调用方没有声明它，不等于"任意值都可以"。
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ActionPreconditions {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub revision: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub draft_revision: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub selection_revision: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub config_revision: Option<String>,
}

/// v2 与 v1 共享身份、TTL、幂等键与 receipt 结构，只增加 target/preconditions。
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct AppActionV2 {
    pub schema_version: u8,
    pub id: String,
    pub action_type: String,
    pub args: Map<String, Value>,
    pub origin: AppActionOrigin,
    pub reason: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub session_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub run_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub parent_run_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub goal_id: Option<String>,
    pub idempotency_key: String,
    pub visibility: VisibilityPolicy,
    pub created_at: String,
    pub expires_at: String,
    pub target: ActionTarget,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub preconditions: Option<ActionPreconditions>,
}

impl AppActionV2 {
    /// 投影成内部统一形状：校验、幂等比较和审计只看这一份，避免双真源。
    fn into_action(self) -> AppAction {
        AppAction {
            schema_version: self.schema_version,
            id: self.id,
            action_type: self.action_type,
            args: self.args,
            origin: self.origin,
            reason: self.reason,
            session_id: self.session_id,
            run_id: self.run_id,
            parent_run_id: self.parent_run_id,
            goal_id: self.goal_id,
            project_id: self.target.project_id.clone(),
            idempotency_key: self.idempotency_key,
            visibility: self.visibility,
            created_at: self.created_at,
            expires_at: self.expires_at,
        }
    }
}

/// 按 `schemaVersion` 分派到各自的严格结构；不做全字段并集。
fn parse_action_payload(raw: &Value) -> Result<AppAction, String> {
    let version = raw
        .get("schemaVersion")
        .and_then(Value::as_u64)
        .unwrap_or(1);
    match version {
        1 => serde_json::from_value::<AppAction>(raw.clone()).map_err(|error| error.to_string()),
        2 => serde_json::from_value::<AppActionV2>(raw.clone())
            .map(AppActionV2::into_action)
            .map_err(|error| error.to_string()),
        other => Err(format!("unsupported schemaVersion {other}")),
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ActionStatus {
    Accepted,
    Completed,
    Rejected,
    NeedsUser,
    Expired,
    Failed,
}

impl ActionStatus {
    fn as_str(&self) -> &'static str {
        match self {
            Self::Accepted => "accepted",
            Self::Completed => "completed",
            Self::Rejected => "rejected",
            Self::NeedsUser => "needs_user",
            Self::Expired => "expired",
            Self::Failed => "failed",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReceiptCode {
    Ok,
    PolicyDenied,
    InvalidArgs,
    StaleContext,
    DirtyDocument,
    NotFound,
    UserConfirmationRequired,
    Timeout,
    InternalError,
    /// 以下错误码只会在 v2 动作或协议入口上出现。v1 动作继续返回上面九种，
    /// 避免新增枚举破坏已部署的严格解析客户端。
    Unsupported,
    NotReady,
    RevisionConflict,
    Busy,
    UserInterrupted,
    PartialFailure,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AppActionReceipt {
    pub action_id: String,
    pub status: ActionStatus,
    pub code: ReceiptCode,
    pub summary: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<Map<String, Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub executed_at: Option<String>,
    pub audit_event_id: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppStateSnapshot {
    pub schema_version: u8,
    pub captured_at: String,
    pub active_project: ActiveProjectSnapshot,
    pub runtime: RuntimeSnapshot,
    pub ui: UiSnapshot,
    pub supported_actions: Vec<&'static str>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ActiveProjectSnapshot {
    pub id: String,
    pub title: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeSnapshot {
    pub host_online: bool,
    pub sidecar_online: bool,
}

/// UI details remain unknown until the React bridge starts reporting state.
/// Optional fields avoid manufacturing a false current view or dirty state.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UiSnapshot {
    pub bridge_connected: bool,
    pub view: Option<String>,
    pub current_file: Option<String>,
    #[serde(default)]
    pub workspace_project_id: Option<String>,
    pub pending_unsaved_decision: Option<bool>,
    pub settings_tab: Option<String>,
    /// 项目页当前选中的项目。与 workspace_project_id 是两个状态：后者是工作区
    /// 文件树的根，前者是项目页在看哪个项目，侧栏切换只动后者之外的那个。
    #[serde(default)]
    pub active_project_id: Option<String>,
    /// 项目页当前标签（requirements / tasks / materials / whiteboards / devlog）。
    #[serde(default)]
    pub active_project_tab: Option<String>,
    /// Gallery 当前分区（resources / knowledge / databases）。
    #[serde(default)]
    pub gallery_section: Option<String>,
}

impl Default for UiSnapshot {
    fn default() -> Self {
        Self {
            bridge_connected: false,
            view: None,
            current_file: None,
            workspace_project_id: None,
            pending_unsaved_decision: None,
            settings_tab: None,
            active_project_id: None,
            active_project_tab: None,
            gallery_section: None,
        }
    }
}

/// 快照里每个 Provider 只展示一个"当前"模型的配置：优先当前激活模型，
/// 其次最近使用且仍有保存的模型，最后按模型 ID 稳定取第一个。
///
/// profile 现在按 `(provider, model)` 存，一个 Provider 下可能有多个模型；
/// 快照是给自诊断/Agent 读的概览，不需要把整张表原样铺平。
fn current_model_profile<'a>(
    config: &'a trilobite_runtime::AppConfig,
    provider: &str,
    per_model: &'a HashMap<String, trilobite_runtime::config::LlmProfile>,
) -> Option<&'a trilobite_runtime::config::LlmProfile> {
    if provider == config.llm.provider {
        if let Some(profile) = per_model.get(&config.llm.model) {
            return Some(profile);
        }
    }
    if let Some(profile) = config
        .llm_model_history
        .get(provider)
        .and_then(|models| models.iter().find_map(|model| per_model.get(model)))
    {
        return Some(profile);
    }
    per_model
        .iter()
        .min_by(|a, b| a.0.cmp(b.0))
        .map(|(_, profile)| profile)
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LlmProfileSnapshot {
    pub model: String,
    pub base_url: Option<String>,
    pub reasoning_effort: String,
    pub max_output_tokens: Option<u32>,
    pub temperature: Option<f32>,
    pub context_window_tokens: Option<u32>,
    pub api_key_configured: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LlmConfigSnapshot {
    pub active_provider: String,
    pub active_model: String,
    pub base_url: Option<String>,
    pub api_key_configured: bool,
    pub reasoning_effort: String,
    pub profiles: HashMap<String, LlmProfileSnapshot>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct GitConfigSnapshot {
    pub remote: String,
    pub branch: String,
    pub commit_message_template: String,
    pub ssh_key_configured: bool,
    pub is_git_repo: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SearchConfigSnapshot {
    pub primary_engine: String,
    pub google_cse_id_configured: bool,
    pub duckduckgo_available: bool,
    pub providers_configured: HashMap<String, bool>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EnvironmentConfigSnapshot {
    pub workspace_path: String,
    pub app_data_dir: String,
    pub project_id: String,
    pub language: String,
    pub theme: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct VisionConfigSnapshot {
    pub enabled: bool,
    pub provider: String,
    pub model: String,
    pub base_url: Option<String>,
    pub api_key_configured: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ImageGenConfigSnapshot {
    pub provider: String,
    pub model: String,
    pub size: String,
    pub quality: String,
    pub api_key_configured: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FeaturesConfigSnapshot {
    pub science_enabled: bool,
    pub solvers_enabled: bool,
    pub max_tool_rounds: u32,
    pub reflection_before_save: bool,
    pub vision: VisionConfigSnapshot,
    pub image_generation: ImageGenConfigSnapshot,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppConfigSnapshot {
    pub schema_version: u8,
    pub captured_at: String,
    pub llm: LlmConfigSnapshot,
    pub git: GitConfigSnapshot,
    pub search: SearchConfigSnapshot,
    pub environment: EnvironmentConfigSnapshot,
    pub features: FeaturesConfigSnapshot,
}

/// UI 登记的协议能力。未登记视为"只支持 v1"，Host 据此在分发前阻断 v2。
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct UiCapabilities {
    #[serde(default)]
    pub supported_schema_versions: Vec<u8>,
    #[serde(default)]
    pub supported_actions: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ui_instance_id: Option<String>,
}

impl Default for UiCapabilities {
    fn default() -> Self {
        Self {
            supported_schema_versions: vec![1],
            supported_actions: Vec::new(),
            ui_instance_id: None,
        }
    }
}

impl UiCapabilities {
    fn supports(&self, version: u8) -> bool {
        self.supported_schema_versions.contains(&version)
    }
}

#[derive(Clone)]
pub struct AppControlStore {
    connection: Arc<Mutex<Connection>>,
    ui: Arc<Mutex<UiSnapshot>>,
    ui_caps: Arc<Mutex<UiCapabilities>>,
}

impl AppControlStore {
    pub fn open(connection: Connection) -> Result<Self, String> {
        connection
            .execute_batch(
                "CREATE TABLE IF NOT EXISTS app_actions (
                    id TEXT PRIMARY KEY,
                    schema_version INTEGER NOT NULL,
                    action_type TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    visibility TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    status TEXT NOT NULL,
                    receipt_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                 );
                 CREATE INDEX IF NOT EXISTS idx_app_actions_status
                    ON app_actions(status, updated_at);",
            )
            .map_err(|error| format!("initialize app action store: {error}"))?;
        Ok(Self {
            connection: Arc::new(Mutex::new(connection)),
            ui: Arc::new(Mutex::new(UiSnapshot::default())),
            ui_caps: Arc::new(Mutex::new(UiCapabilities::default())),
        })
    }

    pub fn set_ui(&self, snapshot: UiSnapshot) -> Result<(), String> {
        *self.ui.lock().map_err(|error| error.to_string())? = snapshot;
        Ok(())
    }

    pub fn ui_snapshot(&self) -> Result<UiSnapshot, String> {
        Ok(self.ui.lock().map_err(|error| error.to_string())?.clone())
    }

    /// UI 启动时登记"能解析什么"，这不是授权——权限仍由 Host 的动作表决定。
    pub fn register_ui(&self, caps: UiCapabilities) -> Result<UiCapabilities, String> {
        let mut next = caps;
        next.supported_schema_versions.sort_unstable();
        next.supported_schema_versions.dedup();
        // v1 是所有 UI 的底线能力，不允许登记成"不支持 v1"。
        if !next.supported_schema_versions.contains(&1) {
            next.supported_schema_versions.push(1);
            next.supported_schema_versions.sort_unstable();
        }
        *self.ui_caps.lock().map_err(|error| error.to_string())? = next.clone();
        Ok(next)
    }

    pub fn ui_capabilities(&self) -> Result<UiCapabilities, String> {
        Ok(self
            .ui_caps
            .lock()
            .map_err(|error| error.to_string())?
            .clone())
    }

    /// 返回原始请求 JSON（v1 或 v2 形状），由接收方按 `schemaVersion` 自行解析。
    /// 存原始形状而不是投影后的 v1 形状，前端才能读到 v2 的 target/preconditions。
    pub fn list_pending(&self) -> Result<Vec<Value>, String> {
        let connection = self.connection.lock().map_err(|error| error.to_string())?;
        let mut statement = connection
            .prepare(
                "SELECT request_json FROM app_actions
                 WHERE status='accepted'
                 ORDER BY created_at ASC",
            )
            .map_err(|error| error.to_string())?;
        let rows = statement
            .query_map([], |row| row.get::<_, String>(0))
            .map_err(|error| error.to_string())?;
        let mut actions = Vec::new();
        for raw in rows {
            let value = raw.map_err(|error| error.to_string())?;
            actions.push(serde_json::from_str(&value).map_err(|error| error.to_string())?);
        }
        Ok(actions)
    }

    /// v1 便捷入口：请求体由动作本身生成。测试与内部调用走这条。
    pub fn submit(&self, action: AppAction, now: DateTime<Utc>) -> Result<AppActionReceipt, String> {
        let raw = serde_json::to_value(&action).unwrap_or(Value::Null);
        self.submit_with_payload(action, raw, now)
    }

    /// 带原始请求体的入口：v2 的 target/preconditions 只能从这里保留下来。
    pub fn submit_with_payload(
        &self,
        action: AppAction,
        raw: Value,
        now: DateTime<Utc>,
    ) -> Result<AppActionReceipt, String> {
        // 分发前阻断：UI 没登记支持该版本就不让它进入可执行队列，
        // 否则旧界面会把看不懂的动作当成"点了没反应"。
        if action.schema_version >= 2 && !self.ui_capabilities()?.supports(action.schema_version) {
            return Ok(receipt(
                action.id.clone(),
                ActionStatus::Rejected,
                ReceiptCode::Unsupported,
                "当前界面尚未登记支持该协议版本，动作未分发",
                Some(now),
            ));
        }
        if let Some(existing) = self.find_by_idempotency_key(&action.idempotency_key)? {
            if same_idempotent_operation(&existing.0, &action) {
                return Ok(existing.1);
            }
            return Ok(receipt(
                existing.0.id,
                ActionStatus::Rejected,
                ReceiptCode::InvalidArgs,
                "idempotency key was already used for a different action",
                Some(now),
            ));
        }

        let (risk, next_receipt) = match validate_action(&action, now) {
            Ok(descriptor) => (
                descriptor.risk,
                receipt(
                    action.id.clone(),
                    ActionStatus::Accepted,
                    ReceiptCode::Ok,
                    "action accepted and awaiting UI acknowledgement",
                    None,
                ),
            ),
            Err(rejection) => (ActionRisk::L3, rejection),
        };
        self.insert(&action, &raw, risk, &next_receipt, now)?;
        Ok(next_receipt)
    }

    pub fn get(&self, action_id: &str) -> Result<Option<AppActionReceipt>, String> {
        let connection = self.connection.lock().map_err(|error| error.to_string())?;
        let raw: Option<String> = connection
            .query_row(
                "SELECT receipt_json FROM app_actions WHERE id=?1",
                params![action_id],
                |row| row.get(0),
            )
            .optional()
            .map_err(|error| error.to_string())?;
        raw.map(|value| serde_json::from_str(&value).map_err(|error| error.to_string()))
            .transpose()
    }

    /// Reserved for the trusted React bridge. The public Sidecar action API
    /// cannot call this transition directly.
    pub fn acknowledge(
        &self,
        action_id: &str,
        status: ActionStatus,
        code: ReceiptCode,
        summary: impl Into<String>,
        result: Option<Map<String, Value>>,
        now: DateTime<Utc>,
    ) -> Result<Option<AppActionReceipt>, String> {
        if status == ActionStatus::Accepted {
            return Err("acknowledgement must be terminal".to_string());
        }
        let Some(current) = self.get(action_id)? else {
            return Ok(None);
        };
        if current.status != ActionStatus::Accepted {
            return Ok(Some(current));
        }
        let mut next = receipt(action_id.to_string(), status, code, summary, Some(now));
        next.audit_event_id = current.audit_event_id;
        next.result = result;
        let raw = serde_json::to_string(&next).map_err(|error| error.to_string())?;
        let connection = self.connection.lock().map_err(|error| error.to_string())?;
        connection
            .execute(
                "UPDATE app_actions SET status=?1, receipt_json=?2, updated_at=?3
                 WHERE id=?4 AND status='accepted'",
                params![next.status.as_str(), raw, iso(now), action_id],
            )
            .map_err(|error| error.to_string())?;
        Ok(Some(next))
    }

    fn find_by_idempotency_key(
        &self,
        key: &str,
    ) -> Result<Option<(AppAction, AppActionReceipt)>, String> {
        let connection = self.connection.lock().map_err(|error| error.to_string())?;
        let raw: Option<(String, String)> = connection
            .query_row(
                "SELECT request_json, receipt_json FROM app_actions WHERE idempotency_key=?1",
                params![key],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()
            .map_err(|error| error.to_string())?;
        raw.map(|(request, receipt)| {
            let value: Value =
                serde_json::from_str(&request).map_err(|error| error.to_string())?;
            Ok((
                parse_action_payload(&value)?,
                serde_json::from_str(&receipt).map_err(|error| error.to_string())?,
            ))
        })
        .transpose()
    }

    fn insert(
        &self,
        action: &AppAction,
        raw: &Value,
        risk: ActionRisk,
        next_receipt: &AppActionReceipt,
        now: DateTime<Utc>,
    ) -> Result<(), String> {
        // 存原始请求形状（保留 v2 的 target/preconditions），不是投影后的 v1 形状。
        let request_json = serde_json::to_string(raw).map_err(|error| error.to_string())?;
        let receipt_json =
            serde_json::to_string(next_receipt).map_err(|error| error.to_string())?;
        let connection = self.connection.lock().map_err(|error| error.to_string())?;
        connection
            .execute(
                "INSERT INTO app_actions (
                    id, schema_version, action_type, request_json, origin,
                    idempotency_key, visibility, risk_level, status,
                    receipt_json, created_at, expires_at, updated_at
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13)",
                params![
                    action.id,
                    action.schema_version,
                    action.action_type,
                    request_json,
                    enum_json(&action.origin)?,
                    action.idempotency_key,
                    enum_json(&action.visibility)?,
                    format!("{:?}", risk),
                    next_receipt.status.as_str(),
                    receipt_json,
                    action.created_at,
                    action.expires_at,
                    iso(now),
                ],
            )
            .map_err(|error| error.to_string())?;
        Ok(())
    }
}

pub async fn state_snapshot(
    State(host): State<HostState>,
) -> Result<Json<AppStateSnapshot>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let vault = state
        .vault
        .lock()
        .map_err(|error| internal_error(error.to_string()))?;
    let sidecar_online = state.runtime.sidecar_online();
    let ui = host
        .app_control
        .ui_snapshot()
        .map_err(internal_error)?;
    Ok(Json(AppStateSnapshot {
        schema_version: SCHEMA_VERSION,
        captured_at: iso(Utc::now()),
        active_project: ActiveProjectSnapshot {
            id: vault.id.clone(),
            title: vault.name.clone(),
        },
        runtime: RuntimeSnapshot {
            host_online: true,
            sidecar_online,
        },
        ui,
        supported_actions: action_names(),
    }))
}

pub async fn app_config_snapshot(
    State(host): State<HostState>,
) -> Result<Json<AppConfigSnapshot>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let config = state
        .config
        .read()
        .map_err(|error| internal_error(error.to_string()))?
        .clone();
    let vault = state
        .vault
        .lock()
        .map_err(|error| internal_error(error.to_string()))?;
    let workspace_path = vault.root.clone();
    let is_git_repo = workspace_path.join(".git").exists();
    let app_data_dir = state.app_data_dir.to_string_lossy().to_string();
    let project_id = vault.id.clone();

    let active_provider = config.llm.provider.clone();
    let active_key_configured = config.api_key_providers.contains(&active_provider);

    let active_profile = config.llm_profile(&active_provider, &config.llm.model);
    let reasoning_effort = active_profile
        .map(|p| p.reasoning_effort.clone())
        .unwrap_or_else(trilobite_runtime::config::default_reasoning_effort);

    let mut profiles = HashMap::new();
    for (name, per_model) in &config.llm_profiles {
        let Some(p) = current_model_profile(&config, name, per_model) else {
            continue;
        };
        profiles.insert(
            name.clone(),
            LlmProfileSnapshot {
                model: p.model.clone(),
                base_url: p.base_url.clone(),
                reasoning_effort: p.reasoning_effort.clone(),
                max_output_tokens: p.max_output_tokens,
                temperature: p.temperature,
                context_window_tokens: p.context_window_tokens,
                api_key_configured: config.api_key_providers.contains(name),
            },
        );
    }

    let mut search_providers = HashMap::new();
    for sp in [
        "tavily",
        "serper",
        "google",
        "bing",
        "github",
        "openalex",
        "semantic_scholar",
    ] {
        search_providers.insert(sp.to_string(), config.api_key_providers.contains(sp));
    }

    let vision_key_configured = config.api_key_providers.contains(&config.vision.provider);
    let image_key_configured = config.api_key_providers.contains(&config.image_generation.provider);

    Ok(Json(AppConfigSnapshot {
        schema_version: SCHEMA_VERSION,
        captured_at: iso(Utc::now()),
        llm: LlmConfigSnapshot {
            active_provider: active_provider.clone(),
            active_model: config.llm.model.clone(),
            base_url: config.llm.base_url.clone(),
            api_key_configured: active_key_configured,
            reasoning_effort,
            profiles,
        },
        git: GitConfigSnapshot {
            remote: config.git.remote.clone(),
            branch: config.git.branch.clone(),
            commit_message_template: config.git.commit_message_template.clone(),
            ssh_key_configured: config.git.ssh_key_path.is_some(),
            is_git_repo,
        },
        search: SearchConfigSnapshot {
            primary_engine: config.search.engine.clone(),
            google_cse_id_configured: !config.search.google_cse_id.is_empty(),
            duckduckgo_available: true,
            providers_configured: search_providers,
        },
        environment: EnvironmentConfigSnapshot {
            workspace_path: workspace_path.to_string_lossy().to_string(),
            app_data_dir,
            project_id,
            language: config.language.clone(),
            theme: config.theme.clone(),
        },
        features: FeaturesConfigSnapshot {
            science_enabled: config.science_enabled,
            solvers_enabled: config.solvers_enabled,
            max_tool_rounds: config.max_tool_rounds,
            reflection_before_save: config.reflection_before_save,
            vision: VisionConfigSnapshot {
                enabled: config.vision.enabled,
                provider: config.vision.provider.clone(),
                model: config.vision.model.clone(),
                base_url: config.vision.base_url.clone(),
                api_key_configured: vision_key_configured,
            },
            image_generation: ImageGenConfigSnapshot {
                provider: config.image_generation.provider.clone(),
                model: config.image_generation.model.clone(),
                size: config.image_generation.size.clone(),
                quality: config.image_generation.quality.clone(),
                api_key_configured: image_key_configured,
            },
        },
    }))
}

pub async fn submit_action(
    State(host): State<HostState>,
    Json(raw): Json<Value>,
) -> Result<(StatusCode, Json<AppActionReceipt>), (StatusCode, String)> {
    let action = match parse_action_payload(&raw) {
        Ok(action) => action,
        Err(error) => {
            // 认得出 actionId 就回结构化拒绝，让调用方知道"没执行"而不是网络出错。
            let candidate = raw
                .get("id")
                .and_then(Value::as_str)
                .filter(|id| Uuid::parse_str(id).is_ok());
            return match candidate {
                Some(id) => Ok((
                    StatusCode::BAD_REQUEST,
                    Json(receipt(
                        id.to_string(),
                        ActionStatus::Rejected,
                        ReceiptCode::InvalidArgs,
                        format!("动作报文不符合已登记的协议版本：{error}"),
                        Some(Utc::now()),
                    )),
                )),
                None => Err((
                    StatusCode::BAD_REQUEST,
                    format!("invalid action payload: {error}"),
                )),
            };
        }
    };
    let dispatched = raw.clone();
    let receipt = host
        .app_control
        .submit_with_payload(action, raw, Utc::now())
        .map_err(internal_error)?;
    if receipt.status == ActionStatus::Accepted {
        let _ = host.app.emit("tlb:app-action", dispatched);
    }
    let status = match receipt.status {
        ActionStatus::Accepted => StatusCode::ACCEPTED,
        ActionStatus::Expired | ActionStatus::Rejected => StatusCode::BAD_REQUEST,
        _ => StatusCode::OK,
    };
    Ok((status, Json(receipt)))
}

pub async fn get_action(
    State(host): State<HostState>,
    AxumPath(action_id): AxumPath<String>,
) -> Result<Json<AppActionReceipt>, (StatusCode, String)> {
    host.app_control
        .get(&action_id)
        .map_err(internal_error)?
        .map(Json)
        .ok_or((StatusCode::NOT_FOUND, "action not found".to_string()))
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProtocolCapabilities {
    pub schema_version: u8,
    pub supported_schema_versions: Vec<u8>,
    pub actions: Vec<&'static str>,
    pub ui: UiCapabilities,
}

/// 独立的协议能力入口：旧界面不必把新字段塞进自己会严格拒绝的状态快照。
pub async fn protocol_capabilities(
    State(host): State<HostState>,
) -> Result<Json<ProtocolCapabilities>, (StatusCode, String)> {
    Ok(Json(ProtocolCapabilities {
        schema_version: PROTOCOL_SCHEMA_VERSION,
        supported_schema_versions: vec![1, 2],
        actions: action_names(),
        ui: host
            .app_control
            .ui_capabilities()
            .map_err(internal_error)?,
    }))
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AckAppActionInput {
    action_id: String,
    status: ActionStatus,
    code: ReceiptCode,
    summary: String,
    result: Option<Map<String, Value>>,
}

#[tauri::command]
pub fn ack_app_action(
    state: TauriState<'_, AppState>,
    input: AckAppActionInput,
) -> Result<AppActionReceipt, String> {
    state
        .app_control
        .acknowledge(
            &input.action_id,
            input.status,
            input.code,
            input.summary,
            input.result,
            Utc::now(),
        )?
        .ok_or_else(|| "action not found".to_string())
}

/// 返回原始请求 JSON，由前端按 `schemaVersion` 自行解析（v1/v2 双严格结构）。
#[tauri::command]
pub fn list_pending_app_actions(state: TauriState<'_, AppState>) -> Result<Vec<Value>, String> {
    state.app_control.list_pending()
}

/// UI 启动时登记协议能力；未登记时 Host 只向它分发 v1。
#[tauri::command]
pub fn register_app_ui_capabilities(
    state: TauriState<'_, AppState>,
    capabilities: UiCapabilities,
) -> Result<UiCapabilities, String> {
    state.app_control.register_ui(capabilities)
}

#[tauri::command]
pub fn report_app_ui_state(
    state: TauriState<'_, AppState>,
    snapshot: UiSnapshot,
) -> Result<(), String> {
    let mut next = snapshot;
    next.bridge_connected = true;
    state.app_control.set_ui(next)
}

fn validate_action(
    action: &AppAction,
    now: DateTime<Utc>,
) -> Result<ActionDescriptor, AppActionReceipt> {
    let reject = |code, summary| {
        receipt(
            action.id.clone(),
            ActionStatus::Rejected,
            code,
            summary,
            Some(now),
        )
    };
    if !matches!(action.schema_version, 1 | 2) || Uuid::parse_str(&action.id).is_err() {
        return Err(reject(
            ReceiptCode::InvalidArgs,
            "invalid schema version or action id",
        ));
    }
    if action.reason.trim().is_empty()
        || action.reason.chars().count() > 500
        || action.idempotency_key.trim().is_empty()
        || action.idempotency_key.chars().count() > 200
    {
        return Err(reject(
            ReceiptCode::InvalidArgs,
            "reason or idempotency key is invalid",
        ));
    }
    if action.origin != AppActionOrigin::UserDelegated {
        return Err(reject(
            ReceiptCode::PolicyDenied,
            "only user-delegated actions are enabled in this phase",
        ));
    }
    let created_at = parse_time(&action.created_at)
        .map_err(|_| reject(ReceiptCode::InvalidArgs, "createdAt is not RFC 3339"))?;
    let expires_at = parse_time(&action.expires_at)
        .map_err(|_| reject(ReceiptCode::InvalidArgs, "expiresAt is not RFC 3339"))?;
    if expires_at <= now {
        return Err(receipt(
            action.id.clone(),
            ActionStatus::Expired,
            ReceiptCode::Timeout,
            "action expired before it reached the Host",
            Some(now),
        ));
    }
    if expires_at <= created_at
        || expires_at - created_at > Duration::minutes(MAX_ACTION_TTL_MINUTES)
        || created_at > now + Duration::seconds(30)
        || expires_at > now + Duration::minutes(MAX_ACTION_TTL_MINUTES)
    {
        return Err(reject(
            ReceiptCode::InvalidArgs,
            "action TTL is invalid or too long",
        ));
    }
    let Some(descriptor) = descriptor(&action.action_type) else {
        return Err(reject(
            ReceiptCode::PolicyDenied,
            "action type is not registered",
        ));
    };
    if action.action_type == "voice.speak_text"
        && (action.run_id.as_deref().unwrap_or("").is_empty()
            || action.session_id.as_deref().unwrap_or("").is_empty()
            || action.visibility != VisibilityPolicy::Foreground)
    {
        return Err(reject(ReceiptCode::InvalidArgs, "speech requires a foreground run and conversation"));
    }
    (descriptor.validate_args)(&action.args)
        .map_err(|summary| reject(ReceiptCode::InvalidArgs, summary))?;
    Ok(descriptor)
}

/// 动作描述的唯一真源：`descriptor` 与 `supported_actions` 都从这里投影，
/// 不再维护第二份手写动作表（设计 12 节）。
/// 日程提醒播报：不要求前台对话（提醒恰恰发生在用户不在场时），
/// 但来源必须限定为日程，避免任意后台任务突然发声。
fn validate_announce(args: &Map<String, Value>) -> Result<(), &'static str> {
    let text = args.get("text").and_then(Value::as_str).unwrap_or("");
    if text.trim().is_empty() || text.chars().count() > 200 {
        return Err("announce text is empty or too long");
    }
    let source = args.get("source").and_then(Value::as_str).unwrap_or("");
    if !source.starts_with("schedule:") {
        return Err("announce is limited to schedule reminders");
    }
    Ok(())
}

const ACTION_TABLE: &[(&str, fn(&Map<String, Value>) -> Result<(), &'static str>)] = &[
    ("navigation.open_view", validate_open_view),
    ("navigation.open_target", validate_open_target),
    ("workspace.open_file", validate_open_file),
    ("document.control", validate_document_control),
    ("agent.control", validate_agent_control),
    ("agent.submit", validate_agent_submit),
    ("settings.open_tab", validate_settings_tab),
    ("settings.read", validate_settings_read),
    ("settings.stage", validate_settings_stage),
    ("settings.commit", validate_settings_commit),
    ("settings.discard", validate_settings_discard),
    ("settings.activate", validate_settings_activate),
    ("voice.speak_text", validate_speech),
    ("voice.announce", validate_announce),
];

fn descriptor(name: &str) -> Option<ActionDescriptor> {
    ACTION_TABLE
        .iter()
        .find(|(registered, _)| *registered == name)
        .map(|(_, validate_args)| ActionDescriptor {
            risk: ActionRisk::L0,
            validate_args: *validate_args,
        })
}

fn action_names() -> Vec<&'static str> {
    ACTION_TABLE.iter().map(|(name, _)| *name).collect()
}

fn validate_speech(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["text", "tone", "utteranceHash"])?;
    if let Some(hash) = args.get("utteranceHash") {
        match hash.as_str() {
            Some(value) if value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit()) => {}
            _ => return Err("speech utterance hash must be a SHA-256 hex digest"),
        }
    }
    match args.get("text").and_then(Value::as_str) {
        Some(text) if !text.trim().is_empty() && text.chars().count() <= 120 => {}
        _ => return Err("speech text must contain 1 to 120 characters"),
    }
    match args.get("tone").and_then(Value::as_str) {
        Some("自然" | "疑问" | "惊喜" | "轻松" | "认真") => Ok(()),
        _ => Err("speech tone is not registered"),
    }
}

/// 文档翻页与放映。这两个能力原先只能靠桌面自动化触达，因此也最容易被绕过；
/// 校验只拦明显非法输入，真正的到页确认由界面回执承担。
fn validate_agent_control(args: &Map<String, Value>) -> Result<(), &'static str> {
    for key in args.keys() {
        if !matches!(
            key.as_str(),
            "action"
                | "conversation_id"
                | "provider"
                | "model"
                | "effort"
                | "path"
                | "text"
                | "expected_revision"
        ) {
            return Err(
                "agent.control accepts only action, conversation_id, provider, model, effort, path, text and expected_revision",
            );
        }
    }

    let action = match args.get("action").and_then(Value::as_str) {
        Some(action) => action,
        None => return Err("action is required"),
    };
    if ![
        "select_conversation",
        "set_model",
        "set_effort",
        "inherit_global",
        "add_attachment",
        "remove_attachment",
        "append_text",
        "replace_text",
    ]
    .contains(&action)
    {
        return Err("agent action is not registered");
    }

    // 空串不是"未提供"：界面侧若拿到空 conversation_id 会去查一个不可能存在的会话，
    // 报错信息就会变成找不到会话，掩盖真正的参数问题。
    // text 例外：清空草稿是合法意图，空串在这里有意义，交给界面侧判断。
    for key in [
        "conversation_id",
        "provider",
        "model",
        "effort",
        "path",
        "expected_revision",
    ] {
        if let Some(value) = args.get(key) {
            match value.as_str() {
                Some(text) if !text.trim().is_empty() => {}
                _ => return Err("agent.control arguments must be non-empty strings"),
            }
        }
    }

    match action {
        "select_conversation" if args.get("conversation_id").is_none() => {
            Err("select_conversation requires conversation_id")
        }
        "set_model" if args.get("provider").is_none() || args.get("model").is_none() => {
            Err("set_model requires provider and model")
        }
        "set_effort" if args.get("effort").is_none() => Err("set_effort requires effort"),
        "add_attachment" | "remove_attachment" if args.get("path").is_none() => {
            Err("attachment actions require path")
        }
        "append_text"
            if args
                .get("text")
                .and_then(Value::as_str)
                .map_or(true, |text| text.trim().is_empty()) =>
        {
            Err("append_text requires non-empty text")
        }
        // 替换必须带 revision：没有它就等于允许覆盖用户刚输入的内容。
        "replace_text" if args.get("expected_revision").is_none() => {
            Err("replace_text requires expected_revision")
        }
        "replace_text" if args.get("text").and_then(Value::as_str).is_none() => {
            Err("replace_text requires text")
        }
        _ => Ok(()),
    }
}

/// 提交流程动作：把一句话交给某个会话。
///
/// 与 `agent.control` 分开是刻意的：控制类动作只改界面状态，这条会**真的发起一轮 run**，
/// 权限与审计粒度不同。这里也刻意不提供 `wait` / `watch` 参数——
/// 调用方若等这一轮的终态，就会和自己正在跑的这轮互相等待。
fn validate_agent_submit(args: &Map<String, Value>) -> Result<(), &'static str> {
    for key in args.keys() {
        if !matches!(key.as_str(), "text" | "conversation_id") {
            return Err("agent.submit accepts only text and conversation_id");
        }
    }

    let text = match args.get("text").and_then(Value::as_str) {
        Some(text) if !text.trim().is_empty() => text,
        _ => return Err("agent.submit requires non-empty text"),
    };
    // 上限不是防大文件（附件走 add_attachment），是防一次动作把整段会话灌进去。
    if text.chars().count() > 32_000 {
        return Err("agent.submit text is too long (max 32000 chars)");
    }

    if let Some(value) = args.get("conversation_id") {
        match value.as_str() {
            Some(id) if !id.trim().is_empty() => {}
            _ => return Err("conversation_id must be a non-empty string"),
        }
    }

    Ok(())
}

fn validate_document_control(args: &Map<String, Value>) -> Result<(), &'static str> {
    for key in args.keys() {
        if !matches!(key.as_str(), "action" | "page" | "include_text") {
            return Err("document.control accepts only action, page and include_text");
        }
    }
    let action = match args.get("action").and_then(Value::as_str) {
        Some(action) => action,
        None => return Err("action is required"),
    };
    let allowed = ["show_page", "present", "exit_present", "next", "prev"];
    if !allowed.contains(&action) {
        return Err("document action is not registered");
    }
    if let Some(value) = args.get("include_text") {
        if !value.is_boolean() {
            return Err("include_text must be a boolean");
        }
    }
    match args.get("page") {
        Some(value) => match value.as_u64() {
            Some(page) if page >= 1 => Ok(()),
            _ => Err("page must be a positive integer"),
        },
        None if action == "show_page" => Err("show_page requires page"),
        None => Ok(()),
    }
}

fn validate_open_view(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["view"])?;
    let allowed = [
        "workspace",
        "gallery",
        "projects",
        "schedule",
        "agent",
        "git",
        "settings",
        "inbox",
    ];
    match args.get("view").and_then(Value::as_str) {
        Some(view) if allowed.contains(&view) => Ok(()),
        _ => Err("view is not registered"),
    }
}

/// 顶层视图白名单，与前端 AppView 对齐。
const OPEN_TARGET_VIEWS: &[&str] = &[
    "workspace", "gallery", "projects", "schedule", "agent", "git", "settings", "inbox",
];
const OPEN_TARGET_PROJECT_TABS: &[&str] = &[
    "overview",
    "requirements",
    "tasks",
    "materials",
    "whiteboards",
    "dev_log",
];
const OPEN_TARGET_GALLERY_SECTIONS: &[&str] = &["resources", "knowledge", "databases"];

/// 「停在哪一页」的一次性描述：视图 + 可选的子状态。
///
/// 与 open_view 分开而不是加参数：open_view 的语义是切顶层视图，已经在用；
/// 子状态有归属约束（标签只属于项目页、分区只属于 Gallery），单独校验比
/// 放松既有动作的白名单更清楚。
fn validate_open_target(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["view", "projectId", "projectTab", "gallerySection"])?;
    let Some(view) = args.get("view").and_then(Value::as_str) else {
        return Err("view must be a registered view");
    };
    if !OPEN_TARGET_VIEWS.contains(&view) {
        return Err("view is not registered");
    }
    if let Some(project) = args.get("projectId") {
        if !project.is_string() {
            return Err("projectId must be a string");
        }
    }
    if let Some(tab) = args.get("projectTab") {
        let Some(tab) = tab.as_str() else {
            return Err("projectTab must be a string");
        };
        if !OPEN_TARGET_PROJECT_TABS.contains(&tab) {
            return Err("projectTab is not registered");
        }
        if view != "projects" {
            return Err("projectTab requires view=projects");
        }
    }
    if let Some(section) = args.get("gallerySection") {
        let Some(section) = section.as_str() else {
            return Err("gallerySection must be a string");
        };
        if !OPEN_TARGET_GALLERY_SECTIONS.contains(&section) {
            return Err("gallerySection is not registered");
        }
        if view != "gallery" {
            return Err("gallerySection requires view=gallery");
        }
    }
    Ok(())
}

fn validate_open_file(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["path", "line"])?;
    let Some(path) = args.get("path").and_then(Value::as_str) else {
        return Err("path must be a workspace-relative string");
    };
    if path.is_empty()
        || path.contains('\\')
        || path.contains(':')
        || Path::new(path).is_absolute()
        || Path::new(path)
            .components()
            .any(|part| !matches!(part, Component::Normal(_)))
    {
        return Err("path must stay inside the active workspace");
    }
    if let Some(line) = args.get("line") {
        if line.as_u64().is_none_or(|value| value == 0) {
            return Err("line must be a positive integer");
        }
    }
    Ok(())
}

/// 设置字段允许表：Host 独立校验，不依赖前端隐藏表单（设计 9.1）。
///
/// 首批只登记 appearance 与 llm_profile。未列出的 section 直接在 Host 拒绝，
/// 而不是放行到 UI 再由 UI 拒绝——那等于把权限判定交给被调用方。
const SETTINGS_FIELDS: &[(&str, &[&str])] = &[
    ("appearance", &["theme", "locale"]),
    (
        "llm_profile",
        &[
            "model",
            "reasoningEffort",
            "maxOutputTokens",
            "temperature",
            "contextWindowTokens",
        ],
    ),
];

fn settings_fields(section: &str) -> Option<&'static [&'static str]> {
    SETTINGS_FIELDS
        .iter()
        .find(|(name, _)| *name == section)
        .map(|(_, fields)| *fields)
}

fn settings_section(args: &Map<String, Value>) -> Result<&'static [&'static str], &'static str> {
    let section = args.get("section").and_then(Value::as_str).unwrap_or("");
    settings_fields(section).ok_or("unsupported settings section")
}

fn validate_settings_read(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["section"])?;
    settings_section(args)?;
    Ok(())
}

fn validate_settings_stage(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["section", "changes", "draftId"])?;
    let fields = settings_section(args)?;
    let changes = args
        .get("changes")
        .and_then(Value::as_object)
        .ok_or("changes must be an object")?;
    if changes.is_empty() {
        return Err("changes is empty");
    }
    for key in changes.keys() {
        if !fields.contains(&key.as_str()) {
            return Err("field is not registered for this section");
        }
    }
    if let Some(draft) = args.get("draftId") {
        if !draft.is_string() {
            return Err("draftId must be a string");
        }
    }
    Ok(())
}

fn validate_settings_commit(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["section", "draftId", "draftRevision"])?;
    settings_section(args)?;
    // draftId 必填：没有它就无法核对「提交的是不是当前草稿」。
    if !args.get("draftId").map(Value::is_string).unwrap_or(false) {
        return Err("draftId is required");
    }
    if let Some(revision) = args.get("draftRevision") {
        if revision.as_u64().is_none() {
            return Err("draftRevision must be a non-negative integer");
        }
    }
    Ok(())
}

fn validate_settings_discard(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["section", "draftId"])?;
    settings_section(args)?;
    if let Some(draft) = args.get("draftId") {
        if !draft.is_string() {
            return Err("draftId must be a string");
        }
    }
    Ok(())
}

/// 全局激活只对 LLM profile 有意义：主题与语言本来就是即时生效的。
fn validate_settings_activate(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["section"])?;
    settings_section(args)?;
    if args.get("section").and_then(Value::as_str).unwrap_or("") != "llm_profile" {
        return Err("only llm_profile supports activation");
    }
    Ok(())
}

fn validate_settings_tab(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["tab"])?;
    // 必须与 ui/src/components/SettingsPage.tsx 的 TABS 完全一致：
    // 名单里多一项会切到不存在的栏目（空白页），少一项则真实栏目切不过去。
    // 由 ui/src/lib/settingsTabContract.test.ts 交叉校验，不要在别处另存副本。
    let allowed = [
        "llm",
        "voice",
        "schedule",
        "runtime",
        "git",
        "search",
        "knowledge",
        "science",
        "solvers",
        "skills",
        "memory",
        "events",
        "archived",
        "tools",
        "mcp",
        "appearance",
        "about",
    ];
    match args.get("tab").and_then(Value::as_str) {
        Some(tab) if allowed.contains(&tab) => Ok(()),
        _ => Err("settings tab is not registered"),
    }
}

fn validate_exact_keys(args: &Map<String, Value>, allowed: &[&str]) -> Result<(), &'static str> {
    if args.keys().all(|key| allowed.contains(&key.as_str())) {
        Ok(())
    } else {
        Err("action contains unregistered arguments")
    }
}

fn same_idempotent_operation(left: &AppAction, right: &AppAction) -> bool {
    left.action_type == right.action_type
        && left.args == right.args
        && left.origin == right.origin
        && left.project_id == right.project_id
        && left.visibility == right.visibility
}

fn receipt(
    action_id: String,
    status: ActionStatus,
    code: ReceiptCode,
    summary: impl Into<String>,
    executed_at: Option<DateTime<Utc>>,
) -> AppActionReceipt {
    AppActionReceipt {
        action_id,
        status,
        code,
        summary: summary.into(),
        result: None,
        executed_at: executed_at.map(iso),
        audit_event_id: Uuid::new_v4().to_string(),
    }
}

fn iso(value: DateTime<Utc>) -> String {
    value.to_rfc3339_opts(SecondsFormat::Millis, true)
}

fn parse_time(value: &str) -> Result<DateTime<Utc>, chrono::ParseError> {
    DateTime::parse_from_rfc3339(value).map(|time| time.with_timezone(&Utc))
}

fn enum_json<T: Serialize>(value: &T) -> Result<String, String> {
    serde_json::to_value(value)
        .map_err(|error| error.to_string())?
        .as_str()
        .map(ToOwned::to_owned)
        .ok_or_else(|| "enum did not serialize as a string".to_string())
}

fn internal_error(message: String) -> (StatusCode, String) {
    (StatusCode::INTERNAL_SERVER_ERROR, message)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn store() -> AppControlStore {
        AppControlStore::open(Connection::open_in_memory().unwrap()).unwrap()
    }

    fn action(action_type: &str, args: Value, now: DateTime<Utc>) -> AppAction {
        AppAction {
            schema_version: 1,
            id: Uuid::new_v4().to_string(),
            action_type: action_type.to_string(),
            args: args.as_object().unwrap().clone(),
            origin: AppActionOrigin::UserDelegated,
            reason: "user asked to open this content".to_string(),
            session_id: Some("session-1".to_string()),
            run_id: None,
            parent_run_id: None,
            goal_id: None,
            project_id: Some("project-1".to_string()),
            idempotency_key: Uuid::new_v4().to_string(),
            visibility: VisibilityPolicy::Foreground,
            created_at: iso(now),
            expires_at: iso(now + Duration::minutes(2)),
        }
    }

    #[test]
    #[test]
    fn open_target_requires_matching_view() {
        let now = Utc::now();
        let store = store();

        // 标签只属于项目页：挂到 gallery 上必须拒，否则动作语义会漂。
        let candidate = action(
            "navigation.open_target",
            serde_json::json!({"view": "gallery", "projectTab": "tasks"}),
            now,
        );
        assert_eq!(
            store.submit(candidate, now).unwrap().code,
            ReceiptCode::InvalidArgs
        );

        // 合法形态：切到项目页的任务标签。
        let candidate = action(
            "navigation.open_target",
            serde_json::json!({"view": "projects", "projectId": "p1", "projectTab": "tasks"}),
            now,
        );
        assert_eq!(
            store.submit(candidate, now).unwrap().status,
            ActionStatus::Accepted
        );

        // 已登记视图但未登记分区。
        let candidate = action(
            "navigation.open_target",
            serde_json::json!({"view": "gallery", "gallerySection": "plugins"}),
            now,
        );
        assert_eq!(
            store.submit(candidate, now).unwrap().code,
            ReceiptCode::InvalidArgs
        );

        // inbox 此前漏在 open_view 白名单外，现应可打开。
        let candidate = action("navigation.open_view", serde_json::json!({"view": "inbox"}), now);
        assert_eq!(
            store.submit(candidate, now).unwrap().status,
            ActionStatus::Accepted
        );
    }

    #[test]
    fn rejects_unknown_and_sensitive_actions() {
        let now = Utc::now();
        // settings.read 已登记为首批设置读取，不再是「未登记动作」。它的边界改由
        // 分组与字段白名单守（见 rejects_unregistered_settings_sections_and_fields）。
        // 凭据读取与任意 Tauri 调用仍然没有 descriptor，一律 PolicyDenied。
        for action_type in ["credentials.export", "tauri.invoke"] {
            let candidate = action(action_type, serde_json::json!({}), now);
            let id = candidate.id.clone();
            let store = store();
            let receipt = store.submit(candidate, now).unwrap();
            assert_eq!(receipt.status, ActionStatus::Rejected);
            assert_eq!(receipt.code, ReceiptCode::PolicyDenied);
            assert_eq!(store.get(&id).unwrap(), Some(receipt));
        }
    }

    #[test]
    fn rejects_unregistered_settings_sections_and_fields() {
        let now = Utc::now();

        // 未登记分组：Host 直接拒绝，不放行到 UI 再拦——那等于把权限判定交给被调用方。
        let candidate = action(
            "settings.read",
            serde_json::json!({"section": "credentials"}),
            now,
        );
        assert_eq!(
            store().submit(candidate, now).unwrap().code,
            ReceiptCode::InvalidArgs
        );

        // 分组合法但字段未登记：同样拒绝。apiKey 即使写进 llm_profile 也不通。
        let candidate = action(
            "settings.stage",
            serde_json::json!({
                "section": "llm_profile",
                "changes": {"apiKey": "sk-should-not-pass"}
            }),
            now,
        );
        assert_eq!(
            store().submit(candidate, now).unwrap().code,
            ReceiptCode::InvalidArgs
        );

        // 合法形态正常入队。
        let candidate = action(
            "settings.stage",
            serde_json::json!({
                "section": "appearance",
                "changes": {"theme": "dark"}
            }),
            now,
        );
        assert_eq!(
            store().submit(candidate, now).unwrap().status,
            ActionStatus::Accepted
        );
    }

    #[test]
    fn speech_requires_run_validates_args_and_waits_for_playback_ack() {
        let now = Utc::now();
        let mut candidate = action("voice.speak_text", serde_json::json!({"text":"这里是工作区。","tone":"自然"}), now);
        assert_eq!(store().submit(candidate.clone(), now).unwrap().status, ActionStatus::Rejected);
        candidate.run_id = Some("user-run".into());
        let ledger = store();
        let accepted = ledger.submit(candidate.clone(), now).unwrap();
        assert_eq!(accepted.status, ActionStatus::Accepted);
        assert!(accepted.executed_at.is_none());
        assert_eq!(ledger.submit(candidate.clone(), now).unwrap(), accepted);
        let mut changed = candidate.clone();
        changed.args.insert("text".into(), Value::String("不能借重试换内容".into()));
        assert_eq!(ledger.submit(changed, now).unwrap().status, ActionStatus::Rejected);
        let played = ledger.acknowledge(&candidate.id, ActionStatus::Completed, ReceiptCode::Ok,
            "player ended", Some(serde_json::json!({"playback_completed":true}).as_object().unwrap().clone()), now).unwrap().unwrap();
        assert_eq!(ledger.submit(candidate.clone(), now).unwrap(), played);
        candidate.id = Uuid::new_v4().to_string();
        candidate.idempotency_key = Uuid::new_v4().to_string();
        candidate.args.insert("text".into(), Value::String("字".repeat(121)));
        assert_eq!(store().submit(candidate, now).unwrap().status, ActionStatus::Rejected);
    }

    #[test]
    fn speech_parts_commit_full_utterance_before_reusing_a_receipt() {
        let now = Utc::now();
        let mut candidate = action("voice.speak_text", serde_json::json!({
            "text":"相同的第一段", "tone":"自然", "utteranceHash":"a".repeat(64)
        }), now);
        candidate.run_id = Some("user-run".into());
        let ledger = store();
        assert_eq!(ledger.submit(candidate.clone(), now).unwrap().status, ActionStatus::Accepted);
        candidate.args.insert("utteranceHash".into(), Value::String("b".repeat(64)));
        assert_eq!(ledger.submit(candidate.clone(), now).unwrap().status, ActionStatus::Rejected);
        for invalid in [serde_json::json!("short"), serde_json::json!("z".repeat(64)), Value::Null] {
            candidate.args.insert("utteranceHash".into(), invalid);
            assert_eq!(store().submit(candidate.clone(), now).unwrap().status, ActionStatus::Rejected);
        }
    }

    #[test]
    fn request_cannot_supply_a_forged_risk_level() {
        let now = Utc::now();
        let candidate = action("settings.open_tab", serde_json::json!({"tab": "tools"}), now);
        let mut value = serde_json::to_value(candidate).unwrap();
        value["riskLevel"] = Value::String("L0".to_string());
        assert!(serde_json::from_value::<AppAction>(value).is_err());
    }

    #[test]
    fn expires_stale_requests_and_keeps_the_receipt_queryable() {
        let now = Utc::now();
        let mut candidate = action(
            "navigation.open_view",
            serde_json::json!({"view": "agent"}),
            now,
        );
        candidate.created_at = iso(now - Duration::minutes(3));
        candidate.expires_at = iso(now - Duration::minutes(1));
        let id = candidate.id.clone();
        let store = store();
        let receipt = store.submit(candidate, now).unwrap();
        assert_eq!(receipt.status, ActionStatus::Expired);
        assert_eq!(store.get(&id).unwrap(), Some(receipt));
    }

    #[test]
    fn accepted_is_not_completed_until_trusted_ack() {
        let now = Utc::now();
        let candidate = action(
            "settings.open_tab",
            serde_json::json!({"tab": "tools"}),
            now,
        );
        let id = candidate.id.clone();
        let store = store();
        let accepted = store.submit(candidate, now).unwrap();
        assert_eq!(accepted.status, ActionStatus::Accepted);
        assert!(accepted.executed_at.is_none());

        let completed = store
            .acknowledge(
                &id,
                ActionStatus::Completed,
                ReceiptCode::Ok,
                "settings tab opened",
                None,
                now + Duration::seconds(1),
            )
            .unwrap()
            .unwrap();
        assert_eq!(completed.status, ActionStatus::Completed);
        assert_eq!(store.get(&id).unwrap(), Some(completed));
    }

    #[test]
    fn duplicate_idempotency_key_returns_the_original_receipt() {
        let now = Utc::now();
        let first = action("settings.open_tab", serde_json::json!({"tab": "tools"}), now);
        let mut retry = first.clone();
        retry.id = Uuid::new_v4().to_string();
        let store = store();
        let original = store.submit(first, now).unwrap();
        let duplicate = store.submit(retry, now).unwrap();
        assert_eq!(duplicate, original);
    }

    #[test]
    fn rejects_workspace_escape_and_unregistered_arguments() {
        let now = Utc::now();
        let escape = action(
            "workspace.open_file",
            serde_json::json!({"path": "../secret", "riskLevel": "L0"}),
            now,
        );
        let receipt = store().submit(escape, now).unwrap();
        assert_eq!(receipt.status, ActionStatus::Rejected);
        assert_eq!(receipt.code, ReceiptCode::InvalidArgs);
    }

    #[test]
    fn snapshot_shape_has_no_secret_or_absolute_path_fields() {
        let snapshot = AppStateSnapshot {
            schema_version: 1,
            captured_at: iso(Utc::now()),
            active_project: ActiveProjectSnapshot {
                id: "project-1".to_string(),
                title: "Trilobite".to_string(),
            },
            runtime: RuntimeSnapshot {
                host_online: true,
                sidecar_online: true,
            },
            ui: UiSnapshot::default(),
            supported_actions: action_names(),
        };
        let raw = serde_json::to_string(&snapshot).unwrap().to_lowercase();
        for forbidden in [
            "token",
            "api_key",
            "apikey",
            "config_path",
            "notes_dir",
            "/users/",
        ] {
            assert!(!raw.contains(forbidden), "snapshot leaked {forbidden}");
        }
    }

    fn v2_payload(now: DateTime<Utc>) -> Value {
        serde_json::json!({
            "schemaVersion": 2,
            "id": Uuid::new_v4().to_string(),
            "actionType": "settings.open_tab",
            "args": {"tab": "tools"},
            "origin": "user_delegated",
            "reason": "user asked to open settings",
            "idempotencyKey": Uuid::new_v4().to_string(),
            "visibility": "foreground",
            "createdAt": iso(now),
            "expiresAt": iso(now + Duration::minutes(2)),
            "target": {"uiInstanceId": "ui-1"},
        })
    }

    #[test]
    fn agent_control_rejects_malformed_arguments() {
        let mut args = Map::new();
        assert!(validate_agent_control(&args).is_err(), "action is required");

        args.insert("action".into(), Value::String("send".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "send is not a registered action; this tool must never submit messages"
        );

        args.insert("action".into(), Value::String("select_conversation".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "conversation_id is required"
        );

        args.insert("conversation_id".into(), Value::String("   ".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "blank id must not be treated as provided"
        );

        args.insert("conversation_id".into(), Value::String("conv-1".into()));
        assert!(validate_agent_control(&args).is_ok());

        args.insert("action".into(), Value::String("set_model".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "set_model requires provider and model"
        );

        args.insert("provider".into(), Value::String("openai".into()));
        args.insert("model".into(), Value::String("gpt-4o".into()));
        assert!(validate_agent_control(&args).is_ok());

        args.insert("action".into(), Value::String("set_effort".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "set_effort requires effort"
        );

        args.insert("effort".into(), Value::String("high".into()));
        assert!(validate_agent_control(&args).is_ok());

        args.insert("action".into(), Value::String("add_attachment".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "attachment actions require path"
        );

        args.insert("path".into(), Value::String("docs/report.pdf".into()));
        assert!(validate_agent_control(&args).is_ok());

        args.insert("action".into(), Value::String("append_text".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "append_text requires non-empty text"
        );

        args.insert("text".into(), Value::String("   ".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "whitespace-only text is not an append"
        );

        args.insert("text".into(), Value::String("hello".into()));
        assert!(validate_agent_control(&args).is_ok());

        args.insert("action".into(), Value::String("replace_text".into()));
        assert!(
            validate_agent_control(&args).is_err(),
            "replace_text requires expected_revision"
        );

        args.insert("expected_revision".into(), Value::String("3:abc".into()));
        assert!(validate_agent_control(&args).is_ok());

        // 空 text 是合法的"清空草稿"，不能被当成没给。
        args.insert("text".into(), Value::String(String::new()));
        assert!(
            validate_agent_control(&args).is_ok(),
            "empty text is a legal clear"
        );

        args.insert("unexpected".into(), Value::from(1));
        assert!(
            validate_agent_control(&args).is_err(),
            "unknown keys are rejected rather than ignored"
        );
    }

    #[test]
    fn agent_submit_requires_bounded_text() {
        let mut args = Map::new();
        assert!(validate_agent_submit(&args).is_err(), "text is required");

        args.insert("text".into(), Value::String("   ".into()));
        assert!(validate_agent_submit(&args).is_err(), "blank text is not a message");

        args.insert("text".into(), Value::String("你好".into()));
        assert!(validate_agent_submit(&args).is_ok());

        args.insert("conversation_id".into(), Value::String("  ".into()));
        assert!(
            validate_agent_submit(&args).is_err(),
            "blank conversation_id is not 'unset'"
        );

        args.insert("conversation_id".into(), Value::String("conv-1".into()));
        assert!(validate_agent_submit(&args).is_ok());

        // wait / watch 这类必须报错而不是被忽略：等终态会和本轮互相阻塞。
        args.insert("wait".into(), Value::Bool(true));
        assert!(
            validate_agent_submit(&args).is_err(),
            "waiting for the new run is rejected, not silently ignored"
        );
        args.remove("wait");

        args.insert("text".into(), Value::String("x".repeat(32_001)));
        assert!(validate_agent_submit(&args).is_err(), "oversized text is rejected");
    }

    #[test]
    fn document_control_rejects_malformed_arguments() {
        let mut args = Map::new();
        assert!(
            validate_document_control(&args).is_err(),
            "action is required"
        );

        args.insert("action".into(), Value::String("slideshow".into()));
        assert!(
            validate_document_control(&args).is_err(),
            "unknown actions must not reach the UI"
        );

        args.insert("action".into(), Value::String("show_page".into()));
        assert!(
            validate_document_control(&args).is_err(),
            "show_page without page is meaningless"
        );

        args.insert("page".into(), Value::String("3".into()));
        assert!(
            validate_document_control(&args).is_err(),
            "page must be numeric"
        );

        args.insert("page".into(), Value::from(3));
        assert!(validate_document_control(&args).is_ok());

        args.insert("include_text".into(), Value::String("yes".into()));
        assert!(
            validate_document_control(&args).is_err(),
            "include_text must be a boolean"
        );
        args.insert("include_text".into(), Value::Bool(false));
        assert!(validate_document_control(&args).is_ok());

        args.insert("extra".into(), Value::from(1));
        assert!(
            validate_document_control(&args).is_err(),
            "unknown keys are rejected rather than ignored"
        );
    }

    #[test]
    fn v1_and_v2_are_parsed_as_separate_strict_shapes() {
        let now = Utc::now();
        let mut v1 = serde_json::to_value(action(
            "settings.open_tab",
            serde_json::json!({"tab": "tools"}),
            now,
        ))
        .unwrap();
        assert!(parse_action_payload(&v1).is_ok());
        v1["target"] = serde_json::json!({"uiInstanceId": "ui-1"});
        assert!(
            parse_action_payload(&v1).is_err(),
            "v1 must reject v2-only fields"
        );

        let mut v2 = v2_payload(now);
        assert!(parse_action_payload(&v2).is_ok());
        v2["projectId"] = serde_json::json!("legacy-vault");
        assert!(
            parse_action_payload(&v2).is_err(),
            "v2 must not accept a duplicate top-level projectId"
        );
    }

    #[test]
    fn v2_action_is_blocked_until_the_ui_registers_the_version() {
        let now = Utc::now();
        let raw = v2_payload(now);
        let store = store();
        let receipt = store
            .submit_with_payload(parse_action_payload(&raw).unwrap(), raw.clone(), now)
            .unwrap();
        assert_eq!(receipt.status, ActionStatus::Rejected);
        assert_eq!(receipt.code, ReceiptCode::Unsupported);

        store
            .register_ui(UiCapabilities {
                supported_schema_versions: vec![2],
                supported_actions: vec!["settings.open_tab".to_string()],
                ui_instance_id: Some("ui-1".to_string()),
            })
            .unwrap();
        let receipt = store
            .submit_with_payload(parse_action_payload(&raw).unwrap(), raw, now)
            .unwrap();
        assert_eq!(receipt.status, ActionStatus::Accepted);
    }

    #[test]
    fn pending_v2_action_keeps_its_target_for_the_bridge() {
        let now = Utc::now();
        let raw = v2_payload(now);
        let id = raw["id"].as_str().unwrap().to_string();
        let store = store();
        store
            .register_ui(UiCapabilities {
                supported_schema_versions: vec![1, 2],
                supported_actions: Vec::new(),
                ui_instance_id: Some("ui-1".to_string()),
            })
            .unwrap();
        store
            .submit_with_payload(parse_action_payload(&raw).unwrap(), raw, now)
            .unwrap();
        let pending = store.list_pending().unwrap();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0]["id"].as_str(), Some(id.as_str()));
        assert_eq!(pending[0]["target"]["uiInstanceId"], "ui-1");
        assert_eq!(pending[0]["schemaVersion"], 2);
    }

    #[test]
    fn pending_actions_are_listed_until_acked() {
        let now = Utc::now();
        let candidate = action("settings.open_tab", serde_json::json!({"tab": "tools"}), now);
        let id = candidate.id.clone();
        let store = store();
        store.submit(candidate, now).unwrap();
        let pending = store.list_pending().unwrap();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0]["id"].as_str(), Some(id.as_str()));
        store
            .acknowledge(
                &id,
                ActionStatus::Completed,
                ReceiptCode::Ok,
                "done",
                None,
                now,
            )
            .unwrap();
        assert!(store.list_pending().unwrap().is_empty());
    }

    #[test]
    fn ui_snapshot_can_be_reported_without_secrets() {
        let store = store();
        store
            .set_ui(UiSnapshot {
                bridge_connected: true,
                view: Some("settings".to_string()),
                current_file: Some("README.md".to_string()),
                workspace_project_id: Some("workspace-project".to_string()),
                pending_unsaved_decision: Some(false),
                settings_tab: Some("tools".to_string()),
                ..UiSnapshot::default()
            })
            .unwrap();
        let snapshot = store.ui_snapshot().unwrap();
        assert_eq!(snapshot.view.as_deref(), Some("settings"));
        assert_eq!(snapshot.settings_tab.as_deref(), Some("tools"));
        assert!(serde_json::to_string(&snapshot)
            .unwrap()
            .to_lowercase()
            .contains("readme.md"));
    }

    #[test]
    fn config_snapshot_has_no_secrets() {
        let snapshot = AppConfigSnapshot {
            schema_version: SCHEMA_VERSION,
            captured_at: iso(Utc::now()),
            llm: LlmConfigSnapshot {
                active_provider: "anthropic".to_string(),
                active_model: "claude-sonnet-4-6".to_string(),
                base_url: None,
                api_key_configured: true,
                reasoning_effort: "provider_default".to_string(),
                profiles: HashMap::new(),
            },
            git: GitConfigSnapshot {
                remote: "https://github.com/user/repo.git".to_string(),
                branch: "main".to_string(),
                commit_message_template: "feat: update".to_string(),
                ssh_key_configured: false,
                is_git_repo: true,
            },
            search: SearchConfigSnapshot {
                primary_engine: "duckduckgo".to_string(),
                google_cse_id_configured: false,
                duckduckgo_available: true,
                providers_configured: HashMap::new(),
            },
            environment: EnvironmentConfigSnapshot {
                workspace_path: "/test/workspace".to_string(),
                app_data_dir: "/test/.trilobite".to_string(),
                project_id: "test-proj".to_string(),
                language: "zh-CN".to_string(),
                theme: "system".to_string(),
            },
            features: FeaturesConfigSnapshot {
                science_enabled: false,
                solvers_enabled: false,
                max_tool_rounds: 24,
                reflection_before_save: true,
                vision: VisionConfigSnapshot {
                    enabled: false,
                    provider: "gemini".to_string(),
                    model: "gemini-2.5-flash".to_string(),
                    base_url: None,
                    api_key_configured: false,
                },
                image_generation: ImageGenConfigSnapshot {
                    provider: "gemini".to_string(),
                    model: "gemini-3.1-flash-image".to_string(),
                    size: "1K".to_string(),
                    quality: "auto".to_string(),
                    api_key_configured: false,
                },
            },
        };
        let raw = serde_json::to_string(&snapshot).unwrap().to_lowercase();
        for forbidden in ["bearer", "secret", "password", "sk-", "keychain"] {
            assert!(!raw.contains(forbidden), "config snapshot leaked {forbidden}");
        }
        assert!(raw.contains("apikeyconfigured"));
        assert!(raw.contains("isgitrepo"));
    }
}
