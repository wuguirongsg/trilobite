//! Canonical Trilobite data root: `~/.trilobite` for release builds and
//! `~/.trilobite-dev` for debug builds (`pnpm tauri dev`). Source-first installs
//! have no packaged-app identity, so Tauri `app_data_dir` (Application Support /
//! APPDATA) is only a legacy source to absorb once.

use std::fs;
use std::path::{Path, PathBuf};

const ENV_OVERRIDE: &str = "TRILOBITE_DATA_DIR";
const MOVED_MARKER: &str = "MOVED_TO_DOT_TRILOBITE";
const VAULT_MIGRATE_MARKER: &str = ".inknote-migrated";

/// Subdirectories copied out of a vault `.inknote/` tree.
const VAULT_DIR_MAP: &[(&str, &str)] = &[
    ("assets", "assets"),
    ("agent-scratch", "scratch"),
    ("agent-history", "history"),
    ("databases", "databases"),
    ("skills", "skills"),
    ("video-scripts", "video-scripts"),
    ("annotations", "annotations"),
];

pub fn user_home() -> PathBuf {
    std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

pub fn canonical_root(home: &Path) -> PathBuf {
    // 开发/调试构建与正式发行版隔离数据根，避免相互污染与单实例冲突。
    let name = if cfg!(debug_assertions) {
        ".trilobite-dev"
    } else {
        ".trilobite"
    };
    home.join(name)
}

/// Resolve the live data root, absorbing a legacy Tauri app_data_dir once.
pub fn resolve_and_absorb(home: &Path, tauri_app_data: &Path) -> Result<PathBuf, String> {
    if let Ok(raw) = std::env::var(ENV_OVERRIDE) {
        let path = PathBuf::from(raw);
        fs::create_dir_all(&path).map_err(|e| format!("创建 TRILOBITE_DATA_DIR 失败: {e}"))?;
        return Ok(path);
    }

    let dest = canonical_root(home);
    fs::create_dir_all(&dest).map_err(|e| format!("创建数据根 {} 失败: {e}", dest.display()))?;
    absorb_tauri_app_data(tauri_app_data, &dest)?;
    Ok(dest)
}

pub fn project_dir(data_root: &Path, project_id: &str) -> PathBuf {
    data_root.join("projects").join(project_id)
}

pub fn ensure_project_dir(data_root: &Path, project_id: &str) -> Result<PathBuf, String> {
    let dir = project_dir(data_root, project_id);
    fs::create_dir_all(&dir).map_err(|e| format!("创建项目数据目录失败: {e}"))?;
    Ok(dir)
}

pub fn project_subdir(data_root: &Path, project_id: &str, name: &str) -> PathBuf {
    let dir = project_dir(data_root, project_id).join(name);
    let _ = fs::create_dir_all(&dir);
    dir
}

/// Agent conversations are app-global, not tied to the active workspace.
pub fn conversations_dir(data_root: &Path) -> PathBuf {
    let dir = data_root.join("conversations");
    let _ = fs::create_dir_all(&dir);
    dir
}

fn absorb_tauri_app_data(src: &Path, dest: &Path) -> Result<(), String> {
    if !src.exists() {
        return Ok(());
    }
    if paths_equal(src, dest) {
        return Ok(());
    }
    let dest_db = dest.join("trilobite.db");
    if dest_db.exists() {
        return Ok(());
    }
    if !src.join("trilobite.db").exists() {
        return Ok(());
    }

    let entries = fs::read_dir(src).map_err(|e| format!("读取旧 app_data_dir 失败: {e}"))?;
    for entry in entries {
        let entry = entry.map_err(|e| e.to_string())?;
        let name = entry.file_name();
        if name == MOVED_MARKER {
            continue;
        }
        let from = entry.path();
        let to = dest.join(&name);
        if to.exists() {
            continue;
        }
        relocate(&from, &to)?;
    }

    let _ = fs::write(
        src.join(MOVED_MARKER),
        format!("{}\n", dest.display()).as_bytes(),
    );
    Ok(())
}

/// Copy a vault `.inknote/` tree into `~/.trilobite/projects/{id}/` once, then
/// try to remove the leftover directory so the workspace stays clean.
pub fn migrate_vault_inknote(
    vault_path: &Path,
    data_root: &Path,
    project_id: &str,
) -> Result<PathBuf, String> {
    let dest = ensure_project_dir(data_root, project_id)?;
    let marker = dest.join(VAULT_MIGRATE_MARKER);
    let legacy = vault_path.join(".inknote");
    if marker.exists() || !legacy.exists() {
        return Ok(dest);
    }

    for (from_name, to_name) in VAULT_DIR_MAP {
        let from = legacy.join(from_name);
        if !from.exists() {
            continue;
        }
        let to = dest.join(to_name);
        merge_into(&from, &to)?;
    }

    let db_json = legacy.join("databases.json");
    let db_json_dest = dest.join("databases.json");
    if db_json.is_file() && !db_json_dest.exists() {
        let _ = fs::copy(&db_json, &db_json_dest);
    }

    let onboard = legacy.join("onboarding-guide-initialized");
    let onboard_dest = dest.join("onboarding-guide-initialized");
    if onboard.is_file() && !onboard_dest.exists() {
        let _ = fs::copy(&onboard, &onboard_dest);
    }

    fs::write(&marker, "ok\n").map_err(|e| format!("写入迁移标记失败: {e}"))?;

    // Best-effort cleanup. projects.db is leftover after trilobite.db import.
    let _ = fs::remove_file(legacy.join("projects.db"));
    for (from_name, _) in VAULT_DIR_MAP {
        let _ = fs::remove_dir_all(legacy.join(from_name));
    }
    let _ = fs::remove_file(legacy.join("databases.json"));
    let _ = fs::remove_file(legacy.join("onboarding-guide-initialized"));
    let _ = fs::remove_dir_all(&legacy);

    Ok(dest)
}

/// 逻辑前缀：指向数据根 `projects/{id}/` 下的资产与临时目录（磁盘实际位置）。
/// 前缀后的目录名与数据根保持一致：`assets/`、`scratch/`、`history/`、`video-scripts/`、`materials/`。
pub const PROJECT_LOGICAL_PREFIX: &str = ".trilobite/";
/// 历史逻辑前缀：旧笔记里写入的引用，读取时继续兼容。
pub const LEGACY_LOGICAL_PREFIX: &str = ".inknote/";

/// Resolve a logical `.trilobite/...` (or legacy `.inknote/...`) relative path to a real file.
pub fn resolve_logical_inknote(
    vault_path: &Path,
    project_data: &Path,
    relative: &str,
) -> PathBuf {
    let cleaned = relative.replace('\\', "/");
    let stripped = cleaned.strip_prefix("./").unwrap_or(&cleaned);
    let mapped = map_logical_to_project(stripped);
    let in_project = project_data.join(&mapped);
    if in_project.exists() {
        return in_project;
    }
    vault_path.join(stripped)
}

/// 找出逻辑前缀在路径中的位置（新 `.trilobite/` 优先，其次旧 `.inknote/`）。
fn find_logical_prefix(trimmed: &str) -> Option<(usize, &'static str)> {
    if let Some(idx) = trimmed.find(PROJECT_LOGICAL_PREFIX) {
        return Some((idx, PROJECT_LOGICAL_PREFIX));
    }
    trimmed
        .find(LEGACY_LOGICAL_PREFIX)
        .map(|idx| (idx, LEGACY_LOGICAL_PREFIX))
}

/// 路径中是否含逻辑前缀（新 `.trilobite/` 或旧 `.inknote/`）。
pub fn contains_logical_prefix(path: &str) -> bool {
    find_logical_prefix(&path.replace('\\', "/")).is_some()
}

fn map_logical_to_project(relative: &str) -> PathBuf {
    let normalized = relative.replace('\\', "/");
    let trimmed = normalized.trim_start_matches('/');
    let Some((idx, prefix)) = find_logical_prefix(trimmed) else {
        return PathBuf::from(trimmed);
    };
    let rest = &trimmed[idx + prefix.len()..];
    if let Some(rest) = rest.strip_prefix("agent-scratch/") {
        return PathBuf::from("scratch").join(rest);
    }
    if let Some(rest) = rest.strip_prefix("agent-history/") {
        return PathBuf::from("history").join(rest);
    }
    PathBuf::from(rest)
}

fn relocate(from: &Path, to: &Path) -> Result<(), String> {
    match fs::rename(from, to) {
        Ok(()) => Ok(()),
        Err(_) => {
            copy_recursive(from, to)?;
            if from.is_dir() {
                fs::remove_dir_all(from).map_err(|e| e.to_string())?;
            } else {
                fs::remove_file(from).map_err(|e| e.to_string())?;
            }
            Ok(())
        }
    }
}

fn merge_into(from: &Path, to: &Path) -> Result<(), String> {
    if !from.exists() {
        return Ok(());
    }
    if !to.exists() {
        return relocate(from, to);
    }
    if from.is_file() {
        return Ok(());
    }
    let entries = fs::read_dir(from).map_err(|e| e.to_string())?;
    for entry in entries {
        let entry = entry.map_err(|e| e.to_string())?;
        let dest = to.join(entry.file_name());
        if dest.exists() {
            continue;
        }
        relocate(&entry.path(), &dest)?;
    }
    Ok(())
}

fn copy_recursive(from: &Path, to: &Path) -> Result<(), String> {
    if from.is_file() {
        if let Some(parent) = to.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        fs::copy(from, to).map_err(|e| e.to_string())?;
        return Ok(());
    }
    fs::create_dir_all(to).map_err(|e| e.to_string())?;
    for entry in fs::read_dir(from).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        copy_recursive(&entry.path(), &to.join(entry.file_name()))?;
    }
    Ok(())
}

fn paths_equal(a: &Path, b: &Path) -> bool {
    let ca = fs::canonicalize(a).unwrap_or_else(|_| a.to_path_buf());
    let cb = fs::canonicalize(b).unwrap_or_else(|_| b.to_path_buf());
    ca == cb
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    static ENV_LOCK: Mutex<()> = Mutex::new(());

    fn temp_root(label: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "trilobite-data-dir-{}-{}",
            label,
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn absorbs_legacy_app_data_when_home_empty() {
        let _guard = ENV_LOCK.lock().unwrap();
        let previous = std::env::var(ENV_OVERRIDE).ok();
        std::env::remove_var(ENV_OVERRIDE);
        let root = temp_root("absorb");
        let home = root.join("home");
        let tauri = root.join("tauri");
        fs::create_dir_all(&tauri).unwrap();
        fs::write(tauri.join("trilobite.db"), b"db").unwrap();
        fs::write(tauri.join("config.json"), b"{}").unwrap();

        let dest = resolve_and_absorb(&home, &tauri).unwrap();
        assert_eq!(dest, canonical_root(&home));
        assert!(dest.join("trilobite.db").is_file());
        assert!(dest.join("config.json").is_file());
        assert!(tauri.join(MOVED_MARKER).is_file());
        fs::remove_dir_all(root).unwrap();
        match previous {
            Some(value) => std::env::set_var(ENV_OVERRIDE, value),
            None => std::env::remove_var(ENV_OVERRIDE),
        }
    }

    #[test]
    fn env_override_skips_home_and_tauri() {
        let _guard = ENV_LOCK.lock().unwrap();
        let previous = std::env::var(ENV_OVERRIDE).ok();
        let root = temp_root("env");
        let override_dir = root.join("override");
        std::env::set_var(ENV_OVERRIDE, &override_dir);
        let dest = resolve_and_absorb(&root.join("home"), &root.join("tauri")).unwrap();
        match previous {
            Some(value) => std::env::set_var(ENV_OVERRIDE, value),
            None => std::env::remove_var(ENV_OVERRIDE),
        }
        assert_eq!(dest, override_dir);
        assert!(override_dir.is_dir());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn migrates_vault_tlb_once() {
        let root = temp_root("vault");
        let vault = root.join("vault");
        let data = root.join("data");
        let assets = vault.join(".inknote").join("assets").join("2026");
        fs::create_dir_all(&assets).unwrap();
        fs::write(assets.join("a.png"), b"img").unwrap();
        fs::create_dir_all(vault.join(".inknote").join("agent-history")).unwrap();
        fs::write(
            vault.join(".inknote").join("agent-history").join("c.json"),
            b"{}",
        )
        .unwrap();
        fs::write(vault.join(".inknote").join("projects.db"), b"old").unwrap();

        let dest = migrate_vault_inknote(&vault, &data, "proj-1").unwrap();
        assert!(dest.join("assets").join("2026").join("a.png").is_file());
        assert!(dest.join("history").join("c.json").is_file());
        assert!(dest.join(VAULT_MIGRATE_MARKER).is_file());
        assert!(!vault.join(".inknote").exists());

        // second run is a no-op
        fs::create_dir_all(vault.join(".inknote").join("assets")).unwrap();
        fs::write(vault.join(".inknote").join("assets").join("b.png"), b"x").unwrap();
        migrate_vault_inknote(&vault, &data, "proj-1").unwrap();
        assert!(!dest.join("assets").join("b.png").exists());

        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn logical_path_prefers_project_data() {
        let root = temp_root("resolve");
        let vault = root.join("vault");
        let project = root.join("project");
        fs::create_dir_all(project.join("assets")).unwrap();
        fs::write(project.join("assets").join("x.png"), b"new").unwrap();
        fs::create_dir_all(vault.join(".inknote").join("assets")).unwrap();
        fs::write(vault.join(".inknote").join("assets").join("x.png"), b"old").unwrap();

        let resolved = resolve_logical_inknote(&vault, &project, ".inknote/assets/x.png");
        assert_eq!(resolved, project.join("assets").join("x.png"));

        let nested = resolve_logical_inknote(
            &vault,
            &project,
            "../../.inknote/assets/x.png",
        );
        assert_eq!(nested, project.join("assets").join("x.png"));

        // 新前缀：`.trilobite/` 同样映射到项目数据目录。
        let current = resolve_logical_inknote(&vault, &project, ".trilobite/assets/x.png");
        assert_eq!(current, project.join("assets").join("x.png"));

        std::fs::create_dir_all(project.join("scratch").join("paste")).unwrap();
        std::fs::write(project.join("scratch").join("paste").join("p.png"), b"p").unwrap();
        let scratch = resolve_logical_inknote(
            &vault,
            &project,
            ".trilobite/scratch/paste/p.png",
        );
        assert_eq!(scratch, project.join("scratch").join("paste").join("p.png"));

        assert!(contains_logical_prefix(".trilobite/assets/x.png"));
        assert!(contains_logical_prefix("../../.inknote/assets/x.png"));
        assert!(!contains_logical_prefix("assets/x.png"));

        fs::remove_dir_all(root).unwrap();
    }
}

/// 把「已添加项目」的路径并入受信根（trusted-roots.json），使智能体可访问项目路径空间。
///
/// vault 概念移除后，权限根 = 已添加项目路径集合 + 数据根；这里只做增量补齐，
/// 不删除用户自己添加的根（source=user 的条目原样保留）。
pub fn sync_project_trusted_roots(app_data_dir: &Path) {
    use std::collections::HashSet;

    let conn = match crate::commands::projects::open_trilobite_db(app_data_dir) {
        Ok(conn) => conn,
        Err(error) => {
            tracing::warn!("trusted roots sync skipped: {error}");
            return;
        }
    };
    let mut paths: Vec<String> = Vec::new();
    if let Ok(mut stmt) = conn.prepare("SELECT path FROM projects WHERE status != 'deleted'") {
        if let Ok(rows) = stmt.query_map([], |r| r.get::<_, String>(0)) {
            for row in rows.flatten() {
                paths.push(row);
            }
        }
    }
    if paths.is_empty() {
        return;
    }

    let cfg_path = app_data_dir.join("trusted-roots.json");
    let mut root: serde_json::Value = std::fs::read_to_string(&cfg_path)
        .ok()
        .and_then(|raw| serde_json::from_str(&raw).ok())
        .unwrap_or_else(|| serde_json::json!({ "version": 1, "roots": [] }));

    let Some(roots) = root.get_mut("roots").and_then(|v| v.as_array_mut()) else {
        tracing::warn!("trusted roots sync skipped: unexpected config shape");
        return;
    };
    let existing: HashSet<String> = roots
        .iter()
        .filter_map(|entry| entry.get("path").and_then(|v| v.as_str()))
        .map(|p| p.trim_end_matches('/').to_string())
        .collect();

    let mut added = 0usize;
    for path in paths {
        let key = path.trim_end_matches('/').to_string();
        if key.is_empty() || existing.contains(&key) {
            continue;
        }
        roots.push(serde_json::json!({ "path": key, "scope": "rw", "source": "project" }));
        added += 1;
    }
    if added == 0 {
        return;
    }
    match serde_json::to_string_pretty(&root) {
        Ok(json) => match std::fs::write(&cfg_path, json) {
            Ok(()) => tracing::info!("trusted roots: added {added} project path(s)"),
            Err(error) => tracing::warn!("trusted roots write failed: {error}"),
        },
        Err(error) => tracing::warn!("trusted roots serialize failed: {error}"),
    }
}
