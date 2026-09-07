use std::path::PathBuf;
use rusqlite::{params, OptionalExtension};
use serde::Serialize;
use tauri::{AppHandle, Manager, State};

use crate::state::{AppState, build_active_vault};
use crate::onboarding::ensure_getting_started_guide;
use crate::vault::{VaultEntry, vault_id_from_path};

#[derive(Debug, Clone, Serialize)]
pub struct VaultInfo {
    pub id: String,
    pub name: String,
    pub path: String,
    pub active: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub project_id: Option<String>,
}

/// 列出所有已配置的 vault / 工作空间（从全局 trilobite.db 查询）
#[tauri::command]
pub fn list_vaults(state: State<'_, AppState>) -> Vec<VaultInfo> {
    let Ok(conn) = state.open_db() else {
        return Vec::new();
    };
    let Ok(mut stmt) = conn.prepare(
        "SELECT id, title, path, is_active FROM projects
         WHERE status != 'deleted'
         ORDER BY is_active DESC, updated_at DESC",
    ) else {
        return Vec::new();
    };
    let Ok(rows) = stmt.query_map([], |row| {
        let id: String = row.get(0)?;
        let name: String = row.get(1)?;
        let path: String = row.get(2)?;
        let is_active: i64 = row.get(3)?;
        Ok(VaultInfo {
            id: id.clone(),
            name,
            path,
            active: is_active == 1,
            project_id: Some(id),
        })
    }) else {
        return Vec::new();
    };
    rows.flatten().collect()
}

/// 添加新 vault / 工作空间（目录必须已存在；若已在全局数据库中则直接返回）
#[tauri::command]
pub fn add_vault(name: String, path: String, state: State<'_, AppState>) -> Result<VaultInfo, String> {
    let vault_path = PathBuf::from(&path);
    if !vault_path.exists() {
        return Err(format!("目录不存在：{}", path));
    }

    let conn = state.open_db()?;
    let path_str = vault_path.display().to_string();

    // 检查是否已存在
    let existing: Option<(String, String, i64)> = conn
        .query_row(
            "SELECT id, title, is_active FROM projects WHERE path=?1 AND status != 'deleted'",
            params![path_str],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;

    if let Some((id, title, is_active)) = existing {
        return Ok(VaultInfo {
            id: id.clone(),
            name: title,
            path: path_str,
            active: is_active == 1,
            project_id: Some(id),
        });
    }

    let id = vault_id_from_path(&vault_path);
    let entry = VaultEntry {
        id: id.clone(),
        name: name.clone(),
        path: vault_path.clone(),
    };
    let new_vault = build_active_vault(&entry)?;
    let language = state.config.read().map_err(|e| e.to_string())?.language.clone();
    let project_data = crate::data_dir::migrate_vault_inknote(&vault_path, &state.app_data_dir, &id)?;
    ensure_getting_started_guide(
        &new_vault.fs,
        &new_vault.git,
        &state.resource_dir,
        &language,
        &project_data.join("onboarding-guide-initialized"),
    )?;

    let now = crate::commands::projects::now_iso();
    conn.execute(
        "INSERT INTO projects (id, title, path, kind, goal, status, is_active, created_at, updated_at)
         VALUES (?1, ?2, ?3, 'blank', '通用敏捷工程工作空间', 'active', 0, ?4, ?4)",
        params![id, name, path_str, now],
    )
    .map_err(|e| e.to_string())?;

    Ok(VaultInfo {
        id: id.clone(),
        name,
        path: path_str,
        active: false,
        project_id: Some(id),
    })
}

/// 切换活跃 vault / 工作空间（热切换，从全局 trilobite.db 读取对应项目路径）
#[tauri::command]
pub async fn switch_vault(
    id: String,
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<VaultInfo, String> {
    let conn = state.open_db()?;
    let row: Option<(String, String, String)> = conn
        .query_row(
            "SELECT id, title, path FROM projects WHERE id=?1 AND status != 'deleted'",
            params![id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;

    let (project_id, name, path_str) = row.ok_or_else(|| format!("工作空间不存在: {}", id))?;
    let path = PathBuf::from(&path_str);

    let entry = VaultEntry {
        id: project_id.clone(),
        name: name.clone(),
        path: path.clone(),
    };

    let new_vault = build_active_vault(&entry)?;
    let language = state.config.read().map_err(|e| e.to_string())?.language.clone();
    let project_data =
        crate::data_dir::migrate_vault_inknote(&path, &state.app_data_dir, &project_id)?;
    ensure_getting_started_guide(
        &new_vault.fs,
        &new_vault.git,
        &state.resource_dir,
        &language,
        &project_data.join("onboarding-guide-initialized"),
    )?;

    // 原子更新活跃状态
    conn.execute_batch(&format!(
        "UPDATE projects SET is_active=0 WHERE status != 'deleted';
         UPDATE projects SET is_active=1 WHERE id='{project_id}';"
    ))
    .map_err(|e| e.to_string())?;

    let info = VaultInfo {
        id: project_id.clone(),
        name: name.clone(),
        path: path_str.clone(),
        active: true,
        project_id: Some(project_id.clone()),
    };

    // 原子替换 vault 状态
    *state.vault.lock().unwrap() = new_vault;
    let _ = app.asset_protocol_scope()
        .allow_directory(project_data.join("assets"), true);
    let _ = app.asset_protocol_scope()
        .allow_directory(project_data.join("scratch"), true);

    if let Ok(index_dir) = crate::data_dir::ensure_project_dir(&state.app_data_dir, &project_id) {
        let search_dir = index_dir.join("search-index");
        if let Ok(mut search) = inknote_storage::SearchIndex::open_or_create(&search_dir) {
            let _ = search.clear();
            let notes_dir = {
                let vault = state.vault.lock().unwrap();
                vault.fs.notes_dir.clone()
            };
            if let Ok(fs) = inknote_storage::FsStorage::new(notes_dir) {
                if let Ok(all_notes) = fs.list_notes(None) {
                    for meta in &all_notes {
                        if let Ok(note) = fs.read_note(&meta.path) {
                            let _ = search.index_note(&note);
                        }
                    }
                }
            }
            *state.search.lock().unwrap() = search;
        }
    }

    // sidecar 进程内缓存了 vault 路径（LanceDB / PlanStore 等），切换后需重启
    if let Err(e) = crate::commands::sidecar::restart_sidecar_internal(&state, false).await {
        tracing::warn!("sidecar restart after vault switch failed: {e}");
    }

    Ok(info)
}

/// 从列表中移除 vault / 工作空间（逻辑删除，不能移除当前活跃工作空间）
#[tauri::command]
pub fn remove_vault(id: String, state: State<'_, AppState>) -> Result<(), String> {
    let conn = state.open_db()?;
    let is_active: Option<i64> = conn
        .query_row(
            "SELECT is_active FROM projects WHERE id=?1 AND status != 'deleted'",
            params![id],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;

    if is_active == Some(1) {
        return Err("不能移除当前正在使用的工作空间，请先切换到其他工作空间".to_string());
    }

    let affected = conn
        .execute(
            "UPDATE projects SET status='deleted', is_active=0 WHERE id=?1",
            params![id],
        )
        .map_err(|e| e.to_string())?;

    if affected == 0 {
        return Err(format!("工作空间不存在: {}", id));
    }

    Ok(())
}

/// 获取当前活跃 vault / 工作空间信息
#[tauri::command]
pub fn get_active_vault(state: State<'_, AppState>) -> VaultInfo {
    let vault = state.vault.lock().unwrap();
    VaultInfo {
        id: vault.id.clone(),
        name: vault.name.clone(),
        path: vault.fs.notes_dir.display().to_string(),
        active: true,
        project_id: Some(vault.id.clone()),
    }
}
