use serde::Serialize;
use tauri::{AppHandle, Manager, State};

use crate::state::{AppState, build_active_vault};
use crate::onboarding::ensure_getting_started_guide;
use crate::vault::{VaultEntry, VaultsConfig, vault_id_from_path};

#[derive(Debug, Clone, Serialize)]
pub struct VaultInfo {
    pub id: String,
    pub name: String,
    pub path: String,
    pub active: bool,
}

/// 列出所有已配置的 vault
#[tauri::command]
pub fn list_vaults(state: State<'_, AppState>) -> Vec<VaultInfo> {
    let cfg = VaultsConfig::load(&state.vaults_config_path);
    let active_id = cfg.active_id.clone().unwrap_or_default();
    cfg.vaults
        .iter()
        .map(|v| VaultInfo {
            id: v.id.clone(),
            name: v.name.clone(),
            path: v.path.display().to_string(),
            active: v.id == active_id,
        })
        .collect()
}

/// 添加新 vault（目录必须已存在；若已在列表中则直接返回）
#[tauri::command]
pub fn add_vault(name: String, path: String, state: State<'_, AppState>) -> Result<VaultInfo, String> {
    let vault_path = std::path::PathBuf::from(&path);
    if !vault_path.exists() {
        return Err(format!("目录不存在：{}", path));
    }

    let id = vault_id_from_path(&vault_path);
    let mut cfg = VaultsConfig::load(&state.vaults_config_path);

    // 已存在则直接返回
    if let Some(existing) = cfg.vaults.iter().find(|v| v.id == id) {
        let active_id = cfg.active_id.clone().unwrap_or_default();
        return Ok(VaultInfo {
            id: existing.id.clone(),
            name: existing.name.clone(),
            path: existing.path.display().to_string(),
            active: existing.id == active_id,
        });
    }

    let entry = VaultEntry {
        id: id.clone(),
        name: name.clone(),
        path: vault_path,
    };
    let new_vault = build_active_vault(&entry)?;
    let language = state.config.read().map_err(|e| e.to_string())?.language.clone();
    ensure_getting_started_guide(
        &new_vault.fs,
        &new_vault.git,
        &state.resource_dir,
        &language,
    )?;

    cfg.vaults.push(entry);
    cfg.save(&state.vaults_config_path).map_err(|e| e.to_string())?;

    Ok(VaultInfo {
        id,
        name,
        path,
        active: false,
    })
}

/// 切换活跃 vault（热切换，不需要重启）
#[tauri::command]
pub async fn switch_vault(
    id: String,
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<VaultInfo, String> {
    let mut cfg = VaultsConfig::load(&state.vaults_config_path);
    let entry = cfg
        .vaults
        .iter()
        .find(|v| v.id == id)
        .ok_or_else(|| format!("vault 不存在：{}", id))?
        .clone();

    let new_vault = build_active_vault(&entry)?;
    let language = state.config.read().map_err(|e| e.to_string())?.language.clone();
    ensure_getting_started_guide(
        &new_vault.fs,
        &new_vault.git,
        &state.resource_dir,
        &language,
    )?;
    let info = VaultInfo {
        id: entry.id.clone(),
        name: entry.name.clone(),
        path: entry.path.display().to_string(),
        active: true,
    };

    // 原子替换 vault 状态
    *state.vault.lock().unwrap() = new_vault;
    app.asset_protocol_scope()
        .allow_directory(entry.path.join(".inknote").join("assets"), true)
        .map_err(|e| e.to_string())?;
    app.asset_protocol_scope()
        .allow_directory(entry.path.join(".inknote").join("agent-scratch"), true)
        .map_err(|e| e.to_string())?;

    cfg.active_id = Some(id);
    cfg.save(&state.vaults_config_path).map_err(|e| e.to_string())?;

    // sidecar 进程内缓存了 vault 路径（LanceDB / PlanStore 等），切换后需重启
    if let Err(e) = crate::commands::sidecar::restart_sidecar_internal(&state, false).await {
        tracing::warn!("sidecar restart after vault switch failed: {e}");
    }

    Ok(info)
}

/// 从列表中移除 vault（不删除文件，不能移除当前活跃 vault）
#[tauri::command]
pub fn remove_vault(id: String, state: State<'_, AppState>) -> Result<(), String> {
    let mut cfg = VaultsConfig::load(&state.vaults_config_path);

    if cfg.active_id.as_deref() == Some(&id) {
        return Err("不能移除当前正在使用的 vault，请先切换到其他 vault".to_string());
    }

    let before = cfg.vaults.len();
    cfg.vaults.retain(|v| v.id != id);
    if cfg.vaults.len() == before {
        return Err(format!("vault 不存在：{}", id));
    }

    cfg.save(&state.vaults_config_path).map_err(|e| e.to_string())
}

/// 获取当前活跃 vault 信息
#[tauri::command]
pub fn get_active_vault(state: State<'_, AppState>) -> VaultInfo {
    let vault = state.vault.lock().unwrap();
    VaultInfo {
        id: vault.id.clone(),
        name: vault.name.clone(),
        path: vault.fs.notes_dir.display().to_string(),
        active: true,
    }
}
