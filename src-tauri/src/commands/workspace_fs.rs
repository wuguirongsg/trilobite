use std::path::Path;

use serde::Deserialize;
use tauri::{Manager, State};
use trilobite_capability::{
    create_text_file, list_dir, read_text, resolve_for_create, resolve_in_vault, write_text,
    write_text_in_roots, TrustedRootSpec, WorkspaceEntry,
};

use crate::state::AppState;

#[derive(Debug, Deserialize)]
pub struct TrustedRootArg {
    pub path: String,
    #[serde(default)]
    pub writable: bool,
}

pub fn schedule_semantic_index(state: &AppState, path: String, content: String) {
    let extension = Path::new(&path)
        .extension()
        .and_then(|value| value.to_str())
        .map(str::to_ascii_lowercase);
    if !matches!(
        extension.as_deref(),
        Some("md" | "markdown" | "txt" | "rst" | "adoc" | "asciidoc" | "org" | "tex")
    ) {
        return;
    }
    let Some(port) = state.runtime.sidecar_port() else {
        return;
    };
    let title = Path::new(&path)
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or(&path)
        .to_string();
    tauri::async_runtime::spawn(async move {
        let _ = reqwest::Client::new()
            .post(format!("http://127.0.0.1:{port}/index/document"))
            .json(&serde_json::json!({ "path": path, "title": title, "content": content }))
            .timeout(std::time::Duration::from_secs(60))
            .send()
            .await;
    });
}

pub fn schedule_semantic_delete(state: &AppState, path: String) {
    let Some(port) = state.runtime.sidecar_port() else {
        return;
    };
    tauri::async_runtime::spawn(async move {
        let _ = reqwest::Client::new()
            .post(format!("http://127.0.0.1:{port}/index/document/delete"))
            .json(&serde_json::json!({ "path": path }))
            .timeout(std::time::Duration::from_secs(30))
            .send()
            .await;
    });
}

#[tauri::command]
pub fn list_workspace_dir(
    path: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<WorkspaceEntry>, String> {
    let vault = state.vault.lock().unwrap();
    list_dir(&vault.root, path.as_deref())
}

#[tauri::command]
pub fn read_workspace_file(path: String, state: State<'_, AppState>) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    read_text(&vault.root, &path)
}

#[tauri::command]
pub fn write_workspace_file(
    path: String,
    content: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let root = vault.root.clone();
    let absolute = resolve_in_vault(&root, &path)?;
    write_text(&root, &path, &content)?;
    drop(vault);
    if let Ok(mut index) = state.search.lock() {
        let _ = index.index_workspace_file(&root, &absolute);
    }
    schedule_semantic_index(&state, path, content);
    Ok(())
}

/// 写入 vault 或可写可信根内文件（REQ-27）。可信根外仍被拒；外部写入不索引。
#[tauri::command]
pub fn write_workspace_file_scoped(
    path: String,
    content: String,
    trusted_roots: Option<Vec<TrustedRootArg>>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let root = vault.root.clone();
    let specs: Vec<TrustedRootSpec> = trusted_roots
        .unwrap_or_default()
        .into_iter()
        .filter(|r| r.writable && !r.path.trim().is_empty())
        .map(|r| TrustedRootSpec {
            path: std::path::PathBuf::from(r.path),
            writable: r.writable,
        })
        .collect();
    let (in_vault, _created, _bytes) = write_text_in_roots(&root, &specs, &path, &content)?;
    if in_vault {
        let absolute = resolve_in_vault(&root, &path)?;
        drop(vault);
        if let Ok(mut index) = state.search.lock() {
            let _ = index.index_workspace_file(&root, &absolute);
        }
        schedule_semantic_index(&state, path, content);
    } else {
        drop(vault);
    }
    Ok(())
}

/// 显式创建工作区新文件（如快速录入）。目标已存在则拒绝，不覆盖。
#[tauri::command]
pub fn create_workspace_file(
    path: String,
    content: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let root = vault.root.clone();
    let absolute = resolve_for_create(&root, &path)?;
    create_text_file(&root, &path, &content)?;
    drop(vault);
    if let Ok(mut index) = state.search.lock() {
        let _ = index.index_workspace_file(&root, &absolute);
    }
    schedule_semantic_index(&state, path, content);
    Ok(())
}

#[tauri::command]
pub fn resolve_workspace_path(
    path: String,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    let absolute = resolve_in_vault(&vault.root, &path)?;
    if !absolute.is_file() {
        return Err(if absolute.is_dir() {
            "is a directory".into()
        } else {
            "not a file".into()
        });
    }
    app.asset_protocol_scope()
        .allow_file(&absolute)
        .map_err(|e| e.to_string())?;
    Ok(absolute.to_string_lossy().into_owned())
}
