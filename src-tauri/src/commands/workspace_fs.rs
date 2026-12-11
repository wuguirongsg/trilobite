use std::path::Path;

use base64::Engine as _;
use serde::Deserialize;
use tauri::{Manager, State};
use trilobite_capability::{
    copy_entry, create_directory, create_text_file, delete_entry, import_external_entry, list_dir,
    move_entry, read_text, rename_entry, resolve_for_create, resolve_in_vault, write_text,
    write_text_in_roots, TrustedRootSpec, WorkspaceEntry,
};

use crate::state::AppState;

/// 记录一条工作区文件事件（发布端）。
///
/// 为什么 fire-and-forget：事件是旁路观测，写入失败绝不能让一次真实文件写入回滚。
/// `actor` 区分用户（界面命令）与智能体（sidecar 经 Host HTTP 写入），
/// 否则 Agent 自己产生的大量写入会淹没用户的操作记录。
fn record_file_event(
    state: &AppState,
    kind: &str,
    actor: crate::app_event_log::Actor,
    project_id: Option<&str>,
    key: String,
    payload: serde_json::Value,
    refs: serde_json::Value,
) {
    let conn = match state.open_db() {
        Ok(conn) => conn,
        Err(err) => {
            tracing::warn!("记录文件事件失败（打开事件库）: {err}");
            return;
        }
    };
    let mut event = crate::app_event_log::NewEvent::new(kind, actor, key)
        .payload(payload)
        .refs(refs);
    if let Some(pid) = project_id.map(str::trim).filter(|v| !v.is_empty()) {
        event = event.project(pid);
    }
    if let Err(err) = crate::app_event_log::record(&conn, event) {
        tracing::warn!("记录文件事件失败: {err}");
    }
}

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
    let content_hash = crate::app_event_log::content_key(&content);
    record_file_event(
        &state,
        crate::app_event_log::kind::WORKSPACE_FILE_UPDATED,
        crate::app_event_log::Actor::User,
        project_id.as_deref(),
        format!("write:{path}:{content_hash}"),
        serde_json::json!({
            "path": path,
            "bytes": content.chars().count(),
            "contentHash": content_hash,
        }),
        serde_json::json!({ "path": path }),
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
    record_file_event(
        &state,
        crate::app_event_log::kind::WORKSPACE_FILE_CREATED,
        crate::app_event_log::Actor::User,
        project_id.as_deref(),
        format!("create:{path}:{}", crate::app_event_log::content_key(&content)),
        serde_json::json!({
            "path": path,
            "bytes": content.chars().count(),
        }),
        serde_json::json!({ "path": path }),
    );
    Ok(())
}

/// 新建工作区目录（REQ-131）。目标已存在则报错，不覆盖；返回规范化相对路径。
#[tauri::command]
pub fn create_workspace_dir(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    create_directory(&root, &path)
}

/// 把系统剪贴板里的文件/文件夹粘贴进工作区目录（REQ-131）。
///
/// 剪贴板内容由宿主原生读取（macOS 读 NSPasteboard 的 file URL），不依赖 WebView
/// 能否把 Finder 的复制内容派发到 DOM，因此右键菜单始终可用。同名自动加序号，
/// 不覆盖既有条目；返回新建条目的相对路径（顺序与剪贴板一致）。
#[tauri::command]
pub fn paste_workspace_entries_from_clipboard(
    target_dir: Option<String>,
    project_id: Option<String>,
    app: tauri::AppHandle,
    state: State<'_, AppState>,
) -> Result<Vec<String>, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let sources = clipboard_file_paths(&app);
    if sources.is_empty() {
        return Err("clipboard has no files".into());
    }
    let target = target_dir.unwrap_or_default();
    let mut created = Vec::new();
    for source in &sources {
        let relative = import_external_entry(&root, Path::new(source), &target)?;
        reindex_entry_change(&state, &root, project_id.as_deref(), None, &relative);
        created.push(relative);
    }
    Ok(created)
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


/// 工作区文件的元信息：解析后的绝对路径、文件名、字节数。
///
/// 附件校验要的三件事——存在、是文件、多大——都不该由前端猜：前端拿不到真实路径边界，
/// 也无法判断符号链接指向哪里。这里复用 `resolve_workspace_path` 同一套
/// `resolve_in_vault` 校验，只多返回一个 size，**不读文件内容**；
/// 读内容会把「添加附件」变成一次全文传输，大文件直接卡住输入框。
#[derive(Debug, serde::Serialize)]
pub struct WorkspaceFileMeta {
    pub absolute_path: String,
    pub name: String,
    pub size: u64,
}

#[tauri::command]
pub fn workspace_file_meta(
    path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<WorkspaceFileMeta, String> {
    let root = state.resolve_workspace_root(project_id.as_deref())?;
    let absolute = resolve_in_vault(&root, &path)?;
    if !absolute.is_file() {
        return Err(if absolute.is_dir() {
            "is a directory".into()
        } else {
            "not a file".into()
        });
    }
    let metadata = std::fs::metadata(&absolute).map_err(|e| e.to_string())?;
    // 与 resolve_workspace_path 同一处理：放行给 asset protocol，图片附件才能出缩略图。
    app.asset_protocol_scope()
        .allow_file(&absolute)
        .map_err(|e| e.to_string())?;
    Ok(WorkspaceFileMeta {
        name: absolute
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_else(|| path.clone()),
        absolute_path: absolute.to_string_lossy().into_owned(),
        size: metadata.len(),
    })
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
    record_file_event(
        &state,
        crate::app_event_log::kind::WORKSPACE_FILE_RENAMED,
        crate::app_event_log::Actor::User,
        project_id.as_deref(),
        format!("rename:{path}->{new_path}"),
        serde_json::json!({ "path": new_path, "from": path, "to": new_path }),
        serde_json::json!({ "path": new_path, "from": path }),
    );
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
    record_file_event(
        &state,
        crate::app_event_log::kind::WORKSPACE_FILE_DELETED,
        crate::app_event_log::Actor::User,
        project_id.as_deref(),
        format!("delete:{path}"),
        serde_json::json!({ "path": path }),
        serde_json::json!({ "path": path }),
    );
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
    record_file_event(
        &state,
        crate::app_event_log::kind::WORKSPACE_FILE_CREATED,
        crate::app_event_log::Actor::User,
        project_id.as_deref(),
        format!("copy:{path}->{created}"),
        serde_json::json!({ "path": created, "from": path, "copied": true }),
        serde_json::json!({ "path": created, "from": path }),
    );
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
    record_file_event(
        &state,
        crate::app_event_log::kind::WORKSPACE_FILE_RENAMED,
        crate::app_event_log::Actor::User,
        project_id.as_deref(),
        format!("move:{path}->{created}"),
        serde_json::json!({ "path": created, "from": path, "to": created }),
        serde_json::json!({ "path": created, "from": path }),
    );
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


/// 读取系统剪贴板里的文件 URL（REQ-131）。
///
/// macOS 走 AppKit 的 NSPasteboard（主线程 + 超时兜底，不阻塞调用方）；
/// 其它平台暂不提供该通道，返回空列表，由前端提示剪贴板无文件。
fn clipboard_file_paths(app: &tauri::AppHandle) -> Vec<String> {
    #[cfg(target_os = "macos")]
    {
        let (tx, rx) = std::sync::mpsc::channel();
        if app
            .run_on_main_thread(move || {
                let _ = tx.send(read_pasteboard_file_urls());
            })
            .is_err()
        {
            return Vec::new();
        }
        rx.recv_timeout(std::time::Duration::from_secs(3))
            .unwrap_or_default()
    }
    #[cfg(target_os = "windows")]
    {
        // Windows 的剪贴板不要求主线程（与 macOS 的 AppKit 不同），可直接读。
        let _ = app;
        read_clipboard_file_paths_windows()
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        let _ = app;
        Vec::new()
    }
}

/// 读出剪贴板里的 `CF_HDROP`（资源管理器复制文件时写入的格式）。
///
/// 剪贴板是全局共享状态，必须成对 `OpenClipboard` / `CloseClipboard`，否则其它
/// 程序会读不到剪贴板。格式不存在时返回空列表，交由前端提示「剪贴板没有文件」。
#[cfg(target_os = "windows")]
fn read_clipboard_file_paths_windows() -> Vec<String> {
    use windows_sys::Win32::System::DataExchange::{
        CloseClipboard, GetClipboardData, IsClipboardFormatAvailable, OpenClipboard,
    };

    // SAFETY: 全部是只读查询；成功打开后才关闭，句柄不跨调用保存。
    unsafe {
        if OpenClipboard(std::ptr::null_mut()) == 0 {
            return Vec::new();
        }
        let paths = if IsClipboardFormatAvailable(CF_HDROP) == 0 {
            Vec::new()
        } else {
            let handle = GetClipboardData(CF_HDROP);
            if handle.is_null() {
                Vec::new()
            } else {
                parse_file_drop(handle)
            }
        };
        CloseClipboard();
        paths
    }
}

/// `CF_HDROP` 的剪贴板格式号（`RegisterClipboardFormat` 时代的固定值，不会变）。
#[cfg(target_os = "windows")]
const CF_HDROP: u32 = 15;

/// 把 `HDROP`（`DROPFILES` 结构 + 双 NUL 结尾的文件名列表）解析成路径列表。
///
/// 与 `DragQueryFileW` 的行为一致：`fWide` 为真时按 UTF-16 读，否则按 ANSI 读。
#[cfg(target_os = "windows")]
fn parse_file_drop(hdrop: *mut core::ffi::c_void) -> Vec<String> {
    use windows_sys::Win32::UI::Shell::DragQueryFileW;

    let mut paths = Vec::new();
    // SAFETY: hdrop 由调用方保证是有效的 HDROP；这里只读，且每次都用局部缓冲接收。
    let count = unsafe { DragQueryFileW(hdrop, u32::MAX, std::ptr::null_mut(), 0) };
    for index in 0..count {
        let length = unsafe { DragQueryFileW(hdrop, index, std::ptr::null_mut(), 0) };
        if length == 0 {
            continue;
        }
        let mut buffer = vec![0u16; length as usize + 1];
        let written = unsafe {
            DragQueryFileW(
                hdrop,
                index,
                buffer.as_mut_ptr(),
                buffer.len() as u32,
            )
        };
        if written == 0 {
            continue;
        }
        buffer.truncate(written as usize);
        let path = String::from_utf16_lossy(&buffer);
        if !path.trim().is_empty() {
            paths.push(path);
        }
    }
    paths
}

/// 读出 NSPasteboard 中每个条目声明的 `public.file-url`（REQ-131）。
#[cfg(target_os = "macos")]
fn read_pasteboard_file_urls() -> Vec<String> {
    use objc2::rc::autoreleasepool;
    use objc2_app_kit::{NSPasteboard, NSPasteboardTypeFileURL};

    autoreleasepool(|_pool| {
        let pasteboard = NSPasteboard::generalPasteboard();
        let Some(items) = pasteboard.pasteboardItems() else {
            return Vec::new();
        };
        let mut paths = Vec::new();
        for item in items.iter() {
            // SAFETY: 该静态量是 AppKit 导出的 `public.file-url` 常量字符串标识符，
            // 只在只读查询里用作类型参数，不参与别名或可变借用。
            let file_url_type = unsafe { NSPasteboardTypeFileURL };
            let Some(value) = item.stringForType(file_url_type) else {
                continue;
            };
            let raw = value.to_string();
            // Finder 复制文件时常给出 *file reference URL*（`file:///.file/id=...`），
            // 直接当路径 stat 会得到 `Not a directory`，必须经 NSURL 还原。
            if let Some(path) = file_url_string_to_path(&raw).or_else(|| file_url_to_path(&raw)) {
                paths.push(path);
            }
        }
        paths
    })
}

/// 用 AppKit 把 file URL 解析成可直接访问的本地路径（REQ-131）。
///
/// Finder 复制文件时 NSPasteboard 常给出 *file reference URL*
/// （`file:///.file/id=...`），它不能直接 `stat`；`NSURL` 的
/// `filePathURL` 会把这类引用还原成普通路径。
#[cfg(target_os = "macos")]
fn file_url_string_to_path(url_string: &str) -> Option<String> {
    use objc2_foundation::{NSString, NSURL};

    let ns_string = NSString::from_str(url_string);
    let url = NSURL::URLWithString(&ns_string)?;
    let path = url.filePathURL()?.path()?;
    let value = path.to_string();
    if value.trim().is_empty() {
        None
    } else {
        Some(value)
    }
}

/// 把 `file://` URL 还原成本地绝对路径（去掉本机主机段并解码百分号转义）。
fn file_url_to_path(url: &str) -> Option<String> {
    let rest = url.strip_prefix("file://")?;
    let rest = rest.strip_prefix("localhost").unwrap_or(rest);
    if !rest.starts_with('/') {
        return None;
    }
    let decoded = percent_decode(rest);
    if decoded.trim().is_empty() {
        None
    } else {
        Some(decoded)
    }
}

/// 解码 `%XX` 转义（URL 路径里空格等字符会被百分号编码）。
fn percent_decode(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() {
            let hex = std::str::from_utf8(&bytes[index + 1..index + 3]).ok();
            if let Some(value) = hex.and_then(|text| u8::from_str_radix(text, 16).ok()) {
                out.push(value);
                index += 3;
                continue;
            }
        }
        out.push(bytes[index]);
        index += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

#[cfg(test)]
mod clipboard_path_tests {
    use super::*;

    #[test]
    fn turns_file_url_into_local_path() {
        assert_eq!(
            file_url_to_path("file:///Users/me/My%20Notes/a.md").as_deref(),
            Some("/Users/me/My Notes/a.md")
        );
        assert_eq!(
            file_url_to_path("file://localhost/Users/me/b.txt").as_deref(),
            Some("/Users/me/b.txt")
        );
    }

    #[test]
    fn ignores_non_file_urls() {
        assert_eq!(file_url_to_path("https://example.com/a.md"), None);
        assert_eq!(file_url_to_path("file://example.com/share/a.md"), None);
    }

    /// 手动诊断：读取当前系统剪贴板里声明的文件 URL。
    ///
    /// 需要先在 Finder 里复制一个文件；只读剪贴板，不修改任何内容。
    /// `cargo test -p tlb-tauri --lib clipboard_path_tests -- --ignored --nocapture`
    #[cfg(target_os = "macos")]
    #[test]
    #[ignore = "手动诊断用，依赖真实系统剪贴板内容"]
    fn reads_file_urls_from_current_clipboard() {
        let paths = read_pasteboard_file_urls();
        println!("clipboard file paths: {paths:?}");
        assert!(!paths.is_empty(), "剪贴板里没有读到文件路径");
        for path in &paths {
            assert!(
                std::path::Path::new(path).exists(),
                "{path} 不是可直接访问的本地路径"
            );
        }
    }

    /// file reference URL（`file:///.file/id=...`）必须被还原成普通路径。
    #[cfg(target_os = "macos")]
    #[test]
    fn resolves_file_url_through_appkit() {
        assert_eq!(
            file_url_string_to_path("file:///Users/me/My%20Notes/a.md").as_deref(),
            Some("/Users/me/My Notes/a.md")
        );
        assert_eq!(file_url_string_to_path("https://example.com/a.md"), None);
    }

    #[test]
    fn decodes_percent_escapes_and_keeps_literal_percent() {
        assert_eq!(percent_decode("a%20b%E4%B8%AD.md"), "a b中.md");
        assert_eq!(percent_decode("100%"), "100%");
        assert_eq!(percent_decode("%zz"), "%zz");
    }
}


/// Windows 剪贴板文件列表的解析用例（不读写真实剪贴板，避免影响用户当前内容）。
#[cfg(all(test, target_os = "windows"))]
mod windows_drop_files_tests {
    use super::*;

    /// 构造 `DROPFILES` 内存块：20 字节头 + UTF-16 双 NUL 结尾的文件名列表。
    fn build_drop_files(names: &[&str]) -> Vec<u64> {
        let mut payload: Vec<u16> = Vec::new();
        for name in names {
            payload.extend(name.encode_utf16());
            payload.push(0);
        }
        payload.push(0);
        let total = 20 + payload.len() * 2;
        // 用 u64 承载，保证块首按 8 字节对齐：DROPFILES 头里有 DWORD 与 POINT。
        let mut storage = vec![0u64; (total + 7) / 8];
        // SAFETY: storage 至少覆盖 total 字节，两处写入都在其范围内。
        unsafe {
            let base = storage.as_mut_ptr() as *mut u8;
            std::ptr::write_unaligned(base as *mut u32, 20); // pFiles：列表起始偏移
            std::ptr::write_unaligned((base as *mut i32).add(4), 1); // fWide = TRUE
            std::ptr::copy_nonoverlapping(
                payload.as_ptr() as *const u8,
                base.add(20),
                payload.len() * 2,
            );
        }
        storage
    }

    #[test]
    fn parses_file_list_from_drop_structure() {
        let names = ["C:\\Users\\me\\笔记.md", "D:\\tmp\\b c.txt"];
        let block = build_drop_files(&names);
        let parsed = parse_file_drop(block.as_ptr() as *mut core::ffi::c_void);
        assert_eq!(parsed, names);
    }

    #[test]
    fn empty_drop_structure_yields_no_paths() {
        let block = build_drop_files(&[]);
        assert!(parse_file_drop(block.as_ptr() as *mut core::ffi::c_void).is_empty());
    }
}


/// 真实剪贴板服务的连通性：不写入任何内容，只确认读取路径成对释放且不 panic。
#[cfg(all(test, target_os = "windows"))]
mod windows_clipboard_smoke_tests {
    use super::*;

    #[test]
    fn reading_clipboard_is_safe_without_file_content() {
        let paths = read_clipboard_file_paths_windows();
        // 用例不假定剪贴板里有没有文件：只要求解出的路径都是非空字符串。
        assert!(paths.iter().all(|path| !path.trim().is_empty()));
    }
}
