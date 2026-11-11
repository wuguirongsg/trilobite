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

#[derive(Clone)]
pub struct AppControlStore {
    connection: Arc<Mutex<Connection>>,
    ui: Arc<Mutex<UiSnapshot>>,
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
        })
    }

    pub fn set_ui(&self, snapshot: UiSnapshot) -> Result<(), String> {
        *self.ui.lock().map_err(|error| error.to_string())? = snapshot;
        Ok(())
    }

    pub fn ui_snapshot(&self) -> Result<UiSnapshot, String> {
        Ok(self.ui.lock().map_err(|error| error.to_string())?.clone())
    }

    pub fn list_pending(&self) -> Result<Vec<AppAction>, String> {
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

    pub fn submit(
        &self,
        action: AppAction,
        now: DateTime<Utc>,
    ) -> Result<AppActionReceipt, String> {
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
        self.insert(&action, risk, &next_receipt, now)?;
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
            Ok((
                serde_json::from_str(&request).map_err(|error| error.to_string())?,
                serde_json::from_str(&receipt).map_err(|error| error.to_string())?,
            ))
        })
        .transpose()
    }

    fn insert(
        &self,
        action: &AppAction,
        risk: ActionRisk,
        next_receipt: &AppActionReceipt,
        now: DateTime<Utc>,
    ) -> Result<(), String> {
        let request_json = serde_json::to_string(action).map_err(|error| error.to_string())?;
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
    Json(action): Json<AppAction>,
) -> Result<(StatusCode, Json<AppActionReceipt>), (StatusCode, String)> {
    let dispatched = action.clone();
    let receipt = host
        .app_control
        .submit(action, Utc::now())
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

#[tauri::command]
pub fn list_pending_app_actions(state: TauriState<'_, AppState>) -> Result<Vec<AppAction>, String> {
    state.app_control.list_pending()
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
    if action.schema_version != SCHEMA_VERSION || Uuid::parse_str(&action.id).is_err() {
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

fn descriptor(name: &str) -> Option<ActionDescriptor> {
    let validate_args = match name {
        "navigation.open_view" => validate_open_view as fn(&Map<String, Value>) -> _,
        "workspace.open_file" => validate_open_file,
        "settings.open_tab" => validate_settings_tab,
        "voice.speak_text" => validate_speech,
        _ => return None,
    };
    Some(ActionDescriptor {
        risk: ActionRisk::L0,
        validate_args,
    })
}

fn action_names() -> Vec<&'static str> {
    vec![
        "navigation.open_view",
        "workspace.open_file",
        "settings.open_tab",
        "voice.speak_text",
    ]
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

fn validate_open_view(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["view"])?;
    let allowed = [
        "workspace",
        "gallery",
        "projects",
        "agent",
        "git",
        "settings",
    ];
    match args.get("view").and_then(Value::as_str) {
        Some(view) if allowed.contains(&view) => Ok(()),
        _ => Err("view is not registered"),
    }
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

fn validate_settings_tab(args: &Map<String, Value>) -> Result<(), &'static str> {
    validate_exact_keys(args, &["tab"])?;
    let allowed = [
        "llm",
        "runtime",
        "vault",
        "git",
        "search",
        "knowledge",
        "science",
        "solvers",
        "skills",
        "memory",
        "tools",
        "appearance",
        "trash",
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
    fn rejects_unknown_and_sensitive_actions() {
        let now = Utc::now();
        for action_type in ["settings.read", "credentials.export", "tauri.invoke"] {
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
            ui: UiSnapshot {
                bridge_connected: false,
                view: None,
                current_file: None,
                workspace_project_id: None,
                pending_unsaved_decision: None,
                settings_tab: None,
            },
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

    #[test]
    fn pending_actions_are_listed_until_acked() {
        let now = Utc::now();
        let candidate = action("settings.open_tab", serde_json::json!({"tab": "tools"}), now);
        let id = candidate.id.clone();
        let store = store();
        store.submit(candidate, now).unwrap();
        let pending = store.list_pending().unwrap();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0].id, id);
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
