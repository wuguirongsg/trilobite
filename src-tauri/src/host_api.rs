//! 本地 HTTP API：Python sidecar 回调 Rust 落盘（单写入者原则）

use std::collections::HashMap;
use std::net::SocketAddr;
use std::sync::Arc;

use axum::extract::State;
use axum::http::{header::AUTHORIZATION, Request, StatusCode};
use axum::middleware::{from_fn_with_state, Next};
use axum::response::Response;
use axum::routing::{get, post};
use axum::{Json, Router};
use base64::Engine;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Emitter, Manager};
use tokio::net::TcpListener;
use uuid::Uuid;

use crate::commands::database::{
    agent_create_database, agent_create_table, agent_delete_rows, agent_get_schema,
    agent_insert_rows, agent_list_databases, agent_query_raw, agent_table_owner, update_rows_inner,
    ColumnDef, DatabaseMeta, QueryResult, TableMeta,
};
use crate::commands::notes::{
    create_handwriting_draft, persist_note_from_input, save_agent_asset, AgentDraftResponse,
    HandwritingDraftInput, NoteInput, SavedAsset,
};
use crate::commands::workspace_fs::{
    schedule_semantic_index, write_text_create, WorkspaceWriteResult,
};
use crate::state::AppState;

#[derive(Clone)]
pub struct HostState {
    pub app: AppHandle,
    pub token: String,
    pub app_control: crate::app_control::AppControlStore,
    /// Serializes compare-and-apply draft commits so two agent operations cannot
    /// both pass the same revision check and overwrite one another.
    pub note_apply_lock: Arc<tokio::sync::Mutex<()>>,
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

#[derive(Debug, Serialize)]
struct SaveNoteResponse {
    note_id: String,
    title: String,
}

/// Sidecar 读取笔记时使用的稳定快照。revision 覆盖文件的原始字节，
/// 因而正文或 front matter 被用户修改都会让后续草稿提交产生冲突。
#[derive(Debug, Deserialize)]
struct NoteSnapshotRequest {
    note_id: String,
}

#[derive(Debug, Serialize)]
struct NoteSnapshotResponse {
    note_id: String,
    title: String,
    body: String,
    revision: String,
    body_chars: usize,
    encrypted: bool,
    locked: bool,
}

#[derive(Debug, Deserialize)]
struct ApplyNoteBodyDraftRequest {
    note_id: String,
    expected_revision: String,
    body: String,
    tags: Option<Vec<String>>,
}

#[derive(Debug, Serialize)]
struct ApplyNoteBodyDraftResponse {
    note_id: String,
    title: String,
    revision: String,
    body_chars: usize,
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

async fn health() -> Json<HealthResponse> {
    Json(HealthResponse { status: "ok" })
}

async fn draft_save(
    State(host): State<HostState>,
    Json(input): Json<NoteInput>,
) -> Result<Json<SaveNoteResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let saved = persist_note_from_input(&state, input).map_err(internal_err)?;

    let _ = host.app.emit("inknote:notes-changed", ());
    Ok(Json(SaveNoteResponse {
        note_id: saved.id,
        title: saved.front_matter.title,
    }))
}

#[derive(Debug, Deserialize)]
struct WorkspaceWriteRequest {
    path: String,
    content: String,
}

async fn workspace_write(
    State(host): State<HostState>,
    Json(req): Json<WorkspaceWriteRequest>,
) -> Result<Json<WorkspaceWriteResult>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let vault = state.vault.lock().map_err(|e| internal_err(e.to_string()))?;
    let root = vault.fs.notes_dir.clone();
    let result = write_text_create(&root, &req.path, &req.content)
        .map_err(bad_request)?;
    let absolute = root.join(&result.path);
    drop(vault);
    if let Ok(mut index) = state.search.lock() {
        let _ = index.index_workspace_file(&root, &absolute);
    }
    schedule_semantic_index(&state, result.path.clone(), req.content);
    Ok(Json(result))
}

fn safe_note_path(state: &AppState, note_id: &str) -> Result<std::path::PathBuf, String> {
    use std::path::Component;

    if note_id.is_empty()
        || !note_id.ends_with(".md")
        || std::path::Path::new(note_id).is_absolute()
        || std::path::Path::new(note_id)
            .components()
            .any(|part| matches!(part, Component::ParentDir | Component::RootDir | Component::Prefix(_)))
    {
        return Err("invalid note_id".to_string());
    }
    let vault = state.vault.lock().map_err(|e| e.to_string())?;
    Ok(vault.fs.id_to_path(note_id))
}

fn file_revision(path: &std::path::Path) -> Result<String, String> {
    let raw = std::fs::read(path).map_err(|e| e.to_string())?;
    Ok(format!("{:x}", Sha256::digest(raw)))
}

async fn note_snapshot(
    State(host): State<HostState>,
    Json(req): Json<NoteSnapshotRequest>,
) -> Result<Json<NoteSnapshotResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let path = safe_note_path(&state, &req.note_id).map_err(bad_request)?;
    let vault = state.vault.lock().map_err(|e| internal_err(e.to_string()))?;
    let note = vault.fs.read_note(&path).map_err(|e| bad_request(e.to_string()))?;
    let revision = file_revision(&path).map_err(internal_err)?;
    let encrypted = note.front_matter.encrypted;

    Ok(Json(NoteSnapshotResponse {
        note_id: note.id,
        title: note.front_matter.title,
        body: if encrypted { String::new() } else { note.body.clone() },
        revision,
        body_chars: if encrypted { 0 } else { note.body.chars().count() },
        encrypted,
        locked: encrypted,
    }))
}

async fn apply_note_body_draft(
    State(host): State<HostState>,
    Json(req): Json<ApplyNoteBodyDraftRequest>,
) -> Result<Json<ApplyNoteBodyDraftResponse>, (StatusCode, String)> {
    let _apply_guard = host.note_apply_lock.lock().await;
    let state = host.app.state::<AppState>();
    let path = safe_note_path(&state, &req.note_id).map_err(bad_request)?;
    let current_revision = file_revision(&path).map_err(|e| bad_request(e))?;
    if current_revision != req.expected_revision {
        return Err((
            StatusCode::CONFLICT,
            "note revision conflict; reload before applying draft".to_string(),
        ));
    }

    let vault = state.vault.lock().map_err(|e| internal_err(e.to_string()))?;
    let mut existing = vault.fs.read_note(&path).map_err(|e| bad_request(e.to_string()))?;
    drop(vault);
    if existing.front_matter.encrypted {
        return Err((
            StatusCode::CONFLICT,
            "encrypted note must be unlocked and saved through the editor".to_string(),
        ));
    }
    if let Some(tags) = req.tags {
        existing.front_matter.tags = tags;
    }

    // 复用 Rust 的单写入/索引路径，同时携带原有完整 front matter，避免 Agent
    // 编辑正文时丢失 blocknote、layout、annotation 等元数据。
    let saved = persist_note_from_input(
        &state,
        NoteInput {
            id: req.note_id,
            target_folder: None,
            front_matter: existing.front_matter,
            body: req.body,
        },
    )
    .map_err(internal_err)?;

    let revision = file_revision(&saved.path).map_err(internal_err)?;
    let _ = host.app.emit("inknote:notes-changed", ());

    Ok(Json(ApplyNoteBodyDraftResponse {
        note_id: saved.id,
        title: saved.front_matter.title,
        revision,
        body_chars: saved.body.chars().count(),
    }))
}

async fn draft_handwriting(
    State(host): State<HostState>,
    Json(input): Json<HandwritingDraftInput>,
) -> Result<Json<AgentDraftResponse>, (StatusCode, String)> {
    let state = host.app.state::<AppState>();
    let (saved, _commit_paths) = create_handwriting_draft(&state, input).map_err(internal_err)?;

    let _ = host.app.emit("inknote:notes-changed", ());
    Ok(Json(AgentDraftResponse {
        note_id: saved.id,
        title: saved.front_matter.title,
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
    let _ = host.app.emit("inknote:databases-changed", ());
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
    let _ = host.app.emit("inknote:databases-changed", ());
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
    let _ = host.app.emit("inknote:databases-changed", ());
    Ok(Json(MutateResponse {
        row_ids: None,
        updated: None,
        deleted: Some(deleted),
    }))
}

fn internal_err(message: String) -> (StatusCode, String) {
    (StatusCode::INTERNAL_SERVER_ERROR, message)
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

    let app_control = app.state::<AppState>().app_control.clone();
    let host_state = HostState {
        app: app.clone(),
        token: token.clone(),
        app_control,
        note_apply_lock: Arc::new(tokio::sync::Mutex::new(())),
    };
    let router = Router::new()
        .route("/health", get(health))
        .route("/draft/save", post(draft_save))
        .route("/workspace/write", post(workspace_write))
        .route("/app/state", get(crate::app_control::state_snapshot))
        .route("/app/config", get(crate::app_control::app_config_snapshot))
        .route("/app/window/visibility", post(set_window_visibility))
        .route("/app/actions", post(crate::app_control::submit_action))
        .route(
            "/app/actions/:action_id",
            get(crate::app_control::get_action),
        )
        .route("/notes/snapshot", post(note_snapshot))
        .route("/notes/apply-body-draft", post(apply_note_body_draft))
        .route("/draft/handwriting", post(draft_handwriting))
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
            "/projects/:project_id/tasks",
            post(crate::host_projects::post_project_tasks),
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
