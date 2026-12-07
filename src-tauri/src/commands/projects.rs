//! Project Workspace 权威数据层：`~/.trilobite/trilobite.db`（Rust 单写入）。

use chrono::Utc;
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use tauri::{AppHandle, Manager, State};
use uuid::Uuid;

use crate::state::{build_active_vault, AppState};


// ── Types ────────────────────────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectSummary {
    pub id: String,
    pub title: String,
    pub kind: String,
    pub goal: String,
    pub status: String,
    pub stage: String,
    pub description: String,
    pub audience: String,
    pub target_scale: String,
    pub deadline: Option<String>,
    pub created_at: String,
    pub updated_at: String,
    #[serde(default)]
    pub requirement_count: i64,
    #[serde(default)]
    pub task_count: i64,
    #[serde(default)]
    pub task_done_count: i64,
    #[serde(default)]
    pub material_count: i64,
    #[serde(default)]
    pub path: Option<String>,
    #[serde(default)]
    pub workspace_id: Option<String>,
    #[serde(default)]
    pub is_active: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ContextTypeDef {
    pub id: String,
    pub key: String,
    pub label: String,
    pub icon: Option<String>,
    pub color: Option<String>,
    pub sort_order: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DeliverableNode {
    pub id: String,
    pub parent_id: Option<String>,
    pub title: String,
    pub status: String,
    pub note_path: Option<String>,
    pub block_ref: Option<String>,
    pub summary: Option<String>,
    pub sort_order: i64,
    pub children: Vec<DeliverableNode>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RequirementItem {
    pub id: String,
    pub project_id: String,
    pub parent_id: Option<String>,
    pub req_no: String,
    pub title: String,
    pub description: String,
    pub status: String,
    pub priority: String,
    pub acceptance_criteria: String,
    pub sort_order: i64,
    pub created_at: String,
    pub updated_at: String,
    pub children: Vec<RequirementItem>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateRequirementInput {
    pub parent_id: Option<String>,
    pub req_no: Option<String>,
    pub title: String,
    pub description: Option<String>,
    pub status: Option<String>,
    pub priority: Option<String>,
    pub acceptance_criteria: Option<String>,
    pub sort_order: Option<i64>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateRequirementInput {
    pub parent_id: Option<String>,
    pub req_no: Option<String>,
    pub title: Option<String>,
    pub description: Option<String>,
    pub status: Option<String>,
    pub priority: Option<String>,
    pub acceptance_criteria: Option<String>,
    pub sort_order: Option<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MaterialItem {
    pub id: String,
    pub source_type: String,
    pub title: String,
    pub ref_path: Option<String>,
    pub url: Option<String>,
    pub tags: Vec<String>,
    pub cite_status: String,
    pub file_size: Option<i64>,
    pub linked_node_ids: Vec<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ContextItem {
    pub id: String,
    pub type_key: String,
    pub title: String,
    pub content: String,
    pub tags: Vec<String>,
    pub status: String,
    pub cover_path: Option<String>,
    pub source_material_ids: Vec<String>,
    pub linked_node_ids: Vec<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TaskLink {
    pub link_type: String,
    pub target_id: String,
    pub block_ref: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectTask {
    pub id: String,
    pub title: String,
    pub description: String,
    pub status: String,
    pub priority: i64,
    pub due_at: Option<String>,
    pub plan_run_id: Option<String>,
    pub checklist: Vec<ChecklistItem>,
    pub links: Vec<TaskLink>,
    pub req_id: Option<String>,
    // Completion contract (process model increment 1)
    pub evidence_kind: String,
    pub completion: String,
    /// 证据引用：与写入侧 `EvidenceRef` 同构，保证 round-trip 不丢字段。
    pub evidence_refs: Vec<EvidenceRef>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DevLogEntry {
    pub id: String,
    pub project_id: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub summary: String,
    pub detail: String,
    pub author: String,
    pub refs: Vec<String>,
    pub run_id: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AppendDevLogInput {
    pub project_id: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub summary: String,
    #[serde(default)]
    pub detail: String,
    #[serde(default)]
    pub author: Option<String>,
    #[serde(default)]
    pub refs: Vec<String>,
    #[serde(default)]
    pub run_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SearchDevLogInput {
    pub project_id: String,
    #[serde(rename = "type", default)]
    pub kind: Option<String>,
    /// 排除某一类型（「主要记录」视图用于排除 run_summary）；与 kind 互斥。
    #[serde(default, rename = "excludeType")]
    pub exclude_kind: Option<String>,
    #[serde(default)]
    pub query: Option<String>,
    #[serde(default)]
    pub limit: Option<i64>,
    /// Keyset pagination: return entries strictly older than this created_at.
    #[serde(default)]
    pub before: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ChecklistItem {
    /// 缺省时自动生成：UI 显式带 id，Agent 工具（只发 text/done）也能落库。
    #[serde(default = "default_checklist_id")]
    pub id: String,
    pub text: String,
    pub done: bool,
}

fn default_checklist_id() -> String {
    Uuid::new_v4().to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Whiteboard {
    pub id: String,
    pub project_id: String,
    pub name: String,
    pub description: String,
    pub content: String,
    pub template: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Milestone {
    pub id: String,
    pub title: String,
    pub description: String,
    pub status: String,
    pub due_at: Option<String>,
    pub sort_order: i64,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceProfile {
    pub root_path: String,
    pub workspace_type: String, // "code" | "writing" | "data" | "hybrid" | "general"
    pub indicators: Vec<String>,
    pub key_files: Vec<String>,
    pub top_structure: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectDetail {
    pub project: ProjectSummary,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub workspace_profile: Option<WorkspaceProfile>,
    pub context_types: Vec<ContextTypeDef>,
    pub deliverables: Vec<DeliverableNode>,
    pub requirements: Vec<RequirementItem>,
    pub materials: Vec<MaterialItem>,
    pub context_items: Vec<ContextItem>,
    pub tasks: Vec<ProjectTask>,
    pub milestones: Vec<Milestone>,
    pub whiteboards: Vec<Whiteboard>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateProjectInput {
    pub title: String,
    pub kind: String,
    #[serde(default)]
    pub goal: String,
    #[serde(default)]
    pub audience: String,
    #[serde(default)]
    pub target_scale: String,
    pub deadline: Option<String>,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub stage: String,
    /// UI locale at creation time (`zh-CN` | `en-US`). Seeds template labels once; later edits are user data.
    #[serde(default = "default_locale")]
    pub locale: String,
    #[serde(default)]
    pub workspace_path: Option<String>,
}

fn default_locale() -> String {
    "zh-CN".into()
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateProjectInput {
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

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateNodeInput {
    pub title: String,
    pub parent_id: Option<String>,
    #[serde(default = "default_node_status")]
    pub status: String,
    pub note_path: Option<String>,
    pub block_ref: Option<String>,
    pub summary: Option<String>,
}

fn default_node_status() -> String {
    "planning".into()
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateNodeInput {
    pub title: Option<String>,
    pub status: Option<String>,
    pub note_path: Option<Option<String>>,
    pub block_ref: Option<Option<String>>,
    pub summary: Option<Option<String>>,
    pub parent_id: Option<Option<String>>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReorderNodesInput {
    /// 同级节点 id 按新顺序排列；parent_id=None 表示根级
    pub parent_id: Option<String>,
    pub ordered_ids: Vec<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpsertContextTypeInput {
    pub key: String,
    pub label: String,
    pub icon: Option<String>,
    pub color: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateContextItemInput {
    pub type_key: String,
    pub title: String,
    #[serde(default)]
    pub content: String,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default = "default_context_status")]
    pub status: String,
    #[serde(default)]
    pub linked_node_ids: Vec<String>,
    pub cover_path: Option<String>,
    #[serde(default)]
    pub source_material_ids: Vec<String>,
}

fn default_context_status() -> String {
    "confirmed".into()
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateContextItemInput {
    pub type_key: Option<String>,
    pub title: Option<String>,
    pub content: Option<String>,
    pub tags: Option<Vec<String>>,
    pub status: Option<String>,
    pub linked_node_ids: Option<Vec<String>>,
    pub cover_path: Option<Option<String>>,
    pub source_material_ids: Option<Vec<String>>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateMilestoneInput {
    pub title: Option<String>,
    pub description: Option<String>,
    pub status: Option<String>,
    pub due_at: Option<Option<String>>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AddNoteMaterialInput {
    pub note_path: String,
    pub title: Option<String>,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default)]
    pub linked_node_ids: Vec<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ImportMaterialInput {
    pub source_path: String,
    pub title: Option<String>,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default)]
    pub linked_node_ids: Vec<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateMaterialInput {
    pub title: Option<String>,
    pub tags: Option<Vec<String>>,
    pub cite_status: Option<String>,
    pub linked_node_ids: Option<Vec<String>>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateTaskInput {
    pub title: String,
    #[serde(default)]
    pub description: String,
    #[serde(default = "default_task_status")]
    pub status: String,
    #[serde(default)]
    pub priority: i64,
    pub due_at: Option<String>,
    #[serde(default)]
    pub checklist: Vec<ChecklistItem>,
    #[serde(default)]
    pub links: Vec<TaskLink>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateWhiteboardInput {
    pub name: String,
    pub description: Option<String>,
    pub template: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateWhiteboardInput {
    pub name: Option<String>,
    pub description: Option<String>,
    pub content: Option<String>,
}

fn default_task_status() -> String {
    "todo".into()
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateTaskInput {
    pub title: Option<String>,
    pub description: Option<String>,
    pub status: Option<String>,
    pub priority: Option<i64>,
    pub due_at: Option<Option<String>>,
    pub plan_run_id: Option<Option<String>>,
    pub checklist: Option<Vec<ChecklistItem>>,
    pub links: Option<Vec<TaskLink>>,
    /// 可选：更新证据档（programmatic | semantic | manual）。非法值被拒。
    #[serde(default)]
    pub evidence_kind: Option<String>,
}

// ── Paths / connection ───────────────────────────────────────────────────────

fn tlb_dir(state: &AppState) -> PathBuf {
    let vault = state.vault.lock().unwrap();
    vault.root.join(".inknote")
}

#[allow(dead_code)]
fn projects_db_path(state: &AppState) -> PathBuf {
    tlb_dir(state).join("projects.db")
}

fn materials_dir(state: &AppState, project_id: &str) -> PathBuf {
    state.app_data_dir.join("materials").join(project_id)
}

pub(crate) fn now_iso() -> String {
    Utc::now().to_rfc3339()
}

pub(crate) fn open_projects_db(state: &AppState) -> Result<Connection, String> {
    open_trilobite_db(&state.app_data_dir)
}

pub fn ensure_workspace_project(conn: &Connection, path: &Path, name: &str) -> Result<String, String> {
    let path_str = path.display().to_string();
    let existing: Option<String> = conn
        .query_row(
            "SELECT id FROM projects WHERE path=?1 AND status != 'deleted'",
            params![path_str],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;

    if let Some(id) = existing {
        return Ok(id);
    }

    let id = project_id_from_path(path);
    let now = now_iso();
    conn.execute(
        "INSERT INTO projects (id, title, path, kind, goal, status, is_active, created_at, updated_at)
         VALUES (?1, ?2, ?3, 'blank', '通用敏捷工程工作空间', 'active', 0, ?4, ?4)",
        params![id, name, path_str, now],
    )
    .map_err(|e| e.to_string())?;

    Ok(id)
}

pub fn open_trilobite_db(app_data_dir: &Path) -> Result<Connection, String> {
    fs::create_dir_all(app_data_dir).map_err(|e| format!("创建 app_data_dir 失败: {e}"))?;
    let path = app_data_dir.join("trilobite.db");
    let conn = Connection::open(&path).map_err(|e| format!("打开 trilobite.db 失败: {e}"))?;
    conn.execute_batch(
        "PRAGMA journal_mode=WAL;
         PRAGMA foreign_keys=ON;
         PRAGMA busy_timeout=5000;",
    )
    .map_err(|e| format!("PRAGMA 失败: {e}"))?;
    migrate(&conn)?;
    Ok(conn)
}

/// 受管模式下，把以“随包源码根（仓库）”为路径的历史项目迁移到 `<数据根>/self`。
///
/// 这是就地自愈：只有路径恰好等于随包源码根的项目会被改到受管自身源码，已迁移
/// 项目不再命中；开发态（非受管）不执行。
pub fn migrate_legacy_source_project(
    conn: &Connection,
    from: &Path,
    to: &Path,
) -> Result<usize, String> {
    let from = from.to_string_lossy().to_string();
    let to = to.to_string_lossy().to_string();
    if from.is_empty() || from == to {
        return Ok(0);
    }
    conn.execute(
        "UPDATE projects SET path=?1, updated_at=?2 WHERE path=?3",
        params![to, now_iso(), from],
    )
    .map_err(|e| e.to_string())
}

/// 冷启动自动迁移：无损吸收旧有的 vaults.json 以及各个项目的 .inknote/projects.db
pub fn auto_migrate_legacy_data(app_data_dir: &Path, conn: &Connection, default_notes_dir: &Path) {    let vaults_config_path = app_data_dir.join("vaults.json");
    let now = now_iso();
    let mut imported = false;

    if vaults_config_path.exists() {
        let cfg = std::fs::read_to_string(&vaults_config_path)
            .ok()
            .and_then(|raw| serde_json::from_str::<LegacyVaultsConfig>(&raw).ok())
            .unwrap_or_default();
        let active_id = cfg.active_id.clone().unwrap_or_default();

        for v in &cfg.vaults {
            let path_str = v.path.display().to_string();
            let is_active = if v.id == active_id { 1 } else { 0 };

            let exists: Option<String> = conn
                .query_row("SELECT id FROM projects WHERE path=?1", params![path_str], |r| r.get(0))
                .optional()
                .unwrap_or(None);

            let project_id = if let Some(id) = exists {
                id
            } else {
                let id = v.id.clone();
                let _ = conn.execute(
                    "INSERT INTO projects (id, title, path, kind, goal, status, is_active, created_at, updated_at)
                     VALUES (?1, ?2, ?3, 'blank', '通用敏捷工程工作空间', 'active', ?4, ?5, ?5)",
                    params![id, v.name, path_str, is_active, now],
                );
                id
            };

            // 检查并导入该路径下的旧 .inknote/projects.db 数据
            let old_db = v.path.join(".inknote").join("projects.db");
            if old_db.exists() {
                if let Ok(old_conn) = Connection::open(&old_db) {
                    // 迁移 requirements
                    if let Ok(mut stmt) = old_conn.prepare(
                        "SELECT id, req_no, title, description, status, priority, acceptance_criteria, parent_id, sort_order, created_at, updated_at FROM requirements"
                    ) {
                        if let Ok(rows) = stmt.query_map([], |row| {
                            Ok((
                                row.get::<_, String>(0)?,
                                row.get::<_, String>(1)?,
                                row.get::<_, String>(2)?,
                                row.get::<_, String>(3)?,
                                row.get::<_, String>(4)?,
                                row.get::<_, String>(5)?,
                                row.get::<_, String>(6)?,
                                row.get::<_, Option<String>>(7)?,
                                row.get::<_, i64>(8)?,
                                row.get::<_, String>(9)?,
                                row.get::<_, String>(10)?,
                            ))
                        }) {
                            for r in rows.flatten() {
                                let _ = conn.execute(
                                    "INSERT OR IGNORE INTO requirements
                                     (id, project_id, req_no, title, description, status, priority, acceptance_criteria, parent_id, sort_order, created_at, updated_at)
                                     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12)",
                                    params![r.0, project_id, r.1, r.2, r.3, r.4, r.5, r.6, r.7, r.8, r.9, r.10],
                                );
                            }
                        }
                    }

                    // 迁移 tasks
                    if let Ok(mut stmt) = old_conn.prepare(
                        "SELECT id, req_id, title, description, status, priority, due_at, plan_run_id, checklist, created_at, updated_at FROM tasks"
                    ) {
                        if let Ok(rows) = stmt.query_map([], |row| {
                            Ok((
                                row.get::<_, String>(0)?,
                                row.get::<_, Option<String>>(1)?,
                                row.get::<_, String>(2)?,
                                row.get::<_, String>(3)?,
                                row.get::<_, String>(4)?,
                                row.get::<_, i64>(5)?,
                                row.get::<_, Option<String>>(6)?,
                                row.get::<_, Option<String>>(7)?,
                                row.get::<_, String>(8)?,
                                row.get::<_, String>(9)?,
                                row.get::<_, String>(10)?,
                            ))
                        }) {
                            for r in rows.flatten() {
                                let _ = conn.execute(
                                    "INSERT OR IGNORE INTO tasks
                                     (id, project_id, req_id, title, description, status, priority, due_at, plan_run_id, checklist, created_at, updated_at)
                                     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12)",
                                    params![r.0, project_id, r.1, r.2, r.3, r.4, r.5, r.6, r.7, r.8, r.9, r.10],
                                );
                            }
                        }
                    }

                    // 迁移 materials
                    if let Ok(mut stmt) = old_conn.prepare(
                        "SELECT id, source_type, title, ref_path, url, tags, cite_status, file_size, created_at, updated_at FROM materials"
                    ) {
                        if let Ok(rows) = stmt.query_map([], |row| {
                            Ok((
                                row.get::<_, String>(0)?,
                                row.get::<_, String>(1)?,
                                row.get::<_, String>(2)?,
                                row.get::<_, Option<String>>(3)?,
                                row.get::<_, Option<String>>(4)?,
                                row.get::<_, String>(5)?,
                                row.get::<_, String>(6)?,
                                row.get::<_, Option<i64>>(7)?,
                                row.get::<_, String>(8)?,
                                row.get::<_, String>(9)?,
                            ))
                        }) {
                            for r in rows.flatten() {
                                let _ = conn.execute(
                                    "INSERT OR IGNORE INTO materials
                                     (id, project_id, source_type, title, ref_path, url, tags, cite_status, file_size, created_at, updated_at)
                                     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)",
                                    params![r.0, project_id, r.1, r.2, r.3, r.4, r.5, r.6, r.7, r.8, r.9],
                                );
                            }
                        }
                    }

                    // 迁移 whiteboards
                    if let Ok(mut stmt) = old_conn.prepare(
                        "SELECT id, name, description, content, template, created_at, updated_at FROM whiteboards"
                    ) {
                        if let Ok(rows) = stmt.query_map([], |row| {
                            Ok((
                                row.get::<_, String>(0)?,
                                row.get::<_, String>(1)?,
                                row.get::<_, String>(2)?,
                                row.get::<_, String>(3)?,
                                row.get::<_, String>(4)?,
                                row.get::<_, String>(5)?,
                                row.get::<_, String>(6)?,
                            ))
                        }) {
                            for r in rows.flatten() {
                                let _ = conn.execute(
                                    "INSERT OR IGNORE INTO whiteboards
                                     (id, project_id, name, description, content, template, created_at, updated_at)
                                     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
                                    params![r.0, project_id, r.1, r.2, r.3, r.4, r.5, r.6],
                                );
                            }
                        }
                    }
                }
            }

            imported = true;
        }
    }

    // 若依然没有任何项目（如新装环境），将 default_notes_dir 注册为首个默认项目
    if !imported {
        let count: i64 = conn
            .query_row("SELECT COUNT(*) FROM projects WHERE status != 'deleted'", [], |r| r.get(0))
            .unwrap_or(0);
        if count == 0 {
            let path_str = default_notes_dir.display().to_string();
            let id = project_id_from_path(default_notes_dir);
            let name = default_notes_dir
                .file_name()
                .map(|n| n.to_string_lossy().to_string())
                .unwrap_or_else(|| "Trilobite Workspace".into());
            let _ = conn.execute(
                "INSERT INTO projects (id, title, path, kind, goal, status, is_active, created_at, updated_at)
                 VALUES (?1, ?2, ?3, 'blank', '通用敏捷工程工作空间', 'active', 1, ?4, ?4)",
                params![id, name, path_str, now],
            );
        }
    }

    // 确保至少有一个项目处于激活状态
    let active_count: i64 = conn
        .query_row("SELECT COUNT(*) FROM projects WHERE is_active=1 AND status != 'deleted'", [], |r| r.get(0))
        .unwrap_or(0);
    if active_count == 0 {
        let _ = conn.execute(
            "UPDATE projects SET is_active=1 WHERE id=(SELECT id FROM projects WHERE status != 'deleted' ORDER BY updated_at DESC LIMIT 1)",
            [],
        );
    }
}

/// 项目引用（取代旧 VaultEntry）：项目 id、标题与工作区路径。
///
/// vault 概念已移除：项目是唯一的工作区实体，项目路径即其路径空间。
#[derive(Debug, Clone)]
pub struct ProjectRef {
    pub id: String,
    pub name: String,
    pub path: PathBuf,
}

/// 由工作区路径生成稳定项目 ID。
///
/// 哈希算法与历史 vault id 保持一致：既有项目的 id 不能漂移。
pub fn project_id_from_path(path: &Path) -> String {
    use std::collections::hash_map::DefaultHasher;
    use std::hash::{Hash, Hasher};
    let mut h = DefaultHasher::new();
    path.hash(&mut h);
    format!("{:x}", h.finish())
}

/// 旧 vaults.json 的兼容结构：仅用于冷启动数据迁移，运行时不再读写该概念。
#[derive(Debug, Clone, Deserialize, Default)]
struct LegacyVaultsConfig {
    #[serde(default)]
    vaults: Vec<LegacyVaultEntry>,
    #[serde(default)]
    active_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
struct LegacyVaultEntry {
    id: String,
    name: String,
    path: PathBuf,
}

/// 读取当前在数据库中处于活跃状态的项目工作空间（供构建默认工作区）
pub fn get_active_workspace_entry(conn: &Connection) -> Option<ProjectRef> {
    let row: Option<(String, String, String)> = conn
        .query_row(
            "SELECT id, title, path FROM projects WHERE is_active=1 AND status != 'deleted' LIMIT 1",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()
        .unwrap_or(None);

    let row = match row {
        Some(r) => r,
        None => conn
            .query_row(
                "SELECT id, title, path FROM projects WHERE status != 'deleted' ORDER BY updated_at DESC LIMIT 1",
                [],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )
            .optional()
            .unwrap_or(None)?,
    };

    Some(ProjectRef {
        id: row.0,
        name: row.1,
        path: PathBuf::from(row.2),
    })
}

/// 按 project_id 解析项目的工作区路径（项目路径空间）。
///
/// vault 概念移除后，「项目路径」即工作区权威：绑定校验与相对路径解析都以它为准。
pub fn project_workspace_path(conn: &Connection, project_id: &str) -> Option<PathBuf> {
    conn.query_row(
        "SELECT path FROM projects WHERE id=?1 AND status != 'deleted' LIMIT 1",
        params![project_id],
        |r| r.get::<_, String>(0),
    )
    .optional()
    .unwrap_or(None)
    .map(PathBuf::from)
}

fn migrate(conn: &Connection) -> Result<(), String> {
    conn.execute_batch(
        r#"
        CREATE TABLE IF NOT EXISTS whiteboards (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '{}',
            template TEXT NOT NULL DEFAULT 'blank',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            path TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL,
            goal TEXT NOT NULL DEFAULT '',
            audience TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            stage TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            target_scale TEXT NOT NULL DEFAULT '',
            deadline TEXT,
            is_active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS context_types (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            key TEXT NOT NULL,
            label TEXT NOT NULL,
            icon TEXT,
            color TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0,
            UNIQUE(project_id, key)
        );

        CREATE TABLE IF NOT EXISTS deliverable_nodes (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            parent_id TEXT REFERENCES deliverable_nodes(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'planning',
            note_path TEXT,
            block_ref TEXT,
            summary TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS materials (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            source_type TEXT NOT NULL,
            title TEXT NOT NULL,
            ref_path TEXT,
            url TEXT,
            tags TEXT NOT NULL DEFAULT '[]',
            cite_status TEXT NOT NULL DEFAULT 'unread',
            file_size INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS material_nodes (
            material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
            node_id TEXT NOT NULL REFERENCES deliverable_nodes(id) ON DELETE CASCADE,
            PRIMARY KEY (material_id, node_id)
        );

        CREATE TABLE IF NOT EXISTS context_items (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            type_key TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'confirmed',
            cover_path TEXT,
            source_material_ids TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS context_nodes (
            context_id TEXT NOT NULL REFERENCES context_items(id) ON DELETE CASCADE,
            node_id TEXT NOT NULL REFERENCES deliverable_nodes(id) ON DELETE CASCADE,
            PRIMARY KEY (context_id, node_id)
        );

        CREATE TABLE IF NOT EXISTS milestones (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            due_at TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'todo',
            priority INTEGER NOT NULL DEFAULT 0,
            due_at TEXT,
            plan_run_id TEXT,
            checklist TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS task_links (
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            link_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            block_ref TEXT,
            PRIMARY KEY (task_id, link_type, target_id)
        );

        CREATE INDEX IF NOT EXISTS idx_deliverable_project ON deliverable_nodes(project_id, parent_id, sort_order);
        CREATE INDEX IF NOT EXISTS idx_materials_project ON materials(project_id);
        CREATE INDEX IF NOT EXISTS idx_context_project ON context_items(project_id, type_key);
        CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id, status, priority);

        CREATE TABLE IF NOT EXISTS requirements (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            parent_id TEXT REFERENCES requirements(id) ON DELETE CASCADE,
            req_no TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            priority TEXT NOT NULL DEFAULT 'p1',
            acceptance_criteria TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_requirements_project ON requirements(project_id, parent_id, sort_order);

        INSERT OR IGNORE INTO requirements (id, project_id, parent_id, req_no, title, description, status, priority, acceptance_criteria, sort_order, created_at, updated_at)
        SELECT id, project_id, parent_id, 'REQ-' || substr(id, 1, 4), title, coalesce(summary, ''),
               CASE status WHEN 'done' THEN 'done' WHEN 'writing' THEN 'ready' ELSE 'draft' END,
               'p1', '', sort_order, created_at, updated_at
        FROM deliverable_nodes
        WHERE id NOT IN (SELECT id FROM requirements);

        CREATE TABLE IF NOT EXISTS change_proposals (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            session_id TEXT NOT NULL,
            plan_run_id TEXT,
            operations TEXT NOT NULL DEFAULT '[]',
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            idempotency_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            decided_at TEXT,
            UNIQUE(project_id, idempotency_key)
        );

        CREATE TABLE IF NOT EXISTS agent_idempotency (
            project_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (project_id, idempotency_key)
        );

        CREATE INDEX IF NOT EXISTS idx_change_proposals_project
            ON change_proposals(project_id, status, created_at);

        CREATE TABLE IF NOT EXISTS delegation_grants (
            id TEXT PRIMARY KEY,
            vault_id TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            session_id TEXT NOT NULL,
            plan_run_id TEXT,
            capability TEXT NOT NULL DEFAULT 'status:update',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            revoked_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_delegation_session
            ON delegation_grants(session_id, status);
        CREATE INDEX IF NOT EXISTS idx_delegation_task
            ON delegation_grants(project_id, task_id, status);

        -- Append-only development log (process model increment 1).
        -- type: decision | constraint | run_summary | rejected | milestone
        CREATE TABLE IF NOT EXISTS project_dev_log (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            type TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT 'agent',
            refs TEXT NOT NULL DEFAULT '[]',
            run_id TEXT,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_dev_log_project
            ON project_dev_log(project_id, created_at DESC, id DESC);
        CREATE INDEX IF NOT EXISTS idx_dev_log_type
            ON project_dev_log(project_id, type, created_at DESC);
        "#,
    )
    .map_err(|e| format!("迁移 projects.db 失败: {e}"))?;

    // 事件日志（发布端权威存储）。与项目数据同库，便于文件/需求事件与实体同事务写入。
    conn.execute_batch(crate::app_event_log::DDL)
        .map_err(|e| format!("迁移 app_events 失败: {e}"))?;

    let _ = conn.execute("ALTER TABLE context_items ADD COLUMN cover_path TEXT", []);
    let _ = conn.execute(
        "ALTER TABLE context_items ADD COLUMN source_material_ids TEXT NOT NULL DEFAULT '[]'",
        [],
    );
    let _ = conn.execute(
        "ALTER TABLE whiteboards ADD COLUMN description TEXT NOT NULL DEFAULT ''",
        [],
    );
    let _ = conn.execute(
        "ALTER TABLE whiteboards ADD COLUMN template TEXT NOT NULL DEFAULT 'blank'",
        [],
    );
    let _ = conn.execute("ALTER TABLE projects ADD COLUMN path TEXT NOT NULL DEFAULT ''", []);
    let _ = conn.execute("ALTER TABLE projects ADD COLUMN is_active INTEGER NOT NULL DEFAULT 0", []);

    // Completion-contract fields (process model increment 1).
    // evidence_kind: programmatic | semantic | manual
    // completion:    open -> submitted -> verified (forward-only, enforced in runtime gate)
    let _ = conn.execute(
        "ALTER TABLE tasks ADD COLUMN evidence_kind TEXT NOT NULL DEFAULT 'manual'",
        [],
    );
    let _ = conn.execute(
        "ALTER TABLE tasks ADD COLUMN completion TEXT NOT NULL DEFAULT 'open'",
        [],
    );
    let _ = conn.execute(
        "ALTER TABLE tasks ADD COLUMN evidence_refs TEXT NOT NULL DEFAULT '[]'",
        [],
    );
    Ok(())
}

fn parse_json_vec<T: for<'de> Deserialize<'de>>(s: &str) -> Vec<T> {
    serde_json::from_str(s).unwrap_or_default()
}

pub(crate) fn tags_to_json(tags: &[String]) -> String {
    serde_json::to_string(tags).unwrap_or_else(|_| "[]".into())
}

// ── Templates (locale-aware seed labels) ─────────────────────────────────────

struct TemplateSeed {
    context_types: Vec<(&'static str, &'static str)>,
    /// 扁平列表：(title, parent_index_in_this_list_or_-1)
    nodes: Vec<(&'static str, i32)>,
    milestone: &'static str,
    stage: &'static str,
}

fn is_en(locale: &str) -> bool {
    locale.to_ascii_lowercase().starts_with("en")
}

fn template_seed(kind: &str, locale: &str) -> TemplateSeed {
    let en = is_en(locale);
    match kind {
        "paper" => TemplateSeed {
            context_types: if en {
                vec![
                    ("research_question", "Research question"),
                    ("hypothesis", "Hypothesis"),
                    ("argument", "Argument"),
                    ("evidence", "Evidence"),
                    ("citation", "Citation"),
                    ("counterexample", "Counterexample"),
                ]
            } else {
                vec![
                    ("research_question", "研究问题"),
                    ("hypothesis", "假设"),
                    ("argument", "论据"),
                    ("evidence", "证据"),
                    ("citation", "引用"),
                    ("counterexample", "反例"),
                ]
            },
            nodes: if en {
                vec![
                    ("Abstract", -1),
                    ("Introduction", -1),
                    ("Methods", -1),
                    ("Results", -1),
                    ("Discussion", -1),
                ]
            } else {
                vec![
                    ("摘要", -1),
                    ("引言", -1),
                    ("方法", -1),
                    ("结果", -1),
                    ("讨论", -1),
                ]
            },
            milestone: if en {
                "Finish first-draft outline"
            } else {
                "完成初稿大纲"
            },
            stage: if en { "Topic selection" } else { "选题" },
        },
        "novel" => TemplateSeed {
            context_types: if en {
                vec![
                    ("character", "Character"),
                    ("location", "Location"),
                    ("world", "Worldbuilding"),
                    ("timeline", "Timeline"),
                    ("clue", "Clue"),
                    ("conflict", "Conflict"),
                ]
            } else {
                vec![
                    ("character", "角色"),
                    ("location", "地点"),
                    ("world", "世界观"),
                    ("timeline", "时间线"),
                    ("clue", "线索"),
                    ("conflict", "冲突"),
                ]
            },
            nodes: if en {
                vec![
                    ("Part 1", -1),
                    ("Chapter 1", 0),
                    ("Chapter 2", 0),
                    ("Part 2", -1),
                ]
            } else {
                vec![
                    ("第一部", -1),
                    ("第一章", 0),
                    ("第二章", 0),
                    ("第二部", -1),
                ]
            },
            milestone: if en {
                "Finish Part 1 outline"
            } else {
                "完成第一部大纲"
            },
            stage: if en { "Ideation" } else { "构思" },
        },
        "book" => TemplateSeed {
            context_types: if en {
                vec![
                    ("reader", "Reader"),
                    ("thesis", "Core thesis"),
                    ("case", "Case study"),
                    ("source", "Source"),
                    ("term", "Term"),
                ]
            } else {
                vec![
                    ("reader", "读者"),
                    ("thesis", "核心命题"),
                    ("case", "案例"),
                    ("source", "资料"),
                    ("term", "术语"),
                ]
            },
            nodes: if en {
                vec![
                    ("Part 1", -1),
                    ("Chapter 1", 0),
                    ("Section 1", 1),
                ]
            } else {
                vec![
                    ("第一部", -1),
                    ("第一章", 0),
                    ("第一节", 1),
                ]
            },
            milestone: if en {
                "Finish book outline"
            } else {
                "完成全书大纲"
            },
            stage: if en { "Outline" } else { "大纲" },
        },
        _ => TemplateSeed {
            context_types: if en {
                vec![
                    ("fact", "Fact"),
                    ("term", "Term"),
                    ("idea", "Idea"),
                ]
            } else {
                vec![
                    ("fact", "事实"),
                    ("term", "术语"),
                    ("idea", "想法"),
                ]
            },
            nodes: if en {
                vec![("Root", -1)]
            } else {
                vec![("根节点", -1)]
            },
            milestone: if en {
                "Clarify project goal"
            } else {
                "明确项目目标"
            },
            stage: if en { "Kickoff" } else { "启动" },
        },
    }
}

fn normalize_kind(kind: &str) -> String {
    match kind.trim().to_lowercase().as_str() {
        "code" | "codebase" => "code".to_string(),
        "writing" => "writing".to_string(),
        "data" | "analytics" => "data".to_string(),
        "general" => "general".to_string(),
        "paper" | "novel" | "book" | "blank" => kind.to_string(),
        other if !other.is_empty() => other.to_string(),
        _ => "general".to_string(),
    }
}

// ── Row mappers ──────────────────────────────────────────────────────────────

fn map_project(row: &rusqlite::Row<'_>) -> Result<ProjectSummary, rusqlite::Error> {
    let id: String = row.get(0)?;
    let path_str: String = row.get(16).unwrap_or_default();
    let is_active_int: i64 = row.get(17).unwrap_or(0);
    Ok(ProjectSummary {
        id: id.clone(),
        title: row.get(1)?,
        kind: row.get(2)?,
        goal: row.get(3)?,
        audience: row.get(4)?,
        status: row.get(5)?,
        stage: row.get(6)?,
        description: row.get(7)?,
        target_scale: row.get(8)?,
        deadline: row.get(9)?,
        created_at: row.get(10)?,
        updated_at: row.get(11)?,
        requirement_count: row.get(12).unwrap_or(0),
        task_count: row.get(13).unwrap_or(0),
        task_done_count: row.get(14).unwrap_or(0),
        material_count: row.get(15).unwrap_or(0),
        path: if path_str.is_empty() { None } else { Some(path_str) },
        workspace_id: Some(id),
        is_active: Some(is_active_int == 1),
    })
}

const PROJECT_COLS: &str = "p.id, p.title, p.kind, p.goal, p.audience, p.status, p.stage, p.description, p.target_scale, p.deadline, p.created_at, p.updated_at, \
    COALESCE((SELECT COUNT(*) FROM requirements r WHERE r.project_id = p.id), 0), \
    COALESCE((SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.id), 0), \
    COALESCE((SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.id AND t.status = 'done'), 0), \
    COALESCE((SELECT COUNT(*) FROM materials m WHERE m.project_id = p.id), 0), \
    COALESCE(p.path, ''), \
    COALESCE(p.is_active, 0)";

pub(crate) fn load_project(conn: &Connection, id: &str) -> Result<ProjectSummary, String> {
    conn.query_row(
        &format!("SELECT {PROJECT_COLS} FROM projects p WHERE p.id=?1"),
        params![id],
        map_project,
    )
    .map_err(|_| format!("项目不存在: {id}"))
}

fn load_context_types(conn: &Connection, project_id: &str) -> Result<Vec<ContextTypeDef>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, key, label, icon, color, sort_order FROM context_types
             WHERE project_id=?1 ORDER BY sort_order, key",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            Ok(ContextTypeDef {
                id: row.get(0)?,
                key: row.get(1)?,
                label: row.get(2)?,
                icon: row.get(3)?,
                color: row.get(4)?,
                sort_order: row.get(5)?,
            })
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

pub(crate) fn load_flat_nodes(
    conn: &Connection,
    project_id: &str,
) -> Result<Vec<(DeliverableNode, Option<String>)>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, parent_id, title, status, note_path, block_ref, summary, sort_order
             FROM deliverable_nodes WHERE project_id=?1 ORDER BY sort_order, created_at",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            let parent_id: Option<String> = row.get(1)?;
            Ok((
                DeliverableNode {
                    id: row.get(0)?,
                    parent_id: parent_id.clone(),
                    title: row.get(2)?,
                    status: row.get(3)?,
                    note_path: row.get(4)?,
                    block_ref: row.get(5)?,
                    summary: row.get(6)?,
                    sort_order: row.get(7)?,
                    children: vec![],
                },
                parent_id,
            ))
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

fn build_tree(flat: Vec<(DeliverableNode, Option<String>)>) -> Vec<DeliverableNode> {
    use std::collections::HashMap;
    let mut by_parent: HashMap<Option<String>, Vec<DeliverableNode>> = HashMap::new();
    for (node, parent_id) in flat {
        by_parent.entry(parent_id).or_default().push(node);
    }
    fn attach(
        parent_id: Option<String>,
        by_parent: &mut HashMap<Option<String>, Vec<DeliverableNode>>,
    ) -> Vec<DeliverableNode> {
        let mut children = by_parent.remove(&parent_id).unwrap_or_default();
        for child in &mut children {
            child.children = attach(Some(child.id.clone()), by_parent);
        }
        children
    }
    attach(None, &mut by_parent)
}

fn load_material_node_ids(conn: &Connection, material_id: &str) -> Result<Vec<String>, String> {
    let mut stmt = conn
        .prepare("SELECT node_id FROM material_nodes WHERE material_id=?1")
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![material_id], |row| row.get(0))
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

fn load_materials(conn: &Connection, project_id: &str) -> Result<Vec<MaterialItem>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, source_type, title, ref_path, url, tags, cite_status, file_size, created_at, updated_at
             FROM materials WHERE project_id=?1 ORDER BY updated_at DESC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            let tags_json: String = row.get(5)?;
            Ok(MaterialItem {
                id: row.get(0)?,
                source_type: row.get(1)?,
                title: row.get(2)?,
                ref_path: row.get(3)?,
                url: row.get(4)?,
                tags: parse_json_vec(&tags_json),
                cite_status: row.get(6)?,
                file_size: row.get(7)?,
                linked_node_ids: vec![],
                created_at: row.get(8)?,
                updated_at: row.get(9)?,
            })
        })
        .map_err(|e| e.to_string())?;
    let mut items = rows
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())?;
    for item in &mut items {
        item.linked_node_ids = load_material_node_ids(conn, &item.id)?;
    }
    Ok(items)
}

fn load_context_node_ids(conn: &Connection, context_id: &str) -> Result<Vec<String>, String> {
    let mut stmt = conn
        .prepare("SELECT node_id FROM context_nodes WHERE context_id=?1")
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![context_id], |row| row.get(0))
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

pub(crate) fn load_context_items(conn: &Connection, project_id: &str) -> Result<Vec<ContextItem>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, type_key, title, content, tags, status, cover_path, source_material_ids, created_at, updated_at
             FROM context_items WHERE project_id=?1 ORDER BY updated_at DESC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            let tags_json: String = row.get(4)?;
            Ok(ContextItem {
                id: row.get(0)?,
                type_key: row.get(1)?,
                title: row.get(2)?,
                content: row.get(3)?,
                tags: parse_json_vec(&tags_json),
                status: row.get(5)?,
                cover_path: row.get(6)?,
                source_material_ids: parse_json_vec(&row.get::<_, String>(7)?),
                linked_node_ids: vec![],
                created_at: row.get(8)?,
                updated_at: row.get(9)?,
            })
        })
        .map_err(|e| e.to_string())?;
    let mut items = rows
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())?;
    for item in &mut items {
        item.linked_node_ids = load_context_node_ids(conn, &item.id)?;
    }
    Ok(items)
}

const DEV_LOG_TYPES: [&str; 5] = [
    "decision",
    "constraint",
    "run_summary",
    "rejected",
    "milestone",
];

fn map_dev_log(row: &rusqlite::Row<'_>) -> Result<DevLogEntry, rusqlite::Error> {
    let refs_json: String = row.get("refs")?;
    Ok(DevLogEntry {
        id: row.get("id")?,
        project_id: row.get("project_id")?,
        kind: row.get("type")?,
        summary: row.get("summary")?,
        detail: row.get("detail")?,
        author: row.get("author")?,
        refs: parse_json_vec(&refs_json),
        run_id: row.get("run_id")?,
        created_at: row.get("created_at")?,
    })
}

pub(crate) fn load_dev_log(
    conn: &Connection,
    project_id: &str,
    kind: Option<&str>,
    exclude_kind: Option<&str>,
    query: Option<&str>,
    before: Option<&str>,
    limit: i64,
) -> Result<Vec<DevLogEntry>, String> {
    let limit = limit.clamp(1, 200);
    let mut sql = String::from(
        "SELECT id, project_id, type, summary, detail, author, refs, run_id, created_at \
         FROM project_dev_log WHERE project_id = ?1",
    );
    let mut owned: Vec<String> = vec![project_id.to_string()];
    if let Some(k) = kind {
        owned.push(k.to_string());
        sql.push_str(&format!(" AND type = ?{}", owned.len()));
    }
    // 「主要记录」视图：排除高频低信息的 run_summary（仅异常运行才会写入）。
    // 与 kind 互斥使用（kind 精确选一类时无需排除）。
    if kind.is_none() {
        if let Some(ex) = exclude_kind {
            owned.push(ex.to_string());
            sql.push_str(&format!(" AND type != ?{}", owned.len()));
        }
    }
    if let Some(q) = query {
        owned.push(format!("%{}%", q));
        let i = owned.len();
        sql.push_str(&format!(
            " AND (summary LIKE ?{i} OR detail LIKE ?{i})",
            i = i
        ));
    }
    if let Some(b) = before {
        owned.push(b.to_string());
        sql.push_str(&format!(" AND created_at < ?{}", owned.len()));
    }
    sql.push_str(" ORDER BY created_at DESC, id DESC LIMIT ?");
    owned.push(limit.to_string());

    let mut stmt = conn.prepare(&sql).map_err(|e| e.to_string())?;
    let params: Vec<&dyn rusqlite::ToSql> =
        owned.iter().map(|s| s as &dyn rusqlite::ToSql).collect();
    let rows = stmt
        .query_map(params.as_slice(), map_dev_log)
        .map_err(|e| e.to_string())?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r.map_err(|e| e.to_string())?);
    }
    Ok(out)
}

pub(crate) fn append_dev_log(
    conn: &Connection,
    input: &AppendDevLogInput,
) -> Result<DevLogEntry, String> {
    let kind = input.kind.trim();
    if !DEV_LOG_TYPES.contains(&kind) {
        return Err(format!(
            "invalid dev-log type {:?}; expected one of {:?}",
            kind, DEV_LOG_TYPES
        ));
    }
    let id = uuid::Uuid::new_v4().to_string();
    let now = now_iso();
    let author = input
        .author
        .clone()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| "agent".to_string());
    let refs_json = serde_json::to_string(&input.refs).unwrap_or_else(|_| "[]".into());
    conn.execute(
        "INSERT INTO project_dev_log \
         (id, project_id, type, summary, detail, author, refs, run_id, created_at) \
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
        rusqlite::params![
            id,
            input.project_id,
            kind,
            input.summary,
            input.detail,
            author,
            refs_json,
            input.run_id,
            now
        ],
    )
    .map_err(|e| format!("append dev log failed: {e}"))?;
    Ok(DevLogEntry {
        id,
        project_id: input.project_id.clone(),
        kind: kind.to_string(),
        summary: input.summary.clone(),
        detail: input.detail.clone(),
        author,
        refs: input.refs.clone(),
        run_id: input.run_id.clone(),
        created_at: now,
    })
}

fn load_task_links(conn: &Connection, task_id: &str) -> Result<Vec<TaskLink>, String> {
    let mut stmt = conn
        .prepare("SELECT link_type, target_id, block_ref FROM task_links WHERE task_id=?1")
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![task_id], |row| {
            Ok(TaskLink {
                link_type: row.get(0)?,
                target_id: row.get(1)?,
                block_ref: row.get(2)?,
            })
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

pub(crate) fn load_tasks(conn: &Connection, project_id: &str) -> Result<Vec<ProjectTask>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, title, description, status, priority, due_at, plan_run_id, checklist,
                    evidence_kind, completion, evidence_refs, created_at, updated_at
             FROM tasks WHERE project_id=?1 ORDER BY priority DESC, updated_at DESC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            let checklist_json: String = row.get(7)?;
            let evidence_json: String = row.get(10)?;
            Ok(ProjectTask {
                id: row.get(0)?,
                title: row.get(1)?,
                description: row.get(2)?,
                status: row.get(3)?,
                priority: row.get(4)?,
                due_at: row.get(5)?,
                plan_run_id: row.get(6)?,
                checklist: parse_json_vec(&checklist_json),
                links: vec![],
                req_id: None,
                evidence_kind: row.get(8)?,
                completion: row.get(9)?,
                evidence_refs: parse_json_vec(&evidence_json),
                created_at: row.get(11)?,
                updated_at: row.get(12)?,
            })
        })
        .map_err(|e| e.to_string())?;
    let mut items = rows
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())?;
    for item in &mut items {
        item.links = load_task_links(conn, &item.id)?;
        item.req_id = item
            .links
            .iter()
            .find(|l| l.link_type == "requirement")
            .map(|l| l.target_id.clone());
    }
    Ok(items)
}

// ── Completion contract (process model increment 1) ──────────────────────────
//
// completion 状态机：open -> submitted -> verified，只前进不回退。
// 门控规则（运行时强制）：
//   - 执行者（executor）永远不能把 completion 置为 verified；
//     verified 只能由独立验证步骤（verifier）达成。
//   - evidence_kind = programmatic 时，必须至少提供一条带退出码 0
//     且时间戳晚于任务最后修改时间的证据；否则拒绝提交。

/// 允许的执行者角色。
pub(crate) const ACTOR_EXECUTOR: &str = "executor";
pub(crate) const ACTOR_VERIFIER: &str = "verifier";

fn completion_rank(value: &str) -> i32 {
    match value {
        "open" => 0,
        "submitted" => 1,
        "verified" => 2,
        _ => -1,
    }
}

/// 校验 completion 字符串是否为合法值。
pub(crate) fn is_valid_completion(value: &str) -> bool {
    completion_rank(value) >= 0
}

/// 校验 evidence_kind 是否为合法值。
pub(crate) fn is_valid_evidence_kind(value: &str) -> bool {
    matches!(value, "programmatic" | "semantic" | "manual")
}

/// 归一化证据项：要求含 exitCode 与 at（ISO 字符串）。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct EvidenceRef {
    #[serde(default)]
    pub kind: String,
    #[serde(default)]
    pub command: Option<String>,
    #[serde(default)]
    pub exit_code: Option<i64>,
    #[serde(default)]
    pub at: Option<String>,
    #[serde(default)]
    pub note: Option<String>,
    #[serde(default)]
    pub ref_id: Option<String>,
}

/// 一条证据是否“通过”programmatic 档要求。
/// 规则：exitCode == 0 且 at 存在。
fn evidence_is_passing(e: &EvidenceRef) -> bool {
    e.exit_code == Some(0) && e.at.as_deref().map(|s| !s.trim().is_empty()).unwrap_or(false)
}

/// 证据时间是否晚于（>=）给定基线时间。
/// 采用字符串比较（ISO-8601 同一格式下字典序等价于时间序）。
fn evidence_after_baseline(e: &EvidenceRef, baseline: &str) -> bool {
    match e.at.as_deref() {
        Some(at) if !baseline.trim().is_empty() => at >= baseline,
        _ => false,
    }
}

/// 门控错误。
#[derive(Debug)]
pub(crate) struct GateError {
    pub code: &'static str,
    pub message: String,
}

/// 判定一次 completion 迁移是否被允许。
///
/// - `current`：当前 completion
/// - `target`：目标 completion
/// - `actor`：发起者角色（executor | verifier）
/// - `evidence_kind`：任务证据档
/// - `evidence`：随本次迁移提交的证据
/// - `task_updated_at`：任务最后修改时间（用于时序校验）
pub(crate) fn check_completion_transition(
    current: &str,
    target: &str,
    actor: &str,
    evidence_kind: &str,
    evidence: &[EvidenceRef],
    task_updated_at: &str,
) -> Result<(), GateError> {
    let cur = completion_rank(current);
    let tgt = completion_rank(target);
    if cur < 0 {
        return Err(GateError {
            code: "invalid_current_completion",
            message: format!("当前 completion 非法: {current}"),
        });
    }
    if tgt < 0 {
        return Err(GateError {
            code: "invalid_target_completion",
            message: format!("目标 completion 非法: {target}"),
        });
    }
    // 只前进：允许停留原地（幂等），禁止回退。
    if tgt < cur {
        return Err(GateError {
            code: "completion_regression",
            message: format!("completion 只能前进，不能从 {current} 回退到 {target}"),
        });
    }
    // REQ-AGENT-AUTO-DONE：用户显式决定推翻「执行者不得自评完成」约束。
    // 门控从「actor 必须为 verifier」改为「必须提供通过性证据」：
    // 保留 evidence 维度作为自我声明的证据链，但不再强制换人验证。
    // 注：`actor` 参数保留以兼容既有调用点与日志口径。
    let _ = actor;
    // programmatic 档：提交/验证时必须存在“通过且不早于最后修改”的证据。
    if evidence_kind == "programmatic" && tgt >= 1 {
        let passing: Vec<&EvidenceRef> = evidence.iter().filter(|e| evidence_is_passing(e)).collect();
        if passing.is_empty() {
            return Err(GateError {
                code: "missing_programmatic_evidence",
                message: "programmatic 档要求至少一条 exitCode=0 且带时间戳的证据".into(),
            });
        }
        if !passing
            .iter()
            .any(|e| evidence_after_baseline(e, task_updated_at))
        {
            return Err(GateError {
                code: "stale_evidence",
                message: "证据早于任务最后修改时间，视为陈旧证据，拒绝采纳".into(),
            });
        }
    }
    Ok(())
}

/// 应用 completion 迁移（校验通过后写库）。
/// 返回更新后的 completion。
pub(crate) fn apply_task_completion(
    conn: &Connection,
    project_id: &str,
    task_id: &str,
    target: &str,
    actor: &str,
    evidence: &[EvidenceRef],
) -> Result<String, String> {
    let row: Option<(String, String, String, String)> = conn
        .query_row(
            "SELECT completion, evidence_kind, evidence_refs, updated_at FROM tasks
             WHERE id=?1 AND project_id=?2",
            params![task_id, project_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .ok();
    let (current, evidence_kind, existing_json, updated_at) = row
        .ok_or_else(|| format!("task not found: {task_id}"))?;

    let mut all_evidence: Vec<EvidenceRef> = parse_json_vec(&existing_json);
    all_evidence.extend_from_slice(evidence);

    if let Err(gate) = check_completion_transition(
        &current,
        target,
        actor,
        &evidence_kind,
        &all_evidence,
        &updated_at,
    ) {
        // 未通过：任务保持原状态（即停留在 build 阶段），并记一条 rejected 日志。
        // 日志写入是 best-effort——绝不能因为日志失败而放行或改变门控结果。
        log_gate_rejection(conn, project_id, task_id, target, actor, &gate);
        return Err(format!("{}: {}", gate.code, gate.message));
    }

    let evidence_json =
        serde_json::to_string(&all_evidence).unwrap_or_else(|_| "[]".into());
    let now = now_iso();
    conn.execute(
        "UPDATE tasks SET completion=?1, evidence_refs=?2, updated_at=?3
         WHERE id=?4 AND project_id=?5",
        params![target, evidence_json, now, task_id, project_id],
    )
    .map_err(|e| e.to_string())?;
    Ok(target.to_string())
}

/// 完成门控未通过时写一条 rejected 开发日志（best-effort）。
///
/// 门控拒绝意味着任务留在 build 阶段（状态不变），此日志用于留痕与后续审计。
/// 日志失败绝不影响门控结果：本函数吞掉错误。
fn log_gate_rejection(
    conn: &Connection,
    project_id: &str,
    task_id: &str,
    target: &str,
    actor: &str,
    gate: &GateError,
) {
    let input = AppendDevLogInput {
        project_id: project_id.to_string(),
        kind: "rejected".to_string(),
        summary: format!("完成合约门控拒绝：{}（目标 {target}）", gate.code),
        detail: format!("actor={actor}；task={task_id}；{}", gate.message),
        author: Some("runtime".to_string()),
        refs: vec![format!("task:{task_id}")],
        run_id: None,
    };
    let _ = append_dev_log(conn, &input);
}

fn load_flat_requirements(
    conn: &Connection,
    project_id: &str,
) -> Result<Vec<(RequirementItem, Option<String>)>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, project_id, parent_id, req_no, title, description, status, priority,
                    acceptance_criteria, sort_order, created_at, updated_at
             FROM requirements
             WHERE project_id=?1
             ORDER BY sort_order ASC, created_at ASC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            let parent_id: Option<String> = row.get(2)?;
            Ok((
                RequirementItem {
                    id: row.get(0)?,
                    project_id: row.get(1)?,
                    parent_id: parent_id.clone(),
                    req_no: row.get(3)?,
                    title: row.get(4)?,
                    description: row.get(5)?,
                    status: row.get(6)?,
                    priority: row.get(7)?,
                    acceptance_criteria: row.get(8)?,
                    sort_order: row.get(9)?,
                    created_at: row.get(10)?,
                    updated_at: row.get(11)?,
                    children: vec![],
                },
                parent_id,
            ))
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

fn build_requirement_tree(flat: Vec<(RequirementItem, Option<String>)>) -> Vec<RequirementItem> {
    use std::collections::HashMap;
    let mut by_parent: HashMap<Option<String>, Vec<RequirementItem>> = HashMap::new();
    for (item, parent_id) in flat {
        by_parent.entry(parent_id).or_default().push(item);
    }
    fn attach(
        parent_id: Option<String>,
        by_parent: &mut HashMap<Option<String>, Vec<RequirementItem>>,
    ) -> Vec<RequirementItem> {
        let mut children = by_parent.remove(&parent_id).unwrap_or_default();
        for child in &mut children {
            child.children = attach(Some(child.id.clone()), by_parent);
        }
        children
    }
    attach(None, &mut by_parent)
}

pub(crate) fn load_requirements(
    conn: &Connection,
    project_id: &str,
) -> Result<Vec<RequirementItem>, String> {
    let flat = load_flat_requirements(conn, project_id)?;
    Ok(build_requirement_tree(flat))
}

fn load_milestones(conn: &Connection, project_id: &str) -> Result<Vec<Milestone>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, title, description, status, due_at, sort_order, created_at, updated_at
             FROM milestones WHERE project_id=?1 ORDER BY sort_order, created_at",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            Ok(Milestone {
                id: row.get(0)?,
                title: row.get(1)?,
                description: row.get(2)?,
                status: row.get(3)?,
                due_at: row.get(4)?,
                sort_order: row.get(5)?,
                created_at: row.get(6)?,
                updated_at: row.get(7)?,
            })
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

fn load_whiteboards(conn: &Connection, project_id: &str) -> Result<Vec<Whiteboard>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT id, project_id, name, description, content, template, created_at, updated_at FROM whiteboards
             WHERE project_id=?1 ORDER BY updated_at DESC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![project_id], |row| {
            Ok(Whiteboard {
                id: row.get(0)?,
                project_id: row.get(1)?,
                name: row.get(2)?,
                description: row.get(3)?,
                content: row.get(4)?,
                template: row.get(5)?,
                created_at: row.get(6)?,
                updated_at: row.get(7)?,
            })
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>().map_err(|e| e.to_string())
}

pub fn inspect_workspace_profile(path_str: &str) -> WorkspaceProfile {
    let trimmed = path_str.trim();
    let path = std::path::Path::new(trimmed);
    if trimmed.is_empty() || !path.exists() || !path.is_dir() {
        return WorkspaceProfile {
            root_path: trimmed.to_string(),
            workspace_type: "general".to_string(),
            indicators: Vec::new(),
            key_files: Vec::new(),
            top_structure: Vec::new(),
        };
    }

    let mut indicators = Vec::new();
    let mut key_files = Vec::new();
    let mut top_structure = Vec::new();
    let mut code_score = 0;
    let mut writing_score = 0;
    let mut data_score = 0;

    let entries = match std::fs::read_dir(path) {
        Ok(e) => e,
        Err(_) => {
            return WorkspaceProfile {
                root_path: trimmed.to_string(),
                workspace_type: "general".to_string(),
                indicators: Vec::new(),
                key_files: Vec::new(),
                top_structure: Vec::new(),
            };
        }
    };

    let ignore_names = [
        ".git", "node_modules", "target", "dist", ".venv", "venv", ".cargo",
        "__pycache__", ".DS_Store", ".idea", ".vscode", "build", "coverage", ".inknote",
    ];

    let mut collected = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().to_string();
        if ignore_names.contains(&name.as_str()) {
            continue;
        }
        let is_dir = entry.file_type().map(|t| t.is_dir()).unwrap_or(false);
        collected.push((name, is_dir));
    }

    collected.sort_by(|a, b| match (a.1, b.1) {
        (true, false) => std::cmp::Ordering::Less,
        (false, true) => std::cmp::Ordering::Greater,
        _ => a.0.to_lowercase().cmp(&b.0.to_lowercase()),
    });

    for (name, is_dir) in &collected {
        let entry_str = if *is_dir {
            format!("{}/", name)
        } else {
            name.clone()
        };
        if top_structure.len() < 30 {
            top_structure.push(entry_str);
        }

        let lower = name.to_lowercase();
        // Check code indicators
        if [
            "package.json", "cargo.toml", "pyproject.toml", "go.mod", "tsconfig.json",
            "pom.xml", "build.gradle", "cmakelists.txt", "makefile", "gemfile",
            "composer.json", "requirements.txt",
        ].contains(&lower.as_str()) {
            indicators.push(name.clone());
            key_files.push(name.clone());
            code_score += 10;
        } else if *is_dir && ["src", "crates", "pkg", "cmd", "lib", "app", "ui"].contains(&lower.as_str()) {
            code_score += 5;
        }

        // Check data indicators
        if lower.ends_with(".csv") || lower.ends_with(".tsv") || lower.ends_with(".parquet")
            || lower.ends_with(".xlsx") || lower.ends_with(".xls") || lower.ends_with(".jsonl")
            || lower.ends_with(".sqlite") || lower.ends_with(".db") {
            data_score += 3;
            if key_files.len() < 10 {
                key_files.push(name.clone());
            }
            if !indicators.iter().any(|i| i.starts_with("data files")) {
                indicators.push(format!("data files ({})", name));
            }
        } else if *is_dir && ["data", "datasets", "raw_data", "tables"].contains(&lower.as_str()) {
            data_score += 8;
            indicators.push(format!("dir: {}/", name));
        }

        // Check writing indicators
        if lower.ends_with(".md") || lower.ends_with(".markdown") || lower.ends_with(".txt")
            || lower.ends_with(".docx") {
            writing_score += 2;
            if ["readme.md", "summary.md", "intro.md"].contains(&lower.as_str()) {
                key_files.push(name.clone());
            }
        } else if *is_dir && ["chapters", "drafts", "manuscript", "docs", "notes", "articles"].contains(&lower.as_str()) {
            writing_score += 6;
            indicators.push(format!("dir: {}/", name));
        }
    }

    let workspace_type = if code_score >= 10 || (code_score > 0 && code_score >= writing_score + data_score) {
        if data_score >= 6 {
            "hybrid".to_string()
        } else {
            "code".to_string()
        }
    } else if data_score > writing_score && data_score >= 3 {
        "data".to_string()
    } else if writing_score > 0 {
        "writing".to_string()
    } else {
        "general".to_string()
    };

    WorkspaceProfile {
        root_path: trimmed.to_string(),
        workspace_type,
        indicators,
        key_files,
        top_structure,
    }
}

fn load_detail(conn: &Connection, project_id: &str) -> Result<ProjectDetail, String> {
    let project = load_project(conn, project_id)?;
    let workspace_profile = project.path.as_deref().map(inspect_workspace_profile);
    let flat = load_flat_nodes(conn, project_id)?;
    Ok(ProjectDetail {
        project,
        workspace_profile,
        context_types: load_context_types(conn, project_id)?,
        deliverables: build_tree(flat),
        requirements: load_requirements(conn, project_id)?,
        materials: load_materials(conn, project_id)?,
        context_items: load_context_items(conn, project_id)?,
        tasks: load_tasks(conn, project_id)?,
        milestones: load_milestones(conn, project_id)?,
        whiteboards: load_whiteboards(conn, project_id)?,
    })
}

pub(crate) fn touch_project(conn: &Connection, project_id: &str) -> Result<(), String> {
    conn.execute(
        "UPDATE projects SET updated_at=?1 WHERE id=?2",
        params![now_iso(), project_id],
    )
    .map_err(|e| e.to_string())?;
    Ok(())
}

fn replace_material_nodes(
    conn: &Connection,
    material_id: &str,
    node_ids: &[String],
) -> Result<(), String> {
    conn.execute(
        "DELETE FROM material_nodes WHERE material_id=?1",
        params![material_id],
    )
    .map_err(|e| e.to_string())?;
    for nid in node_ids {
        conn.execute(
            "INSERT INTO material_nodes (material_id, node_id) VALUES (?1, ?2)",
            params![material_id, nid],
        )
        .map_err(|e| e.to_string())?;
    }
    Ok(())
}

pub(crate) fn replace_context_nodes(
    conn: &Connection,
    context_id: &str,
    node_ids: &[String],
) -> Result<(), String> {
    conn.execute(
        "DELETE FROM context_nodes WHERE context_id=?1",
        params![context_id],
    )
    .map_err(|e| e.to_string())?;
    for nid in node_ids {
        conn.execute(
            "INSERT INTO context_nodes (context_id, node_id) VALUES (?1, ?2)",
            params![context_id, nid],
        )
        .map_err(|e| e.to_string())?;
    }
    Ok(())
}

pub(crate) fn replace_task_links(conn: &Connection, task_id: &str, links: &[TaskLink]) -> Result<(), String> {
    conn.execute("DELETE FROM task_links WHERE task_id=?1", params![task_id])
        .map_err(|e| e.to_string())?;
    for link in links {
        conn.execute(
            "INSERT INTO task_links (task_id, link_type, target_id, block_ref) VALUES (?1, ?2, ?3, ?4)",
            params![task_id, link.link_type, link.target_id, link.block_ref],
        )
        .map_err(|e| e.to_string())?;
    }
    Ok(())
}

fn guess_source_type(path: &Path) -> &'static str {
    match path
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase())
        .as_deref()
    {
        Some("pdf") => "pdf",
        Some("png" | "jpg" | "jpeg" | "gif" | "webp" | "svg") => "image",
        Some("doc" | "docx" | "odt" | "rtf") => "doc",
        Some("html" | "htm") => "web",
        Some("md" | "markdown") => "note",
        _ => "other",
    }
}

fn sanitize_filename(name: &str) -> String {
    name.chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '.' || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect()
}

// ── Commands: projects ───────────────────────────────────────────────────────

#[tauri::command]
pub fn list_dev_log(
    project_id: String,
    kind: Option<String>,
    exclude_kind: Option<String>,
    query: Option<String>,
    limit: Option<i64>,
    before: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<DevLogEntry>, String> {
    let conn = open_projects_db(&state)?;
    load_dev_log(
        &conn,
        &project_id,
        kind.as_deref(),
        exclude_kind.as_deref(),
        query.as_deref(),
        before.as_deref(),
        limit.unwrap_or(50),
    )
}

#[tauri::command]
pub fn append_dev_log_entry(
    input: AppendDevLogInput,
    state: State<'_, AppState>,
) -> Result<DevLogEntry, String> {
    let conn = open_projects_db(&state)?;
    append_dev_log(&conn, &input)
}

#[tauri::command]
pub fn search_dev_log(
    input: SearchDevLogInput,
    state: State<'_, AppState>,
) -> Result<Vec<DevLogEntry>, String> {
    let conn = open_projects_db(&state)?;
    load_dev_log(
        &conn,
        &input.project_id,
        input.kind.as_deref(),
        input.exclude_kind.as_deref(),
        input.query.as_deref(),
        input.before.as_deref(),
        input.limit.unwrap_or(50),
    )
}

#[tauri::command]
pub fn list_projects(state: State<'_, AppState>) -> Result<Vec<ProjectSummary>, String> {
    let conn = open_projects_db(&state)?;
    let mut stmt = conn
        .prepare(&format!(
            "SELECT {PROJECT_COLS} FROM projects p
             WHERE p.status != 'deleted'
             ORDER BY p.is_active DESC, p.updated_at DESC"
        ))
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map([], map_project)
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_project(project_id: String, state: State<'_, AppState>) -> Result<ProjectDetail, String> {
    let conn = open_projects_db(&state)?;
    load_detail(&conn, &project_id)
}

/// Host API / 内部调用：按 project_id 读取完整 ProjectDetail。
pub(crate) fn get_project_detail(
    state: &AppState,
    project_id: &str,
) -> Result<ProjectDetail, String> {
    let conn = open_projects_db(state)?;
    load_detail(&conn, project_id)
}

/// Host API：按 id 读取白板（校验所属项目）。
pub(crate) fn get_whiteboard(
    state: &AppState,
    project_id: &str,
    whiteboard_id: &str,
) -> Result<Whiteboard, String> {
    let conn = open_projects_db(state)?;
    let _ = load_project(&conn, project_id)?;
    let mut stmt = conn
        .prepare(
            "SELECT id, project_id, name, description, content, template, created_at, updated_at
             FROM whiteboards WHERE id=?1 AND project_id=?2",
        )
        .map_err(|e| e.to_string())?;
    stmt.query_row(params![whiteboard_id, project_id], |row| {
        Ok(Whiteboard {
            id: row.get(0)?,
            project_id: row.get(1)?,
            name: row.get(2)?,
            description: row.get(3)?,
            content: row.get(4)?,
            template: row.get(5)?,
            created_at: row.get(6)?,
            updated_at: row.get(7)?,
        })
    })
    .map_err(|_| "whiteboard_not_found".to_string())
}

/// Host API：按 id 读取材料元数据（校验所属项目）。
pub(crate) fn get_material(
    state: &AppState,
    project_id: &str,
    material_id: &str,
) -> Result<MaterialItem, String> {
    let conn = open_projects_db(state)?;
    let _ = load_project(&conn, project_id)?;
    let mut stmt = conn
        .prepare(
            "SELECT id, source_type, title, ref_path, url, tags, cite_status, file_size, created_at, updated_at
             FROM materials WHERE id=?1 AND project_id=?2",
        )
        .map_err(|e| e.to_string())?;
    let mut item = stmt
        .query_row(params![material_id, project_id], |row| {
            let tags_json: String = row.get(5)?;
            Ok(MaterialItem {
                id: row.get(0)?,
                source_type: row.get(1)?,
                title: row.get(2)?,
                ref_path: row.get(3)?,
                url: row.get(4)?,
                tags: parse_json_vec(&tags_json),
                cite_status: row.get(6)?,
                file_size: row.get(7)?,
                linked_node_ids: vec![],
                created_at: row.get(8)?,
                updated_at: row.get(9)?,
            })
        })
        .map_err(|_| "material_not_found".to_string())?;
    item.linked_node_ids = load_material_node_ids(&conn, &item.id)?;
    Ok(item)
}

#[tauri::command]
pub fn create_project(
    input: CreateProjectInput,
    state: State<'_, AppState>,
) -> Result<ProjectDetail, String> {
    let target_path = if let Some(ref p) = input.workspace_path {
        let p_buf = PathBuf::from(p.trim());
        if p_buf.as_os_str().is_empty() {
            let vault = state.vault.lock().unwrap();
            vault.root.clone()
        } else {
            fs::create_dir_all(&p_buf).map_err(|e| format!("创建工作空间目录失败: {e}"))?;
            p_buf
        }
    } else {
        let vault = state.vault.lock().unwrap();
        vault.root.clone()
    };

    let title = input.title.trim();
    if title.is_empty() {
        return Err("项目标题不能为空".into());
    }

    let conn = open_projects_db(&state)?;
    let target_path_str = target_path.display().to_string();

    let existing: Option<String> = conn
        .query_row(
            "SELECT id FROM projects WHERE path=?1 AND status != 'deleted'",
            params![target_path_str],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;

    if let Some(existing_id) = existing {
        return Err(format!("工作空间目录已被项目占用 (ID: {existing_id})，请指定其他目录"));
    }

    let kind = normalize_kind(&input.kind);
    let seed = template_seed(&kind, &input.locale);
    let id = project_id_from_path(&target_path);
    let now = now_iso();
    let stage = if input.stage.trim().is_empty() {
        seed.stage.to_string()
    } else {
        input.stage
    };

    let tx = conn.unchecked_transaction().map_err(|e| e.to_string())?;

    tx.execute(
        "INSERT INTO projects
         (id, title, path, kind, goal, audience, status, stage, description, target_scale, deadline, is_active, created_at, updated_at)
         VALUES (?1,?2,?3,?4,?5,?6,'active',?7,?8,?9,?10,0,?11,?11)",
        params![
            id,
            title,
            target_path_str,
            kind,
            input.goal,
            input.audience,
            stage,
            input.description,
            input.target_scale,
            input.deadline,
            now,
        ],
    )
    .map_err(|e| e.to_string())?;

    for (i, (key, label)) in seed.context_types.iter().enumerate() {
        tx.execute(
            "INSERT INTO context_types (id, project_id, key, label, sort_order)
             VALUES (?1,?2,?3,?4,?5)",
            params![Uuid::new_v4().to_string(), id, key, label, i as i64],
        )
        .map_err(|e| e.to_string())?;
    }

    let mut node_ids: Vec<String> = Vec::with_capacity(seed.nodes.len());
    for (i, (title, parent_idx)) in seed.nodes.iter().enumerate() {
        let node_id = Uuid::new_v4().to_string();
        let parent_id = if *parent_idx >= 0 {
            Some(node_ids[*parent_idx as usize].clone())
        } else {
            None
        };
        tx.execute(
            "INSERT INTO deliverable_nodes
             (id, project_id, parent_id, title, status, sort_order, created_at, updated_at)
             VALUES (?1,?2,?3,?4,'planning',?5,?6,?6)",
            params![node_id, id, parent_id, title, i as i64, now],
        )
        .map_err(|e| e.to_string())?;
        node_ids.push(node_id);
    }

    tx.execute(
        "INSERT INTO milestones
         (id, project_id, title, description, status, sort_order, created_at, updated_at)
         VALUES (?1,?2,?3,'', 'pending', 0, ?4, ?4)",
        params![Uuid::new_v4().to_string(), id, seed.milestone, now],
    )
    .map_err(|e| e.to_string())?;

    tx.commit().map_err(|e| e.to_string())?;

    // vault 概念移除：新项目路径立即并入受信根，智能体无需重启即可访问该项目路径空间。
    crate::data_dir::sync_project_trusted_roots(&state.app_data_dir);

    load_detail(&conn, &id)
}

/// 按 id 读取项目引用（含工作区路径），不存在或已删除返回错误。
pub fn get_project_ref(conn: &Connection, project_id: &str) -> Result<ProjectRef, String> {
    let row: Option<(String, String, String)> = conn
        .query_row(
            "SELECT id, title, path FROM projects WHERE id=?1 AND status != 'deleted' LIMIT 1",
            params![project_id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    row.map(|(id, name, path)| ProjectRef {
        id,
        name,
        path: PathBuf::from(path),
    })
    .ok_or_else(|| format!("项目不存在: {project_id}"))
}

/// 设为默认项目（原「切换活跃 vault」）。
///
/// vault 概念已移除：这里切换的是**默认项目**——新对话未绑定项目时的回落，以及未显式
/// 指定 project_id 的旧调用点；数据访问的权威始终是调用方传入的 project_id（对话绑定
/// 项目），见 docs/design/remove-vault-concept.md。
#[tauri::command]
pub async fn set_active_project(
    project_id: String,
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let entry = get_project_ref(&conn, &project_id)?;
    let workspace = build_active_vault(&entry)?;
    let language = state
        .config
        .read()
        .map_err(|e| e.to_string())?
        .language
        .clone();
    let project_data =
        crate::data_dir::migrate_vault_inknote(&entry.path, &state.app_data_dir, &project_id)?;
    crate::onboarding::ensure_getting_started_guide(
        &workspace.root,
        &workspace.git,
        &state.resource_dir,
        &language,
        &project_data.join("onboarding-guide-initialized"),
    )?;

    // 原子更新默认项目标记
    conn.execute_batch(&format!(
        "UPDATE projects SET is_active=0 WHERE status != 'deleted';
         UPDATE projects SET is_active=1 WHERE id='{project_id}';"
    ))
    .map_err(|e| e.to_string())?;

    *state.vault.lock().unwrap() = workspace;
    let _ = app
        .asset_protocol_scope()
        .allow_directory(project_data.join("assets"), true);
    let _ = app
        .asset_protocol_scope()
        .allow_directory(project_data.join("scratch"), true);

    if let Ok(index_dir) = crate::data_dir::ensure_project_dir(&state.app_data_dir, &project_id) {
        let search_dir = index_dir.join("retrieval").join("lexical-v1");
        if let Ok(search) = trilobite_capability::SearchIndex::open_or_create(&search_dir) {
            *state.search.lock().unwrap() = search;
        }
    }

    crate::commands::sidecar::notify_sidecar_workspace(
        &state,
        &entry.path.display().to_string(),
        &project_id,
    )
    .await;

    Ok(())
}

#[tauri::command]
pub fn open_project_workspace(
    path: String,
    state: State<'_, AppState>,
) -> Result<ProjectSummary, String> {
    let p_buf = PathBuf::from(path.trim());
    if !p_buf.exists() || !p_buf.is_dir() {
        return Err("指定的目录不存在或不是有效文件夹".into());
    }
    let conn = open_projects_db(&state)?;
    let name = p_buf
        .file_name()
        .map(|n| n.to_string_lossy().to_string())
        .unwrap_or_else(|| "Workspace".into());
    let id = ensure_workspace_project(&conn, &p_buf, &name)?;
    load_project(&conn, &id)
}

pub fn update_project_in_db(
    conn: &rusqlite::Connection,
    project_id: &str,
    input: UpdateProjectInput,
) -> Result<ProjectSummary, String> {
    let mut current = load_project(conn, project_id)?;
    if let Some(v) = input.title {
        let t = v.trim();
        if t.is_empty() {
            return Err("项目标题不能为空".into());
        }
        current.title = t.to_string();
    }
    if let Some(v) = input.kind {
        current.kind = normalize_kind(&v);
    }
    if let Some(v) = input.goal {
        current.goal = v;
    }
    if let Some(v) = input.audience {
        current.audience = v;
    }
    if let Some(v) = input.target_scale {
        current.target_scale = v;
    }
    if let Some(v) = input.deadline {
        current.deadline = v;
    }
    if let Some(v) = input.description {
        current.description = v;
    }
    if let Some(v) = input.stage {
        current.stage = v;
    }
    if let Some(v) = input.status {
        current.status = v;
    }
    current.updated_at = now_iso();
    conn.execute(
        "UPDATE projects SET title=?1, kind=?2, goal=?3, audience=?4, target_scale=?5, deadline=?6,
         description=?7, stage=?8, status=?9, updated_at=?10 WHERE id=?11",
        params![
            current.title,
            current.kind,
            current.goal,
            current.audience,
            current.target_scale,
            current.deadline,
            current.description,
            current.stage,
            current.status,
            current.updated_at,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;
    Ok(current)
}

#[tauri::command]
pub fn update_project(
    project_id: String,
    input: UpdateProjectInput,
    state: State<'_, AppState>,
) -> Result<ProjectSummary, String> {
    let conn = open_projects_db(&state)?;
    update_project_in_db(&conn, &project_id, input)
}

#[tauri::command]
pub fn archive_project(project_id: String, state: State<'_, AppState>) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let n = conn
        .execute(
            "UPDATE projects SET status='archived', updated_at=?1 WHERE id=?2",
            params![now_iso(), project_id],
        )
        .map_err(|e| e.to_string())?;
    if n == 0 {
        return Err(format!("项目不存在: {project_id}"));
    }
    Ok(())
}

#[tauri::command]
pub fn delete_project(project_id: String, state: State<'_, AppState>) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let is_active: Option<i64> = conn
        .query_row(
            "SELECT is_active FROM projects WHERE id=?1",
            params![project_id],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    if is_active == Some(1) {
        return Err("不能删除当前正在使用的活跃工作空间/项目，请先切换到其他工作空间".into());
    }
    let n = conn
        .execute("DELETE FROM projects WHERE id=?1", params![project_id])
        .map_err(|e| e.to_string())?;
    if n == 0 {
        return Err(format!("项目不存在: {project_id}"));
    }
    let mat_dir = materials_dir(&state, &project_id);
    if mat_dir.exists() {
        let _ = fs::remove_dir_all(&mat_dir);
    }
    Ok(())
}

// ── Commands: deliverable nodes ──────────────────────────────────────────────

/// 在已打开的 projects.db 连接上插入结构节点（供 Tauri command / Host Agent 共用）。
pub(crate) fn insert_deliverable_node(
    conn: &Connection,
    project_id: &str,
    input: CreateNodeInput,
) -> Result<DeliverableNode, String> {
    let _ = load_project(conn, project_id)?;
    let title = input.title.trim();
    if title.is_empty() {
        return Err("节点标题不能为空".into());
    }
    if let Some(ref pid) = input.parent_id {
        let exists: Option<String> = conn
            .query_row(
                "SELECT id FROM deliverable_nodes WHERE id=?1 AND project_id=?2",
                params![pid, project_id],
                |row| row.get(0),
            )
            .optional()
            .map_err(|e| e.to_string())?;
        if exists.is_none() {
            return Err("父节点不存在".into());
        }
    }
    let sort_order: i64 = conn
        .query_row(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM deliverable_nodes
             WHERE project_id=?1 AND IFNULL(parent_id,'') = IFNULL(?2,'')",
            params![project_id, input.parent_id],
            |row| row.get(0),
        )
        .map_err(|e| e.to_string())?;
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    conn.execute(
        "INSERT INTO deliverable_nodes
         (id, project_id, parent_id, title, status, note_path, block_ref, summary, sort_order, created_at, updated_at)
         VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?10)",
        params![
            id,
            project_id,
            input.parent_id,
            title,
            input.status,
            input.note_path,
            input.block_ref,
            input.summary,
            sort_order,
            now,
        ],
    )
    .map_err(|e| e.to_string())?;
    touch_project(conn, project_id)?;
    Ok(DeliverableNode {
        id,
        parent_id: input.parent_id,
        title: title.to_string(),
        status: input.status,
        note_path: input.note_path,
        block_ref: input.block_ref,
        summary: input.summary,
        sort_order,
        children: vec![],
    })
}

#[tauri::command]
pub fn create_deliverable_node(
    project_id: String,
    input: CreateNodeInput,
    state: State<'_, AppState>,
) -> Result<DeliverableNode, String> {
    let conn = open_projects_db(&state)?;
    insert_deliverable_node(&conn, &project_id, input)
}

#[tauri::command]
pub fn update_deliverable_node(
    project_id: String,
    node_id: String,
    input: UpdateNodeInput,
    state: State<'_, AppState>,
) -> Result<DeliverableNode, String> {
    let conn = open_projects_db(&state)?;
    let flat = load_flat_nodes(&conn, &project_id)?;
    let mut node = flat
        .into_iter()
        .map(|(n, _)| n)
        .find(|n| n.id == node_id)
        .ok_or_else(|| format!("节点不存在: {node_id}"))?;
    if let Some(v) = input.title {
        let t = v.trim();
        if t.is_empty() {
            return Err("节点标题不能为空".into());
        }
        node.title = t.to_string();
    }
    if let Some(v) = input.status {
        node.status = v;
    }
    if let Some(v) = input.note_path {
        node.note_path = v;
    }
    if let Some(v) = input.block_ref {
        node.block_ref = v;
    }
    if let Some(v) = input.summary {
        node.summary = v;
    }
    if let Some(v) = input.parent_id {
        if v.as_ref() == Some(&node_id) {
            return Err("节点不能成为自己的父节点".into());
        }
        node.parent_id = v;
    }
    let now = now_iso();
    conn.execute(
        "UPDATE deliverable_nodes SET title=?1, status=?2, note_path=?3, block_ref=?4,
         summary=?5, parent_id=?6, updated_at=?7 WHERE id=?8 AND project_id=?9",
        params![
            node.title,
            node.status,
            node.note_path,
            node.block_ref,
            node.summary,
            node.parent_id,
            now,
            node_id,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(node)
}

#[tauri::command]
pub fn delete_deliverable_node(
    project_id: String,
    node_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let n = conn
        .execute(
            "DELETE FROM deliverable_nodes WHERE id=?1 AND project_id=?2",
            params![node_id, project_id],
        )
        .map_err(|e| e.to_string())?;
    if n == 0 {
        return Err(format!("节点不存在: {node_id}"));
    }
    touch_project(&conn, &project_id)?;
    Ok(())
}

#[tauri::command]
pub fn reorder_deliverable_nodes(
    project_id: String,
    input: ReorderNodesInput,
    state: State<'_, AppState>,
) -> Result<Vec<DeliverableNode>, String> {
    let conn = open_projects_db(&state)?;
    let tx = conn.unchecked_transaction().map_err(|e| e.to_string())?;
    for (i, id) in input.ordered_ids.iter().enumerate() {
        let n = tx
            .execute(
                "UPDATE deliverable_nodes SET parent_id=?1, sort_order=?2, updated_at=?3
                 WHERE id=?4 AND project_id=?5",
                params![input.parent_id, i as i64, now_iso(), id, project_id],
            )
            .map_err(|e| e.to_string())?;
        if n == 0 {
            return Err(format!("节点不存在: {id}"));
        }
    }
    tx.commit().map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    let flat = load_flat_nodes(&conn, &project_id)?;
    Ok(build_tree(flat))
}

// ── Commands: requirements ──────────────────────────────────────────────────

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReorderRequirementsInput {
    pub parent_id: Option<String>,
    pub ordered_ids: Vec<String>,
}

pub(crate) fn insert_requirement(
    conn: &Connection,
    project_id: &str,
    input: CreateRequirementInput,
) -> Result<RequirementItem, String> {
    let title = input.title.trim();
    if title.is_empty() {
        return Err("需求标题不能为空".into());
    }
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    let req_no = input.req_no.unwrap_or_else(|| {
        let count: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM requirements WHERE project_id=?1",
                params![project_id],
                |r| r.get(0),
            )
            .unwrap_or(0);
        format!("REQ-{}", count + 1)
    });
    let description = input.description.unwrap_or_default();
    let status = input.status.unwrap_or_else(|| "draft".into());
    let priority = input.priority.unwrap_or_else(|| "p1".into());
    let acceptance_criteria = input.acceptance_criteria.unwrap_or_default();
    let sort_order = input.sort_order.unwrap_or_else(|| {
        conn.query_row(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM requirements WHERE project_id=?1 AND parent_id IS ?2",
            params![project_id, input.parent_id],
            |r| r.get(0),
        )
        .unwrap_or(0)
    });

    conn.execute(
        "INSERT INTO requirements (id, project_id, parent_id, req_no, title, description, status, priority, acceptance_criteria, sort_order, created_at, updated_at)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?11)",
        params![
            id,
            project_id,
            input.parent_id,
            req_no,
            title,
            description,
            status,
            priority,
            acceptance_criteria,
            sort_order,
            now,
        ],
    )
    .map_err(|e| e.to_string())?;

    touch_project(conn, project_id)?;

    Ok(RequirementItem {
        id,
        project_id: project_id.to_string(),
        parent_id: input.parent_id,
        req_no,
        title: title.to_string(),
        description,
        status,
        priority,
        acceptance_criteria,
        sort_order,
        created_at: now.clone(),
        updated_at: now,
        children: Vec::new(),
    })
}

#[tauri::command]
pub fn create_project_requirement(
    project_id: String,
    input: CreateRequirementInput,
    state: State<'_, AppState>,
) -> Result<RequirementItem, String> {
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let item = insert_requirement(&conn, &project_id, input)?;
    // 事件是发布端产物：失败只记日志，不能让一次成功的落库因为记录失败而报错。
    if let Err(warn) = crate::app_event_log::record_requirement_event(
        &conn,
        crate::app_event_log::Actor::User,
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
    Ok(item)
}

#[tauri::command]
pub fn update_project_requirement(
    project_id: String,
    requirement_id: String,
    input: UpdateRequirementInput,
    state: State<'_, AppState>,
) -> Result<RequirementItem, String> {
    let conn = open_projects_db(&state)?;
    let item = update_requirement_in_db(&conn, &project_id, &requirement_id, input)?;
    if let Err(warn) = crate::app_event_log::record_requirement_event(
        &conn,
        crate::app_event_log::Actor::User,
        false,
        &project_id,
        &item.id,
        &item.req_no,
        &item.title,
        &item.status,
        &item.priority,
        &[],
        &item.updated_at,
    ) {
        tracing::warn!("记录需求更新事件失败: {warn}");
    }
    Ok(item)
}

/// 直接更新已有需求（供 Tauri 命令与 Host HTTP 端点共用）。REQ-23。
pub(crate) fn update_requirement_in_db(
    conn: &Connection,
    project_id: &str,
    requirement_id: &str,
    input: UpdateRequirementInput,
) -> Result<RequirementItem, String> {
    let flat = load_flat_requirements(conn, project_id)?;
    let mut item = flat
        .into_iter()
        .map(|(r, _)| r)
        .find(|r| r.id == requirement_id)
        .ok_or_else(|| format!("需求不存在: {requirement_id}"))?;

    if let Some(v) = input.title {
        let t = v.trim();
        if t.is_empty() {
            return Err("需求标题不能为空".into());
        }
        item.title = t.to_string();
    }
    if let Some(v) = input.req_no {
        item.req_no = v;
    }
    if let Some(v) = input.description {
        item.description = v;
    }
    if let Some(v) = input.status {
        item.status = v;
    }
    if let Some(v) = input.priority {
        item.priority = v;
    }
    if let Some(v) = input.acceptance_criteria {
        item.acceptance_criteria = v;
    }
    if let Some(v) = input.sort_order {
        item.sort_order = v;
    }
    if let Some(v) = input.parent_id {
        if v.as_str() == requirement_id {
            return Err("需求不能成为自己的父需求".into());
        }
        item.parent_id = if v.trim().is_empty() { None } else { Some(v) };
    }
    let now = now_iso();
    item.updated_at = now.clone();

    conn.execute(
        "UPDATE requirements SET title=?1, req_no=?2, description=?3, status=?4, priority=?5,
         acceptance_criteria=?6, sort_order=?7, parent_id=?8, updated_at=?9
         WHERE id=?10 AND project_id=?11",
        params![
            item.title,
            item.req_no,
            item.description,
            item.status,
            item.priority,
            item.acceptance_criteria,
            item.sort_order,
            item.parent_id,
            now,
            requirement_id,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;

    touch_project(conn, project_id)?;
    Ok(item)
}

#[tauri::command]
pub fn delete_project_requirement(
    project_id: String,
    requirement_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    conn.execute(
        "DELETE FROM requirements WHERE id=?1 AND project_id=?2",
        params![requirement_id, project_id],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(())
}

#[tauri::command]
pub fn reorder_project_requirements(
    project_id: String,
    input: ReorderRequirementsInput,
    state: State<'_, AppState>,
) -> Result<Vec<RequirementItem>, String> {
    let conn = open_projects_db(&state)?;
    let tx = conn.unchecked_transaction().map_err(|e| e.to_string())?;
    for (i, id) in input.ordered_ids.iter().enumerate() {
        let n = tx
            .execute(
                "UPDATE requirements SET parent_id=?1, sort_order=?2, updated_at=?3
                 WHERE id=?4 AND project_id=?5",
                params![input.parent_id, i as i64, now_iso(), id, project_id],
            )
            .map_err(|e| e.to_string())?;
        if n == 0 {
            return Err(format!("需求不存在: {id}"));
        }
    }
    tx.commit().map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    load_requirements(&conn, &project_id)
}

// ── Commands: context types / items ──────────────────────────────────────────

#[tauri::command]
pub fn upsert_context_type(
    project_id: String,
    input: UpsertContextTypeInput,
    state: State<'_, AppState>,
) -> Result<ContextTypeDef, String> {
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let key = input.key.trim();
    let label = input.label.trim();
    if key.is_empty() || label.is_empty() {
        return Err("类型 key/label 不能为空".into());
    }
    let existing: Option<(String, i64)> = conn
        .query_row(
            "SELECT id, sort_order FROM context_types WHERE project_id=?1 AND key=?2",
            params![project_id, key],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    if let Some((id, sort_order)) = existing {
        conn.execute(
            "UPDATE context_types SET label=?1, icon=?2, color=?3 WHERE id=?4",
            params![label, input.icon, input.color, id],
        )
        .map_err(|e| e.to_string())?;
        touch_project(&conn, &project_id)?;
        return Ok(ContextTypeDef {
            id,
            key: key.to_string(),
            label: label.to_string(),
            icon: input.icon,
            color: input.color,
            sort_order,
        });
    }
    let sort_order: i64 = conn
        .query_row(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM context_types WHERE project_id=?1",
            params![project_id],
            |row| row.get(0),
        )
        .map_err(|e| e.to_string())?;
    let id = Uuid::new_v4().to_string();
    conn.execute(
        "INSERT INTO context_types (id, project_id, key, label, icon, color, sort_order)
         VALUES (?1,?2,?3,?4,?5,?6,?7)",
        params![id, project_id, key, label, input.icon, input.color, sort_order],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(ContextTypeDef {
        id,
        key: key.to_string(),
        label: label.to_string(),
        icon: input.icon,
        color: input.color,
        sort_order,
    })
}

#[tauri::command]
pub fn rename_context_type(
    project_id: String,
    key: String,
    new_key: Option<String>,
    new_label: Option<String>,
    state: State<'_, AppState>,
) -> Result<ContextTypeDef, String> {
    let conn = open_projects_db(&state)?;
    let mut stmt_row = conn
        .query_row(
            "SELECT id, key, label, icon, color, sort_order FROM context_types
             WHERE project_id=?1 AND key=?2",
            params![project_id, key],
            |row| {
                Ok(ContextTypeDef {
                    id: row.get(0)?,
                    key: row.get(1)?,
                    label: row.get(2)?,
                    icon: row.get(3)?,
                    color: row.get(4)?,
                    sort_order: row.get(5)?,
                })
            },
        )
        .map_err(|_| format!("类型不存在: {key}"))?;
    if let Some(nk) = new_key {
        let nk = nk.trim().to_string();
        if nk.is_empty() {
            return Err("新 key 不能为空".into());
        }
        if nk != stmt_row.key {
            conn.execute(
                "UPDATE context_items SET type_key=?1 WHERE project_id=?2 AND type_key=?3",
                params![nk, project_id, stmt_row.key],
            )
            .map_err(|e| e.to_string())?;
            stmt_row.key = nk;
        }
    }
    if let Some(nl) = new_label {
        let nl = nl.trim().to_string();
        if nl.is_empty() {
            return Err("新 label 不能为空".into());
        }
        stmt_row.label = nl;
    }
    conn.execute(
        "UPDATE context_types SET key=?1, label=?2 WHERE id=?3",
        params![stmt_row.key, stmt_row.label, stmt_row.id],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(stmt_row)
}

#[tauri::command]
pub fn delete_context_type(
    project_id: String,
    key: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let n = conn
        .execute(
            "DELETE FROM context_types WHERE project_id=?1 AND key=?2",
            params![project_id, key],
        )
        .map_err(|e| e.to_string())?;
    if n == 0 {
        return Err(format!("类型不存在: {key}"));
    }
    // 保留已有卡片，仅去掉类型定义；前端可显示为未知类型
    touch_project(&conn, &project_id)?;
    Ok(())
}

#[tauri::command]
pub fn create_context_item(
    project_id: String,
    input: CreateContextItemInput,
    state: State<'_, AppState>,
) -> Result<ContextItem, String> {
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let title = input.title.trim();
    if title.is_empty() {
        return Err("上下文标题不能为空".into());
    }
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    conn.execute(
        "INSERT INTO context_items
         (id, project_id, type_key, title, content, tags, status, cover_path, source_material_ids, created_at, updated_at)
         VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?10)",
        params![
            id,
            project_id,
            input.type_key,
            title,
            input.content,
            tags_to_json(&input.tags),
            input.status,
            input.cover_path,
            tags_to_json(&input.source_material_ids),
            now,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_context_nodes(&conn, &id, &input.linked_node_ids)?;
    touch_project(&conn, &project_id)?;
    Ok(ContextItem {
        id,
        type_key: input.type_key,
        title: title.to_string(),
        content: input.content,
        tags: input.tags,
        status: input.status,
        cover_path: input.cover_path,
        source_material_ids: input.source_material_ids,
        linked_node_ids: input.linked_node_ids,
        created_at: now.clone(),
        updated_at: now,
    })
}

#[tauri::command]
pub fn update_context_item(
    project_id: String,
    item_id: String,
    input: UpdateContextItemInput,
    state: State<'_, AppState>,
) -> Result<ContextItem, String> {
    let conn = open_projects_db(&state)?;
    let mut items = load_context_items(&conn, &project_id)?;
    let item = items
        .iter_mut()
        .find(|i| i.id == item_id)
        .ok_or_else(|| format!("上下文不存在: {item_id}"))?;
    if let Some(v) = input.type_key {
        item.type_key = v;
    }
    if let Some(v) = input.title {
        let t = v.trim();
        if t.is_empty() {
            return Err("上下文标题不能为空".into());
        }
        item.title = t.to_string();
    }
    if let Some(v) = input.content {
        item.content = v;
    }
    if let Some(v) = input.tags {
        item.tags = v;
    }
    if let Some(v) = input.status {
        item.status = v;
    }
    if let Some(v) = input.cover_path {
        item.cover_path = v;
    }
    if let Some(v) = input.source_material_ids {
        item.source_material_ids = v;
    }
    if let Some(v) = input.linked_node_ids {
        item.linked_node_ids = v;
    }
    item.updated_at = now_iso();
    conn.execute(
        "UPDATE context_items SET type_key=?1, title=?2, content=?3, tags=?4, status=?5, cover_path=?6, source_material_ids=?7, updated_at=?8 WHERE id=?9 AND project_id=?10",
        params![
            item.type_key,
            item.title,
            item.content,
            tags_to_json(&item.tags),
            item.status,
            item.cover_path,
            tags_to_json(&item.source_material_ids),
            item.updated_at,
            item_id,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_context_nodes(&conn, &item_id, &item.linked_node_ids)?;
    touch_project(&conn, &project_id)?;
    Ok(item.clone())
}

#[tauri::command]
pub fn delete_context_item(
    project_id: String,
    item_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let n = conn
        .execute(
            "DELETE FROM context_items WHERE id=?1 AND project_id=?2",
            params![item_id, project_id],
        )
        .map_err(|e| e.to_string())?;
    if n == 0 {
        return Err(format!("上下文不存在: {item_id}"));
    }
    touch_project(&conn, &project_id)?;
    Ok(())
}

// ── Commands: materials ──────────────────────────────────────────────────────

#[tauri::command]
pub fn add_note_material(
    project_id: String,
    input: AddNoteMaterialInput,
    state: State<'_, AppState>,
) -> Result<MaterialItem, String> {
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let note_path = input.note_path.trim();
    if note_path.is_empty() {
        return Err("笔记路径不能为空".into());
    }
    let title = input
        .title
        .unwrap_or_else(|| {
            Path::new(note_path)
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or(note_path)
                .to_string()
        });
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    conn.execute(
        "INSERT INTO materials
         (id, project_id, source_type, title, ref_path, tags, cite_status, created_at, updated_at)
         VALUES (?1,?2,'note',?3,?4,?5,'unread',?6,?6)",
        params![id, project_id, title, note_path, tags_to_json(&input.tags), now],
    )
    .map_err(|e| e.to_string())?;
    replace_material_nodes(&conn, &id, &input.linked_node_ids)?;
    touch_project(&conn, &project_id)?;
    Ok(MaterialItem {
        id,
        source_type: "note".into(),
        title,
        ref_path: Some(note_path.to_string()),
        url: None,
        tags: input.tags,
        cite_status: "unread".into(),
        file_size: None,
        linked_node_ids: input.linked_node_ids,
        created_at: now.clone(),
        updated_at: now,
    })
}

#[tauri::command]
pub fn import_project_material(
    project_id: String,
    input: ImportMaterialInput,
    state: State<'_, AppState>,
) -> Result<MaterialItem, String> {
    let source = PathBuf::from(&input.source_path);
    if !source.is_file() {
        return Err(format!("源文件不存在: {}", input.source_path));
    }
    let mut file = fs::File::open(&source).map_err(|e| format!("打开源文件失败: {e}"))?;
    let mut bytes = Vec::new();
    file.read_to_end(&mut bytes)
        .map_err(|e| format!("读取源文件失败: {e}"))?;
    let digest = format!("{:x}", Sha256::digest(&bytes));
    let short = &digest[..8.min(digest.len())];
    let original_name = source
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("material.bin");
    let safe_name = sanitize_filename(original_name);
    let dest_name = format!("{short}-{safe_name}");
    let dest_dir = materials_dir(&state, &project_id);
    fs::create_dir_all(&dest_dir).map_err(|e| format!("创建材料目录失败: {e}"))?;
    let dest_path = dest_dir.join(&dest_name);
    if !dest_path.exists() {
        fs::write(&dest_path, &bytes).map_err(|e| format!("写入材料失败: {e}"))?;
    }
    let rel_path = format!("{}materials/{project_id}/{dest_name}", crate::data_dir::PROJECT_LOGICAL_PREFIX);
    let source_type = guess_source_type(&source).to_string();
    let title = input.title.unwrap_or_else(|| {
        Path::new(original_name)
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or(original_name)
            .to_string()
    });
    let file_size = bytes.len() as i64;
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    conn.execute(
        "INSERT INTO materials
         (id, project_id, source_type, title, ref_path, tags, cite_status, file_size, created_at, updated_at)
         VALUES (?1,?2,?3,?4,?5,?6,'unread',?7,?8,?8)",
        params![
            id,
            project_id,
            source_type,
            title,
            rel_path,
            tags_to_json(&input.tags),
            file_size,
            now,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_material_nodes(&conn, &id, &input.linked_node_ids)?;
    touch_project(&conn, &project_id)?;
    Ok(MaterialItem {
        id,
        source_type,
        title,
        ref_path: Some(rel_path),
        url: None,
        tags: input.tags,
        cite_status: "unread".into(),
        file_size: Some(file_size),
        linked_node_ids: input.linked_node_ids,
        created_at: now.clone(),
        updated_at: now,
    })
}

#[tauri::command]
pub fn update_material(
    project_id: String,
    material_id: String,
    input: UpdateMaterialInput,
    state: State<'_, AppState>,
) -> Result<MaterialItem, String> {
    let conn = open_projects_db(&state)?;
    let mut items = load_materials(&conn, &project_id)?;
    let item = items
        .iter_mut()
        .find(|m| m.id == material_id)
        .ok_or_else(|| format!("材料不存在: {material_id}"))?;
    if let Some(v) = input.title {
        let t = v.trim();
        if t.is_empty() {
            return Err("材料标题不能为空".into());
        }
        item.title = t.to_string();
    }
    if let Some(v) = input.tags {
        item.tags = v;
    }
    if let Some(v) = input.cite_status {
        item.cite_status = v;
    }
    if let Some(v) = input.linked_node_ids {
        item.linked_node_ids = v;
    }
    item.updated_at = now_iso();
    conn.execute(
        "UPDATE materials SET title=?1, tags=?2, cite_status=?3, updated_at=?4
         WHERE id=?5 AND project_id=?6",
        params![
            item.title,
            tags_to_json(&item.tags),
            item.cite_status,
            item.updated_at,
            material_id,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_material_nodes(&conn, &material_id, &item.linked_node_ids)?;
    touch_project(&conn, &project_id)?;
    Ok(item.clone())
}

#[tauri::command]
pub fn delete_material(
    project_id: String,
    material_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let item = load_materials(&conn, &project_id)?
        .into_iter()
        .find(|m| m.id == material_id)
        .ok_or_else(|| format!("材料不存在: {material_id}"))?;
    conn.execute(
        "DELETE FROM materials WHERE id=?1 AND project_id=?2",
        params![material_id, project_id],
    )
    .map_err(|e| e.to_string())?;
    // 仅删除外部导入文件，不删除笔记。
    // vault 概念已移除：必须按**材料所属项目**的路径空间解析，绝不能用「当前活跃工作区根」，
    // 否则会删到另一个项目下的同名文件（见 docs/design/remove-vault-concept.md）。
    if item.source_type != "note" {
        if let Some(ref_path) = item.ref_path {
            if ref_path.starts_with(&format!(
                "{}materials/",
                crate::data_dir::PROJECT_LOGICAL_PREFIX
            )) || ref_path.starts_with(&format!(
                "{}materials/",
                crate::data_dir::LEGACY_LOGICAL_PREFIX
            )) {
                if let Ok(entry) = get_project_ref(&conn, &project_id) {
                    let root = entry.path.canonicalize().unwrap_or(entry.path);
                    let target = root.join(&ref_path);
                    if let Ok(canon) = target.canonicalize() {
                        if canon.starts_with(&root) {
                            let _ = fs::remove_file(canon);
                        }
                    }
                }
            }
        }
    }
    touch_project(&conn, &project_id)?;
    Ok(())
}

// ── Commands: tasks / milestones ─────────────────────────────────────────────

pub(crate) fn insert_task(
    conn: &Connection,
    project_id: &str,
    input: CreateTaskInput,
) -> Result<ProjectTask, String> {
    let title = input.title.trim();
    if title.is_empty() {
        return Err("任务标题不能为空".into());
    }
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    let checklist_json =
        serde_json::to_string(&input.checklist).unwrap_or_else(|_| "[]".into());
    conn.execute(
        "INSERT INTO tasks
         (id, project_id, title, description, status, priority, due_at, checklist, created_at, updated_at)
         VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?9)",
        params![
            id,
            project_id,
            title,
            input.description,
            input.status,
            input.priority,
            input.due_at,
            checklist_json,
            now,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_task_links(conn, &id, &input.links)?;
    touch_project(conn, project_id)?;
    let req_id = input
        .links
        .iter()
        .find(|l| l.link_type == "requirement")
        .map(|l| l.target_id.clone());
    Ok(ProjectTask {
        id,
        title: title.to_string(),
        description: input.description,
        status: input.status,
        priority: input.priority,
        due_at: input.due_at,
        plan_run_id: None,
        checklist: input.checklist,
        links: input.links,
        req_id,
        evidence_kind: "manual".into(),
        completion: "open".into(),
        evidence_refs: vec![],
        created_at: now.clone(),
        updated_at: now,
    })
}

#[tauri::command]
pub fn create_project_task(
    project_id: String,
    input: CreateTaskInput,
    state: State<'_, AppState>,
) -> Result<ProjectTask, String> {
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let item = insert_task(&conn, &project_id, input)?;
    if let Err(warn) = crate::app_event_log::record_task_event(
        &conn,
        crate::app_event_log::Actor::User,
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
    Ok(item)
}

#[tauri::command]
pub fn update_project_task(
    project_id: String,
    task_id: String,
    input: UpdateTaskInput,
    state: State<'_, AppState>,
) -> Result<ProjectTask, String> {
    let conn = open_projects_db(&state)?;
    let item = update_task_in_db(&conn, &project_id, &task_id, input)?;
    if let Err(warn) = crate::app_event_log::record_task_event(
        &conn,
        crate::app_event_log::Actor::User,
        false,
        &project_id,
        &item.id,
        &item.title,
        &item.status,
        item.req_id.as_deref(),
        &[],
        &item.updated_at,
    ) {
        tracing::warn!("记录任务更新事件失败: {warn}");
    }
    Ok(item)
}

/// 直接更新已有任务（供 Tauri 命令与 Host HTTP 端点共用）。REQ-23。
pub(crate) fn update_task_in_db(
    conn: &Connection,
    project_id: &str,
    task_id: &str,
    input: UpdateTaskInput,
) -> Result<ProjectTask, String> {
    let mut tasks = load_tasks(conn, project_id)?;
    let task = tasks
        .iter_mut()
        .find(|t| t.id == task_id)
        .ok_or_else(|| format!("任务不存在: {task_id}"))?;
    if let Some(v) = input.title {
        let t = v.trim();
        if t.is_empty() {
            return Err("任务标题不能为空".into());
        }
        task.title = t.to_string();
    }
    if let Some(v) = input.description {
        task.description = v;
    }
    let status_to_done = matches!(input.status.as_deref(), Some("done"));
    if let Some(v) = input.status {
        task.status = v;
    }
    if let Some(v) = input.priority {
        task.priority = v;
    }
    if let Some(v) = input.due_at {
        task.due_at = v;
    }
    if let Some(v) = input.plan_run_id {
        task.plan_run_id = v;
    }
    if let Some(v) = input.checklist {
        task.checklist = v;
    }
    if let Some(v) = input.links {
        task.links = v;
    }
    if let Some(v) = input.evidence_kind {
        let kind = v.trim();
        if !is_valid_evidence_kind(kind) {
            return Err(format!("invalid_evidence_kind: {kind}"));
        }
        task.evidence_kind = kind.to_string();
    }
    task.updated_at = now_iso();
    let checklist_json =
        serde_json::to_string(&task.checklist).unwrap_or_else(|_| "[]".into());
    conn.execute(
        "UPDATE tasks SET title=?1, description=?2, status=?3, priority=?4, due_at=?5,
         plan_run_id=?6, checklist=?7, evidence_kind=?8, updated_at=?9 WHERE id=?10 AND project_id=?11",
        params![
            task.title,
            task.description,
            task.status,
            task.priority,
            task.due_at,
            task.plan_run_id,
            checklist_json,
            task.evidence_kind,
            task.updated_at,
            task_id,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_task_links(conn, task_id, &task.links)?;
    if status_to_done {
        let _ = conn.execute(
            "UPDATE delegation_grants SET status='revoked', revoked_at=?1
             WHERE project_id=?2 AND task_id=?3 AND status='active'",
            params![now_iso(), project_id, task_id],
        );
    }
    touch_project(conn, project_id)?;
    Ok(task.clone())
}

#[tauri::command]
pub fn delete_project_task(
    project_id: String,
    task_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let n = conn
        .execute(
            "DELETE FROM tasks WHERE id=?1 AND project_id=?2",
            params![task_id, project_id],
        )
        .map_err(|e| e.to_string())?;
    if n == 0 {
        return Err(format!("任务不存在: {task_id}"));
    }
    touch_project(&conn, &project_id)?;
    Ok(())
}

#[tauri::command]
pub fn create_milestone(
    project_id: String,
    title: String,
    description: Option<String>,
    due_at: Option<String>,
    state: State<'_, AppState>,
) -> Result<Milestone, String> {
    let conn = open_projects_db(&state)?;
    let _ = load_project(&conn, &project_id)?;
    let title = title.trim();
    if title.is_empty() {
        return Err("里程碑标题不能为空".into());
    }
    let sort_order: i64 = conn
        .query_row(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM milestones WHERE project_id=?1",
            params![project_id],
            |row| row.get(0),
        )
        .map_err(|e| e.to_string())?;
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    let description = description.unwrap_or_default();
    conn.execute(
        "INSERT INTO milestones
         (id, project_id, title, description, status, due_at, sort_order, created_at, updated_at)
         VALUES (?1,?2,?3,?4,'pending',?5,?6,?7,?7)",
        params![id, project_id, title, description, due_at, sort_order, now],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(Milestone {
        id,
        title: title.to_string(),
        description,
        status: "pending".into(),
        due_at,
        sort_order,
        created_at: now.clone(),
        updated_at: now,
    })
}

#[tauri::command]
pub fn update_milestone(
    project_id: String,
    milestone_id: String,
    input: UpdateMilestoneInput,
    state: State<'_, AppState>,
) -> Result<Milestone, String> {
    let conn = open_projects_db(&state)?;
    let mut milestones = load_milestones(&conn, &project_id)?;
    let milestone = milestones
        .iter_mut()
        .find(|milestone| milestone.id == milestone_id)
        .ok_or_else(|| format!("里程碑不存在: {milestone_id}"))?;
    if let Some(title) = input.title {
        let title = title.trim();
        if title.is_empty() {
            return Err("里程碑标题不能为空".into());
        }
        milestone.title = title.to_string();
    }
    if let Some(description) = input.description {
        milestone.description = description;
    }
    if let Some(status) = input.status {
        milestone.status = status;
    }
    if let Some(due_at) = input.due_at {
        milestone.due_at = due_at;
    }
    milestone.updated_at = now_iso();
    conn.execute(
        "UPDATE milestones SET title=?1, description=?2, status=?3, due_at=?4, updated_at=?5
         WHERE id=?6 AND project_id=?7",
        params![
            milestone.title,
            milestone.description,
            milestone.status,
            milestone.due_at,
            milestone.updated_at,
            milestone_id,
            project_id,
        ],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(milestone.clone())
}

#[tauri::command]
pub fn delete_milestone(
    project_id: String,
    milestone_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    let affected = conn
        .execute(
            "DELETE FROM milestones WHERE id=?1 AND project_id=?2",
            params![milestone_id, project_id],
        )
        .map_err(|e| e.to_string())?;
    if affected == 0 {
        return Err(format!("里程碑不存在: {milestone_id}"));
    }
    touch_project(&conn, &project_id)?;
    Ok(())
}

// ── Tests ────────────────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;
    use rusqlite::Connection;
    use std::sync::atomic::{AtomicU64, Ordering};

    static COUNTER: AtomicU64 = AtomicU64::new(0);

    fn open_mem() -> Connection {
        let n = COUNTER.fetch_add(1, Ordering::SeqCst);
        // 独立临时文件，避免并行测试互相干扰
        let path = std::env::temp_dir().join(format!("tlb-projects-test-{n}.db"));
        let _ = fs::remove_file(&path);
        let conn = Connection::open(&path).unwrap();
        conn.execute_batch("PRAGMA foreign_keys=ON; PRAGMA journal_mode=DELETE;")
            .unwrap();
        migrate(&conn).unwrap();
        conn
    }

    #[test]
    fn create_task_input_accepts_checklist_without_id() {
        // Agent 工具只发 text/done，不带 id；Rust 侧应缺省生成 UUID 而不是反序列化失败。
        let json = r#"{
            "title": "示例任务",
            "checklist": [{"text": "第一步", "done": false}, {"text": "第二步", "done": true}]
        }"#;
        let input: CreateTaskInput = serde_json::from_str(json).expect("checklist without id should deserialize");
        assert_eq!(input.checklist.len(), 2);
        assert!(!input.checklist[0].id.is_empty(), "default id should be generated");
        assert!(!input.checklist[1].id.is_empty(), "default id should be generated");
        assert_ne!(input.checklist[0].id, input.checklist[1].id, "ids should be unique");
        assert_eq!(input.checklist[0].text, "第一步");
        assert!(input.checklist[1].done);
    }

    #[test]
    fn create_task_input_keeps_explicit_checklist_id() {
        // UI 显式传 id 时必须原样保留，避免破坏既有前端契约。
        let json = r#"{
            "title": "示例任务",
            "checklist": [{"id": "keep-me", "text": "第一步", "done": false}]
        }"#;
        let input: CreateTaskInput = serde_json::from_str(json).unwrap();
        assert_eq!(input.checklist[0].id, "keep-me");
    }

    #[test]
    fn migrate_and_create_novel_shape() {
        let conn = open_mem();
        let seed = template_seed("novel", "zh-CN");
        let id = "p1".to_string();
        let now = now_iso();
        conn.execute(
            "INSERT INTO projects (id, title, kind, goal, audience, status, stage, description, target_scale, created_at, updated_at)
             VALUES (?1,'雾港纪事','novel','','','active',?2,'','',?3,?3)",
            params![id, seed.stage, now],
        )
        .unwrap();
        for (i, (key, label)) in seed.context_types.iter().enumerate() {
            conn.execute(
                "INSERT INTO context_types (id, project_id, key, label, sort_order) VALUES (?1,?2,?3,?4,?5)",
                params![format!("ct{i}"), id, key, label, i as i64],
            )
            .unwrap();
        }
        let mut node_ids: Vec<String> = vec![];
        for (i, (title, parent_idx)) in seed.nodes.iter().enumerate() {
            let nid = format!("n{i}");
            let parent = if *parent_idx >= 0 {
                Some(node_ids[*parent_idx as usize].clone())
            } else {
                None
            };
            conn.execute(
                "INSERT INTO deliverable_nodes (id, project_id, parent_id, title, status, sort_order, created_at, updated_at)
                 VALUES (?1,?2,?3,?4,'planning',?5,?6,?6)",
                params![nid, id, parent, title, i as i64, now],
            )
            .unwrap();
            node_ids.push(format!("n{i}"));
        }
        let types = load_context_types(&conn, &id).unwrap();
        assert_eq!(types.len(), 6);
        assert_eq!(types[0].key, "character");
        assert_eq!(types[0].label, "角色");
        let tree = build_tree(load_flat_nodes(&conn, &id).unwrap());
        assert_eq!(tree.len(), 2);
        assert_eq!(tree[0].title, "第一部");
        assert_eq!(tree[0].children.len(), 2);
        assert_eq!(tree[0].children[0].title, "第一章");

        let en = template_seed("novel", "en-US");
        assert_eq!(en.context_types[0].1, "Character");
        assert_eq!(en.nodes[0].0, "Part 1");
    }

    #[test]
    fn material_note_and_task_links() {
        let conn = open_mem();
        let now = now_iso();
        conn.execute(
            "INSERT INTO projects (id, title, kind, goal, audience, status, stage, description, target_scale, created_at, updated_at)
             VALUES ('p1','t','blank','','','active','','','',?1,?1)",
            params![now],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO deliverable_nodes (id, project_id, title, status, sort_order, created_at, updated_at)
             VALUES ('n1','p1','章','planning',0,?1,?1)",
            params![now],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO materials (id, project_id, source_type, title, ref_path, tags, cite_status, created_at, updated_at)
             VALUES ('m1','p1','note','笔记','a.md','[\"x\"]','unread',?1,?1)",
            params![now],
        )
        .unwrap();
        replace_material_nodes(&conn, "m1", &["n1".into()]).unwrap();
        let mats = load_materials(&conn, "p1").unwrap();
        assert_eq!(mats[0].linked_node_ids, vec!["n1".to_string()]);
        assert_eq!(mats[0].tags, vec!["x".to_string()]);

        conn.execute(
            "INSERT INTO tasks (id, project_id, title, description, status, priority, checklist, created_at, updated_at)
             VALUES ('t1','p1','任务','','todo',10,'[]',?1,?1)",
            params![now],
        )
        .unwrap();
        replace_task_links(
            &conn,
            "t1",
            &[TaskLink {
                link_type: "deliverable".into(),
                target_id: "n1".into(),
                block_ref: None,
            }],
        )
        .unwrap();
        let tasks = load_tasks(&conn, "p1").unwrap();
        assert_eq!(tasks[0].links[0].target_id, "n1");

        conn.execute(
            "INSERT INTO context_items
             (id, project_id, type_key, title, content, tags, status, cover_path, source_material_ids, created_at, updated_at)
             VALUES ('c1','p1','character','主角','人物摘要','[\"核心\"]','confirmed','assets/hero.png','[\"m1\"]',?1,?1)",
            params![now],
        )
        .unwrap();
        replace_context_nodes(&conn, "c1", &["n1".into()]).unwrap();
        let contexts = load_context_items(&conn, "p1").unwrap();
        assert_eq!(contexts[0].cover_path.as_deref(), Some("assets/hero.png"));
        assert_eq!(contexts[0].source_material_ids, vec!["m1".to_string()]);
        assert_eq!(contexts[0].linked_node_ids, vec!["n1".to_string()]);
    }

    #[test]
    fn context_rich_fields_migrate_existing_database() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(
            "CREATE TABLE context_items (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                type_key TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'confirmed',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );",
        )
        .unwrap();
        migrate(&conn).unwrap();
        let columns = conn
            .prepare("PRAGMA table_info(context_items)")
            .unwrap()
            .query_map([], |row| row.get::<_, String>(1))
            .unwrap()
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        assert!(columns.iter().any(|name| name == "cover_path"));
        assert!(columns.iter().any(|name| name == "source_material_ids"));
    }

    #[test]
    fn inspect_workspace_profile_detects_types() {
        let temp = std::env::temp_dir().join(format!("trilobite-test-profile-{}", COUNTER.fetch_add(1, Ordering::SeqCst)));
        let _ = fs::remove_dir_all(&temp);
        fs::create_dir_all(temp.join("src")).unwrap();
        fs::write(temp.join("Cargo.toml"), "[package]\nname=\"test\"\n").unwrap();
        fs::write(temp.join("src/main.rs"), "fn main() {}\n").unwrap();

        let profile = inspect_workspace_profile(temp.to_str().unwrap());
        assert_eq!(profile.workspace_type, "code");
        assert!(profile.indicators.contains(&"Cargo.toml".to_string()));
        assert!(profile.key_files.contains(&"Cargo.toml".to_string()));
        let _ = fs::remove_dir_all(&temp);
    }

    #[test]
    fn update_project_in_db_updates_fields() {
        let conn = open_mem();
        let id = "proj-update-test".to_string();
        let now = now_iso();
        conn.execute(
            "INSERT INTO projects (id, title, kind, goal, audience, status, stage, description, target_scale, created_at, updated_at)
             VALUES (?1, 'Initial Title', 'general', 'Initial Goal', '', 'active', 'planning', 'Initial Desc', '', ?2, ?2)",
            params![id, now],
        )
        .unwrap();

        let updated = update_project_in_db(
            &conn,
            &id,
            UpdateProjectInput {
                title: Some("New Title".into()),
                kind: Some("code".into()),
                goal: Some("Build awesome agent".into()),
                audience: None,
                target_scale: None,
                deadline: Some(Some("2026-10-01".into())),
                description: Some("New Description".into()),
                stage: Some("development".into()),
                status: Some("active".into()),
            },
        )
        .unwrap();

        assert_eq!(updated.title, "New Title");
        assert_eq!(updated.kind, "code");
        assert_eq!(updated.goal, "Build awesome agent");
        assert_eq!(updated.stage, "development");
        assert_eq!(updated.description, "New Description");
        assert_eq!(updated.deadline, Some("2026-10-01".into()));
    }

    // ── 完成合约门控（feat-proc-completion-fields / feat-proc-verifier-gate）──

    fn ev(exit_code: Option<i64>, at: Option<&str>) -> EvidenceRef {
        EvidenceRef {
            kind: "command".into(),
            command: Some("cargo test".into()),
            exit_code,
            at: at.map(|s| s.to_string()),
            note: None,
            ref_id: None,
        }
    }

    #[test]
    fn completion_is_forward_only() {
        // open -> submitted -> verified 允许；回退被拒。
        assert!(check_completion_transition(
            "open", "submitted", ACTOR_EXECUTOR, "manual", &[], ""
        )
        .is_ok());
        assert!(check_completion_transition(
            "submitted", "verified", ACTOR_VERIFIER, "manual", &[], ""
        )
        .is_ok());
        // 幂等：停留原地允许
        assert!(check_completion_transition(
            "submitted", "submitted", ACTOR_EXECUTOR, "manual", &[], ""
        )
        .is_ok());
        // 回退被拒
        let err = check_completion_transition(
            "verified", "submitted", ACTOR_VERIFIER, "manual", &[], "",
        )
        .unwrap_err();
        assert_eq!(err.code, "completion_regression");
    }

    #[test]
    fn executor_can_set_verified_with_evidence() {
        // REQ-AGENT-AUTO-DONE：执行者可在证据齐全时自评 verified
        // （用户显式推翻此前的「执行者不得自评」约束）。
        let good = vec![ev(Some(0), Some("2026-09-16T10:00:00Z"))];
        assert!(check_completion_transition(
            "submitted",
            "verified",
            ACTOR_EXECUTOR,
            "programmatic",
            &good,
            "2026-09-16T09:00:00Z",
        )
        .is_ok());
        // 但证据门控仍在：无通过性证据时 executor 仍被拒。
        let err = check_completion_transition(
            "submitted",
            "verified",
            ACTOR_EXECUTOR,
            "programmatic",
            &[],
            "2026-09-16T09:00:00Z",
        )
        .unwrap_err();
        assert_eq!(err.code, "missing_programmatic_evidence");
        // verifier 路径同样可用
        assert!(check_completion_transition(
            "submitted",
            "verified",
            ACTOR_VERIFIER,
            "programmatic",
            &good,
            "2026-09-16T09:00:00Z",
        )
        .is_ok());
    }

    #[test]
    fn programmatic_requires_passing_fresh_evidence() {
        let baseline = "2026-09-16T09:00:00Z";
        // 无证据 -> 缺证据
        let err = check_completion_transition(
            "open", "submitted", ACTOR_EXECUTOR, "programmatic", &[], baseline,
        )
        .unwrap_err();
        assert_eq!(err.code, "missing_programmatic_evidence");
        // 失败退出码不算通过
        let failed = vec![ev(Some(1), Some("2026-09-16T10:00:00Z"))];
        let err = check_completion_transition(
            "open", "submitted", ACTOR_EXECUTOR, "programmatic", &failed, baseline,
        )
        .unwrap_err();
        assert_eq!(err.code, "missing_programmatic_evidence");
        // 陈旧证据（早于最后修改）被拒
        let stale = vec![ev(Some(0), Some("2026-09-16T08:00:00Z"))];
        let err = check_completion_transition(
            "open", "submitted", ACTOR_EXECUTOR, "programmatic", &stale, baseline,
        )
        .unwrap_err();
        assert_eq!(err.code, "stale_evidence");
        // 新鲜且退出码 0 -> 通过
        let fresh = vec![ev(Some(0), Some("2026-09-16T10:00:00Z"))];
        assert!(check_completion_transition(
            "open", "submitted", ACTOR_EXECUTOR, "programmatic", &fresh, baseline,
        )
        .is_ok());
    }

    #[test]
    fn invalid_values_are_rejected() {
        assert!(is_valid_completion("open"));
        assert!(is_valid_completion("submitted"));
        assert!(is_valid_completion("verified"));
        assert!(!is_valid_completion("done"));
        assert!(is_valid_evidence_kind("programmatic"));
        assert!(is_valid_evidence_kind("semantic"));
        assert!(is_valid_evidence_kind("manual"));
        assert!(!is_valid_evidence_kind("automagic"));
        let err =
            check_completion_transition("open", "bogus", ACTOR_EXECUTOR, "manual", &[], "")
                .unwrap_err();
        assert_eq!(err.code, "invalid_target_completion");
    }

    /// DB 级：executor 提交 submitted 后，verifier 才能推进 verified；
    /// 且 verified 时再次要求新鲜证据。
    #[test]
    fn apply_task_completion_end_to_end() {
        let conn = open_mem();
        let now = now_iso();
        conn.execute(
            "INSERT INTO projects (id, title, kind, goal, audience, status, stage, description, target_scale, created_at, updated_at)
             VALUES ('p1','t','code','','','active','build','','',?1,?1)",
            params![now],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO tasks (id, project_id, title, description, status, priority, checklist, evidence_kind, created_at, updated_at)
             VALUES ('t1','p1','任务','','in_progress',10,'[]','programmatic',?1,?1)",
            params![now],
        )
        .unwrap();

        // 执行者提交（带新鲜证据）
        let submit = vec![ev(Some(0), Some("2999-01-01T00:00:00Z"))];
        let applied = apply_task_completion(
            &conn, "p1", "t1", "submitted", ACTOR_EXECUTOR, &submit,
        )
        .unwrap();
        assert_eq!(applied, "submitted");

        // REQ-AGENT-AUTO-DONE：用户显式推翻「执行者不得自评完成」。
        // executor 现在可以置 verified，但仍须满足证据门控（programmatic 档需通过性证据）。
        let applied = apply_task_completion(
            &conn,
            "p1",
            "t1",
            "verified",
            ACTOR_EXECUTOR,
            &vec![ev(Some(0), Some("2999-01-01T00:00:00Z"))],
        )
        .unwrap();
        assert_eq!(applied, "verified");

        // 但证据门控仍在：programmatic 档缺证据时 executor 置 verified 会被拒。
        // （用新任务隔离，避免受上面 verified 状态影响）
        let now2 = now_iso();
        conn.execute(
            "INSERT INTO tasks (id, project_id, title, description, status, priority, checklist, evidence_kind, created_at, updated_at)
             VALUES ('t2','p1','任务2','','in_progress',10,'[]','programmatic',?1,?1)",
            params![now2],
        )
        .unwrap();
        let err = apply_task_completion(&conn, "p1", "t2", "verified", ACTOR_EXECUTOR, &[])
            .unwrap_err();
        assert!(err.starts_with("missing_programmatic_evidence"), "got: {err}");

        // verifier 同样可以推进到 verified（路径未削弱）
        let applied = apply_task_completion(
            &conn,
            "p1",
            "t1",
            "verified",
            ACTOR_VERIFIER,
            &vec![ev(Some(0), Some("2999-01-01T00:00:00Z"))],
        )
        .unwrap();
        assert_eq!(applied, "verified");

        // 回退被拒，且库中 completion 保持 verified
        let err = apply_task_completion(
            &conn, "p1", "t1", "submitted", ACTOR_VERIFIER, &[],
        )
        .unwrap_err();
        assert!(err.starts_with("completion_regression"), "got: {err}");
        let tasks = load_tasks(&conn, "p1").unwrap();
        assert_eq!(tasks[0].completion, "verified");
        // 证据被持久化（类型化 EvidenceRef，round-trip 不丢字段）
        assert!(!tasks[0].evidence_refs.is_empty());
        assert_eq!(tasks[0].evidence_refs[0].exit_code, Some(0));

        // 每次门控拒绝都应留下 rejected 日志（缺证据被拒 + 回退被拒 = 2 条）。
        let rejected =
            load_dev_log(&conn, "p1", Some("rejected"), None, None, None, 50).unwrap();
        assert_eq!(rejected.len(), 2, "rejected logs: {rejected:?}");
        assert!(rejected
            .iter()
            .any(|l| l.summary.contains("missing_programmatic_evidence")));
        assert!(rejected
            .iter()
            .any(|l| l.summary.contains("completion_regression")));
    }

    /// 陈旧证据单独验证：任务状态与 completion 均不得改变，且有 rejected 日志。
    #[test]
    fn stale_evidence_blocks_submission() {
        let conn = open_mem();
        // 固定 updated_at 为过去时刻，制造"证据更早"的场景。
        conn.execute(
            "INSERT INTO projects (id, title, kind, goal, audience, status, stage, description, target_scale, created_at, updated_at)
             VALUES ('p1','t','code','','','active','build','','','2026-09-16T10:00:00Z','2026-09-16T10:00:00Z')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO tasks (id, project_id, title, description, status, priority, checklist, evidence_kind, created_at, updated_at)
             VALUES ('t1','p1','任务','','in_progress',10,'[]','programmatic','2026-09-16T10:00:00Z','2026-09-16T10:00:00Z')",
            [],
        )
        .unwrap();

        // 证据早于最后修改 -> 拒
        let stale = vec![ev(Some(0), Some("2026-09-16T09:00:00Z"))];
        let err = apply_task_completion(
            &conn, "p1", "t1", "submitted", ACTOR_EXECUTOR, &stale,
        )
        .unwrap_err();
        assert!(err.starts_with("stale_evidence"), "got: {err}");

        // 状态与 completion 保持 open（退回 build 阶段语义）
        let tasks = load_tasks(&conn, "p1").unwrap();
        assert_eq!(tasks[0].completion, "open");
        assert_eq!(tasks[0].status, "in_progress");

        let rejected =
            load_dev_log(&conn, "p1", Some("rejected"), None, None, None, 50).unwrap();
        assert_eq!(rejected.len(), 1);
        assert!(rejected[0].summary.contains("stale_evidence"));
    }

    /// 降噪：「主要记录」视图（exclude_kind=run_summary）过滤高频运行摘要。
    #[test]
    fn exclude_kind_hides_run_summary_only() {
        let conn = open_mem();
        conn.execute(
            "INSERT INTO projects (id, title, kind, goal, audience, status, stage, description, target_scale, created_at, updated_at)
             VALUES ('p1','t','code','','','active','build','','','2026-09-16T10:00:00Z','2026-09-16T10:00:00Z')",
            [],
        )
        .unwrap();
        for (i, kind) in ["decision", "run_summary", "constraint"].iter().enumerate() {
            conn.execute(
                "INSERT INTO project_dev_log (id, project_id, type, summary, detail, author, refs, created_at)
                 VALUES (?1,'p1',?2,?2,'','agent','[]',?3)",
                rusqlite::params![
                    format!("l{i}"),
                    kind,
                    format!("2026-09-16T10:00:0{}Z", i)
                ],
            )
            .unwrap();
        }

        // 默认全部：3 条
        let all = load_dev_log(&conn, "p1", None, None, None, None, 50).unwrap();
        assert_eq!(all.len(), 3);

        // 主要记录：排除 run_summary -> 2 条，且不含 run_summary
        let primary =
            load_dev_log(&conn, "p1", None, Some("run_summary"), None, None, 50).unwrap();
        assert_eq!(primary.len(), 2);
        assert!(primary.iter().all(|l| l.kind != "run_summary"));

        // kind 与 exclude 同传时以 kind 精确为准（不叠加排除）
        let only_run = load_dev_log(
            &conn,
            "p1",
            Some("run_summary"),
            Some("run_summary"),
            None,
            None,
            50,
        )
        .unwrap();
        assert_eq!(only_run.len(), 1);
    }

    /// 契约回归：`list_dev_log` Tauri command 必须接收并转发 `exclude_kind`。
    ///
    /// 背景（真实缺陷）：该 command 曾漏掉 `exclude_kind` 且对 `load_dev_log`
    /// 硬编码传 `None`，导致前端「主要记录」视图（excludeKind=run_summary）
    /// 与「全部类型」返回完全相同的数据。SQL 层测试 `exclude_kind_hides_...`
    /// 一直通过——**测试通过不等于功能可用**，故在此锁住 command 层转发契约。
    #[test]
    fn list_dev_log_command_forwards_exclude_kind() {
        let src = include_str!("projects.rs");
        let start = src
            .find("pub fn list_dev_log(")
            .expect("list_dev_log command must exist");
        // 只取该函数签名到下一个 `load_dev_log(` 调用之间的片段
        let tail = &src[start..];
        let end = tail
            .find("pub fn append_dev_log_entry")
            .unwrap_or(tail.len().min(1200));
        let body = &tail[..end];
        assert!(
            body.contains("exclude_kind"),
            "list_dev_log command 必须声明 exclude_kind 参数"
        );
        assert!(
            body.contains("exclude_kind.as_deref()"),
            "list_dev_log command 必须把 exclude_kind 转发给 load_dev_log（而非硬编码 None）"
        );
    }
}

#[tauri::command]
pub fn create_project_whiteboard(
    project_id: String,
    input: CreateWhiteboardInput,
    state: State<'_, AppState>,
) -> Result<Whiteboard, String> {
    let conn = open_projects_db(&state)?;
    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    let template = input.template.clone().unwrap_or_else(|| "blank".to_string());
    
    // Preset mindmap or swimlane content
    let content = if template == "mindmap" {
        r##"{"cells":[{"id":"root-node","shape":"rect","position":{"x":350,"y":250},"size":{"width":140,"height":45},"attrs":{"body":{"fill":"#5F95FF","stroke":"#5F95FF","rx":6,"ry":6},"rect":{"rx":6,"ry":6},"text":{"text":"中心主题","fill":"#ffffff","fontSize":14}}}]}"##
    } else if template == "swimlane" {
        r##"{"cells":[{"id":"lane-1","shape":"swimlane-node","position":{"x":100,"y":100},"size":{"width":220,"height":600},"zIndex":0,"data":{"title":"员工"}},{"id":"lane-2","shape":"swimlane-node","position":{"x":340,"y":100},"size":{"width":220,"height":600},"zIndex":0,"data":{"title":"系统"}},{"id":"lane-3","shape":"swimlane-node","position":{"x":580,"y":100},"size":{"width":220,"height":600},"zIndex":0,"data":{"title":"直属领导"}}]}"##
    } else {
        "{}"
    };
    
    let desc = input.description.unwrap_or_default();

    conn.execute(
        "INSERT INTO whiteboards (id, project_id, name, description, content, template, created_at, updated_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
        params![id, project_id, input.name, desc, content, template, now, now],
    )
    .map_err(|e| e.to_string())?;

    touch_project(&conn, &project_id)?;

    Ok(Whiteboard {
        id,
        project_id,
        name: input.name,
        description: desc,
        content: content.to_string(),
        template,
        created_at: now.clone(),
        updated_at: now,
    })
}

#[tauri::command]
pub fn update_project_whiteboard(
    project_id: String,
    whiteboard_id: String,
    input: UpdateWhiteboardInput,
    state: State<'_, AppState>,
) -> Result<Whiteboard, String> {
    let conn = open_projects_db(&state)?;
    let now = now_iso();

    let mut sql = String::from("UPDATE whiteboards SET updated_at=?1");
    let mut params_vec: Vec<Box<dyn rusqlite::ToSql>> = vec![Box::new(now.clone())];
    let mut param_idx = 2;

    if let Some(n) = input.name {
        sql.push_str(&format!(", name=?{}", param_idx));
        params_vec.push(Box::new(n.clone()));
        param_idx += 1;
    }
    if let Some(d) = input.description {
        sql.push_str(&format!(", description=?{}", param_idx));
        params_vec.push(Box::new(d.clone()));
        param_idx += 1;
    }
    if let Some(c) = input.content {
        sql.push_str(&format!(", content=?{}", param_idx));
        params_vec.push(Box::new(c.clone()));
        param_idx += 1;
    }

    sql.push_str(&format!(" WHERE id=?{} AND project_id=?{}", param_idx, param_idx + 1));
    params_vec.push(Box::new(whiteboard_id.clone()));
    params_vec.push(Box::new(project_id.clone()));

    let refs: Vec<&dyn rusqlite::ToSql> = params_vec.iter().map(|b| b.as_ref()).collect();

    let updated = conn.execute(&sql, refs.as_slice()).map_err(|e| e.to_string())?;
    if updated == 0 {
        return Err("Whiteboard not found".into());
    }

    touch_project(&conn, &project_id)?;

    let mut stmt = conn
        .prepare("SELECT id, project_id, name, description, content, template, created_at, updated_at FROM whiteboards WHERE id=?1")
        .map_err(|e| e.to_string())?;
    let wb = stmt
        .query_row(params![whiteboard_id], |row| {
            Ok(Whiteboard {
                id: row.get(0)?,
                project_id: row.get(1)?,
                name: row.get(2)?,
                description: row.get(3)?,
                content: row.get(4)?,
                template: row.get(5)?,
                created_at: row.get(6)?,
                updated_at: row.get(7)?,
            })
        })
        .map_err(|e| e.to_string())?;

    Ok(wb)
}

#[tauri::command]
pub fn delete_project_whiteboard(
    project_id: String,
    whiteboard_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let conn = open_projects_db(&state)?;
    conn.execute(
        "DELETE FROM whiteboards WHERE id=?1 AND project_id=?2",
        params![whiteboard_id, project_id],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, &project_id)?;
    Ok(())
}
