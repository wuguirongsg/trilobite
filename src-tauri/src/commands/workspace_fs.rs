use std::path::Path;

use base64::Engine as _;
use serde::Deserialize;
use tauri::{Manager, State};
use trilobite_capability::{
    copy_entry, create_text_file, delete_entry, list_dir, move_entry, read_text, rename_entry,
    resolve_for_create, resolve_in_vault, write_text, write_text_in_roots, TrustedRootSpec,
    WorkspaceEntry,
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
pub async fn search_workspace_files(
    query: String,
    project_id: String,
    limit: Option<usize>,
    state: State<'_, AppState>,
) -> Result<Vec<WorkspaceEntry>, String> {
    if project_id.trim().is_empty() {
        return Err("project is required".into());
    }
    let root = state.resolve_workspace_root(Some(&project_id))?;
    tauri::async_runtime::spawn_blocking(move || {
        trilobite_capability::search_file_names(&root, &query, limit.unwrap_or(30).min(200))
    })
    .await
    .map_err(|e| e.to_string())?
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


/// 条目改名 / 移动 / 复制后的派生索引维护（REQ-96）。
///
/// 旧路径（若有）先从 tantivy 索引与 sidecar 语义索引移除，再按新路径的
/// 实际内容重建；目录本身不入索引（其内部文件由既有的工作区扫描负责）。
fn reindex_entry_change(
    state: &AppState,
    root: &Path,
    project_id: Option<&str>,
    removed: Option<&str>,
    created: &str,
) {
    if let Some(old) = removed.filter(|value| !value.trim().is_empty()) {
        schedule_semantic_delete(state, old.to_string(), project_id);
        if state.is_active_workspace_root(root) {
            if let Ok(mut index) = state.search.lock() {
                let _ = index.delete_document(old);
            }
        }
    }
    let Ok(absolute) = resolve_in_vault(root, created) else {
        return;
    };
    if !absolute.is_file() {
        return;
    }
    let content = read_text(root, created).unwrap_or_default();
    index_written(state, root, project_id, &absolute, created, &content);
}

/// 在系统文件管理器中定位条目（macOS 为 Finder 的「显示」语义）。
fn reveal_in_file_manager(path: &Path) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    let mut command = {
        let mut command = std::process::Command::new("open");
        command.arg("-R").arg(path);
        command
    };
    #[cfg(target_os = "windows")]
    let mut command = {
        let mut command = std::process::Command::new("explorer");
        command.arg(format!("/select,{}", path.display()));
        command
    };
    #[cfg(all(unix, not(target_os = "macos")))]
    let mut command = {
        // 桌面 Linux 没有统一的「在文件中选中」入口，退化为打开所在目录。
        let target = if path.is_dir() {
            path
        } else {
            path.parent().unwrap_or(path)
        };
        let mut command = std::process::Command::new("xdg-open");
        command.arg(target);
        command
    };
    let status = command.status().map_err(|e| e.to_string())?;
    if !status.success() {
        return Err("reveal failed".into());
    }
    Ok(())
}

/// 重命名工作区条目（同目录内改名），返回规范化后的新相对路径（REQ-96）。
#[tauri::command]
pub fn rename_workspace_entry(
    path: String,
    new_name: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let new_path = rename_entry(&root, &path, &new_name)?;
    reindex_entry_change(&state, &root, project_id.as_deref(), Some(&path), &new_path);
    Ok(new_path)
}

/// 删除工作区文件或目录（目录递归），并清理派生索引（REQ-96）。
#[tauri::command]
pub fn delete_workspace_entry(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    delete_entry(&root, &path)?;
    schedule_semantic_delete(&state, path.clone(), project_id.as_deref());
    if state.is_active_workspace_root(&root) {
        if let Ok(mut index) = state.search.lock() {
            let _ = index.delete_document(&path);
        }
    }
    Ok(())
}

/// 复制条目到目标目录（target_dir 为空表示工作区根），返回新相对路径（REQ-96）。
#[tauri::command]
pub fn copy_workspace_entry(
    path: String,
    target_dir: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let target = target_dir.unwrap_or_default();
    let created = copy_entry(&root, &path, &target)?;
    reindex_entry_change(&state, &root, project_id.as_deref(), None, &created);
    Ok(created)
}

/// 移动（剪切后粘贴）条目到目标目录，返回新相对路径（REQ-96）。
#[tauri::command]
pub fn move_workspace_entry(
    path: String,
    target_dir: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let target = target_dir.unwrap_or_default();
    let created = move_entry(&root, &path, &target)?;
    reindex_entry_change(&state, &root, project_id.as_deref(), Some(&path), &created);
    Ok(created)
}

/// 在系统文件管理器中显示条目（macOS：Finder 中显示）（REQ-96）。
#[tauri::command]
pub fn reveal_workspace_entry(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_in_vault(&root, &path)?;
    reveal_in_file_manager(&absolute)
}

/// 解析条目的绝对路径（文件与目录都允许），供「复制文件路径」使用（REQ-96）。
#[tauri::command]
pub fn resolve_workspace_entry_path(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_in_vault(&root, &path)?;
    Ok(absolute.to_string_lossy().into_owned())
}
