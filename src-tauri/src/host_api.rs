//! 本地 HTTP API：Python sidecar 回调 Rust 落盘（单写入者原则）

use std::collections::HashMap;
use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::Arc;

use axum::extract::State;
use axum::http::{header::AUTHORIZATION, Request, StatusCode};
use axum::middleware::{from_fn_with_state, Next};
use axum::response::Response;
use axum::routing::{get, post};
use axum::{Json, Router};
use base64::Engine;
use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager};
use tokio::net::TcpListener;
use uuid::Uuid;

use crate::commands::database::{
    agent_create_database, agent_create_table, agent_delete_rows, agent_get_schema,
    agent_insert_rows, agent_list_databases, agent_query_raw, agent_table_owner, update_rows_inner,
    ColumnDef, DatabaseMeta, QueryResult, TableMeta,
};
use crate::commands::notes::{save_agent_asset, SavedAsset};
use crate::commands::workspace_fs::{index_written, TrustedRootArg};
use crate::state::AppState;
use trilobite_capability::{
    resolve_in_vault, write_text_create, write_text_in_roots, TrustedRootSpec,
    WorkspaceWriteResult,
};

#[derive(Clone)]
pub struct HostState {
    pub app: AppHandle,
    pub token: String,
    pub app_control: crate::app_control::AppControlStore,
}

#[derive(Debug, Serialize)]
struct HealthResponse {
    status: &'static str,
}

#[derive(Debug, Deserialize)]
struct SaveAssetRequest {
    bytes_b64: String,
    mime_type: String,
    original_name: Option<String>,
    folder: Option<String>,
}

#[derive(Debug, Deserialize)]
struct DbQueryRequest {
    db_id: String,
    sql: String,
}

#[derive(Debug, Deserialize)]
struct CreateDatabaseRequest {
    name: String,
}

#[derive(Debug, Deserialize)]
struct CreateTableRequest {
    db_id: String,
    table_name: String,
    description: Option<String>,
    columns: Vec<ColumnDef>,
}

#[derive(Debug, Deserialize)]
struct RowWriteRequest {
    db_id: String,
    table_name: String,
    session_id: String,
    /// 仅用户表写需要；agent 表可省略。sidecar 在用户批准后先调 /databases/grant
    rows: Option<Vec<HashMap<String, serde_json::Value>>>,
    updates: Option<Vec<HashMap<String, serde_json::Value>>>,
    row_ids: Option<Vec<String>>,
}

#[derive(Debug, Deserialize)]
struct GrantRequest {
    session_id: String,
    db_id: String,
    table_name: String,
}

#[derive(Debug, Serialize)]
struct GrantResponse {
    ok: bool,
}

#[derive(Debug, Serialize)]
struct MutateResponse {
    row_ids: Option<Vec<String>>,
    updated: Option<u64>,
    deleted: Option<u64>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct VoiceCompanionMessage {
    conversation_id: String,
    request_id: String,
    content: String,
    project_id: Option<String>,
}

async fn voice_companion_message(
    State(host): State<HostState>, Json(req): Json<VoiceCompanionMessage>,
) -> Result<Json<serde_json::Value>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    Uuid::parse_str(&req.request_id).map_err(|_| bad_request("invalid voice request id".into()))?;
    if req.content.trim().is_empty() || req.content.chars().count() > 65_536 {
        return Err(bad_request("invalid voice delegation content".into()));
    }
    // This endpoint only admits separately registered voice delegations. It
    // cannot write to a goal conversation or manufacture B/A messages.
    crate::commands::conv_history::register_voice_conversation(
        &state.app_data_dir, &req.conversation_id, req.project_id.as_deref(), &req.content,
    ).map_err(bad_request)?;
    crate::commands::conv_history::submit_companion_message_inner(
        &state, req.conversation_id, req.content, req.request_id,
    ).await.map(Json).map_err(bad_request)
}

async fn health() -> Json<HealthResponse> {
    Json(HealthResponse { status: "ok" })
}

#[derive(Debug, Deserialize)]
struct WorkspaceWriteRequest {
    path: String,
    content: String,
    /// REQ-62：可指定目标项目（Host 按该项目根解析路径，并把索引写进该项目的桶）。
    #[serde(default)]
    project_id: Option<String>,
}

async fn workspace_write(
    State(host): State<HostState>,
    Json(req): Json<WorkspaceWriteRequest>,
) -> Result<Json<WorkspaceWriteResult>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let root = state
        .resolve_workspace_root(req.project_id.as_deref())
        .map_err(bad_request)?;
    let result = write_text_create(&root, &req.path, &req.content).map_err(bad_request)?;
    let absolute = root.join(&result.path);
    index_written(
        &state,
        &root,
        req.project_id.as_deref(),
        &absolute,
        &result.path,
        &req.content,
    );
    Ok(Json(result))
}

#[derive(Debug, Deserialize)]
struct WorkspaceWriteScopedRequest {
    path: String,
    content: String,
    /// 调用方声明的可信根（sidecar 从 trusted-roots.json 取生效的 rw 条目）。
    #[serde(default)]
    trusted_roots: Vec<TrustedRootArg>,
}

/// 写入 vault 或**可写可信根**内文件（REQ-27）。可信根外仍被拒；外部写入不索引。
///
/// 与 `/workspace/write` 的差别：作用域是 vault ∪ 调用方声明的可写可信根，路径按绝对
/// 路径解析。授权判定直接复用 `write_text_in_roots` → `resolve_in_roots`，与 Tauri 命令
/// `write_workspace_file_scoped` 是同一实现，不新增授权面。
async fn workspace_write_scoped(
    State(host): State<HostState>,
    Json(req): Json<WorkspaceWriteScopedRequest>,
) -> Result<Json<WorkspaceWriteResult>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let root = state.resolve_workspace_root(None).map_err(bad_request)?;
    let specs: Vec<TrustedRootSpec> = req
        .trusted_roots
        .iter()
        .filter(|item| item.writable && !item.path.trim().is_empty())
        .map(|item| TrustedRootSpec {
            path: PathBuf::from(&item.path),
            writable: item.writable,
        })
        .collect();
    let (in_vault, created, bytes) =
        write_text_in_roots(&root, &specs, &req.path, &req.content).map_err(bad_request)?;
    if in_vault {
        let absolute = resolve_in_vault(&root, &req.path).map_err(bad_request)?;
        index_written(&state, &root, None, &absolute, &req.path, &req.content);
    }
    Ok(Json(WorkspaceWriteResult {
        path: req.path,
        created,
        bytes,
    }))
}

async fn draft_asset(
    State(host): State<HostState>,
    Json(input): Json<SaveAssetRequest>,
) -> Result<Json<SavedAsset>, (StatusCode, String)> {
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(input.bytes_b64.trim())
        .map_err(|e| bad_request(format!("bytes_b64 解码失败: {e}")))?;
    let state = host.app.state::<AppState>();
    let data_root = state.project_data_dir();
    let saved = save_agent_asset(
        &data_root,
        &bytes,
        &input.mime_type,
        input.original_name.as_deref(),
        input.folder.as_deref(),
    )
    .map_err(internal_err)?;
    Ok(Json(saved))
}

async fn databases_list(
    State(host): State<HostState>,
) -> Result<Json<Vec<DatabaseMeta>>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    agent_list_databases(&state).map(Json).map_err(internal_err)
}

async fn databases_schema(
    State(host): State<HostState>,
    axum::extract::Path(db_id): axum::extract::Path<String>,
) -> Result<Json<Vec<TableMeta>>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    agent_get_schema(&state, &db_id)
        .map(Json)
        .map_err(internal_err)
}

async fn databases_query(
    State(host): State<HostState>,
    Json(req): Json<DbQueryRequest>,
) -> Result<Json<QueryResult>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    agent_query_raw(&state, &req.db_id, &req.sql)
        .map(Json)
        .map_err(bad_request)
}

async fn databases_create(
    State(host): State<HostState>,
    Json(req): Json<CreateDatabaseRequest>,
) -> Result<Json<DatabaseMeta>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    agent_create_database(&state, &req.name)
        .map(Json)
        .map_err(bad_request)
}

async fn databases_create_table(
    State(host): State<HostState>,
    Json(req): Json<CreateTableRequest>,
) -> Result<Json<TableMeta>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    agent_create_table(
        &state,
        &req.db_id,
        &req.table_name,
        req.description,
        req.columns,
    )
    .map(Json)
    .map_err(bad_request)
}

async fn databases_grant(
    State(host): State<HostState>,
    Json(req): Json<GrantRequest>,
) -> Result<Json<GrantResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    // 仅允许对已存在的表授权
    let _ = agent_table_owner(&state, &req.db_id, &req.table_name).map_err(bad_request)?;
    state.grant_db_row_access(&req.session_id, &req.db_id, &req.table_name);
    Ok(Json(GrantResponse { ok: true }))
}

fn ensure_row_write_allowed(
    state: &AppState,
    session_id: &str,
    db_id: &str,
    table_name: &str,
) -> Result<(), (StatusCode, String)> {
    let owner = agent_table_owner(state, db_id, table_name).map_err(bad_request)?;
    if owner == "agent" {
        return Ok(());
    }
    if state.has_db_row_grant(session_id, db_id, table_name) {
        return Ok(());
    }
    Err((
        StatusCode::FORBIDDEN,
        format!(
            "表 '{table_name}' 为用户表，需要本对话显式授权后才能写入（session={session_id}）"
        ),
    ))
}

async fn databases_insert_rows(
    State(host): State<HostState>,
    Json(req): Json<RowWriteRequest>,
) -> Result<Json<MutateResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    ensure_row_write_allowed(&state, &req.session_id, &req.db_id, &req.table_name)?;
    let rows = req.rows.unwrap_or_default();
    let row_ids = agent_insert_rows(&state, &req.db_id, &req.table_name, rows).map_err(bad_request)?;
    let _ = host.app.emit("tlb:databases-changed", ());
    Ok(Json(MutateResponse {
        row_ids: Some(row_ids),
        updated: None,
        deleted: None,
    }))
}

async fn databases_update_rows(
    State(host): State<HostState>,
    Json(req): Json<RowWriteRequest>,
) -> Result<Json<MutateResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    ensure_row_write_allowed(&state, &req.session_id, &req.db_id, &req.table_name)?;
    let updates = req.updates.unwrap_or_default();
    let updated =
        update_rows_inner(&state, &req.db_id, &req.table_name, updates).map_err(bad_request)?;
    let _ = host.app.emit("tlb:databases-changed", ());
    Ok(Json(MutateResponse {
        row_ids: None,
        updated: Some(updated),
        deleted: None,
    }))
}

async fn databases_delete_rows(
    State(host): State<HostState>,
    Json(req): Json<RowWriteRequest>,
) -> Result<Json<MutateResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    ensure_row_write_allowed(&state, &req.session_id, &req.db_id, &req.table_name)?;
    let row_ids = req.row_ids.unwrap_or_default();
    let deleted =
        agent_delete_rows(&state, &req.db_id, &req.table_name, row_ids).map_err(bad_request)?;
    let _ = host.app.emit("tlb:databases-changed", ());
    Ok(Json(MutateResponse {
        row_ids: None,
        updated: None,
        deleted: Some(deleted),
    }))
}

fn internal_err(message: String) -> (StatusCode, String) {
    (StatusCode::INTERNAL_SERVER_ERROR, message)
}

#[derive(Debug, Deserialize)]
struct InstallLocalModelRequest {
    url: String,
    #[serde(default)]
    display_name: Option<String>,
}

#[derive(Debug, Deserialize)]
struct LocalModelIdRequest {
    model_id: String,
}

/// 列出签名清单里的推荐模型与用户自添加的模型（含安装状态）。
async fn local_models_list(
    State(host): State<HostState>,
) -> Result<Json<serde_json::Value>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let models = crate::commands::runtime::local_model_overview(&state.app_data_dir)
        .await
        .map_err(bad_request)?;
    Ok(Json(serde_json::json!({ "models": models })))
}

/// 按用户/agent 给出的 GGUF 地址开始下载；下载在后台继续，模型不做内容校验。
async fn local_models_install(
    State(host): State<HostState>,
    Json(req): Json<InstallLocalModelRequest>,
) -> Result<Json<serde_json::Value>, (StatusCode, String)> {
    let model_id = crate::commands::runtime::spawn_user_model_install(
        host.app.clone(),
        &req.url,
        req.display_name,
    )
    .map_err(bad_request)?;
    Ok(Json(serde_json::json!({
        "model_id": model_id,
        "status": "downloading",
    })))
}

/// 删除用户自添加的模型。
async fn local_models_remove(
    State(host): State<HostState>,
    Json(req): Json<LocalModelIdRequest>,
) -> Result<Json<serde_json::Value>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let app_data_dir = state.app_data_dir.clone();
    crate::commands::runtime::remove_user_model_files(&app_data_dir, req.model_id.trim())
        .map_err(bad_request)?;
    Ok(Json(serde_json::json!({ "ok": true })))
}

fn bad_request(message: String) -> (StatusCode, String) {
    (StatusCode::BAD_REQUEST, message)
}

async fn require_host_token(
    State(host): State<HostState>,
    request: Request<axum::body::Body>,
    next: Next,
) -> Result<Response, StatusCode> {
    if request.uri().path() == "/health" {
        return Ok(next.run(request).await);
    }
    let header = request
        .headers()
        .get(AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    let expected = format!("Bearer {}", host.token);
    if header != expected {
        return Err(StatusCode::UNAUTHORIZED);
    }
    Ok(next.run(request).await)
}

#[derive(Debug, Deserialize)]
struct WindowVisibilityRequest {
    visible: bool,
}

#[derive(Debug, Serialize)]
struct WindowVisibilityResponse {
    ok: bool,
}

async fn set_window_visibility(
    State(host): State<HostState>,
    Json(req): Json<WindowVisibilityRequest>,
) -> Result<Json<WindowVisibilityResponse>, (StatusCode, String)> {
    if let Some(w) = host.app.get_webview_window("main") {
        let res = if req.visible {
            w.show().and_then(|_| w.set_focus())
        } else {
            w.hide()
        };
        if let Err(e) = res {
            return Err((StatusCode::INTERNAL_SERVER_ERROR, e.to_string()));
        }
    }
    Ok(Json(WindowVisibilityResponse { ok: true }))
}

#[derive(Deserialize)]
struct BrowserOpRequest {
    op: serde_json::Value,
}

/// Drive the page in the open browser window: the sidecar agent sends one page
/// operation and waits for the result.
///
/// The size bound and the handover gate live in `BrowserSession::request`, not
/// here, so this route and any future caller cannot each grow their own rules.
async fn browser_op(
    State(host): State<HostState>,
    Json(req): Json<BrowserOpRequest>,
) -> Result<Json<serde_json::Value>, (StatusCode, String)> {
    let session = host.app.state::<crate::browser_chat::BrowserSession>();
    match session.request(req.op).await {
        Ok(value) => Ok(Json(value)),
        Err(refusal) => Err((
            StatusCode::from_u16(refusal.status).unwrap_or(StatusCode::BAD_GATEWAY),
            refusal.message,
        )),
    }
}

#[derive(Serialize)]
struct BrowserStateResponse {
    attached: bool,
    agent_may_operate: bool,
}

/// Read-only session state, so the agent can tell "no browser is open" from "the
/// user is driving" before it tries anything.
///
/// There is deliberately no endpoint that hands control back to the agent:
/// reopening the page to automation stays a human gesture in the window.
async fn browser_state(State(host): State<HostState>) -> Json<BrowserStateResponse> {
    let session = host.app.state::<crate::browser_chat::BrowserSession>();
    Json(BrowserStateResponse {
        attached: session.attached(),
        agent_may_operate: session.agent_may_operate(),
    })
}

/// 绑定 127.0.0.1:0 启动 host API，返回 `(port, bearer_token)`。
pub async fn start(app: AppHandle) -> Result<(u16, String), String> {
    let listener = TcpListener::bind("127.0.0.1:0")
        .await
        .map_err(|e| format!("host api bind failed: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| e.to_string())?
        .port();

    let token = format!("inkhost-{}", Uuid::new_v4());
    {
        let state = app.state::<AppState>();
        *state.host_token.lock().map_err(|e| e.to_string())? = Some(token.clone());
    }

    if let Err(error) = crate::companion_source_variants::recover(&app.state::<AppState>()) {
        // Autonomous recovery may stay blocked, but cannot take down normal chat.
        tracing::error!("companion source recovery unavailable: {}", error);
    }
    let app_control = app.state::<AppState>().app_control.clone();
    let host_state = HostState {
        app: app.clone(),
        token: token.clone(),
        app_control,
    };
    let router = Router::new()
        .route("/health", get(health))
        .route("/companion/source-variants", post(crate::companion_source_variants::handle))
        .route("/companion/goal-actions/check", post(crate::companion_policy::check))
        .route("/companion/goal-actions/write", post(crate::companion_policy::write))
        .route("/companion/goal-actions/finish", post(crate::companion_policy::finish))
        .route("/workspace/write", post(workspace_write))
        .route("/workspace/write-scoped", post(workspace_write_scoped))
        .route("/app/state", get(crate::app_control::state_snapshot))
        .route(
            "/app/protocol",
            get(crate::app_control::protocol_capabilities),
        )
        .route("/app/config", get(crate::app_control::app_config_snapshot))
        .route("/app/window/visibility", post(set_window_visibility))
        .route("/app/actions", post(crate::app_control::submit_action))
        .route("/presentations/show", post(crate::voice_results::show_from_host))
        .route("/presentations/open-link", post(crate::voice_results::link_from_host))
        .route("/browser/op", post(browser_op))
        .route("/local-ai/models", get(local_models_list))
        .route("/local-ai/models/install", post(local_models_install))
        .route("/local-ai/models/remove", post(local_models_remove))
        .route("/browser/state", get(browser_state))
        .route(
            "/app/actions/:action_id",
            get(crate::app_control::get_action),
        )
        .route("/draft/asset", post(draft_asset))
        .route("/databases", get(databases_list).post(databases_create))
        .route("/databases/:db_id/schema", get(databases_schema))
        .route("/databases/query", post(databases_query))
        .route("/databases/tables", post(databases_create_table))
        .route("/databases/grant", post(databases_grant))
        .route("/databases/rows/insert", post(databases_insert_rows))
        .route("/databases/rows/update", post(databases_update_rows))
        .route("/databases/rows/delete", post(databases_delete_rows))
        .route(
            "/conversations/:session_id/project-scope",
            get(crate::host_projects::conversation_project_scope),
        )
        .route(
            "/conversations/:session_id/companion-scope",
            get(crate::host_projects::companion_project_scope),
        )
        .route(
            "/companion/task-scopes",
            post(crate::host_projects::issue_companion_task_scope),
        )
        .route(
            "/companion/task-scopes/:task_id",
            get(crate::host_projects::companion_task_scope),
        )
        .route("/companion/voice/messages", post(voice_companion_message))
        .route("/companion/home", get(crate::host_projects::companion_home))
        .route("/companion/goal-conversation", post(crate::host_projects::companion_goal_conversation))
        .route("/companion/home/started", post(crate::host_projects::companion_home_started))
        .route(
            "/conversations/:session_id/llm",
            get(crate::host_projects::conversation_llm_override),
        )
        .route(
            "/conversations/:session_id/approval-mode",
            get(crate::host_projects::conversation_approval_mode),
        )
        .route(
            "/projects/discovery",
            get(crate::host_projects::project_discovery),
        )
        .route(
            "/voice/projects/:project_id/scope",
            get(crate::host_projects::voice_project_scope),
        )
        .route(
            "/companion/projects/:project_id/inspect",
            get(crate::host_projects::companion_project_inspection),
        )
        .route(
            "/companion/projects/:project_id/files",
            get(crate::host_projects::companion_project_file),
        )
        .route(
            "/projects/:project_id/snapshot",
            get(crate::host_projects::project_snapshot),
        )
        .route(
            "/projects/:project_id/materials/:material_id/content",
            get(crate::host_projects::material_content),
        )
        .route(
            "/projects/:project_id/items/:kind/:item_id",
            get(crate::host_projects::focus_item_content),
        )
        .route(
            "/projects/:project_id/whiteboards/:whiteboard_id/flow",
            get(crate::host_projects::whiteboard_flow),
        )
        .route(
            "/projects/:project_id/structure-nodes",
            post(crate::host_projects::post_structure_nodes),
        )
        .route(
            "/projects/:project_id/requirements",
            post(crate::host_projects::post_requirements),
        )
        .route(
            "/projects/:project_id/requirements/:requirement_id",
            post(crate::host_projects::post_update_requirement),
        )
        .route(
            "/projects/:project_id/tasks",
            post(crate::host_projects::post_project_tasks),
        )
        .route(
            "/projects/:project_id/tasks/:task_id/update",
            post(crate::host_projects::post_update_task),
        )
        .route(
            "/projects/:project_id/overview",
            post(crate::host_projects::post_project_overview),
        )
        .route(
            "/projects/:project_id/context-candidates",
            post(crate::host_projects::post_context_candidate),
        )
        .route(
            "/projects/:project_id/change-proposals",
            post(crate::host_projects::post_change_proposal),
        )
        .route(
            "/projects/:project_id/change-proposals/status",
            get(crate::host_projects::change_proposal_status),
        )
        .route(
            "/projects/:project_id/dev-log",
            get(crate::host_projects::list_dev_log_endpoint)
                .post(crate::host_projects::post_dev_log),
        )
        .route(
            "/projects/:project_id/tasks/:task_id/status",
            post(crate::host_projects::post_assigned_task_status),
        )
        .layer(from_fn_with_state(host_state.clone(), require_host_token))
        .with_state(host_state);

    tauri::async_runtime::spawn(async move {
        if let Err(error) = axum::serve(
            listener,
            router.into_make_service_with_connect_info::<SocketAddr>(),
        )
        .await
        {
            tracing::warn!("host api stopped: {error}");
        }
    });

    tracing::info!("host api ready on port {port} (bearer auth enabled)");
    Ok((port, token))
}
