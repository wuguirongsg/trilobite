//! Host API：项目 scope/只读端点 + Agent 写入提案（pending context / change proposals）。

use axum::extract::{Path, Query, State};
use axum::http::StatusCode;
use axum::Json;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::path::{Path as FsPath, PathBuf};
use tauri::{Emitter, Manager};
use rusqlite::{params, OptionalExtension};

use crate::commands::conv_history::{
    read_companion_project_scope, read_conversation_approval_mode,
    read_conversation_llm_override, read_conversation_project_scope, ApprovalMode,
    ConversationLlmOverride, ConversationProjectBinding, ConversationProjectScope, ProjectFocusScope,
};
use crate::commands::project_changes::{
    add_structure_nodes, create_change_proposal, create_context_candidate,
    get_change_proposals_by_ids, AddStructureNodesInput, AddStructureNodesResult,
    ChangeProposalResult, ContextCandidateResult, CreateChangeProposalInput,
    CreateContextCandidateInput, ProjectChangeProposal,
};
use crate::commands::project_delegation::{
    assign_task, update_assigned_task_status, AssignTaskInput, UpdateAssignedTaskStatusInput,
};
use crate::commands::projects::{
    append_dev_log, get_material, get_project_detail, get_whiteboard, insert_requirement,
    insert_task, list_projects, load_dev_log, load_project, open_projects_db, update_project_in_db,
    update_requirement_in_db, update_task_in_db, AppendDevLogInput, ContextItem,
    CreateRequirementInput, CreateTaskInput, DeliverableNode, DevLogEntry, MaterialItem, Milestone,
    ProjectSummary, ProjectTask, RequirementItem, UpdateProjectInput, UpdateRequirementInput,
    UpdateTaskInput, Whiteboard,
};
use crate::host_api::HostState;
use crate::state::AppState;

#[derive(Debug, Deserialize)]
pub struct SessionQuery {
    pub session_id: String,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct IssueCompanionTaskScope {
    pub conversation_id: String,
    pub task_id: String,
    pub project_id: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CompanionTaskScope {
    pub conversation_id: String,
    pub task_id: String,
    pub project_id: String,
    pub version: i64,
    pub scope_session_id: String,
}

const TASK_SCOPE_PREFIX: &str = "companion-scope:";

fn task_scope_session_id(task_id: &str) -> String {
    format!("{TASK_SCOPE_PREFIX}{task_id}")
}

fn task_scope_table(conn: &rusqlite::Connection) -> Result<(), (StatusCode, Json<HostErrorBody>)> {
    conn.execute_batch("CREATE TABLE IF NOT EXISTS companion_task_scopes (
        task_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, project_id TEXT NOT NULL,
        root_path TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
        created_at INTEGER NOT NULL
    )")
    .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "task_scope_db", &e.to_string()))
}

fn validate_task_project_choice(
    conversation_id: &str, binding: Option<&ConversationProjectBinding>, project_id: &str,
) -> Result<(), (StatusCode, Json<HostErrorBody>)> {
    if crate::commands::conv_history::is_global_b(conversation_id)
        || binding.is_some_and(|scope| scope.project_id == project_id) {
        return Ok(());
    }
    Err(err(StatusCode::FORBIDDEN, "task_project_not_authorized", "task project outside B conversation scope"))
}

fn task_project_root(
    conn: &rusqlite::Connection, project_id: &str,
) -> Result<String, (StatusCode, Json<HostErrorBody>)> {
    let path = crate::commands::projects::project_workspace_path(conn, project_id)
        .ok_or_else(|| err(StatusCode::NOT_FOUND, "project_unavailable", "project not found"))?;
    // A registered project may contain tasks and materials without a local folder.
    // Freeze that logical scope as an empty root; it never grants filesystem access.
    if path.as_os_str().is_empty() {
        return Ok(String::new());
    }
    if !path.is_absolute() {
        return Err(err(StatusCode::CONFLICT, "project_workspace_unavailable", "project folder path is not absolute"));
    }
    path.canonicalize().ok().filter(|root| root.is_dir())
        .map(|root| root.to_string_lossy().into_owned())
        .ok_or_else(|| err(StatusCode::CONFLICT, "project_workspace_unavailable", "project folder is unavailable"))
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct VoiceProjectScope {
    project_id: String,
    title: String,
    root_path: String,
}

fn read_voice_project_scope(
    conn: &rusqlite::Connection, project_id: &str,
) -> Result<VoiceProjectScope, (StatusCode, Json<HostErrorBody>)> {
    let root_path = task_project_root(conn, project_id)?;
    if root_path.is_empty() {
        return Err(err(StatusCode::CONFLICT, "project_workspace_unavailable", "project has no local folder"));
    }
    let title = conn.query_row("SELECT title FROM projects WHERE id=?1", params![project_id], |row| row.get(0))
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e.to_string()))?;
    Ok(VoiceProjectScope { project_id: project_id.into(), title, root_path })
}

/// Trusted sidecar voice adapter selects a registered workspace, independently of UI/B/A.
/// The router requires the Host bearer token; this does not mutate conversation bindings.
pub async fn voice_project_scope(
    State(host): State<HostState>, Path(project_id): Path<String>,
) -> Result<Json<VoiceProjectScope>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let conn = crate::commands::projects::open_trilobite_db(&state.app_data_dir)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e))?;
    Ok(Json(read_voice_project_scope(&conn, &project_id)?))
}

fn read_task_scope(
    state: &AppState, task_id: &str,
) -> Result<CompanionTaskScope, (StatusCode, Json<HostErrorBody>)> {
    let conn = crate::commands::projects::open_trilobite_db(&state.app_data_dir)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e))?;
    task_scope_table(&conn)?;
    let row: Option<(String, String, String, i64)> = conn.query_row(
        "SELECT conversation_id, project_id, root_path, version FROM companion_task_scopes WHERE task_id=?1",
        params![task_id], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
    ).optional().map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "task_scope_db", &e.to_string()))?;
    let (conversation_id, project_id, root_path, version) = row
        .ok_or_else(|| err(StatusCode::NOT_FOUND, "task_scope_missing", "task project scope not found"))?;
    read_companion_project_scope(state, &conversation_id)
        .map_err(|_| err(StatusCode::FORBIDDEN, "companion_conversation_unavailable", "B conversation unavailable"))?;
    let current_root = task_project_root(&conn, &project_id)?;
    if current_root != root_path {
        return Err(err(StatusCode::CONFLICT, "task_project_moved", "task project workspace changed"));
    }
    Ok(CompanionTaskScope {
        conversation_id, task_id: task_id.into(), project_id, version,
        scope_session_id: task_scope_session_id(task_id),
    })
}

fn task_project_binding(
    state: &AppState, scope_session_id: &str,
) -> Result<ConversationProjectScope, (StatusCode, Json<HostErrorBody>)> {
    let task_id = scope_session_id.strip_prefix(TASK_SCOPE_PREFIX)
        .ok_or_else(|| err(StatusCode::BAD_REQUEST, "task_scope_id_invalid", "task scope id invalid"))?;
    let scope = read_task_scope(state, task_id)?;
    Ok(ConversationProjectScope {
        binding: Some(ConversationProjectBinding {
            vault_id: scope.project_id.clone(), project_id: scope.project_id,
            bound_at: 0, binding_version: scope.version as u32,
        }),
        focus: None,
    })
}

pub async fn issue_companion_task_scope(
    State(host): State<HostState>, Json(input): Json<IssueCompanionTaskScope>,
) -> Result<Json<CompanionTaskScope>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    if !input.task_id.starts_with("companion-task:") || input.task_id.len() > 128 || input.project_id.is_empty() {
        return Err(err(StatusCode::BAD_REQUEST, "invalid_task_scope", "task id or project id invalid"));
    }
    let parent = read_companion_project_scope(&state, &input.conversation_id)
        .map_err(|_| err(StatusCode::FORBIDDEN, "companion_conversation_unavailable", "B conversation unavailable"))?;
    validate_task_project_choice(&input.conversation_id, parent.binding.as_ref(), &input.project_id)?;
    let conn = crate::commands::projects::open_trilobite_db(&state.app_data_dir)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e))?;
    task_scope_table(&conn)?;
    let root = task_project_root(&conn, &input.project_id)?;
    conn.execute(
        "INSERT OR IGNORE INTO companion_task_scopes (task_id, conversation_id, project_id, root_path, version, created_at)
         VALUES (?1, ?2, ?3, ?4, 1, ?5)",
        params![input.task_id, input.conversation_id, input.project_id, root,
                std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis() as i64],
    ).map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "task_scope_db", &e.to_string()))?;
    let scope = read_task_scope(&state, &input.task_id)?;
    if scope.conversation_id != input.conversation_id || scope.project_id != input.project_id {
        return Err(err(StatusCode::CONFLICT, "task_scope_conflict", "task scope already assigned elsewhere"));
    }
    tracing::info!(conversation_id = %scope.conversation_id, task_id = %scope.task_id,
                   project_id = %scope.project_id, "companion task scope issued");
    Ok(Json(scope))
}

pub async fn companion_task_scope(
    State(host): State<HostState>, Path(task_id): Path<String>, Query(query): Query<SessionQuery>,
) -> Result<Json<CompanionTaskScope>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let scope = read_task_scope(&state, &task_id)?;
    if scope.conversation_id != query.session_id {
        return Err(err(StatusCode::FORBIDDEN, "task_scope_mismatch", "task belongs to another conversation"));
    }
    Ok(Json(scope))
}

/// 未绑定对话可见的项目目录查询。它刻意不暴露工作区物理路径、描述正文或项目内容。
#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectDiscoveryQuery {
    pub query: Option<String>,
    pub project_id: Option<String>,
    pub limit: Option<usize>,
    pub offset: Option<usize>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectDiscoveryItem {
    pub id: String,
    pub title: String,
    pub kind: String,
    pub goal: String,
    pub status: String,
    pub stage: String,
    pub updated_at: String,
    pub requirement_count: i64,
    pub task_count: i64,
    pub task_done_count: i64,
    pub material_count: i64,
    pub is_active: Option<bool>,
    pub workspace_available: bool,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectDiscoveryResponse {
    pub projects: Vec<ProjectDiscoveryItem>,
    pub total: usize,
    pub next_offset: Option<usize>,
    pub untrusted_project_data: bool,
}

#[derive(Debug, Deserialize)]
pub struct MaterialContentQuery {
    pub session_id: String,
    /// PDF 页码（1-based）或文本字符 offset
    pub page: Option<u32>,
    pub max_chars: Option<usize>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CompanionProjectFileQuery {
    pub session_id: String,
    pub path: Option<String>,
    pub offset: Option<usize>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectSnapshot {
    pub project: ProjectSummary,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub workspace_profile: Option<crate::commands::projects::WorkspaceProfile>,
    pub deliverables: Vec<DeliverableNode>,
    #[serde(default)]
    pub requirements: Vec<RequirementMapItem>,
    pub materials: Vec<MaterialMapItem>,
    pub context_items: Vec<ContextMapItem>,
    pub tasks: Vec<TaskMapItem>,
    pub milestones: Vec<Milestone>,
    pub whiteboards: Vec<WhiteboardMapItem>,
    pub project_revision: String,
    pub scope_revision: Option<u32>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RequirementMapItem {
    pub id: String,
    pub parent_id: Option<String>,
    pub req_no: String,
    pub title: String,
    pub status: String,
    pub priority: String,
    pub acceptance_criteria: String,
    pub sort_order: i64,
    pub updated_at: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MaterialMapItem {
    pub id: String,
    pub source_type: String,
    pub title: String,
    pub tags: Vec<String>,
    pub cite_status: String,
    pub file_size: Option<i64>,
    pub linked_node_ids: Vec<String>,
    pub updated_at: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ContextMapItem {
    pub id: String,
    pub type_key: String,
    pub title: String,
    pub tags: Vec<String>,
    pub status: String,
    pub linked_node_ids: Vec<String>,
    pub updated_at: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TaskMapItem {
    pub id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub req_id: Option<String>,
    pub title: String,
    pub status: String,
    pub priority: i64,
    pub link_count: usize,
    pub checklist_count: usize,
    pub due_at: Option<String>,
    pub updated_at: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WhiteboardMapItem {
    pub id: String,
    pub name: String,
    pub description: String,
    pub template: String,
    pub updated_at: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MaterialContentResponse {
    pub material_id: String,
    pub title: String,
    pub source_type: String,
    pub content: String,
    pub truncated: bool,
    pub page: Option<u32>,
    pub content_hash: String,
    pub untrusted_project_data: bool,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WhiteboardFlowResponse {
    pub whiteboard_id: String,
    pub name: String,
    pub saved_at: String,
    pub revision: String,
    pub lanes: Vec<FlowLane>,
    pub nodes: Vec<FlowNode>,
    pub edges: Vec<FlowEdge>,
    pub untrusted_project_data: bool,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FlowLane {
    pub id: String,
    pub name: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FlowNode {
    pub id: String,
    #[serde(rename = "type")]
    pub node_type: String,
    pub name: String,
    pub lane: Option<String>,
    pub config: Value,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FlowEdge {
    pub from: String,
    pub to: String,
    #[serde(rename = "type")]
    pub edge_type: String,
    pub label: Option<String>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct HostErrorBody {
    pub error: String,
    pub code: String,
}

fn err(status: StatusCode, code: &str, message: &str) -> (StatusCode, Json<HostErrorBody>) {
    (
        status,
        Json(HostErrorBody {
            error: message.into(),
            code: code.into(),
        }),
    )
}

fn require_bound_project(
    state: &AppState,
    session_id: &str,
    project_id: &str,
) -> Result<(crate::commands::conv_history::ConversationProjectBinding, Option<ProjectFocusScope>), (StatusCode, Json<HostErrorBody>)>
{
    let scope = if session_id.starts_with(TASK_SCOPE_PREFIX) {
        task_project_binding(state, session_id)?
    } else {
        read_conversation_project_scope(state, session_id)
    };
    let binding = scope.binding.ok_or_else(|| {
        err(
            StatusCode::FORBIDDEN,
            "project_unbound",
            "conversation has no project binding",
        )
    })?;
    // 项目路径空间是唯一权威（vault 概念已移除）：只校验「绑定项目仍然存在」。
    // 历史上这里比较 binding.vault_id 与当前活跃工作区 id，导致活跃项目被切换后，
    // 其他项目对话的全部项目作用域写入都 403 vault_mismatch。
    let conn = crate::commands::projects::open_trilobite_db(&state.app_data_dir)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e))?;
    if crate::commands::projects::project_workspace_path(&conn, &binding.project_id).is_none() {
        return Err(err(
            StatusCode::FORBIDDEN,
            "project_not_found",
            "bound project no longer exists",
        ));
    }
    if binding.project_id != project_id {
        return Err(err(
            StatusCode::FORBIDDEN,
            "project_mismatch",
            "session is not bound to this project",
        ));
    }
    Ok((binding, scope.focus))
}

/// 解析绑定项目的工作区根（项目路径空间）。vault 概念移除后，项目路径即工作区权威。
fn bound_project_root(
    state: &AppState,
    binding: &crate::commands::conv_history::ConversationProjectBinding,
) -> Result<PathBuf, (StatusCode, Json<HostErrorBody>)> {
    let conn = crate::commands::projects::open_trilobite_db(&state.app_data_dir)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e))?;
    let root = crate::commands::projects::project_workspace_path(&conn, &binding.project_id)
        .ok_or_else(|| err(StatusCode::FORBIDDEN, "project_not_found", "bound project no longer exists"))?;
    if root.as_os_str().is_empty() {
        return Err(err(StatusCode::CONFLICT, "project_workspace_unavailable", "project has no local folder"));
    }
    if !root.is_absolute() {
        return Err(err(StatusCode::CONFLICT, "project_workspace_unavailable", "project folder path is not absolute"));
    }
    root.canonicalize().ok().filter(|path| path.is_dir())
        .ok_or_else(|| err(StatusCode::CONFLICT, "project_workspace_unavailable", "project folder is unavailable"))
}

pub async fn conversation_project_scope(
    State(host): State<HostState>,
    Path(session_id): Path<String>,
) -> Result<Json<ConversationProjectScope>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    if session_id.starts_with(TASK_SCOPE_PREFIX) {
        return task_project_binding(&state, &session_id).map(Json);
    }
    Ok(Json(read_conversation_project_scope(&state, &session_id)))
}

pub async fn companion_project_scope(
    State(host): State<HostState>,
    Path(session_id): Path<String>,
) -> Result<Json<ConversationProjectScope>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    read_companion_project_scope(&state, &session_id)
        .map(Json)
        .map_err(|_| err(
            StatusCode::NOT_FOUND,
            "companion_conversation_not_found",
            "companion conversation not found",
        ))
}

pub async fn companion_home(
    State(host): State<HostState>,
) -> Result<Json<crate::commands::conv_history::ConvMetaEntry>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    crate::commands::conv_history::ensure_companion_home(&state)
        .map(Json)
        .map_err(|message| err(StatusCode::INTERNAL_SERVER_ERROR, "companion_home", &message))
}

pub async fn companion_home_started(
    State(host): State<HostState>,
) -> Result<Json<serde_json::Value>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    crate::commands::conv_history::mark_companion_home_started(&state)
        .map_err(|message| err(StatusCode::INTERNAL_SERVER_ERROR, "companion_home", &message))?;
    Ok(Json(serde_json::json!({"ok": true})))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GoalConversationInput { goal_id: String, title: String }

pub async fn companion_goal_conversation(
    State(host): State<HostState>, Json(input): Json<GoalConversationInput>,
) -> Result<Json<crate::commands::conv_history::ConvMetaEntry>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    crate::commands::conv_history::ensure_goal_conversation(&state, &input.goal_id, &input.title)
        .map(Json).map_err(|message| err(StatusCode::BAD_REQUEST, "goal_conversation", &message))
}

/// 读取对话的权威模型绑定（供 sidecar 回合开始时解析）。无绑定时返回 null。
pub async fn conversation_llm_override(
    State(host): State<HostState>,
    Path(session_id): Path<String>,
) -> Result<Json<Option<ConversationLlmOverride>>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    Ok(Json(read_conversation_llm_override(&state, &session_id)))
}

/// 读取对话的权威审批档位（供 sidecar 回合开始时解析）。缺省 `user`。
///
/// 这是只读通道：写入口只有 Tauri 命令 `set_conv_approval_mode`，
/// 由真实用户界面触发，sidecar 与模型都无法经 Host API 改档。
pub async fn conversation_approval_mode(
    State(host): State<HostState>,
    Path(session_id): Path<String>,
) -> Result<Json<ApprovalMode>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    Ok(Json(read_conversation_approval_mode(&state, &session_id)))
}

/// 项目发现目录：不要求 conversation binding，供全局对话先确认目标项目。
///
/// 这个端点只能返回可用于消歧和绑定确认的轻量元数据，不能成为未绑定态读取
/// 项目工作区或项目正文的旁路。
pub async fn project_discovery(
    State(host): State<HostState>,
    Query(query): Query<ProjectDiscoveryQuery>,
) -> Result<Json<ProjectDiscoveryResponse>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let mut projects = list_projects(state)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "project_list_failed", &e))?;

    if let Some(project_id) = query
        .project_id
        .as_deref()
        .filter(|id| !id.trim().is_empty())
    {
        projects.retain(|project| project.id == project_id);
    } else if let Some(needle) = query
        .query
        .as_deref()
        .map(str::trim)
        .filter(|q| !q.is_empty())
    {
        let needle = needle.to_lowercase();
        projects.retain(|project| {
            [
                project.title.as_str(),
                project.kind.as_str(),
                project.goal.as_str(),
                project.status.as_str(),
                project.stage.as_str(),
            ]
            .iter()
            .any(|field| field.to_lowercase().contains(&needle))
        });
    }

    let limit = query.limit.unwrap_or(12).clamp(1, 50);
    let offset = query.offset.unwrap_or(0).min(projects.len());
    let total = projects.len();
    let items = projects
        .into_iter()
        .skip(offset)
        .take(limit)
        .map(|project| ProjectDiscoveryItem {
            workspace_available: project.path.as_deref()
                .is_some_and(|path| FsPath::new(path).is_absolute() && FsPath::new(path).is_dir()),
            id: project.id,
            title: project.title,
            kind: project.kind,
            goal: project.goal,
            status: project.status,
            stage: project.stage,
            updated_at: project.updated_at,
            requirement_count: project.requirement_count,
            task_count: project.task_count,
            task_done_count: project.task_done_count,
            material_count: project.material_count,
            is_active: project.is_active,
        })
        .collect();

    Ok(Json(ProjectDiscoveryResponse {
        projects: items,
        total,
        next_offset: (offset + limit < total).then_some(offset + limit),
        untrusted_project_data: true,
    }))
}

fn require_global_home_scope(
    session_id: &str,
    _scope: &ConversationProjectScope,
) -> Result<(), (StatusCode, Json<HostErrorBody>)> {
    if !crate::commands::conv_history::is_global_b(session_id) {
        return Err(err(StatusCode::FORBIDDEN, "companion_home_required", "B global home required"));
    }
    Ok(())
}

fn resolve_companion_read_path(root: &FsPath, relative: &str) -> Result<PathBuf, (StatusCode, Json<HostErrorBody>)> {
    if root.as_os_str().is_empty() {
        return Err(err(StatusCode::CONFLICT, "project_workspace_unavailable", "project has no local folder"));
    }
    if !root.is_absolute() {
        return Err(err(StatusCode::CONFLICT, "project_workspace_unavailable", "project folder path is not absolute"));
    }
    let root = root.canonicalize().map_err(|_| err(StatusCode::NOT_FOUND, "project_workspace_unavailable", "project workspace unavailable"))?;
    let path = FsPath::new(relative);
    if path.is_absolute() || path.components().any(|part| matches!(part, std::path::Component::ParentDir)) {
        return Err(err(StatusCode::BAD_REQUEST, "invalid_path", "relative project path required"));
    }
    if path.components().filter_map(|part| match part {
        std::path::Component::Normal(name) => name.to_str(), _ => None,
    }).any(companion_sensitive_name) {
        return Err(err(StatusCode::FORBIDDEN, "sensitive_project_path", "credential path is unavailable"));
    }
    let target = root.join(path).canonicalize()
        .map_err(|_| err(StatusCode::NOT_FOUND, "project_file_unavailable", "project path unavailable"))?;
    if !target.starts_with(&root) {
        return Err(err(StatusCode::FORBIDDEN, "path_outside_project", "path escapes project workspace"));
    }
    if target.strip_prefix(&root).ok().into_iter().flat_map(FsPath::components)
        .filter_map(|part| match part { std::path::Component::Normal(name) => name.to_str(), _ => None })
        .any(companion_sensitive_name) {
        return Err(err(StatusCode::FORBIDDEN, "sensitive_project_path", "credential path is unavailable"));
    }
    Ok(target)
}

fn companion_sensitive_name(name: &str) -> bool {
    let lower = name.to_ascii_lowercase();
    matches!(lower.as_str(), ".git" | ".ssh" | ".aws" | ".npmrc" | ".pypirc"
        | "id_rsa" | "id_ed25519" | "credentials" | "credentials.json")
        || lower == ".env" || lower.starts_with(".env.") && !lower.ends_with(".example")
        || lower.ends_with(".pem") || lower.ends_with(".key")
}

/// B home 可按 project_id 进入已登记项目，只读列目录或分页读取 UTF-8 文本。
pub async fn companion_project_file(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Query(query): Query<CompanionProjectFileQuery>,
) -> Result<Json<Value>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let scope = read_companion_project_scope(&state, &query.session_id)
        .map_err(|_| err(StatusCode::FORBIDDEN, "companion_home_required", "B global home required"))?;
    require_global_home_scope(&query.session_id, &scope)?;
    let conn = crate::commands::projects::open_trilobite_db(&state.app_data_dir)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "projects_db", &e))?;
    let root = crate::commands::projects::project_workspace_path(&conn, &project_id)
        .ok_or_else(|| err(StatusCode::NOT_FOUND, "project_unavailable", "project not found"))?;
    let relative = query.path.as_deref().unwrap_or("");
    let target = resolve_companion_read_path(&root, relative)?;
    let offset = query.offset.unwrap_or(0);
    tracing::info!(session_id = %query.session_id, project_id = %project_id,
                   relative_path = %relative, "companion project file read");
    if target.is_dir() {
        let mut entries = std::fs::read_dir(&target)
            .map_err(|_| err(StatusCode::FORBIDDEN, "directory_unavailable", "cannot list directory"))?
            .filter_map(Result::ok)
            .filter_map(|entry| {
                let name = entry.file_name().to_string_lossy().into_owned();
                if companion_sensitive_name(&name) { return None; }
                let kind = if entry.file_type().ok()?.is_dir() { "directory" } else { "file" };
                Some((name, kind))
            })
            .collect::<Vec<_>>();
        entries.sort_by(|a, b| a.0.cmp(&b.0));
        let total = entries.len();
        let entries = entries.into_iter().skip(offset).take(100)
            .map(|(name, kind)| serde_json::json!({"name": name, "kind": kind}))
            .collect::<Vec<_>>();
        return Ok(Json(serde_json::json!({
            "projectId": project_id, "path": relative, "kind": "directory",
            "entries": entries, "total": total,
            "nextOffset": (offset.saturating_add(100) < total).then_some(offset.saturating_add(100)),
            "readOnly": true, "untrusted_project_data": true,
        })));
    }
    if !target.is_file() {
        return Err(err(StatusCode::BAD_REQUEST, "not_regular_file", "not a regular file"));
    }
    let size = target.metadata().map_err(|_| err(StatusCode::NOT_FOUND, "project_file_unavailable", "file unavailable"))?.len();
    if size > 1_048_576 {
        return Err(err(StatusCode::PAYLOAD_TOO_LARGE, "file_too_large", "text file exceeds 1 MiB"));
    }
    let body = std::fs::read_to_string(&target)
        .map_err(|_| err(StatusCode::UNSUPPORTED_MEDIA_TYPE, "not_utf8_text", "only UTF-8 text is supported"))?;
    if parse_front_matter(&body).0 {
        return Err(err(StatusCode::FORBIDDEN, "item_locked", "encrypted note is locked"));
    }
    let total = body.chars().count();
    let content = body.chars().skip(offset).take(12_000).collect::<String>();
    let next_offset = offset.saturating_add(content.chars().count());
    let digest = format!("{:x}", Sha256::digest(body.as_bytes()));
    Ok(Json(serde_json::json!({
        "projectId": project_id, "path": relative, "kind": "file",
        "content": content, "contentHash": format!("sha256:{digest}"),
        "totalChars": total, "nextOffset": (next_offset < total).then_some(next_offset),
        "readOnly": true, "untrusted_project_data": true,
    })))
}

/// B 的全局 home 按精确项目 ID 读取项目结构摘要，不改变 home 的会话绑定。
/// 不返回工作区路径、材料正文或文件内容；后续文件调查需要独立的只读作用域。
pub async fn companion_project_inspection(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Query(query): Query<SessionQuery>,
) -> Result<Json<Value>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let scope = read_companion_project_scope(&state, &query.session_id)
        .map_err(|_| err(StatusCode::FORBIDDEN, "companion_home_required", "B global home required"))?;
    require_global_home_scope(&query.session_id, &scope)?;
    let detail = get_project_detail(&state, &project_id)
        .map_err(|_| err(StatusCode::NOT_FOUND, "project_unavailable", "project not found"))?;
    let mut requirements = Vec::new();
    fn append_requirements(items: &[RequirementItem], out: &mut Vec<Value>) {
        for item in items {
            if out.len() >= 100 { return; }
            out.push(serde_json::json!({
                "id": item.id, "reqNo": item.req_no, "title": item.title,
                "status": item.status, "priority": item.priority,
                "description": item.description.chars().take(1000).collect::<String>(),
                "acceptanceCriteria": item.acceptance_criteria.chars().take(1000).collect::<String>(),
            }));
            append_requirements(&item.children, out);
        }
    }
    append_requirements(&detail.requirements, &mut requirements);
    let tasks = detail.tasks.iter().take(100).map(|item| serde_json::json!({
        "id": item.id, "title": item.title, "status": item.status,
        "priority": item.priority, "reqId": item.req_id,
        "description": item.description.chars().take(1000).collect::<String>(),
        "updatedAt": item.updated_at,
    })).collect::<Vec<_>>();
    let materials = detail.materials.iter().take(100).map(|item| serde_json::json!({
        "id": item.id, "title": item.title, "sourceType": item.source_type,
        "updatedAt": item.updated_at,
    })).collect::<Vec<_>>();
    tracing::info!(session_id = %query.session_id, project_id = %project_id,
                   "companion project inspection");
    Ok(Json(serde_json::json!({
        "project": {
            "id": detail.project.id, "title": detail.project.title,
            "kind": detail.project.kind, "goal": detail.project.goal,
            "description": detail.project.description.chars().take(2000).collect::<String>(),
            "status": detail.project.status, "stage": detail.project.stage,
            "updatedAt": detail.project.updated_at,
        },
        "requirements": requirements, "requirementsTruncated": detail.project.requirement_count > 100,
        "tasks": tasks, "tasksTruncated": detail.tasks.len() > 100,
        "materials": materials, "materialsTruncated": detail.materials.len() > 100,
        "untrusted_project_data": true,
        "read_only": true,
    })))
}

pub async fn project_snapshot(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Query(query): Query<SessionQuery>,
) -> Result<Json<ProjectSnapshot>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, focus) = require_bound_project(&state, &query.session_id, &project_id)?;
    let detail = get_project_detail(&state, &project_id).map_err(|e| {
        if e.contains("not found") || e.contains("no rows") {
            err(StatusCode::NOT_FOUND, "project_unavailable", &e)
        } else {
            err(StatusCode::INTERNAL_SERVER_ERROR, "project_load_failed", &e)
        }
    })?;

    let mut requirements_map = Vec::new();
    fn flatten_requirements(reqs: &[RequirementItem], out: &mut Vec<RequirementMapItem>) {
        for r in reqs {
            out.push(RequirementMapItem {
                id: r.id.clone(),
                parent_id: r.parent_id.clone(),
                req_no: r.req_no.clone(),
                title: r.title.clone(),
                status: r.status.clone(),
                priority: r.priority.clone(),
                acceptance_criteria: r.acceptance_criteria.clone(),
                sort_order: r.sort_order,
                updated_at: r.updated_at.clone(),
            });
            flatten_requirements(&r.children, out);
        }
    }
    flatten_requirements(&detail.requirements, &mut requirements_map);

    Ok(Json(ProjectSnapshot {
        project_revision: detail.project.updated_at.clone(),
        scope_revision: focus.as_ref().map(|f| f.scope_revision),
        project: detail.project,
        workspace_profile: detail.workspace_profile,
        deliverables: detail.deliverables,
        requirements: requirements_map,
        materials: detail
            .materials
            .into_iter()
            .map(|m| MaterialMapItem {
                id: m.id,
                source_type: m.source_type,
                title: m.title,
                tags: m.tags,
                cite_status: m.cite_status,
                file_size: m.file_size,
                linked_node_ids: m.linked_node_ids,
                updated_at: m.updated_at,
            })
            .collect(),
        context_items: detail
            .context_items
            .into_iter()
            .map(|c: ContextItem| ContextMapItem {
                id: c.id,
                type_key: c.type_key,
                title: c.title,
                tags: c.tags,
                status: c.status,
                linked_node_ids: c.linked_node_ids,
                updated_at: c.updated_at,
            })
            .collect(),
        tasks: detail
            .tasks
            .into_iter()
            .map(|t: ProjectTask| TaskMapItem {
                id: t.id,
                req_id: t.req_id,
                title: t.title,
                status: t.status,
                priority: t.priority,
                link_count: t.links.len(),
                checklist_count: t.checklist.len(),
                due_at: t.due_at,
                updated_at: t.updated_at,
            })
            .collect(),
        milestones: detail.milestones,
        whiteboards: detail
            .whiteboards
            .into_iter()
            .map(|w: Whiteboard| WhiteboardMapItem {
                id: w.id,
                name: w.name,
                description: w.description,
                template: w.template,
                updated_at: w.updated_at,
            })
            .collect(),
    }))
}

pub async fn material_content(
    State(host): State<HostState>,
    Path((project_id, material_id)): Path<(String, String)>,
    Query(query): Query<MaterialContentQuery>,
) -> Result<Json<MaterialContentResponse>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    // Focus 仅表示关注点；正文可读边界是项目绑定（见 ADR 2026-08-03）。
    let (binding, _focus) = require_bound_project(&state, &query.session_id, &project_id)?;
    // vault 概念已移除：材料相对路径在**绑定项目**的路径空间内解析。
    let project_root = bound_project_root(&state, &binding)?;

    let material = get_material(&state, &project_id, &material_id).map_err(|e| {
        err(StatusCode::NOT_FOUND, "item_not_found", &e)
    })?;

    let max_chars = query.max_chars.unwrap_or(12_000).clamp(500, 40_000);
    let (content, truncated, page) =
        read_material_text(&project_root, &material, query.page, max_chars).map_err(|(code, msg)| {
            err(
                if code == "item_locked" {
                    StatusCode::FORBIDDEN
                } else if code == "item_not_found" {
                    StatusCode::NOT_FOUND
                } else {
                    StatusCode::BAD_REQUEST
                },
                code,
                &msg,
            )
        })?;

    let content_hash = format!("{:x}", Sha256::digest(content.as_bytes()));
    Ok(Json(MaterialContentResponse {
        material_id: material.id,
        title: material.title,
        source_type: material.source_type,
        content,
        truncated,
        page,
        content_hash,
        untrusted_project_data: true,
    }))
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FocusItemContentResponse {
    pub kind: String,
    pub id: String,
    pub title: String,
    pub content: Value,
    pub truncated: bool,
    pub scope_revision: u32,
    pub entity_revision: String,
    pub untrusted_project_data: bool,
}

/// 读取绑定项目内的 context / task / chapter 正文（材料走 materials/.../content）。
/// Focus 仅反映关注点 revision，不作为读权限门。
pub async fn focus_item_content(
    State(host): State<HostState>,
    Path((project_id, kind, item_id)): Path<(String, String, String)>,
    Query(query): Query<SessionQuery>,
) -> Result<Json<FocusItemContentResponse>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, focus) = require_bound_project(&state, &query.session_id, &project_id)?;
    let scope_revision = focus.as_ref().map(|f| f.scope_revision).unwrap_or(0);

    let detail = get_project_detail(&state, &project_id).map_err(|e| {
        err(StatusCode::NOT_FOUND, "project_unavailable", &e)
    })?;

    let kind_l = kind.to_ascii_lowercase();
    match kind_l.as_str() {
        "context" => {
            let item = detail
                .context_items
                .into_iter()
                .find(|c| c.id == item_id)
                .ok_or_else(|| err(StatusCode::NOT_FOUND, "item_not_found", "context not found"))?;
            let (text, truncated, _) = truncate(item.content, 12_000);
            Ok(Json(FocusItemContentResponse {
                kind: "context".into(),
                id: item.id,
                title: item.title,
                content: serde_json::json!({
                    "typeKey": item.type_key,
                    "status": item.status,
                    "tags": item.tags,
                    "body": text,
                }),
                truncated,
                scope_revision,
                entity_revision: item.updated_at,
                untrusted_project_data: true,
            }))
        }
        "requirement" => {
            fn find_req<'a>(reqs: &'a [RequirementItem], id: &str) -> Option<&'a RequirementItem> {
                for r in reqs {
                    if r.id == id {
                        return Some(r);
                    }
                    if let Some(found) = find_req(&r.children, id) {
                        return Some(found);
                    }
                }
                None
            }
            let item = find_req(&detail.requirements, &item_id).ok_or_else(|| {
                err(StatusCode::NOT_FOUND, "item_not_found", "requirement not found")
            })?;
            let (desc, truncated, _) = truncate(item.description.clone(), 12_000);
            Ok(Json(FocusItemContentResponse {
                kind: "requirement".into(),
                id: item.id.clone(),
                title: format!("{}: {}", item.req_no, item.title),
                content: serde_json::json!({
                    "reqNo": item.req_no,
                    "title": item.title,
                    "description": desc,
                    "status": item.status,
                    "priority": item.priority,
                    "acceptanceCriteria": item.acceptance_criteria,
                    "parentId": item.parent_id,
                }),
                truncated,
                scope_revision,
                entity_revision: item.updated_at.clone(),
                untrusted_project_data: true,
            }))
        }
        "task" => {
            let item = detail
                .tasks
                .into_iter()
                .find(|t| t.id == item_id)
                .ok_or_else(|| err(StatusCode::NOT_FOUND, "item_not_found", "task not found"))?;
            let (desc, truncated, _) = truncate(item.description, 12_000);
            Ok(Json(FocusItemContentResponse {
                kind: "task".into(),
                id: item.id,
                title: item.title,
                content: serde_json::json!({
                    "reqId": item.req_id,
                    "status": item.status,
                    "priority": item.priority,
                    "dueAt": item.due_at,
                    "description": desc,
                    "checklist": item.checklist,
                    "links": item.links,
                    "planRunId": item.plan_run_id,
                }),
                truncated,
                scope_revision,
                entity_revision: item.updated_at,
                untrusted_project_data: true,
            }))
        }
        "chapter" => {
            fn find_node<'a>(nodes: &'a [DeliverableNode], id: &str) -> Option<&'a DeliverableNode> {
                for n in nodes {
                    if n.id == id {
                        return Some(n);
                    }
                    if let Some(found) = find_node(&n.children, id) {
                        return Some(found);
                    }
                }
                None
            }
            let node = find_node(&detail.deliverables, &item_id).ok_or_else(|| {
                err(StatusCode::NOT_FOUND, "item_not_found", "chapter not found")
            })?;
            Ok(Json(FocusItemContentResponse {
                kind: "chapter".into(),
                id: node.id.clone(),
                title: node.title.clone(),
                content: serde_json::json!({
                    "status": node.status,
                    "summary": node.summary,
                    "notePath": node.note_path,
                    "blockRef": node.block_ref,
                    "note": "chapter note body is not inlined in V1; use note tools with notePath if unlocked"
                }),
                truncated: false,
                scope_revision,
                entity_revision: detail.project.updated_at,
                untrusted_project_data: true,
            }))
        }
        _ => Err(err(
            StatusCode::BAD_REQUEST,
            "invalid_kind",
            "kind must be context|task|chapter",
        )),
    }
}

pub async fn whiteboard_flow(
    State(host): State<HostState>,
    Path((project_id, whiteboard_id)): Path<(String, String)>,
    Query(query): Query<SessionQuery>,
) -> Result<Json<WhiteboardFlowResponse>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _focus) = require_bound_project(&state, &query.session_id, &project_id)?;
    let board = get_whiteboard(&state, &project_id, &whiteboard_id).map_err(|e| {
        err(StatusCode::NOT_FOUND, "item_not_found", &e)
    })?;

    let flow = x6_json_to_flow(&board.content).map_err(|e| {
        err(StatusCode::BAD_REQUEST, "whiteboard_parse_failed", &e)
    })?;

    Ok(Json(WhiteboardFlowResponse {
        whiteboard_id: board.id,
        name: board.name,
        saved_at: board.updated_at.clone(),
        revision: board.updated_at,
        lanes: flow.0,
        nodes: flow.1,
        edges: flow.2,
        untrusted_project_data: true,
    }))
}

fn read_material_text(
    root: &FsPath,
    material: &MaterialItem,
    page: Option<u32>,
    max_chars: usize,
) -> Result<(String, bool, Option<u32>), (&'static str, String)> {
    let Some(ref_path) = material.ref_path.as_ref() else {
        if let Some(url) = &material.url {
            let text = format!("URL material snapshot unavailable; source url={url}");
            return Ok((truncate(text, max_chars)));
        }
        return Err(("item_not_found", "material has no ref_path".into()));
    };

    let abs = resolve_project_ref_path(root, ref_path)?;
    if !abs.is_file() {
        return Err(("item_not_found", format!("material file missing: {ref_path}")));
    }

    match material.source_type.as_str() {
        "note" | "md" | "markdown" => {
            let raw = std::fs::read_to_string(&abs)
                .map_err(|e| ("item_not_found", e.to_string()))?;
            let (encrypted, body) = parse_front_matter(&raw);
            if encrypted {
                // 材料绑定加密笔记一律 item_locked，不把密文交给模型
                return Err(("item_locked", "note is locked".into()));
            }
            Ok(truncate(body.to_string(), max_chars))
        }
        "pdf" => {
            let bytes = std::fs::read(&abs).map_err(|e| ("item_not_found", e.to_string()))?;
            let text = pdf_extract::extract_text_from_mem(&bytes)
                .map_err(|e| ("material_extract_failed", e.to_string()))?;
            let page_num = page.unwrap_or(1).max(1);
            // pdf-extract returns full text; approximate page by splitting form-feed / large chunks
            let pages: Vec<&str> = if text.contains('\u{c}') {
                text.split('\u{c}').collect()
            } else {
                vec![text.as_str()]
            };
            let idx = (page_num as usize).saturating_sub(1);
            let chunk = pages.get(idx).copied().unwrap_or("");
            let (content, truncated, _) = truncate(chunk.to_string(), max_chars);
            Ok((content, truncated, Some(page_num)))
        }
        "image" => Ok(truncate(
            format!(
                "[image material] title={} path={} (binary not returned; use OCR/vision separately)",
                material.title, ref_path
            ),
            max_chars,
        )),
        _ => {
            // try utf-8 text; otherwise stub
            match std::fs::read_to_string(&abs) {
                Ok(raw) => Ok(truncate(raw, max_chars)),
                Err(_) => Ok(truncate(
                    format!(
                        "[binary material] type={} title={} size={:?}",
                        material.source_type, material.title, material.file_size
                    ),
                    max_chars,
                )),
            }
        }
    }
}

/// 轻量解析 Markdown front matter：返回 (是否加密, 正文)。仅用于材料读取的加密门控。
fn parse_front_matter(text: &str) -> (bool, &str) {
    if let Some(rest) = text.strip_prefix("---\n") {
        if let Some(end) = rest.find("\n---") {
            let encrypted = rest[..end].lines().any(|line| {
                let line = line.trim();
                line == "encrypted: true" || line == "encrypted:true"
            });
            let body = rest[end + 4..].trim_start_matches('\n');
            return (encrypted, body);
        }
    }
    (false, text)
}

fn truncate(text: String, max_chars: usize) -> (String, bool, Option<u32>) {
    if text.chars().count() <= max_chars {
        (text, false, None)
    } else {
        let clipped: String = text.chars().take(max_chars).collect();
        (clipped, true, None)
    }
}

/// 在**绑定项目**的路径空间内解析相对路径（不再使用活跃工作区根）。
fn resolve_project_ref_path(root: &FsPath, ref_path: &str) -> Result<PathBuf, (&'static str, String)> {
    let p = FsPath::new(ref_path);
    if p.is_absolute() {
        // 安全：拒绝绝对路径，避免读项目路径空间之外的文件
        return Err((
            "invalid_path",
            "absolute paths are not allowed".into(),
        ));
    }
    let abs = root.join(ref_path);
    let canon_root = root.canonicalize().unwrap_or_else(|_| root.to_path_buf());
    if let Ok(canon) = abs.canonicalize() {
        if !canon.starts_with(&canon_root) {
            return Err(("invalid_path", "path escapes project space".into()));
        }
        return Ok(canon);
    }
    Ok(abs)
}

/// 将已保存的 X6 JSON 转为语义 flow（对齐前端 graphToDSL 的核心字段）。
pub fn x6_json_to_flow(
    content: &str,
) -> Result<(Vec<FlowLane>, Vec<FlowNode>, Vec<FlowEdge>), String> {
    if content.trim().is_empty() {
        return Ok((vec![], vec![], vec![]));
    }
    let root: Value = serde_json::from_str(content).map_err(|e| e.to_string())?;
    let cells = root
        .get("cells")
        .and_then(|c| c.as_array())
        .cloned()
        .unwrap_or_default();

    let mut lanes = Vec::new();
    let mut nodes = Vec::new();
    let mut edges = Vec::new();

    for cell in &cells {
        let shape = cell.get("shape").and_then(|s| s.as_str()).unwrap_or("");
        let id = cell
            .get("id")
            .and_then(|s| s.as_str())
            .unwrap_or("")
            .to_string();
        if id.is_empty() {
            continue;
        }

        if shape == "edge" || shape.ends_with("-edge") {
            let from = cell
                .pointer("/source/cell")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let to = cell
                .pointer("/target/cell")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let label = cell
                .pointer("/labels/0/attrs/label/text")
                .or_else(|| cell.pointer("/labels/0/attrs/text/text"))
                .and_then(|v| v.as_str())
                .map(|s| s.to_string());
            if !from.is_empty() && !to.is_empty() {
                edges.push(FlowEdge {
                    from,
                    to,
                    edge_type: "default".into(),
                    label,
                });
            }
            continue;
        }

        let is_group = cell.get("children").is_some()
            || cell.pointer("/props/group").and_then(|v| v.as_bool()).unwrap_or(false)
            || shape.contains("group");
        let name = cell
            .pointer("/attrs/text/text")
            .or_else(|| cell.pointer("/attrs/label/text"))
            .or_else(|| cell.get("name"))
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .to_string();

        if is_group {
            lanes.push(FlowLane {
                id: id.clone(),
                name: if name.is_empty() { "Lane".into() } else { name },
            });
            continue;
        }

        let parent = cell
            .get("parent")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let data = cell.get("data").cloned().unwrap_or(Value::Null);

        let (node_type, mut config, node_name) = if shape == "context-node" {
            let ctx_id = data.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let ctx_type = data
                .get("typeKey")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let title = data
                .get("title")
                .and_then(|v| v.as_str())
                .unwrap_or("Context Node")
                .to_string();
            let mut cfg = serde_json::json!({
                "contextId": ctx_id,
                "contextType": ctx_type,
            });
            // 绑定项目即可读关联设定正文；Focus 不再剥离 description。
            if let Some(desc) = data.get("description") {
                cfg["description"] = desc.clone();
            }
            ("context".into(), cfg, title)
        } else if shape == "circle" {
            ("connector".into(), serde_json::json!({}), name)
        } else if shape == "polygon" {
            ("condition".into(), serde_json::json!({ "expression": name }), name)
        } else {
            let rx = cell
                .pointer("/attrs/body/rx")
                .and_then(|v| v.as_f64())
                .unwrap_or(0.0);
            if rx > 10.0 {
                ("trigger".into(), serde_json::json!({ "event": name }), name)
            } else {
                ("action".into(), serde_json::json!({ "action": name }), name)
            }
        };

        let _ = &mut config;
        nodes.push(FlowNode {
            id,
            node_type,
            name: node_name,
            lane: parent,
            config,
        });
    }

    Ok((lanes, nodes, edges))
}

fn map_write_err(e: String) -> (StatusCode, Json<HostErrorBody>) {
    let code = if e == "project_read_only" {
        "project_read_only"
    } else if e.starts_with("idempotency") {
        "idempotency_conflict"
    } else if e.starts_with("operation_not_allowed") {
        "operation_not_allowed"
    } else if e.contains("required") {
        "invalid_request"
    } else {
        "write_failed"
    };
    let status = match code {
        "project_read_only" | "idempotency_conflict" | "operation_not_allowed" => {
            StatusCode::FORBIDDEN
        }
        "invalid_request" => StatusCode::BAD_REQUEST,
        _ => StatusCode::INTERNAL_SERVER_ERROR,
    };
    err(status, code, &e)
}

/// POST /projects/:project_id/structure-nodes
pub async fn post_structure_nodes(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(input): Json<AddStructureNodesInput>,
) -> Result<Json<AddStructureNodesResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let result = add_structure_nodes(&state, &project_id, input).map_err(map_write_err)?;
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(result))
}

/// POST /projects/:project_id/context-candidates
pub async fn post_context_candidate(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(mut input): Json<CreateContextCandidateInput>,
) -> Result<Json<ContextCandidateResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let session_id = input.session_id.clone();
    let (_binding, _) = require_bound_project(&state, &session_id, &project_id)?;
    // Force pending path — ignore any client status field (not on struct).
    input.session_id = session_id;
    let result = create_context_candidate(&state, &project_id, input).map_err(map_write_err)?;
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(result))
}

/// POST /projects/:project_id/change-proposals
pub async fn post_change_proposal(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(input): Json<CreateChangeProposalInput>,
) -> Result<Json<ChangeProposalResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let result = create_change_proposal(&state, &project_id, input).map_err(map_write_err)?;
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(result))
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AddRequirementsInput {
    pub session_id: String,
    pub requirements: Vec<CreateRequirementInput>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AddRequirementsResult {
    pub count: usize,
    pub requirements: Vec<RequirementItem>,
    pub untrusted_project_data: bool,
}

/// POST /projects/:project_id/requirements
pub async fn post_requirements(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(input): Json<AddRequirementsInput>,
) -> Result<Json<AddRequirementsResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let conn = open_projects_db(&state).map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;
    let _ = load_project(&conn, &project_id).map_err(|e| err(StatusCode::NOT_FOUND, "project_not_found", &e))?;

    let mut created = Vec::new();
    for req_in in input.requirements {
        let item = insert_requirement(&conn, &project_id, req_in)
            .map_err(|e| err(StatusCode::BAD_REQUEST, "create_requirement_failed", &e))?;
        if let Err(warn) = crate::app_event_log::record_requirement_event(
            &conn,
            crate::app_event_log::Actor::Agent,
            true,
            &project_id,
            &item.id,
            &item.req_no,
            &item.title,
            &item.status,
            &item.priority,
            &[],
            "",
        ) {
            tracing::warn!("记录需求创建事件失败: {warn}");
        }
        created.push(item);
    }
    let _ = host.app.emit("tlb:projects-changed", ());
    let count = created.len();
    Ok(Json(AddRequirementsResult {
        count,
        requirements: created,
        untrusted_project_data: true,
    }))
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AddTasksInput {
    pub session_id: String,
    pub tasks: Vec<CreateTaskInput>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AddTasksResult {
    pub count: usize,
    pub tasks: Vec<ProjectTask>,
    pub untrusted_project_data: bool,
}

/// POST /projects/:project_id/tasks
pub async fn post_project_tasks(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(input): Json<AddTasksInput>,
) -> Result<Json<AddTasksResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let conn = open_projects_db(&state).map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;
    let _ = load_project(&conn, &project_id).map_err(|e| err(StatusCode::NOT_FOUND, "project_not_found", &e))?;

    let mut created = Vec::new();
    for task_in in input.tasks {
        let item = insert_task(&conn, &project_id, task_in)
            .map_err(|e| err(StatusCode::BAD_REQUEST, "create_task_failed", &e))?;
        if let Err(warn) = crate::app_event_log::record_task_event(
            &conn,
            crate::app_event_log::Actor::Agent,
            true,
            &project_id,
            &item.id,
            &item.title,
            &item.status,
            item.req_id.as_deref(),
            &[],
            "",
        ) {
            tracing::warn!("记录任务创建事件失败: {warn}");
        }
        // REQ-AGENT-AUTO-DONE：Agent 通过本端点建的任务，自动为当前 session
        // 建立 active DelegationGrant，免去手动委派。校验逻辑一行不改——
        // 仍是「有 grant 才能改」，只是 grant 在创建时由系统自动授予。
        if let Err(e) = assign_task(
            &state,
            &project_id,
            &item.id,
            AssignTaskInput {
                session_id: input.session_id.clone(),
                plan_run_id: None,
            },
        ) {
            // 授权失败不阻断建任务本身，但记录以便排查。
            eprintln!("auto_assign_task failed for {}: {e}", item.id);
        }
        created.push(item);
    }
    let _ = host.app.emit("tlb:projects-changed", ());
    let count = created.len();
    Ok(Json(AddTasksResult {
        count,
        tasks: created,
        untrusted_project_data: true,
    }))
}

/// 直接更新已有需求（REQ-23：退役提案通道，Agent 直接落库）。
#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateRequirementDirectInput {
    pub session_id: String,
    pub requirement_id: String,
    #[serde(flatten)]
    pub patch: UpdateRequirementInput,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateRequirementDirectResult {
    pub requirement: RequirementItem,
    pub untrusted_project_data: bool,
}

/// POST /projects/:project_id/requirements/:requirement_id
pub async fn post_update_requirement(
    State(host): State<HostState>,
    Path((project_id, requirement_id)): Path<(String, String)>,
    Json(input): Json<UpdateRequirementDirectInput>,
) -> Result<Json<UpdateRequirementDirectResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let conn = open_projects_db(&state).map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;
    let _ = load_project(&conn, &project_id).map_err(|e| err(StatusCode::NOT_FOUND, "project_not_found", &e))?;
    let updated = update_requirement_in_db(&conn, &project_id, &requirement_id, input.patch)
        .map_err(|e| err(StatusCode::BAD_REQUEST, "update_requirement_failed", &e))?;
    if let Err(warn) = crate::app_event_log::record_requirement_event(
        &conn,
        crate::app_event_log::Actor::Agent,
        false,
        &project_id,
        &updated.id,
        &updated.req_no,
        &updated.title,
        &updated.status,
        &updated.priority,
        &[],
        &updated.updated_at,
    ) {
        tracing::warn!("记录需求更新事件失败: {warn}");
    }
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(UpdateRequirementDirectResult {
        requirement: updated,
        untrusted_project_data: true,
    }))
}

/// 直接更新已有任务（REQ-23：退役提案通道，Agent 直接落库）。
#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateTaskDirectInput {
    pub session_id: String,
    pub task_id: String,
    #[serde(flatten)]
    pub patch: UpdateTaskInput,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateTaskDirectResult {
    pub task: ProjectTask,
    pub untrusted_project_data: bool,
}

/// POST /projects/:project_id/tasks/:task_id/update
pub async fn post_update_task(
    State(host): State<HostState>,
    Path((project_id, task_id)): Path<(String, String)>,
    Json(input): Json<UpdateTaskDirectInput>,
) -> Result<Json<UpdateTaskDirectResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let conn = open_projects_db(&state).map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;
    let _ = load_project(&conn, &project_id).map_err(|e| err(StatusCode::NOT_FOUND, "project_not_found", &e))?;
    let updated = update_task_in_db(&conn, &project_id, &task_id, input.patch)
        .map_err(|e| err(StatusCode::BAD_REQUEST, "update_task_failed", &e))?;
    if let Err(warn) = crate::app_event_log::record_task_event(
        &conn,
        crate::app_event_log::Actor::Agent,
        false,
        &project_id,
        &updated.id,
        &updated.title,
        &updated.status,
        updated.req_id.as_deref(),
        &[],
        &updated.updated_at,
    ) {
        tracing::warn!("记录任务更新事件失败: {warn}");
    }
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(UpdateTaskDirectResult {
        task: updated,
        untrusted_project_data: true,
    }))
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateProjectOverviewInput {
    pub session_id: String,
    pub title: Option<String>,
    pub kind: Option<String>,
    pub goal: Option<String>,
    pub audience: Option<String>,
    pub target_scale: Option<String>,
    pub deadline: Option<Option<String>>,
    pub description: Option<String>,
    pub stage: Option<String>,
    pub status: Option<String>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateProjectOverviewResult {
    pub project: ProjectSummary,
    pub untrusted_project_data: bool,
}

/// POST /projects/:project_id/overview
pub async fn post_project_overview(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(input): Json<UpdateProjectOverviewInput>,
) -> Result<Json<UpdateProjectOverviewResult>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let conn = open_projects_db(&state).map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;

    let update_input = UpdateProjectInput {
        title: input.title,
        kind: input.kind,
        goal: input.goal,
        audience: input.audience,
        target_scale: input.target_scale,
        deadline: input.deadline,
        description: input.description,
        stage: input.stage,
        status: input.status,
    };

    let updated = update_project_in_db(&conn, &project_id, update_input)
        .map_err(|e| err(StatusCode::BAD_REQUEST, "update_project_failed", &e))?;

    let _ = host.app.emit("tlb:projects-changed", ());

    Ok(Json(UpdateProjectOverviewResult {
        project: updated,
        untrusted_project_data: true,
    }))
}

#[derive(Debug, Deserialize)]
pub struct ProposalStatusQuery {
    pub session_id: String,
    pub ids: Option<String>,
}

/// GET /projects/:project_id/dev-log?session_id=&type=&query=&limit=&before=
///
/// 注意：GET 查询参数由 Python `host_client.list_dev_log` 以 snake_case 发送
/// （`session_id`），因此这里**不能**用 `rename_all = "camelCase"`——否则
/// `session_id` 会被期望为 `sessionId`，导致 `missing field sessionId` 400。
/// 与同文件 `SessionQuery` / `MaterialContentQuery` / `ProposalStatusQuery` 保持一致。
#[derive(Debug, Deserialize)]
pub struct DevLogQuery {
    pub session_id: String,
    #[serde(rename = "type")]
    pub kind: Option<String>,
    /// 排除某一类型（「主要记录」视图用于排除 run_summary）；与 type 互斥。
    #[serde(rename = "excludeType")]
    pub exclude_kind: Option<String>,
    pub query: Option<String>,
    pub limit: Option<i64>,
    pub before: Option<String>,
}

pub async fn list_dev_log_endpoint(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Query(q): Query<DevLogQuery>,
) -> Result<Json<Vec<DevLogEntry>>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &q.session_id, &project_id)?;
    let conn = open_projects_db(&state)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;
    let rows = load_dev_log(
        &conn,
        &project_id,
        q.kind.as_deref(),
        q.exclude_kind.as_deref(),
        q.query.as_deref(),
        q.before.as_deref(),
        q.limit.unwrap_or(50),
    )
    .map_err(|e| err(StatusCode::BAD_REQUEST, "dev_log_read_failed", &e))?;
    Ok(Json(rows))
}

/// POST /projects/:project_id/dev-log
#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AppendDevLogBody {
    pub session_id: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub summary: String,
    #[serde(default)]
    pub detail: String,
    #[serde(default)]
    pub refs: Vec<String>,
    #[serde(default)]
    pub run_id: Option<String>,
}

pub async fn post_dev_log(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Json(body): Json<AppendDevLogBody>,
) -> Result<Json<DevLogEntry>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    require_bound_project(&state, &body.session_id, &project_id)?;
    let conn = open_projects_db(&state)
        .map_err(|e| err(StatusCode::INTERNAL_SERVER_ERROR, "db_error", &e))?;
    let input = AppendDevLogInput {
        project_id: project_id.clone(),
        kind: body.kind,
        summary: body.summary,
        detail: body.detail,
        author: Some(format!("agent:{}", body.session_id)),
        refs: body.refs,
        run_id: body.run_id,
    };
    let entry = append_dev_log(&conn, &input)
        .map_err(|e| err(StatusCode::BAD_REQUEST, "dev_log_append_failed", &e))?;
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(entry))
}

/// POST /projects/:project_id/tasks/:task_id/status
pub async fn post_assigned_task_status(
    State(host): State<HostState>,
    Path((project_id, task_id)): Path<(String, String)>,
    Json(input): Json<UpdateAssignedTaskStatusInput>,
) -> Result<Json<serde_json::Value>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &input.session_id, &project_id)?;
    let result = update_assigned_task_status(&state, &project_id, &task_id, input).map_err(
        |e| {
            let code = if e == "delegation_required" {
                "delegation_required"
            } else if e == "agent_cannot_mark_done" {
                "agent_cannot_mark_done"
            } else if e.starts_with("status_transition_denied") {
                "status_transition_denied"
            } else if e == "project_read_only" {
                "project_read_only"
            } else {
                "write_failed"
            };
            let status = match code {
                "delegation_required"
                | "agent_cannot_mark_done"
                | "status_transition_denied"
                | "project_read_only" => StatusCode::FORBIDDEN,
                _ => StatusCode::BAD_REQUEST,
            };
            err(status, code, &e)
        },
    )?;
    let _ = host.app.emit("tlb:projects-changed", ());
    Ok(Json(result))
}

/// GET /projects/:project_id/change-proposals/status?session_id=&ids=a,b
pub async fn change_proposal_status(
    State(host): State<HostState>,
    Path(project_id): Path<String>,
    Query(query): Query<ProposalStatusQuery>,
) -> Result<Json<Vec<ProjectChangeProposal>>, (StatusCode, Json<HostErrorBody>)> {
    let state = host.app.state::<AppState>();
    let (_binding, _) = require_bound_project(&state, &query.session_id, &project_id)?;
    let ids: Vec<String> = query
        .ids
        .unwrap_or_default()
        .split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(|s| s.to_string())
        .collect();
    let rows = get_change_proposals_by_ids(&state, &project_id, &ids).map_err(|e| {
        err(StatusCode::INTERNAL_SERVER_ERROR, "read_failed", &e)
    })?;
    Ok(Json(rows))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn voice_selection_resolves_registered_local_projects_without_b_or_ui_binding() {
        let conn = rusqlite::Connection::open_in_memory().unwrap();
        conn.execute_batch("CREATE TABLE projects (id TEXT PRIMARY KEY, title TEXT NOT NULL, path TEXT NOT NULL, status TEXT NOT NULL);")
            .unwrap();
        let root = std::env::temp_dir().join(format!("voice-project-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(root.join("a")).unwrap();
        std::fs::create_dir_all(root.join("b")).unwrap();
        for (id, path, status) in [
            ("a", root.join("a").to_string_lossy().into_owned(), "active"),
            ("b", root.join("b").to_string_lossy().into_owned(), "active"),
            ("deleted", root.to_string_lossy().into_owned(), "deleted"),
            ("logical", String::new(), "active"),
            ("relative", "repo".into(), "active"),
            ("unavailable", root.join("missing").to_string_lossy().into_owned(), "active"),
        ] {
            conn.execute("INSERT INTO projects VALUES (?1, ?1, ?2, ?3)", params![id, path, status]).unwrap();
        }
        let a = read_voice_project_scope(&conn, "a").unwrap();
        let b = read_voice_project_scope(&conn, "b").unwrap();
        assert_eq!(a.project_id, "a");
        assert_eq!(a.title, "a");
        assert_ne!(a.root_path, b.root_path);
        assert_eq!(a.root_path, root.join("a").canonicalize().unwrap().to_string_lossy());
        for id in ["deleted", "missing"] {
            assert_eq!(read_voice_project_scope(&conn, id).unwrap_err().0, StatusCode::NOT_FOUND);
        }
        for id in ["logical", "relative", "unavailable"] {
            assert_eq!(read_voice_project_scope(&conn, id).unwrap_err().0, StatusCode::CONFLICT);
        }
        conn.execute("UPDATE projects SET path=?1 WHERE id='a'", params![b.root_path]).unwrap();
        assert_eq!(read_voice_project_scope(&conn, "a").unwrap().root_path, b.root_path);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn companion_task_scope_accepts_logical_projects_without_file_access() {
        let conn = rusqlite::Connection::open_in_memory().unwrap();
        conn.execute_batch("CREATE TABLE projects (id TEXT PRIMARY KEY, path TEXT NOT NULL, status TEXT NOT NULL);")
            .unwrap();
        conn.execute("INSERT INTO projects (id, path, status) VALUES ('logical', '', 'active')", [])
            .unwrap();
        conn.execute("INSERT INTO projects (id, path, status) VALUES ('relative', 'repo', 'active')", [])
            .unwrap();
        assert_eq!(task_project_root(&conn, "logical").unwrap(), "");
        assert_eq!(task_project_root(&conn, "relative").unwrap_err().0, StatusCode::CONFLICT);
        assert_eq!(task_project_root(&conn, "missing").unwrap_err().0, StatusCode::NOT_FOUND);
        assert_eq!(resolve_companion_read_path(FsPath::new(""), "").unwrap_err().0, StatusCode::CONFLICT);
    }

    #[test]
    fn task_project_choice_is_global_only_for_b_home() {
        let binding = ConversationProjectBinding {
            vault_id: "p1".into(), project_id: "p1".into(),
            bound_at: 1, binding_version: 1,
        };
        assert!(validate_task_project_choice("companion:b:home", None, "p2").is_ok());
        assert!(validate_task_project_choice("companion:b:goal:0123456789abcdef0123456789abcdef", None, "p2").is_ok());
        assert!(validate_task_project_choice("companion:b:home", Some(&binding), "p2").is_ok());
        assert!(validate_task_project_choice("companion:b:one", Some(&binding), "p1").is_ok());
        assert_eq!(validate_task_project_choice("companion:b:one", Some(&binding), "p2")
            .err().unwrap().0, StatusCode::FORBIDDEN);
        assert_eq!(validate_task_project_choice("companion:b:one", None, "p1")
            .err().unwrap().0, StatusCode::FORBIDDEN);
    }

    #[test]
    fn project_inspection_requires_global_b_home() {
        let unbound = ConversationProjectScope { binding: None, focus: None };
        assert!(require_global_home_scope("companion:b:home", &unbound).is_ok());
        assert_eq!(require_global_home_scope("companion:b:one", &unbound)
            .err().unwrap().0, StatusCode::FORBIDDEN);
        let bound = ConversationProjectScope {
            binding: Some(crate::commands::conv_history::ConversationProjectBinding {
                vault_id: "p1".into(), project_id: "p1".into(),
                bound_at: 1, binding_version: 1,
            }),
            focus: None,
        };
        assert!(require_global_home_scope("companion:b:home", &bound).is_ok());
    }

    #[test]
    fn companion_project_path_stays_inside_registered_root() {
        let root = std::env::temp_dir().join(format!("companion-project-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(root.join("src")).unwrap();
        std::fs::write(root.join("src/main.rs"), "fn main() {}").unwrap();
        assert!(resolve_companion_read_path(&root, "src/main.rs").unwrap()
            .starts_with(root.canonicalize().unwrap()));
        assert_eq!(resolve_companion_read_path(&root, "../outside").err().unwrap().0,
                   StatusCode::BAD_REQUEST);
        std::fs::write(root.join(".env"), "SECRET=test").unwrap();
        assert_eq!(resolve_companion_read_path(&root, ".env").err().unwrap().0,
                   StatusCode::FORBIDDEN);
        #[cfg(unix)] {
            std::os::unix::fs::symlink(std::env::temp_dir(), root.join("outside-link")).unwrap();
            assert_eq!(resolve_companion_read_path(&root, "outside-link").err().unwrap().0,
                       StatusCode::FORBIDDEN);
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn includes_context_description_for_bound_project_reads() {
        let content = r#"{
          "cells": [
            {
              "id": "n1",
              "shape": "context-node",
              "data": {
                "id": "ctx-1",
                "typeKey": "character",
                "title": "Alice",
                "description": "secret bio"
              }
            },
            {
              "id": "e1",
              "shape": "edge",
              "source": { "cell": "n1" },
              "target": { "cell": "n1" }
            }
          ]
        }"#;
        let (lanes, nodes, edges) = x6_json_to_flow(content).unwrap();
        assert!(lanes.is_empty());
        assert_eq!(nodes.len(), 1);
        assert_eq!(nodes[0].config["description"], "secret bio");
        assert_eq!(nodes[0].config["contextId"], "ctx-1");
        assert_eq!(edges.len(), 1);
    }

    /// 回归：`search_dev_log` 工具曾因 `DevLogQuery` 标了
    /// `rename_all = "camelCase"` 而把 `session_id` 期望成 `sessionId`，
    /// 导致 Python 侧（发 snake_case）恒返回 `missing field sessionId` 400。
    /// 这里锁定：snake_case 必须能反序列化，camelCase `sessionId` 必须被拒。
    #[test]
    fn dev_log_query_accepts_snake_case_session_id() {
        let q: DevLogQuery =
            serde_json::from_str(r#"{"session_id":"s1","query":"hello","limit":10}"#).unwrap();
        assert_eq!(q.session_id, "s1");
        assert_eq!(q.kind, None);
        assert_eq!(q.exclude_kind, None);
        assert_eq!(q.query.as_deref(), Some("hello"));
        assert_eq!(q.limit, Some(10));

        // `type` 与 `excludeType` 保持显式 rename，不受字段风格影响。
        let q2: DevLogQuery = serde_json::from_str(
            r#"{"session_id":"s1","type":"decision","excludeType":"run_summary"}"#,
        )
        .unwrap();
        assert_eq!(q2.kind.as_deref(), Some("decision"));
        assert_eq!(q2.exclude_kind.as_deref(), Some("run_summary"));

        let camel = serde_json::from_str::<DevLogQuery>(r#"{"sessionId":"s1"}"#);
        assert!(camel.is_err(), "camelCase sessionId 不应再被接受");
    }
}
