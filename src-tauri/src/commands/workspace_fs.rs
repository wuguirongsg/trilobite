use std::fs;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

use serde::Serialize;
use tauri::{Manager, State};

use crate::state::AppState;

pub const MAX_TEXT_BYTES: u64 = 2 * 1024 * 1024;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceEntry {
    pub name: String,
    pub relative_path: String,
    pub kind: String,
    pub size: u64,
    pub modified: Option<i64>,
}

fn is_root_ref(relative: Option<&str>) -> bool {
    matches!(relative.map(str::trim), None | Some("") | Some("."))
}

pub fn resolve_in_vault(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    let trimmed = relative.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Ok(vault_root.to_path_buf());
    }
    if Path::new(trimmed).is_absolute() {
        return Err("invalid path".into());
    }
    let mut joined = PathBuf::new();
    for raw in trimmed.replace('\\', "/").split('/') {
        if raw.is_empty() || raw == "." {
            continue;
        }
        if raw == ".." {
            return Err("invalid path".into());
        }
        if raw.contains(':') {
            return Err("invalid path".into());
        }
        joined.push(raw);
    }
    if joined.as_os_str().is_empty() {
        return Ok(vault_root.to_path_buf());
    }
    let candidate = vault_root.join(&joined);
    let root_canon = vault_root
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    if !candidate.exists() {
        return Err("not found".into());
    }
    let canon = candidate.canonicalize().map_err(|_| "not found".to_string())?;
    if !canon.starts_with(&root_canon) {
        return Err("path escapes vault".into());
    }
    Ok(candidate)
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceWriteResult {
    pub path: String,
    pub created: bool,
    pub bytes: usize,
}

fn parse_relative_parts(relative: &str) -> Result<Vec<String>, String> {
    let trimmed = relative.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Err("invalid path".into());
    }
    if Path::new(trimmed).is_absolute() {
        return Err("invalid path".into());
    }
    let mut parts = Vec::new();
    for raw in trimmed.replace('\\', "/").split('/') {
        if raw.is_empty() || raw == "." {
            continue;
        }
        if raw == ".." || raw.contains(':') {
            return Err("invalid path".into());
        }
        parts.push(raw.to_string());
    }
    if parts.is_empty() {
        return Err("invalid path".into());
    }
    Ok(parts)
}

pub fn resolve_for_create(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    let parts = parse_relative_parts(relative)?;
    let root_canon = vault_root
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    let mut cursor = vault_root.to_path_buf();
    for (i, part) in parts.iter().enumerate() {
        let next = cursor.join(part);
        let is_last = i + 1 == parts.len();
        if next.exists() {
            if is_last && next.is_dir() {
                return Err("is a directory".into());
            }
            if !is_last && !next.is_dir() {
                return Err("not a directory".into());
            }
            let canon = next.canonicalize().map_err(|_| "not found".to_string())?;
            if !canon.starts_with(&root_canon) {
                return Err("path escapes vault".into());
            }
        }
        cursor = next;
    }
    if cursor.exists() {
        let canon = cursor.canonicalize().map_err(|_| "not found".to_string())?;
        if !canon.starts_with(&root_canon) {
            return Err("path escapes vault".into());
        }
    }
    Ok(cursor)
}

pub fn write_text_create(
    vault_root: &Path,
    relative: &str,
    content: &str,
) -> Result<WorkspaceWriteResult, String> {
    let bytes = content.as_bytes();
    if bytes.len() as u64 > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let path = resolve_for_create(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    let created = !path.is_file();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    fs::write(&path, bytes).map_err(|e| e.to_string())?;
    Ok(WorkspaceWriteResult {
        path: to_unix_rel(Path::new(relative.trim().trim_start_matches('/'))),
        created,
        bytes: bytes.len(),
    })
}

fn to_unix_rel(path: &Path) -> String {
    path.iter()
        .map(|c| c.to_string_lossy().into_owned())
        .collect::<Vec<_>>()
        .join("/")
}

fn modified_millis(meta: &fs::Metadata) -> Option<i64> {
    meta.modified().ok().and_then(|t| {
        t.duration_since(SystemTime::UNIX_EPOCH)
            .ok()
            .map(|d| d.as_millis() as i64)
    })
}

pub fn list_dir(vault_root: &Path, relative: Option<&str>) -> Result<Vec<WorkspaceEntry>, String> {
    let dir = if is_root_ref(relative) {
        resolve_in_vault(vault_root, ".")?
    } else {
        resolve_in_vault(vault_root, relative.unwrap_or(""))?
    };
    if !dir.is_dir() {
        return Err("not found".into());
    }
    let prefix = if is_root_ref(relative) {
        PathBuf::new()
    } else {
        PathBuf::from(relative.unwrap().replace('\\', "/").trim_matches('/'))
    };
    let mut entries = Vec::new();
    for item in fs::read_dir(&dir).map_err(|e| e.to_string())? {
        let item = item.map_err(|e| e.to_string())?;
        let name = item.file_name().to_string_lossy().into_owned();
        let meta = item.metadata().map_err(|e| e.to_string())?;
        let kind = if meta.is_dir() { "dir" } else { "file" };
        let rel = if prefix.as_os_str().is_empty() {
            name.clone()
        } else {
            format!("{}/{}", to_unix_rel(&prefix), name)
        };
        entries.push(WorkspaceEntry {
            name,
            relative_path: rel,
            kind: kind.into(),
            size: if meta.is_file() { meta.len() } else { 0 },
            modified: modified_millis(&meta),
        });
    }
    entries.sort_by(|a, b| {
        let dir_cmp = (a.kind != "dir").cmp(&(b.kind != "dir"));
        if dir_cmp != std::cmp::Ordering::Equal {
            return dir_cmp;
        }
        a.name.to_lowercase().cmp(&b.name.to_lowercase())
    });
    Ok(entries)
}

pub fn read_text(vault_root: &Path, relative: &str) -> Result<String, String> {
    let path = resolve_in_vault(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    if !path.is_file() {
        return Err("not a file".into());
    }
    let meta = fs::metadata(&path).map_err(|_| "not found".to_string())?;
    if meta.len() > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let bytes = fs::read(&path).map_err(|e| e.to_string())?;
    String::from_utf8(bytes).map_err(|_| "not utf-8".to_string())
}

pub fn write_text(vault_root: &Path, relative: &str, content: &str) -> Result<(), String> {
    let path = resolve_in_vault(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    if !path.is_file() {
        return Err("not a file".into());
    }
    fs::write(&path, content).map_err(|e| e.to_string())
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
    let port = *state.sidecar_port.lock().unwrap();
    let Some(port) = port else { return };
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
    let port = *state.sidecar_port.lock().unwrap();
    let Some(port) = port else { return };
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
    list_dir(&vault.fs.notes_dir, path.as_deref())
}

#[tauri::command]
pub fn read_workspace_file(path: String, state: State<'_, AppState>) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    read_text(&vault.fs.notes_dir, &path)
}

#[tauri::command]
pub fn write_workspace_file(
    path: String,
    content: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let root = vault.fs.notes_dir.clone();
    let absolute = resolve_in_vault(&root, &path)?;
    write_text(&root, &path, &content)?;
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
    let absolute = resolve_in_vault(&vault.fs.notes_dir, &path)?;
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn temp_vault(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("trilobite-wsfs-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn resolve_rejects_parent_and_absolute() {
        let vault = temp_vault("resolve");
        assert_eq!(resolve_in_vault(&vault, "..").unwrap_err(), "invalid path");
        assert_eq!(
            resolve_in_vault(&vault, "a/../b").unwrap_err(),
            "invalid path"
        );
        assert_eq!(
            resolve_in_vault(&vault, "/etc/passwd").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn resolve_accepts_nested_relative() {
        let vault = temp_vault("ok");
        fs::create_dir_all(vault.join("docs")).unwrap();
        fs::write(vault.join("docs/hi.md"), "hi").unwrap();
        let resolved = resolve_in_vault(&vault, "docs/hi.md").unwrap();
        assert_eq!(resolved, vault.join("docs/hi.md"));
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn list_sorts_dirs_first_case_insensitive() {
        let vault = temp_vault("list");
        fs::create_dir_all(vault.join("Zebra")).unwrap();
        fs::write(vault.join("alpha.md"), "a").unwrap();
        fs::write(vault.join("Beta.md"), "b").unwrap();
        let entries = list_dir(&vault, None).unwrap();
        let names: Vec<_> = entries.iter().map(|e| e.name.as_str()).collect();
        assert_eq!(names, vec!["Zebra", "alpha.md", "Beta.md"]);
        assert_eq!(entries[0].kind, "dir");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn read_rejects_too_large_and_non_utf8() {
        let vault = temp_vault("read");
        fs::write(vault.join("ok.md"), "hello").unwrap();
        assert_eq!(read_text(&vault, "ok.md").unwrap(), "hello");

        let mut big = fs::File::create(vault.join("big.md")).unwrap();
        big.write_all(&vec![b'x'; (MAX_TEXT_BYTES as usize) + 1])
            .unwrap();
        assert_eq!(read_text(&vault, "big.md").unwrap_err(), "too large");

        fs::write(vault.join("bin.md"), [0xff, 0xfe, 0xfd]).unwrap();
        assert_eq!(read_text(&vault, "bin.md").unwrap_err(), "not utf-8");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_does_not_create_or_overwrite_dir() {
        let vault = temp_vault("write");
        fs::create_dir_all(vault.join("folder")).unwrap();
        assert_eq!(
            write_text(&vault, "missing.md", "x").unwrap_err(),
            "not found"
        );
        assert_eq!(
            write_text(&vault, "folder", "x").unwrap_err(),
            "is a directory"
        );
        fs::write(vault.join("exist.md"), "old").unwrap();
        write_text(&vault, "exist.md", "new").unwrap();
        assert_eq!(fs::read_to_string(vault.join("exist.md")).unwrap(), "new");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn resolve_for_create_rejects_parent_and_absolute() {
        let vault = temp_vault("create-resolve");
        assert_eq!(resolve_for_create(&vault, "..").unwrap_err(), "invalid path");
        assert_eq!(
            resolve_for_create(&vault, "a/../b.txt").unwrap_err(),
            "invalid path"
        );
        assert_eq!(
            resolve_for_create(&vault, "/etc/passwd").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_text_create_makes_parents_and_reports_created() {
        let vault = temp_vault("create-write");
        let out = write_text_create(&vault, "a/b/c.txt", "hello").unwrap();
        assert_eq!(out.path, "a/b/c.txt");
        assert!(out.created);
        assert_eq!(out.bytes, 5);
        assert_eq!(fs::read_to_string(vault.join("a/b/c.txt")).unwrap(), "hello");
        let again = write_text_create(&vault, "a/b/c.txt", "world").unwrap();
        assert!(!again.created);
        assert_eq!(fs::read_to_string(vault.join("a/b/c.txt")).unwrap(), "world");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_text_create_rejects_dir_and_too_large() {
        let vault = temp_vault("create-err");
        fs::create_dir_all(vault.join("folder")).unwrap();
        assert_eq!(
            write_text_create(&vault, "folder", "x").unwrap_err(),
            "is a directory"
        );
        fs::write(vault.join("blocker"), "f").unwrap();
        assert_eq!(
            write_text_create(&vault, "blocker/x.txt", "x").unwrap_err(),
            "not a directory"
        );
        let big = "x".repeat((MAX_TEXT_BYTES as usize) + 1);
        assert_eq!(
            write_text_create(&vault, "big.txt", &big).unwrap_err(),
            "too large"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_workspace_file_still_does_not_create() {
        let vault = temp_vault("ui-write");
        assert_eq!(
            write_text(&vault, "missing.md", "x").unwrap_err(),
            "not found"
        );
        fs::remove_dir_all(&vault).ok();
    }
}
