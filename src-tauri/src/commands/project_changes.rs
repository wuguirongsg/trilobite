//! ProjectChangeProposal 与 Agent pending 上下文候选（feat-123）。

use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, State};
use uuid::Uuid;

use crate::commands::projects::{
    insert_deliverable_node, load_context_items, load_flat_nodes, load_project, load_tasks,
    now_iso, open_projects_db, replace_context_nodes, replace_task_links, tags_to_json,
    touch_project, ChecklistItem, ContextItem, CreateNodeInput, DeliverableNode, TaskLink,
};
use crate::state::AppState;

const ALLOWED_OPS: &[&str] = &[
    "structure.update_title",
    "structure.update_summary",
    "structure.replace_context_links",
    "context.update",
    "task.create",
    "task.update_description",
    "task.update_checklist",
    "task.update_status",
    "requirement.create",
    "requirement.update_title",
    "requirement.update_description",
    "requirement.update_criteria",
    "requirement.update_priority",
    "requirement.update_status",
];

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ChangeOperation {
    pub kind: String,
    #[serde(default)]
    pub target_id: Option<String>,
    #[serde(default)]
    pub base_revision: Option<String>,
    #[serde(default)]
    pub before: Value,
    #[serde(default)]
    pub patch: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectChangeProposal {
    pub id: String,
    pub project_id: String,
    pub session_id: String,
    pub plan_run_id: Option<String>,
    pub operations: Vec<ChangeOperation>,
    pub reason: String,
    pub status: String,
    pub idempotency_key: String,
    pub created_at: String,
    pub decided_at: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateContextCandidateInput {
    pub type_key: String,
    pub title: String,
    #[serde(default)]
    pub content: String,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default)]
    pub linked_node_ids: Vec<String>,
    #[serde(default)]
    pub source_material_ids: Vec<String>,
    pub idempotency_key: String,
    pub session_id: String,
    pub plan_run_id: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ContextCandidateResult {
    pub item: ContextItem,
    pub status: String,
    pub reused: bool,
    pub untrusted_project_data: bool,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateChangeProposalInput {
    pub operations: Vec<ChangeOperation>,
    pub reason: String,
    pub idempotency_key: String,
    pub session_id: String,
    pub plan_run_id: Option<String>,
    #[serde(default)]
    pub evidence_refs: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ChangeProposalResult {
    pub proposal: ProjectChangeProposal,
    pub status: String,
    pub reused: bool,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct StructureNodeSpec {
    pub title: String,
    #[serde(default)]
    pub parent_id: Option<String>,
    /// 本批次内临时 id，供后续节点 parent_temp_id 引用
    #[serde(default)]
    pub temp_id: Option<String>,
    #[serde(default)]
    pub parent_temp_id: Option<String>,
    #[serde(default)]
    pub summary: Option<String>,
    pub idempotency_key: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AddStructureNodesInput {
    pub nodes: Vec<StructureNodeSpec>,
    pub session_id: String,
    pub plan_run_id: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StructureNodeCreated {
    pub node: DeliverableNode,
    pub temp_id: Option<String>,
    pub reused: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AddStructureNodesResult {
    pub nodes: Vec<StructureNodeCreated>,
    pub status: String,
    pub untrusted_project_data: bool,
}

fn ensure_writable(conn: &Connection, project_id: &str) -> Result<(), String> {
    let project = load_project(conn, project_id)?;
    if project.status == "archived" {
        return Err("project_read_only".into());
    }
    Ok(())
}

fn lookup_idempotency(
    conn: &Connection,
    project_id: &str,
    key: &str,
) -> Result<Option<(String, String)>, String> {
    conn.query_row(
        "SELECT kind, entity_id FROM agent_idempotency WHERE project_id=?1 AND idempotency_key=?2",
        params![project_id, key],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )
    .optional()
    .map_err(|e| e.to_string())
}

fn remember_idempotency(
    conn: &Connection,
    project_id: &str,
    key: &str,
    kind: &str,
    entity_id: &str,
) -> Result<(), String> {
    conn.execute(
        "INSERT INTO agent_idempotency (project_id, idempotency_key, kind, entity_id, created_at)
         VALUES (?1,?2,?3,?4,?5)",
        params![project_id, key, kind, entity_id, now_iso()],
    )
    .map_err(|e| e.to_string())?;
    Ok(())
}

fn load_proposal(conn: &Connection, project_id: &str, id: &str) -> Result<ProjectChangeProposal, String> {
    conn.query_row(
        "SELECT id, project_id, session_id, plan_run_id, operations, reason, status, idempotency_key, created_at, decided_at
         FROM change_proposals WHERE id=?1 AND project_id=?2",
        params![id, project_id],
        |r| {
            let ops_raw: String = r.get(4)?;
            let operations: Vec<ChangeOperation> =
                serde_json::from_str(&ops_raw).unwrap_or_default();
            Ok(ProjectChangeProposal {
                id: r.get(0)?,
                project_id: r.get(1)?,
                session_id: r.get(2)?,
                plan_run_id: r.get(3)?,
                operations,
                reason: r.get(5)?,
                status: r.get(6)?,
                idempotency_key: r.get(7)?,
                created_at: r.get(8)?,
                decided_at: r.get(9)?,
            })
        },
    )
    .map_err(|_| format!("proposal_not_found: {id}"))
}

fn row_to_proposal(r: &rusqlite::Row<'_>) -> Result<ProjectChangeProposal, rusqlite::Error> {
    let ops_raw: String = r.get(4)?;
    let operations: Vec<ChangeOperation> = serde_json::from_str(&ops_raw).unwrap_or_default();
    Ok(ProjectChangeProposal {
        id: r.get(0)?,
        project_id: r.get(1)?,
        session_id: r.get(2)?,
        plan_run_id: r.get(3)?,
        operations,
        reason: r.get(5)?,
        status: r.get(6)?,
        idempotency_key: r.get(7)?,
        created_at: r.get(8)?,
        decided_at: r.get(9)?,
    })
}

pub(crate) fn create_context_candidate(
    state: &AppState,
    project_id: &str,
    input: CreateContextCandidateInput,
) -> Result<ContextCandidateResult, String> {
    let key = input.idempotency_key.trim();
    if key.is_empty() {
        return Err("idempotency_key required".into());
    }
    let title = input.title.trim();
    if title.is_empty() {
        return Err("title required".into());
    }
    if input.type_key.trim().is_empty() {
        return Err("type_key required".into());
    }

    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;

    if let Some((kind, entity_id)) = lookup_idempotency(&conn, project_id, key)? {
        if kind != "context_candidate" {
            return Err("idempotency_key conflict".into());
        }
        let item = load_context_items(&conn, project_id)?
            .into_iter()
            .find(|c| c.id == entity_id)
            .ok_or_else(|| format!("context missing for idempotency: {entity_id}"))?;
        return Ok(ContextCandidateResult {
            item,
            status: "pending".into(),
            reused: true,
            untrusted_project_data: true,
        });
    }

    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    conn.execute(
        "INSERT INTO context_items
         (id, project_id, type_key, title, content, tags, status, cover_path, source_material_ids, created_at, updated_at)
         VALUES (?1,?2,?3,?4,?5,?6,'pending',NULL,?7,?8,?8)",
        params![
            id,
            project_id,
            input.type_key.trim(),
            title,
            input.content,
            tags_to_json(&input.tags),
            tags_to_json(&input.source_material_ids),
            now,
        ],
    )
    .map_err(|e| e.to_string())?;
    replace_context_nodes(&conn, &id, &input.linked_node_ids)?;
    remember_idempotency(&conn, project_id, key, "context_candidate", &id)?;
    touch_project(&conn, project_id)?;

    Ok(ContextCandidateResult {
        item: ContextItem {
            id,
            type_key: input.type_key.trim().to_string(),
            title: title.to_string(),
            content: input.content,
            tags: input.tags,
            status: "pending".into(),
            cover_path: None,
            source_material_ids: input.source_material_ids,
            linked_node_ids: input.linked_node_ids,
            created_at: now.clone(),
            updated_at: now,
        },
        status: "pending".into(),
        reused: false,
        untrusted_project_data: true,
    })
}

fn load_node_by_id(
    conn: &Connection,
    project_id: &str,
    node_id: &str,
) -> Result<Option<DeliverableNode>, String> {
    Ok(load_flat_nodes(conn, project_id)?
        .into_iter()
        .map(|(n, _)| n)
        .find(|n| n.id == node_id))
}

/// Agent 直接新增结构章节/节点（方案 A：创建立即落库；修改仍走提案）。
pub(crate) fn add_structure_nodes(
    state: &AppState,
    project_id: &str,
    input: AddStructureNodesInput,
) -> Result<AddStructureNodesResult, String> {
    if input.nodes.is_empty() {
        return Err("nodes required".into());
    }
    if input.nodes.len() > 30 {
        return Err("too many nodes (max 30)".into());
    }

    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;

    let mut temp_map: std::collections::HashMap<String, String> = std::collections::HashMap::new();
    let mut created: Vec<StructureNodeCreated> = Vec::new();

    for spec in &input.nodes {
        let key = spec.idempotency_key.trim();
        if key.is_empty() {
            return Err("idempotency_key required".into());
        }
        let title = spec.title.trim();
        if title.is_empty() {
            return Err("title required".into());
        }

        if let Some((kind, entity_id)) = lookup_idempotency(&conn, project_id, key)? {
            if kind != "structure_node" {
                return Err("idempotency_key conflict".into());
            }
            let node = load_node_by_id(&conn, project_id, &entity_id)?
                .ok_or_else(|| format!("structure node missing for idempotency: {entity_id}"))?;
            if let Some(temp) = spec.temp_id.as_ref().map(|s| s.trim()).filter(|s| !s.is_empty()) {
                temp_map.insert(temp.to_string(), node.id.clone());
            }
            created.push(StructureNodeCreated {
                node,
                temp_id: spec.temp_id.clone(),
                reused: true,
            });
            continue;
        }

        let parent_id = if let Some(pt) = spec
            .parent_temp_id
            .as_ref()
            .map(|s| s.trim())
            .filter(|s| !s.is_empty())
        {
            Some(
                temp_map
                    .get(pt)
                    .cloned()
                    .ok_or_else(|| format!("unknown parent_temp_id: {pt}"))?,
            )
        } else {
            spec.parent_id.clone().filter(|s| !s.trim().is_empty())
        };

        let node = insert_deliverable_node(
            &conn,
            project_id,
            CreateNodeInput {
                title: title.to_string(),
                parent_id,
                status: "planning".into(),
                note_path: None,
                block_ref: None,
                summary: spec.summary.clone(),
            },
        )?;
        remember_idempotency(&conn, project_id, key, "structure_node", &node.id)?;
        if let Some(temp) = spec.temp_id.as_ref().map(|s| s.trim()).filter(|s| !s.is_empty()) {
            temp_map.insert(temp.to_string(), node.id.clone());
        }
        created.push(StructureNodeCreated {
            node,
            temp_id: spec.temp_id.clone(),
            reused: false,
        });
    }

    Ok(AddStructureNodesResult {
        nodes: created,
        status: "created".into(),
        untrusted_project_data: true,
    })
}

fn validate_operations(ops: &[ChangeOperation]) -> Result<(), String> {
    if ops.is_empty() {
        return Err("operations required".into());
    }
    if ops.len() > 20 {
        return Err("too many operations".into());
    }
    for op in ops {
        if !ALLOWED_OPS.contains(&op.kind.as_str()) {
            return Err(format!("operation_not_allowed: {}", op.kind));
        }
        if op.kind != "task.create" && op.target_id.as_deref().unwrap_or("").is_empty() {
            return Err(format!("target_id required for {}", op.kind));
        }
    }
    Ok(())
}

pub(crate) fn create_change_proposal(
    state: &AppState,
    project_id: &str,
    input: CreateChangeProposalInput,
) -> Result<ChangeProposalResult, String> {
    let key = input.idempotency_key.trim();
    if key.is_empty() {
        return Err("idempotency_key required".into());
    }
    validate_operations(&input.operations)?;

    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;

    if let Some((kind, entity_id)) = lookup_idempotency(&conn, project_id, key)? {
        if kind != "change_proposal" {
            return Err("idempotency_key conflict".into());
        }
        let proposal = load_proposal(&conn, project_id, &entity_id)?;
        return Ok(ChangeProposalResult {
            status: proposal.status.clone(),
            reused: true,
            proposal,
        });
    }

    // Enrich before snapshots for audit
    let mut ops = input.operations;
    for op in &mut ops {
        if let Some(before) = capture_before(&conn, project_id, op)? {
            op.before = before;
        }
    }

    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    let ops_json = serde_json::to_string(&ops).map_err(|e| e.to_string())?;
    let reason = if input.reason.trim().is_empty() {
        "Agent proposed project changes".into()
    } else {
        input.reason.trim().to_string()
    };
    // evidence_refs stored inside reason metadata for V1 compactness
    let reason = if input.evidence_refs.is_empty() {
        reason
    } else {
        format!(
            "{reason}\n\n[evidence: {}]",
            input.evidence_refs.join(", ")
        )
    };

    conn.execute(
        "INSERT INTO change_proposals
         (id, project_id, session_id, plan_run_id, operations, reason, status, idempotency_key, created_at, decided_at)
         VALUES (?1,?2,?3,?4,?5,?6,'pending',?7,?8,NULL)",
        params![
            id,
            project_id,
            input.session_id,
            input.plan_run_id,
            ops_json,
            reason,
            key,
            now,
        ],
    )
    .map_err(|e| e.to_string())?;
    remember_idempotency(&conn, project_id, key, "change_proposal", &id)?;

    let proposal = ProjectChangeProposal {
        id,
        project_id: project_id.to_string(),
        session_id: input.session_id,
        plan_run_id: input.plan_run_id,
        operations: ops,
        reason,
        status: "pending".into(),
        idempotency_key: key.to_string(),
        created_at: now,
        decided_at: None,
    };
    Ok(ChangeProposalResult {
        status: "pending".into(),
        reused: false,
        proposal,
    })
}

fn node_title_summary_and_rev(
    conn: &Connection,
    project_id: &str,
    node_id: &str,
) -> Result<(String, Option<String>, String), String> {
    conn.query_row(
        "SELECT title, summary, updated_at FROM deliverable_nodes WHERE id=?1 AND project_id=?2",
        params![node_id, project_id],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )
    .map_err(|_| format!("node_not_found: {node_id}"))
}

fn capture_before(
    conn: &Connection,
    project_id: &str,
    op: &ChangeOperation,
) -> Result<Option<Value>, String> {
    match op.kind.as_str() {
        "structure.update_title" | "structure.update_summary" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let (title, summary, updated_at) = node_title_summary_and_rev(conn, project_id, tid)?;
            Ok(Some(json!({
                "title": title,
                "summary": summary,
                "updatedAt": updated_at,
            })))
        }
        "structure.replace_context_links" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let item = load_context_items(conn, project_id)?
                .into_iter()
                .find(|c| c.id == tid);
            Ok(item.map(|c| {
                json!({
                    "linkedNodeIds": c.linked_node_ids,
                    "updatedAt": c.updated_at,
                })
            }))
        }
        "context.update" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let item = load_context_items(conn, project_id)?
                .into_iter()
                .find(|c| c.id == tid);
            Ok(item.map(|c| {
                json!({
                    "title": c.title,
                    "content": c.content,
                    "tags": c.tags,
                    "updatedAt": c.updated_at,
                })
            }))
        }
        "task.update_description" | "task.update_checklist" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let task = load_tasks(conn, project_id)?
                .into_iter()
                .find(|t| t.id == tid);
            Ok(task.map(|t| {
                json!({
                    "description": t.description,
                    "checklist": t.checklist,
                    "updatedAt": t.updated_at,
                })
            }))
        }
        "task.create" => Ok(Some(json!({}))),
        _ => Ok(None),
    }
}

fn node_updated_at(conn: &Connection, project_id: &str, node_id: &str) -> Result<String, String> {
    Ok(node_title_summary_and_rev(conn, project_id, node_id)?.2)
}

fn mark_proposal_status(
    conn: &Connection,
    project_id: &str,
    proposal_id: &str,
    status: &str,
) -> Result<(), String> {
    conn.execute(
        "UPDATE change_proposals SET status=?1, decided_at=?2 WHERE id=?3 AND project_id=?4",
        params![status, now_iso(), proposal_id, project_id],
    )
    .map_err(|e| e.to_string())?;
    Ok(())
}

fn check_base_revision(
    conn: &Connection,
    project_id: &str,
    op: &ChangeOperation,
) -> Result<(), String> {
    let Some(expected) = op.base_revision.as_ref().filter(|s| !s.is_empty()) else {
        return Ok(());
    };
    let current = match op.kind.as_str() {
        "structure.update_title" | "structure.update_summary" => {
            node_updated_at(conn, project_id, op.target_id.as_deref().unwrap_or(""))?
        }
        "structure.replace_context_links" | "context.update" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            load_context_items(conn, project_id)?
                .into_iter()
                .find(|c| c.id == tid)
                .map(|c| c.updated_at)
                .ok_or_else(|| format!("item_not_found: {tid}"))?
        }
        "task.update_description" | "task.update_checklist" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            load_tasks(conn, project_id)?
                .into_iter()
                .find(|t| t.id == tid)
                .map(|t| t.updated_at)
                .ok_or_else(|| format!("task_not_found: {tid}"))?
        }
        "task.create" => return Ok(()),
        _ => return Ok(()),
    };
    if &current != expected {
        return Err("stale".into());
    }
    Ok(())
}

fn apply_operation(conn: &Connection, project_id: &str, op: &ChangeOperation) -> Result<(), String> {
    match op.kind.as_str() {
        "structure.update_title" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let title = op
                .patch
                .get("title")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .ok_or_else(|| "title required in patch".to_string())?;
            let n = conn
                .execute(
                    "UPDATE deliverable_nodes SET title=?1, updated_at=?2 WHERE id=?3 AND project_id=?4",
                    params![title, now_iso(), tid, project_id],
                )
                .map_err(|e| e.to_string())?;
            if n == 0 {
                return Err(format!("node_not_found: {tid}"));
            }
        }
        "structure.update_summary" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            // 兼容旧提案：若误把改名写进 update_summary，同时应用 title
            if let Some(title) = op
                .patch
                .get("title")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                conn.execute(
                    "UPDATE deliverable_nodes SET title=?1, updated_at=?2 WHERE id=?3 AND project_id=?4",
                    params![title, now_iso(), tid, project_id],
                )
                .map_err(|e| e.to_string())?;
            }
            if op.patch.get("summary").is_some() {
                let summary = op
                    .patch
                    .get("summary")
                    .and_then(|v| v.as_str())
                    .map(|s| s.to_string());
                let n = conn
                    .execute(
                        "UPDATE deliverable_nodes SET summary=?1, updated_at=?2 WHERE id=?3 AND project_id=?4",
                        params![summary, now_iso(), tid, project_id],
                    )
                    .map_err(|e| e.to_string())?;
                if n == 0 {
                    return Err(format!("node_not_found: {tid}"));
                }
            } else if op.patch.get("title").is_none() {
                return Err("summary or title required in patch".into());
            }
        }
        "structure.replace_context_links" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let linked: Vec<String> = op
                .patch
                .get("linkedNodeIds")
                .cloned()
                .map(|v| serde_json::from_value(v).unwrap_or_default())
                .unwrap_or_default();
            replace_context_nodes(conn, tid, &linked)?;
            conn.execute(
                "UPDATE context_items SET updated_at=?1 WHERE id=?2 AND project_id=?3",
                params![now_iso(), tid, project_id],
            )
            .map_err(|e| e.to_string())?;
        }
        "context.update" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let mut items = load_context_items(conn, project_id)?;
            let item = items
                .iter_mut()
                .find(|c| c.id == tid)
                .ok_or_else(|| format!("item_not_found: {tid}"))?;
            if let Some(v) = op.patch.get("title").and_then(|v| v.as_str()) {
                let t = v.trim();
                if t.is_empty() {
                    return Err("title cannot be empty".into());
                }
                item.title = t.to_string();
            }
            if let Some(v) = op.patch.get("content").and_then(|v| v.as_str()) {
                item.content = v.to_string();
            }
            if let Some(v) = op.patch.get("tags") {
                item.tags = serde_json::from_value(v.clone()).unwrap_or_default();
            }
            item.updated_at = now_iso();
            conn.execute(
                "UPDATE context_items SET title=?1, content=?2, tags=?3, updated_at=?4 WHERE id=?5 AND project_id=?6",
                params![
                    item.title,
                    item.content,
                    tags_to_json(&item.tags),
                    item.updated_at,
                    tid,
                    project_id
                ],
            )
            .map_err(|e| e.to_string())?;
        }
        "task.create" => {
            let title = op
                .patch
                .get("title")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim();
            if title.is_empty() {
                return Err("task title required".into());
            }
            let description = op
                .patch
                .get("description")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let checklist: Vec<ChecklistItem> = op
                .patch
                .get("checklist")
                .cloned()
                .map(|v| serde_json::from_value(v).unwrap_or_default())
                .unwrap_or_default();
            let links: Vec<TaskLink> = op
                .patch
                .get("links")
                .cloned()
                .map(|v| serde_json::from_value(v).unwrap_or_default())
                .unwrap_or_default();
            let id = Uuid::new_v4().to_string();
            let now = now_iso();
            let checklist_json = serde_json::to_string(&checklist).unwrap_or_else(|_| "[]".into());
            conn.execute(
                "INSERT INTO tasks
                 (id, project_id, title, description, status, priority, due_at, checklist, created_at, updated_at)
                 VALUES (?1,?2,?3,?4,'todo',0,NULL,?5,?6,?6)",
                params![id, project_id, title, description, checklist_json, now],
            )
            .map_err(|e| e.to_string())?;
            replace_task_links(conn, &id, &links)?;
        }
        "task.update_description" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let description = op
                .patch
                .get("description")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            conn.execute(
                "UPDATE tasks SET description=?1, updated_at=?2 WHERE id=?3 AND project_id=?4",
                params![description, now_iso(), tid, project_id],
            )
            .map_err(|e| e.to_string())?;
        }
        "task.update_checklist" => {
            let tid = op.target_id.as_deref().unwrap_or("");
            let checklist: Vec<ChecklistItem> = op
                .patch
                .get("checklist")
                .cloned()
                .map(|v| serde_json::from_value(v).unwrap_or_default())
                .unwrap_or_default();
            let checklist_json = serde_json::to_string(&checklist).unwrap_or_else(|_| "[]".into());
            conn.execute(
                "UPDATE tasks SET checklist=?1, updated_at=?2 WHERE id=?3 AND project_id=?4",
                params![checklist_json, now_iso(), tid, project_id],
            )
            .map_err(|e| e.to_string())?;
        }
        other => return Err(format!("operation_not_allowed: {other}")),
    }
    Ok(())
}

pub(crate) fn approve_change_proposal(
    state: &AppState,
    project_id: &str,
    proposal_id: &str,
    selected_indices: Option<Vec<usize>>,
) -> Result<ProjectChangeProposal, String> {
    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;
    let proposal = load_proposal(&conn, project_id, proposal_id)?;
    if proposal.status != "pending" {
        return Err(format!("proposal_not_pending: {}", proposal.status));
    }

    let indices: Vec<usize> = match selected_indices {
        Some(v) => v,
        None => (0..proposal.operations.len()).collect(),
    };
    for &i in &indices {
        if i >= proposal.operations.len() {
            return Err(format!("invalid_operation_index: {i}"));
        }
    }

    let tx = conn.unchecked_transaction().map_err(|e| e.to_string())?;
    for &i in &indices {
        let op = &proposal.operations[i];
        if let Err(e) = check_base_revision(&tx, project_id, op) {
            if e == "stale" {
                mark_proposal_status(&tx, project_id, proposal_id, "stale")?;
                tx.commit().map_err(|e| e.to_string())?;
                // 明确失败，避免 UI 当成批准成功
                return Err(
                    "stale: base revision changed; refresh and re-propose".into(),
                );
            }
            return Err(e);
        }
    }
    for &i in &indices {
        apply_operation(&tx, project_id, &proposal.operations[i])?;
    }
    touch_project(&tx, project_id)?;
    mark_proposal_status(&tx, project_id, proposal_id, "approved")?;
    tx.commit().map_err(|e| e.to_string())?;
    load_proposal(&conn, project_id, proposal_id)
}

pub(crate) fn reject_change_proposal(
    state: &AppState,
    project_id: &str,
    proposal_id: &str,
) -> Result<ProjectChangeProposal, String> {
    let conn = open_projects_db(state)?;
    let proposal = load_proposal(&conn, project_id, proposal_id)?;
    if proposal.status != "pending" && proposal.status != "stale" {
        return Err(format!("proposal_not_rejectable: {}", proposal.status));
    }
    mark_proposal_status(&conn, project_id, proposal_id, "rejected")?;
    load_proposal(&conn, project_id, proposal_id)
}

pub(crate) fn list_change_proposals(
    state: &AppState,
    project_id: &str,
    status: Option<&str>,
) -> Result<Vec<ProjectChangeProposal>, String> {
    let conn = open_projects_db(state)?;
    let _ = load_project(&conn, project_id)?;
    let mut sql = String::from(
        "SELECT id, project_id, session_id, plan_run_id, operations, reason, status, idempotency_key, created_at, decided_at
         FROM change_proposals WHERE project_id=?1",
    );
    if status.is_some() {
        sql.push_str(" AND status=?2");
    }
    sql.push_str(" ORDER BY created_at DESC");

    let mut stmt = conn.prepare(&sql).map_err(|e| e.to_string())?;
    let rows = if let Some(st) = status {
        stmt.query_map(params![project_id, st], row_to_proposal)
            .map_err(|e| e.to_string())?
    } else {
        stmt.query_map(params![project_id], row_to_proposal)
            .map_err(|e| e.to_string())?
    };
    let mut out = Vec::new();
    for r in rows {
        out.push(r.map_err(|e| e.to_string())?);
    }
    Ok(out)
}

pub(crate) fn get_change_proposals_by_ids(
    state: &AppState,
    project_id: &str,
    ids: &[String],
) -> Result<Vec<ProjectChangeProposal>, String> {
    if ids.is_empty() {
        return Ok(vec![]);
    }
    let conn = open_projects_db(state)?;
    let mut out = Vec::new();
    for id in ids {
        if let Ok(p) = load_proposal(&conn, project_id, id) {
            out.push(p);
        }
    }
    Ok(out)
}

#[tauri::command]
pub fn list_project_change_proposals(
    project_id: String,
    status: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<ProjectChangeProposal>, String> {
    list_change_proposals(&state, &project_id, status.as_deref())
}

#[tauri::command]
pub fn approve_project_change_proposal(
    app: AppHandle,
    project_id: String,
    proposal_id: String,
    selected_indices: Option<Vec<usize>>,
    state: State<'_, AppState>,
) -> Result<ProjectChangeProposal, String> {
    let result = approve_change_proposal(&state, &project_id, &proposal_id, selected_indices)?;
    let _ = app.emit("inknote:projects-changed", ());
    Ok(result)
}

#[tauri::command]
pub fn reject_project_change_proposal(
    app: AppHandle,
    project_id: String,
    proposal_id: String,
    state: State<'_, AppState>,
) -> Result<ProjectChangeProposal, String> {
    let result = reject_change_proposal(&state, &project_id, &proposal_id)?;
    let _ = app.emit("inknote:projects-changed", ());
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validate_operations_allowlist() {
        assert!(validate_operations(&[]).is_err());
        assert!(validate_operations(&[ChangeOperation {
            kind: "task.delete".into(),
            target_id: Some("t1".into()),
            base_revision: None,
            before: Value::Null,
            patch: json!({}),
        }])
        .is_err());
        assert!(validate_operations(&[ChangeOperation {
            kind: "task.create".into(),
            target_id: None,
            base_revision: None,
            before: Value::Null,
            patch: json!({"title": "x"}),
        }])
        .is_ok());
    }

    #[test]
    fn structure_create_not_in_proposal_allowlist() {
        // 新增节点走 add_structure_nodes 直写，不进提案 allowlist
        assert!(validate_operations(&[ChangeOperation {
            kind: "structure.create_node".into(),
            target_id: None,
            base_revision: None,
            before: Value::Null,
            patch: json!({"title": "x"}),
        }])
        .is_err());
    }
}
