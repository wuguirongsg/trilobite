use std::path::Path;

use base64::Engine as _;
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

/// 写入后推送语义索引（REQ-62：可携带目标项目 id，避免落到进程当前项目的桶里）。
pub fn schedule_semantic_index(
    state: &AppState,
    path: String,
    content: String,
    project_id: Option<&str>,
) {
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
    let payload = match project_id.map(str::trim).filter(|value| !value.is_empty()) {
        Some(id) => serde_json::json!({
            "path": path,
            "title": title,
            "content": content,
            "project_id": id,
        }),
        None => serde_json::json!({ "path": path, "title": title, "content": content }),
    };
    tauri::async_runtime::spawn(async move {
        let _ = reqwest::Client::new()
            .post(format!("http://127.0.0.1:{port}/index/document"))
            .json(&payload)
            .timeout(std::time::Duration::from_secs(60))
            .send()
            .await;
    });
}

pub fn schedule_semantic_delete(state: &AppState, path: String, project_id: Option<&str>) {
    let Some(port) = state.runtime.sidecar_port() else {
        return;
    };
    let payload = match project_id.map(str::trim).filter(|value| !value.is_empty()) {
        Some(id) => serde_json::json!({ "path": path, "project_id": id }),
        None => serde_json::json!({ "path": path }),
    };
    tauri::async_runtime::spawn(async move {
        let _ = reqwest::Client::new()
            .post(format!("http://127.0.0.1:{port}/index/document/delete"))
            .json(&payload)
            .timeout(std::time::Duration::from_secs(30))
            .send()
            .await;
    });
}

/// 写入后更新派生索引（REQ-62）。
///
/// 目标即活跃工作区时复用已打开的索引；否则按目标项目打开其索引目录（用完即释放），
/// 保证「写入哪个项目就索引到哪个项目」，不再污染进程当前项目的索引桶。
pub fn index_written(
    state: &AppState,
    root: &Path,
    project_id: Option<&str>,
    absolute: &Path,
    relative_path: &str,
    content: &str,
) {
    let target_project = project_id.map(str::trim).filter(|value| !value.is_empty());
    if state.is_active_workspace_root(root) {
        if let Ok(mut index) = state.search.lock() {
            let _ = index.index_workspace_file(root, absolute);
        }
    } else if let Some(id) = target_project {
        if let Ok(dir) = state.project_index_dir(id) {
            if let Ok(mut index) = trilobite_capability::SearchIndex::open_or_create(&dir) {
                let _ = index.index_workspace_file(root, absolute);
            }
        }
    }
    schedule_semantic_index(
        state,
        relative_path.to_string(),
        content.to_string(),
        target_project,
    );
}

#[tauri::command]
pub fn list_workspace_dir(
    path: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<WorkspaceEntry>, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    list_dir(&root, path.as_deref())
}

#[tauri::command]
pub fn read_workspace_file(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    read_text(&root, &path)
}

#[tauri::command]
pub fn write_workspace_file(
    path: String,
    content: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_in_vault(&root, &path)?;
    write_text(&root, &path, &content)?;
    index_written(
        &state,
        &root,
        project_id.as_deref(),
        &absolute,
        &path,
        &content,
    );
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
    let root = state.resolve_workspace_root(None)?;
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
        index_written(&state, &root, None, &absolute, &path, &content);
    }
    Ok(())
}

/// 显式创建工作区新文件（如快速录入）。目标已存在则拒绝，不覆盖。
#[tauri::command]
pub fn create_workspace_file(
    path: String,
    content: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_for_create(&root, &path)?;
    create_text_file(&root, &path, &content)?;
    index_written(
        &state,
        &root,
        project_id.as_deref(),
        &absolute,
        &path,
        &content,
    );
    Ok(())
}

#[tauri::command]
pub fn resolve_workspace_path(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_in_vault(&root, &path)?;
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


/// 单个内嵌预览文件的字节上限（REQ-83）。超过则由前端回落到「外部打开」。
const MAX_EMBEDDED_PREVIEW_BYTES: u64 = 32 * 1024 * 1024;

/// 读取工作区内文件的原始字节，base64 编码后返回（REQ-83 内嵌文档预览）。
///
/// 路径经 ``resolve_workspace_root``（项目根语义）+ ``resolve_in_vault`` 校验，
/// 与 ``read_workspace_file`` 同一套边界；不新增任意路径读取通道，且仅只读。
#[tauri::command]
pub fn read_workspace_file_bytes(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_in_vault(&root, &path)?;
    let meta = std::fs::metadata(&absolute).map_err(|e| e.to_string())?;
    if !meta.is_file() {
        return Err("not a file".into());
    }
    if meta.len() > MAX_EMBEDDED_PREVIEW_BYTES {
        return Err("too large".into());
    }
    let bytes = std::fs::read(&absolute).map_err(|e| e.to_string())?;
    Ok(base64::engine::general_purpose::STANDARD.encode(bytes))
}
