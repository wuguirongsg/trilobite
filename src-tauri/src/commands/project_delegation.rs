//! 任务委派授权 DelegationGrant（feat-124）。

use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, State};
use uuid::Uuid;

use crate::commands::projects::{
    apply_task_completion, is_valid_completion, load_project, load_tasks, now_iso,
    open_projects_db, touch_project, EvidenceRef, ACTOR_EXECUTOR, ACTOR_VERIFIER,
};
use crate::state::AppState;

const AGENT_TRANSITIONS: &[(&str, &str)] = &[
    ("todo", "in_progress"),
    ("in_progress", "need_material"),
    ("in_progress", "need_rewrite"),
    ("in_progress", "need_review"),
    ("need_material", "in_progress"),
    ("need_rewrite", "in_progress"),
    // REQ-AGENT-AUTO-DONE：用户显式决定允许 Agent 直接收尾置 done
    // （推翻此前「执行者不得自评完成」约束，见开发日志 decision）。
    ("todo", "done"),
    ("in_progress", "done"),
    ("need_material", "done"),
    ("need_rewrite", "done"),
    ("need_review", "done"),
];

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DelegationGrant {
    pub id: String,
    pub vault_id: String,
    pub project_id: String,
    pub task_id: String,
    pub session_id: String,
    pub plan_run_id: Option<String>,
    pub capability: String,
    pub status: String,
    pub created_at: String,
    pub revoked_at: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AssignTaskInput {
    pub session_id: String,
    pub plan_run_id: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AssignTaskResult {
    pub grant: DelegationGrant,
    pub task_status: String,
    pub reused: bool,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateAssignedTaskStatusInput {
    pub session_id: String,
    pub status: String,
    #[serde(default)]
    pub reason: String,
    pub plan_run_id: Option<String>,
    /// 可选：本次同时推进完成合约（open/submitted/verified）。
    /// 若提供，将经由 completion 门控校验；执行者不能置 verified。
    #[serde(default)]
    pub completion: Option<String>,
    #[serde(default)]
    pub evidence: Vec<crate::commands::projects::EvidenceRef>,
}

/// 兼容保留：vault 概念已移除，不再参与任何判定（仅历史数据读取可能引用）。
#[allow(dead_code)]
fn current_vault_id(state: &AppState) -> Result<String, String> {
    let vault = state.vault.lock().map_err(|e| e.to_string())?;
    Ok(vault.id.clone())
}

fn ensure_writable(conn: &Connection, project_id: &str) -> Result<(), String> {
    let project = load_project(conn, project_id)?;
    if project.status == "archived" {
        return Err("project_read_only".into());
    }
    Ok(())
}

fn row_to_grant(r: &rusqlite::Row<'_>) -> Result<DelegationGrant, rusqlite::Error> {
    Ok(DelegationGrant {
        id: r.get(0)?,
        vault_id: r.get(1)?,
        project_id: r.get(2)?,
        task_id: r.get(3)?,
        session_id: r.get(4)?,
        plan_run_id: r.get(5)?,
        capability: r.get(6)?,
        status: r.get(7)?,
        created_at: r.get(8)?,
        revoked_at: r.get(9)?,
    })
}

fn load_active_grant(
    conn: &Connection,
    project_id: &str,
    task_id: &str,
    session_id: &str,
) -> Result<Option<DelegationGrant>, String> {
    conn.query_row(
        "SELECT id, vault_id, project_id, task_id, session_id, plan_run_id, capability, status, created_at, revoked_at
         FROM delegation_grants
         WHERE project_id=?1 AND task_id=?2 AND session_id=?3 AND status='active'
         ORDER BY created_at DESC LIMIT 1",
        params![project_id, task_id, session_id],
        row_to_grant,
    )
    .optional()
    .map_err(|e| e.to_string())
}

pub(crate) fn list_active_grants_for_session(
    state: &AppState,
    session_id: &str,
) -> Result<Vec<DelegationGrant>, String> {
    let conn = open_projects_db(state)?;
    let mut stmt = conn
        .prepare(
            "SELECT id, vault_id, project_id, task_id, session_id, plan_run_id, capability, status, created_at, revoked_at
             FROM delegation_grants WHERE session_id=?1 AND status='active'
             ORDER BY created_at DESC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![session_id], row_to_grant)
        .map_err(|e| e.to_string())?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r.map_err(|e| e.to_string())?);
    }
    Ok(out)
}

fn revoke_grant_row(conn: &Connection, grant_id: &str, status: &str) -> Result<(), String> {
    conn.execute(
        "UPDATE delegation_grants SET status=?1, revoked_at=?2 WHERE id=?3",
        params![status, now_iso(), grant_id],
    )
    .map_err(|e| e.to_string())?;
    Ok(())
}

pub(crate) fn revoke_grants_for_session(
    state: &AppState,
    session_id: &str,
) -> Result<usize, String> {
    let conn = open_projects_db(state)?;
    let n = conn
        .execute(
            "UPDATE delegation_grants SET status='revoked', revoked_at=?1
             WHERE session_id=?2 AND status='active'",
            params![now_iso(), session_id],
        )
        .map_err(|e| e.to_string())?;
    Ok(n)
}

pub(crate) fn revoke_grants_for_task(
    state: &AppState,
    project_id: &str,
    task_id: &str,
) -> Result<usize, String> {
    let conn = open_projects_db(state)?;
    let n = conn
        .execute(
            "UPDATE delegation_grants SET status='revoked', revoked_at=?1
             WHERE project_id=?2 AND task_id=?3 AND status='active'",
            params![now_iso(), project_id, task_id],
        )
        .map_err(|e| e.to_string())?;
    Ok(n)
}

pub(crate) fn assign_task(
    state: &AppState,
    project_id: &str,
    task_id: &str,
    input: AssignTaskInput,
) -> Result<AssignTaskResult, String> {
    let session_id = input.session_id.trim();
    if session_id.is_empty() {
        return Err("session_id required".into());
    }
    let vault_id = project_id.to_string();
    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;

    let task = load_tasks(&conn, project_id)?
        .into_iter()
        .find(|t| t.id == task_id)
        .ok_or_else(|| format!("task_not_found: {task_id}"))?;

    if let Some(existing) = load_active_grant(&conn, project_id, task_id, session_id)? {
        return Ok(AssignTaskResult {
            grant: existing,
            task_status: task.status,
            reused: true,
        });
    }

    // 同一任务的其他会话授权撤销，保证唯一 active assignee（V1）
    conn.execute(
        "UPDATE delegation_grants SET status='revoked', revoked_at=?1
         WHERE project_id=?2 AND task_id=?3 AND status='active'",
        params![now_iso(), project_id, task_id],
    )
    .map_err(|e| e.to_string())?;

    let id = Uuid::new_v4().to_string();
    let now = now_iso();
    conn.execute(
        "INSERT INTO delegation_grants
         (id, vault_id, project_id, task_id, session_id, plan_run_id, capability, status, created_at, revoked_at)
         VALUES (?1,?2,?3,?4,?5,?6,'status:update','active',?7,NULL)",
        params![
            id,
            vault_id,
            project_id,
            task_id,
            session_id,
            input.plan_run_id,
            now
        ],
    )
    .map_err(|e| e.to_string())?;

    let mut task_status = task.status;
    if task_status == "todo" {
        conn.execute(
            "UPDATE tasks SET status='in_progress', updated_at=?1 WHERE id=?2 AND project_id=?3",
            params![now_iso(), task_id, project_id],
        )
        .map_err(|e| e.to_string())?;
        task_status = "in_progress".into();
        touch_project(&conn, project_id)?;
    }

    Ok(AssignTaskResult {
        grant: DelegationGrant {
            id,
            vault_id,
            project_id: project_id.to_string(),
            task_id: task_id.to_string(),
            session_id: session_id.to_string(),
            plan_run_id: input.plan_run_id,
            capability: "status:update".into(),
            status: "active".into(),
            created_at: now,
            revoked_at: None,
        },
        task_status,
        reused: false,
    })
}

fn transition_allowed(from: &str, to: &str) -> bool {
    AGENT_TRANSITIONS
        .iter()
        .any(|(a, b)| *a == from && *b == to)
}

pub(crate) fn update_assigned_task_status(
    state: &AppState,
    project_id: &str,
    task_id: &str,
    input: UpdateAssignedTaskStatusInput,
) -> Result<serde_json::Value, String> {
    let session_id = input.session_id.trim();
    if session_id.is_empty() {
        return Err("session_id required".into());
    }
    let next = input.status.trim();
    if next.is_empty() {
        return Err("status required".into());
    }
    // REQ-AGENT-AUTO-DONE：允许 Agent 置 done（用户显式决定推翻
    // 「执行者不得自评完成」约束）。授权模型本身不削弱——下方仍要求
    // 存在 active DelegationGrant，无 grant 依旧 delegation_required。

    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;

    // vault 概念已移除：授权作用域由 (project_id, task_id, session_id) 决定；
    // 不再比较「当前活跃工作区」，否则切换活跃项目会让其他项目的授权判定失败。
    let grant = load_active_grant(&conn, project_id, task_id, session_id)?
        .ok_or_else(|| "delegation_required".to_string())?;
    if let Some(ref expected) = grant.plan_run_id {
        if let Some(ref got) = input.plan_run_id {
            if got != expected {
                return Err("plan_run_mismatch".into());
            }
        }
    }

    let task = load_tasks(&conn, project_id)?
        .into_iter()
        .find(|t| t.id == task_id)
        .ok_or_else(|| format!("task_not_found: {task_id}"))?;

    if !transition_allowed(&task.status, next) {
        return Err(format!(
            "status_transition_denied: {} -> {}",
            task.status, next
        ));
    }

    let now = now_iso();
    conn.execute(
        "UPDATE tasks SET status=?1, updated_at=?2 WHERE id=?3 AND project_id=?4",
        params![next, now, task_id, project_id],
    )
    .map_err(|e| e.to_string())?;

    // 完成合约门控（条目5/6）：Agent 以 executor 身份流转，可置 verified，
    // 但必须提供通过性证据（REQ-AGENT-AUTO-DONE：用户显式放开执行者自评门控）。
    let mut completion_result: Option<String> = None;
    if let Some(target) = input.completion.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        if !is_valid_completion(target) {
            return Err(format!("invalid_completion: {target}"));
        }
        let applied = apply_task_completion(
            &conn,
            project_id,
            task_id,
            target,
            ACTOR_EXECUTOR,
            &input.evidence,
        )?;
        completion_result = Some(applied);
    }

    touch_project(&conn, project_id)?;

    // Agent 完成进 need_review 后保留 grant，直到用户接受或撤销
    Ok(serde_json::json!({
        "taskId": task_id,
        "status": next,
        "previousStatus": task.status,
        "reason": input.reason,
        "grantId": grant.id,
        "completion": completion_result,
        "updatedAt": now,
    }))
}

/// 独立验证者接受任务评审（条目6 verifier 侧路径）。
///
/// 这是**唯一**能把 completion 推进到 `verified` 的入口：调用者是独立的验证方
/// （用户 / 验证会话），与执行者会话不同，故以 `ACTOR_VERIFIER` 身份行使门控。
/// 执行者会话只能提交到 `submitted`（见 `update_assigned_task_status`）。
pub(crate) fn accept_task_review(
    state: &AppState,
    project_id: &str,
    task_id: &str,
    evidence: &[EvidenceRef],
) -> Result<String, String> {
    let conn = open_projects_db(state)?;
    ensure_writable(&conn, project_id)?;
    let task = load_tasks(&conn, project_id)?
        .into_iter()
        .find(|t| t.id == task_id)
        .ok_or_else(|| format!("task_not_found: {task_id}"))?;
    if task.status != "need_review" {
        return Err(format!("task_not_in_review: {}", task.status));
    }
    // 先行使完成合约门控：programmatic 档要求新鲜且退出码为 0 的证据。
    // 门控不通过则整个评审被拒、任务状态不变，避免"状态已 done 但未验证"的自欺。
    apply_task_completion(
        &conn,
        project_id,
        task_id,
        "verified",
        ACTOR_VERIFIER,
        evidence,
    )?;
    conn.execute(
        "UPDATE tasks SET status='done', updated_at=?1 WHERE id=?2 AND project_id=?3",
        params![now_iso(), task_id, project_id],
    )
    .map_err(|e| e.to_string())?;
    conn.execute(
        "UPDATE delegation_grants SET status='completed', revoked_at=?1
         WHERE project_id=?2 AND task_id=?3 AND status='active'",
        params![now_iso(), project_id, task_id],
    )
    .map_err(|e| e.to_string())?;
    touch_project(&conn, project_id)?;
    Ok("done".into())
}

#[tauri::command]
pub fn assign_project_task_to_agent(
    app: AppHandle,
    project_id: String,
    task_id: String,
    input: AssignTaskInput,
    state: State<'_, AppState>,
) -> Result<AssignTaskResult, String> {
    let result = assign_task(&state, &project_id, &task_id, input)?;
    let _ = app.emit("tlb:projects-changed", ());
    Ok(result)
}

/// 独立验证者接受评审。`evidence` 可选；programmatic 档任务必须随附新鲜证据。
#[tauri::command]
pub fn accept_project_task_review(
    app: AppHandle,
    project_id: String,
    task_id: String,
    evidence: Option<Vec<crate::commands::projects::EvidenceRef>>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let evidence = evidence.unwrap_or_default();
    let status = accept_task_review(&state, &project_id, &task_id, &evidence)?;
    let _ = app.emit("tlb:projects-changed", ());
    Ok(status)
}

#[tauri::command]
pub fn revoke_project_task_delegation(
    app: AppHandle,
    project_id: String,
    task_id: String,
    state: State<'_, AppState>,
) -> Result<usize, String> {
    let n = revoke_grants_for_task(&state, &project_id, &task_id)?;
    let _ = app.emit("tlb:projects-changed", ());
    Ok(n)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn agent_transitions_cover_spec() {
        assert!(transition_allowed("todo", "in_progress"));
        assert!(transition_allowed("in_progress", "need_review"));
        assert!(transition_allowed("need_material", "in_progress"));
        // REQ-AGENT-AUTO-DONE：用户显式放开 Agent 直接置 done。
        assert!(transition_allowed("in_progress", "done"));
        assert!(transition_allowed("todo", "done"));
        assert!(transition_allowed("need_review", "done"));
        // 但非法回退仍被拒（授权与状态机仍有效）。
        assert!(!transition_allowed("done", "in_progress"));
        assert!(!transition_allowed("done", "todo"));
    }
}
