use std::path::{Component, Path, PathBuf};

use chrono::Utc;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Manager, State};

use crate::state::AppState;

const MAX_ASSET_BYTES: usize = 50 * 1024 * 1024;

/// 保存剪贴板粘贴的图片到 agent-scratch/paste/，返回绝对路径供 sidecar 读取。
#[tauri::command]
pub fn save_paste_image(
    bytes: Vec<u8>,
    extension: String,
    state: State<'_, AppState>,
) -> Result<String, String> {
    if bytes.is_empty() {
        return Err("空图片数据".to_string());
    }
    let paste_dir = state.project_subdir("scratch").join("paste");
    std::fs::create_dir_all(&paste_dir).map_err(|e| e.to_string())?;
    let safe_ext: String = extension
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .take(10)
        .collect();
    let safe_ext = if safe_ext.is_empty() { "png".to_string() } else { safe_ext };
    let filename = format!("paste-{}.{}", Utc::now().format("%Y%m%d-%H%M%S-%3f"), safe_ext);
    let path = paste_dir.join(&filename);
    std::fs::write(&path, &bytes).map_err(|e| e.to_string())?;
    Ok(path.to_string_lossy().into_owned())
}

fn image_mime_type(path: &Path) -> Option<&'static str> {
    let ext = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    match ext.as_str() {
        "png" => Some("image/png"),
        "jpg" | "jpeg" => Some("image/jpeg"),
        "gif" => Some("image/gif"),
        "webp" => Some("image/webp"),
        "svg" => Some("image/svg+xml"),
        _ => None,
    }
}

fn base64_encode(data: &[u8]) -> String {
    const CHARS: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((data.len() + 2) / 3 * 4);
    for chunk in data.chunks(3) {
        let b0 = chunk[0];
        let b1 = if chunk.len() > 1 { chunk[1] } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] } else { 0 };
        out.push(CHARS[((b0 >> 2) & 0x3f) as usize] as char);
        out.push(CHARS[(((b0 << 4) | (b1 >> 4)) & 0x3f) as usize] as char);
        if chunk.len() > 1 {
            out.push(CHARS[(((b1 << 2) | (b2 >> 6)) & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(CHARS[(b2 & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
    }
    out
}

/// 读取本地图片并返回 data URL，供 Agent 附件预览使用。
#[tauri::command]
pub fn read_image_data_url(path: String) -> Result<String, String> {
    let file_path = Path::new(&path);
    if !file_path.is_file() {
        return Err("文件不存在".to_string());
    }
    let mime = image_mime_type(file_path).ok_or_else(|| "不支持的图片格式".to_string())?;
    let bytes = std::fs::read(file_path).map_err(|e| e.to_string())?;
    if bytes.is_empty() {
        return Err("空文件".to_string());
    }
    if bytes.len() > MAX_ASSET_BYTES {
        return Err("图片不能超过 10 MB".to_string());
    }
    Ok(format!("data:{mime};base64,{}", base64_encode(&bytes)))
}

#[derive(Debug, Serialize)]
pub struct SavedAsset {
    pub relative_path: String,
    pub markdown_path: String,
    pub absolute_path: String,
}

#[tauri::command]
pub fn save_asset(
    bytes: Vec<u8>,
    mime_type: String,
    original_name: Option<String>,
    note_id: Option<String>,
    draft_folder: Option<String>,
    state: State<'_, AppState>,
) -> Result<SavedAsset, String> {
    let data_root = state.project_data_dir();
    let extension = asset_extension(&mime_type, original_name.as_deref());
    save_asset_to_root(
        &data_root,
        &bytes,
        &mime_type,
        &extension,
        original_name.as_deref(),
        note_id.as_deref(),
        draft_folder.as_deref(),
    )
}

#[tauri::command]
pub fn resolve_asset_path(
    relative_path: String,
    note_id: Option<String>,
    draft_folder: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<String, String> {
    let vault_dir = {
        let vault = state.vault.lock().unwrap();
        vault.root.clone()
    };
    let project_data = owner_project_dir(&state, project_id.as_deref());
    let note_dir = note_directory(note_id.as_deref(), draft_folder.as_deref())?;
    let absolute = resolve_resource_absolute(&vault_dir, &project_data, &note_dir, &relative_path)?;
    // 动态添加到 asset protocol scope，确保前端 convertFileSrc 后能访问
    app.asset_protocol_scope()
        .allow_file(&absolute)
        .map_err(|e| e.to_string())?;
    Ok(absolute.to_string_lossy().into_owned())
}

/// 用系统默认应用打开 vault 内资源（PDF/Word/CSV/音频/图片等）。前端 shell:open 仅允许 URL，须走 Rust。
#[tauri::command]
pub fn open_vault_resource(
    relative_path: String,
    note_id: Option<String>,
    draft_folder: Option<String>,
    project_id: Option<String>,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<(), String> {
    use tauri_plugin_shell::ShellExt;

    let raw_path = relative_path.trim();
    let absolute = if raw_path.starts_with('/') && Path::new(raw_path).is_file() {
        PathBuf::from(raw_path)
    } else if let Some(stripped) = raw_path.strip_prefix("asset://localhost").or_else(|| raw_path.strip_prefix("asset://")) {
        let decoded = simple_percent_decode(stripped);
        let p = Path::new(&decoded);
        if p.is_file() {
            p.to_path_buf()
        } else {
            let vault = state.vault.lock().unwrap();
            let note_dir = note_directory(note_id.as_deref(), draft_folder.as_deref())?;
            let vault_dir = vault.root.clone();
            drop(vault);
            let project_data = owner_project_dir(&state, project_id.as_deref());
            resolve_resource_absolute(&vault_dir, &project_data, &note_dir, raw_path)?
        }
    } else {
        let vault_dir = {
            let vault = state.vault.lock().unwrap();
            vault.root.clone()
        };
        let note_dir = note_directory(note_id.as_deref(), draft_folder.as_deref())?;
        let project_data = owner_project_dir(&state, project_id.as_deref());
        resolve_resource_absolute(&vault_dir, &project_data, &note_dir, raw_path)?
    };

    let file_url = format!("file://{}", absolute.display());
    app.shell().open(&file_url, None).map_err(|e| e.to_string())
}

fn simple_percent_decode(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let bytes = input.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let Ok(val) = u8::from_str_radix(&input[i + 1..i + 3], 16) {
                out.push(val as char);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i] as char);
        i += 1;
    }
    out
}

/// 批量解析资源路径，单次 IPC 替代 N 次 resolve_asset_path 调用。
#[derive(Deserialize)]
pub(crate) struct AssetResolveRequest {
    relative_path: String,
    note_id: Option<String>,
    draft_folder: Option<String>,
    project_id: Option<String>,
}

#[derive(Serialize)]
pub(crate) struct AssetResolveResult {
    resolved_path: Option<String>,
    error: Option<String>,
}

#[tauri::command]
pub fn resolve_asset_paths(
    requests: Vec<AssetResolveRequest>,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<Vec<AssetResolveResult>, String> {
    let vault_dir = {
        let vault = state.vault.lock().map_err(|e| e.to_string())?;
        vault.root.clone()
    };
    let mut results = Vec::with_capacity(requests.len());
    for req in requests {
        let project_data = owner_project_dir(&state, req.project_id.as_deref());
        let note_dir = match note_directory(req.note_id.as_deref(), req.draft_folder.as_deref()) {
            Ok(nd) => nd,
            Err(e) => {
                results.push(AssetResolveResult {
                    resolved_path: None,
                    error: Some(e),
                });
                continue;
            }
        };
        match resolve_resource_absolute(&vault_dir, &project_data, &note_dir, &req.relative_path) {
            Ok(absolute) => {
                let _ = app.asset_protocol_scope().allow_file(&absolute);
                results.push(AssetResolveResult {
                    resolved_path: Some(absolute.to_string_lossy().into_owned()),
                    error: None,
                });
            }
            Err(e) => {
                results.push(AssetResolveResult {
                    resolved_path: None,
                    error: Some(e),
                });
            }
        }
    }
    Ok(results)
}

/// 资源归属项目的数据目录；缺省（None/空）回落到当前活跃项目。
fn owner_project_dir(state: &AppState, project_id: Option<&str>) -> PathBuf {
    match project_id.filter(|id| !id.is_empty()) {
        Some(id) => crate::data_dir::project_dir(&state.app_data_dir, id),
        None => state.project_data_dir(),
    }
}

fn resolve_resource_absolute(
    vault_dir: &Path,
    project_data: &Path,
    note_dir: &Path,
    relative_path: &str,
) -> Result<PathBuf, String> {
    let cleaned = relative_path.replace('\\', "/");
    if Path::new(&cleaned).is_absolute() {
        let absolute = PathBuf::from(&cleaned);
        if absolute.is_file() {
            return Ok(absolute);
        }
    }
    if crate::data_dir::contains_logical_prefix(&cleaned) {
        let mapped =
            crate::data_dir::resolve_logical_inknote(vault_dir, project_data, &cleaned);
        if mapped.is_file() {
            return Ok(mapped);
        }
    }
    for relative in resolve_resource_path_candidates(note_dir, relative_path) {
        let in_project = crate::data_dir::resolve_logical_inknote(
            vault_dir,
            project_data,
            &relative.to_string_lossy(),
        );
        if in_project.is_file() {
            return Ok(in_project);
        }
        let absolute = vault_dir.join(&relative);
        if absolute.is_file() {
            return Ok(absolute);
        }
    }
    Err(format!("资源不存在：{relative_path}"))
}

fn resolve_resource_path_candidates(note_dir: &Path, markdown_path: &str) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Ok(path) = normalize_resource_markdown_path(note_dir, markdown_path, false) {
        candidates.push(path);
    }
    let cleaned = markdown_path.replace('\\', "/");
    if !crate::data_dir::contains_logical_prefix(&cleaned) {
        if let Ok(path) = validate_vault_relative_path(Path::new(&cleaned)) {
            if !candidates.iter().any(|existing| existing == &path) {
                candidates.push(path);
            }
        }
    }
    candidates
}

fn save_asset_to_root(
    data_root: &Path,
    bytes: &[u8],
    mime_type: &str,
    extension: &str,
    original_name: Option<&str>,
    _note_id: Option<&str>,
    _draft_folder: Option<&str>,
) -> Result<SavedAsset, String> {
    let _ = mime_type;
    if bytes.is_empty() {
        return Err("文件内容为空".to_string());
    }
    if bytes.len() > MAX_ASSET_BYTES {
        return Err("文件不能超过 10 MB".to_string());
    }

    let now = Utc::now();
    let year = now.format("%Y").to_string();
    let month = now.format("%m").to_string();
    let store_dir = data_root.join("assets").join(&year).join(&month);
    std::fs::create_dir_all(&store_dir).map_err(|e| e.to_string())?;

    let digest = format!("{:x}", Sha256::digest(bytes));
    let hash_prefix = &digest[..16];
    if let Some(existing) = find_existing_asset(&store_dir, hash_prefix) {
        let filename = existing
            .file_name()
            .unwrap()
            .to_string_lossy()
            .into_owned();
        return saved_logical_asset(data_root, &year, &month, &filename);
    }

    let stem = sanitize_asset_stem(original_name.unwrap_or("attachment"));
    let filename = format!("{hash_prefix}-{stem}.{extension}");
    let absolute_path = store_dir.join(&filename);
    let temporary_path = absolute_path.with_extension(format!("{extension}.tmp"));

    std::fs::write(&temporary_path, bytes).map_err(|e| e.to_string())?;
    std::fs::rename(&temporary_path, &absolute_path).map_err(|e| {
        let _ = std::fs::remove_file(&temporary_path);
        e.to_string()
    })?;

    saved_logical_asset(data_root, &year, &month, &filename)
}

/// Agent host API：保存资源到项目数据目录（逻辑路径为 `.trilobite/assets/...`）
pub(crate) fn save_agent_asset(
    data_root: &Path,
    bytes: &[u8],
    mime_type: &str,
    original_name: Option<&str>,
    note_folder: Option<&str>,
) -> Result<SavedAsset, String> {
    let extension = asset_extension(mime_type, original_name);
    let mut saved = save_asset_to_root(
        data_root,
        bytes,
        mime_type,
        &extension,
        original_name,
        None,
        note_folder,
    )?;
    if let Some(folder) = note_folder.filter(|value| !value.is_empty()) {
        let note_dir = Path::new(folder.trim_matches(['/', '\\']));
        let prefix = asset_markdown_prefix(note_dir);
        let asset_suffix = strip_logical_asset_prefix(&saved.relative_path)
            .unwrap_or(&saved.relative_path);
        saved.markdown_path = format!("{prefix}{asset_suffix}");
    }
    Ok(saved)
}

fn asset_extension(mime_type: &str, original_name: Option<&str>) -> String {
    if let Some(name) = original_name {
        if let Some(ext) = Path::new(name).extension().and_then(|e| e.to_str()) {
            let ext_clean = ext.trim().to_ascii_lowercase();
            if !ext_clean.is_empty()
                && ext_clean.len() <= 16
                && ext_clean.chars().all(|c| c.is_ascii_alphanumeric())
            {
                return ext_clean;
            }
        }
    }

    let mime_clean = mime_type.trim().to_ascii_lowercase();
    match mime_clean.as_str() {
        "image/png" => "png",
        "image/jpeg" => "jpg",
        "image/gif" => "gif",
        "image/webp" => "webp",
        "image/svg+xml" => "svg",
        "audio/mpeg" | "audio/mp3" => "mp3",
        "audio/wav" | "audio/x-wav" => "wav",
        "audio/ogg" => "ogg",
        "audio/mp4" | "audio/m4a" | "audio/x-m4a" | "audio/aac" => "m4a",
        "audio/flac" => "flac",
        "video/mp4" => "mp4",
        "video/webm" => "webm",
        "application/pdf" => "pdf",
        "text/plain" => "txt",
        "text/markdown" => "md",
        "application/json" => "json",
        "application/zip" => "zip",
        _ => "bin",
    }
    .to_string()
}

fn sanitize_asset_stem(original_name: &str) -> String {
    let source = Path::new(original_name)
        .file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("image");
    let cleaned: String = source
        .chars()
        .map(|character| {
            if character.is_ascii_alphanumeric() || matches!(character, '-' | '_') {
                character
            } else {
                '-'
            }
        })
        .collect();
    let cleaned = cleaned.trim_matches('-');
    let shortened: String = cleaned.chars().take(48).collect();
    if shortened.is_empty() {
        "image".to_string()
    } else {
        shortened
    }
}

fn find_existing_asset(directory: &Path, hash_prefix: &str) -> Option<PathBuf> {
    std::fs::read_dir(directory)
        .ok()?
        .filter_map(|entry| entry.ok())
        .map(|entry| entry.path())
        .find(|path| {
            path.file_name()
                .and_then(|name| name.to_str())
                .is_some_and(|name| name.starts_with(hash_prefix))
        })
}

/// 去掉逻辑资产前缀（新 `.trilobite/assets/` 或旧 `.inknote/assets/`），返回 `YYYY/MM/name.ext`。
fn strip_logical_asset_prefix(path: &str) -> Option<&str> {
    [
        crate::data_dir::PROJECT_LOGICAL_PREFIX,
        crate::data_dir::LEGACY_LOGICAL_PREFIX,
    ]
    .iter()
    .find_map(|prefix| path.strip_prefix(prefix)?.strip_prefix("assets/"))
}

/// 是否以逻辑前缀下的某个子目录开头（如 `agent-scratch/`），新旧前缀都认。
fn starts_with_logical_subdir(path: &str, subdir: &str) -> bool {
    [
        crate::data_dir::PROJECT_LOGICAL_PREFIX,
        crate::data_dir::LEGACY_LOGICAL_PREFIX,
    ]
    .iter()
    .any(|prefix| path.starts_with(&format!("{prefix}{subdir}")))
}

fn validate_asset_relative_path(path: &Path) -> Result<PathBuf, String> {
    let mut components = path.components();
    match (components.next(), components.next()) {
        (Some(Component::Normal(first)), Some(Component::Normal(second)))
            if (first == ".trilobite" || first == ".inknote") && second == "assets" => {}
        _ => return Err("无效的图片资源路径".to_string()),
    }
    if components.any(|component| !matches!(component, Component::Normal(_))) {
        return Err("无效的图片资源路径".to_string());
    }
    Ok(path.to_path_buf())
}

fn saved_logical_asset(
    data_root: &Path,
    year: &str,
    month: &str,
    filename: &str,
) -> Result<SavedAsset, String> {
    let markdown_path = format!(
        "{}assets/{year}/{month}/{filename}",
        crate::data_dir::PROJECT_LOGICAL_PREFIX
    );
    let absolute_path = data_root.join("assets").join(year).join(month).join(filename);
    Ok(SavedAsset {
        relative_path: markdown_path.clone(),
        markdown_path,
        absolute_path: absolute_path.to_string_lossy().into_owned(),
    })
}

/// 由笔记 id（或草稿目录）推导笔记所在目录，并拒绝路径穿越。move_note 也复用。
pub(super) fn note_directory(note_id: Option<&str>, draft_folder: Option<&str>) -> Result<PathBuf, String> {
    let raw = note_id
        .filter(|id| !id.is_empty())
        .and_then(|id| Path::new(id).parent().and_then(|parent| parent.to_str()))
        .unwrap_or_else(|| draft_folder.unwrap_or(""));
    let path = Path::new(raw.trim_matches(['/', '\\']));
    if path
        .components()
        .any(|component| !matches!(component, Component::Normal(_)))
    {
        return Err("无效的笔记目录".to_string());
    }
    Ok(path.to_path_buf())
}

/// 笔记目录到 `.trilobite/assets/` 的相对前缀（按目录深度生成 `../`）。move_note 也复用。
pub(super) fn asset_markdown_prefix(note_directory: &Path) -> String {
    let depth = note_directory
        .components()
        .filter(|component| matches!(component, Component::Normal(_)))
        .count();
    format!("{}{}assets/", "../".repeat(depth), crate::data_dir::PROJECT_LOGICAL_PREFIX)
}

fn normalize_asset_markdown_path(
    note_directory: &Path,
    markdown_path: &str,
) -> Result<PathBuf, String> {
    normalize_resource_markdown_path(note_directory, markdown_path, true)
}

/// 解析笔记 Markdown 中的资源相对路径为 vault 内路径。
/// strict_assets=true 时仅允许 `.trilobite/assets/`（写入校验，旧 `.inknote/assets/` 兼容）；
/// false 时允许 agent-scratch 与 vault 根相对路径（读取/预览）。
fn normalize_resource_markdown_path(
    note_directory: &Path,
    markdown_path: &str,
    strict_assets: bool,
) -> Result<PathBuf, String> {
    let cleaned = markdown_path.replace('\\', "/");
    if strip_logical_asset_prefix(&cleaned).is_some() {
        return validate_asset_relative_path(Path::new(&cleaned));
    }
    if !strict_assets
        && (starts_with_logical_subdir(&cleaned, "scratch/")
            || starts_with_logical_subdir(&cleaned, "agent-scratch/")
            || starts_with_logical_subdir(&cleaned, "history/")
            || starts_with_logical_subdir(&cleaned, "video-scripts/")
            || starts_with_logical_subdir(&cleaned, "materials/"))
    {
        return validate_vault_relative_path(Path::new(&cleaned));
    }

    let note_relative = normalize_path_components(note_directory.join(&cleaned))?;
    if !strict_assets {
        return Ok(note_relative);
    }
    validate_asset_relative_path(&note_relative)
}

fn normalize_path_components(path: PathBuf) -> Result<PathBuf, String> {
    let mut normalized = PathBuf::new();
    for component in path.components() {
        match component {
            Component::Normal(value) => normalized.push(value),
            Component::ParentDir => {
                if !normalized.pop() {
                    return Err("无效的资源路径".to_string());
                }
            }
            Component::CurDir => {}
            _ => return Err("无效的资源路径".to_string()),
        }
    }
    Ok(normalized)
}

fn validate_vault_relative_path(path: &Path) -> Result<PathBuf, String> {
    normalize_path_components(path.to_path_buf())
}

#[cfg(test)]
mod tests {
    use std::path::Path;

    use super::{
        asset_markdown_prefix, normalize_asset_markdown_path, normalize_resource_markdown_path, sanitize_asset_stem,
        save_asset_to_root, validate_asset_relative_path,
    };

    #[test]
    fn asset_path_rejects_traversal() {
        assert!(validate_asset_relative_path(Path::new(".trilobite/assets/2026/06/a.png")).is_ok());
        // 旧前缀仍在读取/校验兼容范围内
        assert!(validate_asset_relative_path(Path::new(".inknote/assets/2026/06/a.png")).is_ok());
        assert!(validate_asset_relative_path(Path::new(".trilobite/assets/../secret.png")).is_err());
        assert!(validate_asset_relative_path(Path::new(".inknote/assets/../secret.png")).is_err());
        assert!(validate_asset_relative_path(Path::new("other/a.png")).is_err());
    }

    #[test]
    fn asset_stem_is_safe_and_bounded() {
        assert_eq!(sanitize_asset_stem("../../screen shot?.png"), "screen-shot");
        assert!(sanitize_asset_stem(&"a".repeat(100)).len() <= 48);
    }

    #[test]
    fn asset_paths_resolve_to_vault_root_relative() {
        let note_dir = Path::new("projects/rust");
        // vault 根相对路径直接通过（新前缀）
        assert_eq!(
            normalize_asset_markdown_path(
                note_dir,
                ".trilobite/assets/2026/06/image.png",
            )
            .unwrap(),
            Path::new(".trilobite/assets/2026/06/image.png"),
        );
        // 旧前缀的历史引用仍可解析
        assert_eq!(
            normalize_asset_markdown_path(
                note_dir,
                ".inknote/assets/2026/06/image.png",
            )
            .unwrap(),
            Path::new(".inknote/assets/2026/06/image.png"),
        );
        // 旧格式相对路径（历史笔记向后兼容）也能正确 normalize
        assert_eq!(
            normalize_asset_markdown_path(
                note_dir,
                "../../.inknote/assets/2026/06/image.png",
            )
            .unwrap(),
            Path::new(".inknote/assets/2026/06/image.png"),
        );
    }

    #[test]
    fn project_material_paths_are_previewable_but_not_writable_assets() {
        let note_dir = Path::new("projects/rust");
        assert_eq!(
            normalize_resource_markdown_path(
                note_dir,
                ".trilobite/materials/project-1/source.pdf",
                false,
            )
            .unwrap(),
            Path::new(".trilobite/materials/project-1/source.pdf"),
        );
        assert_eq!(
            normalize_resource_markdown_path(
                note_dir,
                ".inknote/materials/project-1/source.pdf",
                false,
            )
            .unwrap(),
            Path::new(".inknote/materials/project-1/source.pdf"),
        );
        assert!(normalize_resource_markdown_path(
            note_dir,
            ".inknote/materials/project-1/source.pdf",
            true,
        )
        .is_err());
    }

    #[test]
    fn saving_same_asset_reuses_existing_file() {
        let root = std::env::temp_dir().join(format!(
            "tlb-asset-test-{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();

        let first =
            save_asset_to_root(
                &root,
                b"png-data",
                "image/png",
                "png",
                Some("shot.png"),
                Some("nested/note.md"),
                None,
            )
            .unwrap();
        let second =
            save_asset_to_root(
                &root,
                b"png-data",
                "image/png",
                "png",
                Some("other.png"),
                Some("nested/note.md"),
                None,
            )
            .unwrap();

        assert_eq!(first.relative_path, second.relative_path);
        assert!(first.markdown_path.starts_with(".trilobite/assets/"));
        assert!(first.relative_path.starts_with(".trilobite/assets/"));
        assert!(Path::new(&first.absolute_path).is_file());
        assert!(first.absolute_path.contains("/assets/"));
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn asset_extension_supports_audio_and_generic_files() {
        use super::asset_extension;
        assert_eq!(asset_extension("audio/mpeg", Some("recording.mp3")), "mp3");
        assert_eq!(asset_extension("audio/wav", None), "wav");
        assert_eq!(asset_extension("application/pdf", Some("document.pdf")), "pdf");
        assert_eq!(asset_extension("unknown/type", Some("archive.tar.gz")), "gz");
        assert_eq!(asset_extension("unknown/type", None), "bin");
    }
}
