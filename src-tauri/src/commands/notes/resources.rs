use std::path::{Path, PathBuf};
use std::time::SystemTime;

use chrono::{DateTime, Utc};
use serde::Serialize;
use tauri::State;

use crate::state::AppState;

#[derive(Debug, Serialize, Clone)]
pub struct VaultResource {
    pub relative_path: String,
    pub name: String,
    pub kind: String,
    pub category: String,
    pub size_bytes: u64,
    pub modified_at: String,
    /// 归属项目；`None` 表示非项目维度（如当前 vault 的 ASSETS 文件夹）。
    pub project_id: Option<String>,
    /// 归属项目名称，供 UI 直接展示。
    pub project_title: Option<String>,
    /// 是否属于当前活跃项目，决定「复制路径嵌入笔记」是否可用。
    pub is_active_project: bool,
}

#[tauri::command]
pub fn list_vault_resources(
    scope: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<VaultResource>, String> {
    let vault_dir = {
        let vault = state.vault.lock().unwrap();
        vault.root.clone()
    };
    let app_data_dir = state.app_data_dir.clone();
    let active_project_id = state.active_project_id();

    // scope = "all" 时跨项目汇总；缺省或其它值只扫活跃项目（ContextTab 等既有调用点行为不变）。
    // 项目库读取失败时退回「只扫活跃项目」，不让整个 Gallery 因 DB 异常而报错。
    let all_projects = list_project_refs(&state).unwrap_or_default();
    let titles: std::collections::HashMap<String, String> = all_projects.iter().cloned().collect();
    let mut scanned_projects: Vec<(String, String)> = if scope.as_deref() == Some("all") {
        all_projects
    } else {
        all_projects
            .into_iter()
            .filter(|(id, _)| id == &active_project_id)
            .collect()
    };
    if scanned_projects.is_empty() {
        // 活跃项目不在 projects 表（如旧的 default 工作区）时仍按其数据目录扫描。
        let title = titles.get(&active_project_id).cloned().unwrap_or_default();
        scanned_projects.push((active_project_id.clone(), title));
    }

    let mut resources = Vec::new();

    // 1) 项目资源（assets / scratch/*）：逐项目扫描，各自独立受 MAX_RESOURCE_FILES 限制。
    for (project_id, project_title) in scanned_projects {
        let project_dir = crate::data_dir::project_dir(&app_data_dir, &project_id);
        if !project_dir.is_dir() {
            continue;
        }
        let mut project_resources = Vec::new();
        for (root, category) in resource_scan_roots(&project_dir) {
            scan_resource_tree(&project_dir, root, category, &mut project_resources);
        }
        let is_active_project = project_id == active_project_id;
        for mut resource in project_resources {
            resource.project_id = Some(project_id.clone());
            resource.project_title = Some(project_title.clone());
            resource.is_active_project = is_active_project;
            resources.push(resource);
        }
    }

    // 2) 项目材料（<数据根>/materials/{project_id}/...），归属项目从路径首段解析。
    let mut material_resources = Vec::new();
    scan_resource_tree(
        &app_data_dir,
        app_data_dir.join("materials"),
        "project_material",
        &mut material_resources,
    );
    for mut resource in material_resources {
        resource.project_id = material_project_id(&resource.relative_path);
        resource.project_title = resource
            .project_id
            .as_ref()
            .and_then(|id| titles.get(id).cloned());
        resource.is_active_project = resource
            .project_id
            .as_deref()
            .map(|id| id == active_project_id)
            .unwrap_or(false);
        resources.push(resource);
    }

    // 3) 当前 vault 的 ASSETS 等目录：vault 维度，仍可按当前笔记嵌入。
    for folder_name in ["ASSETS", "assets", "Materials", "materials"] {
        let mut vault_resources = Vec::new();
        scan_resource_tree(
            &vault_dir,
            vault_dir.join(folder_name),
            "vault_folder",
            &mut vault_resources,
        );
        for mut resource in vault_resources {
            resource.is_active_project = true;
            resources.push(resource);
        }
    }

    resources.sort_by(|a, b| b.modified_at.cmp(&a.modified_at));
    Ok(resources)
}

#[tauri::command]
pub fn delete_vault_resource(
    relative_path: String,
    project_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault_dir = {
        let vault = state.vault.lock().unwrap();
        vault.root.clone()
    };
    let app_data_dir = state.app_data_dir.clone();
    // 资源可能来自非活跃项目：按「归属项目」解析与校验，缺省回落活跃项目。
    let owner_project_id = project_id
        .filter(|id| !id.is_empty())
        .unwrap_or_else(|| state.active_project_id());
    let project_dir = crate::data_dir::project_dir(&app_data_dir, &owner_project_id);

    let target_file =
        resolve_vault_resource_path(&vault_dir, &project_dir, &app_data_dir, &relative_path)?;
    delete_resource_file_safely(&vault_dir, &project_dir, &app_data_dir, &target_file)?;

    // 若属于 materials 表记录，同步删除
    if let Ok(conn) = crate::commands::projects::open_projects_db(&state) {
        let _ = conn.execute(
            "DELETE FROM materials WHERE ref_path IN (?1, ?2, ?3)",
            rusqlite::params![
                relative_path,
                format!("{}{relative_path}", crate::data_dir::PROJECT_LOGICAL_PREFIX),
                format!("{}{relative_path}", crate::data_dir::LEGACY_LOGICAL_PREFIX),
            ],
        );
    }

    Ok(())
}

pub(crate) fn resolve_vault_resource_path(
    vault_dir: &Path,
    project_dir: &Path,
    app_data_dir: &Path,
    relative_path: &str,
) -> Result<PathBuf, String> {
    let cleaned = relative_path.replace('\\', "/");
    let trimmed = cleaned.trim();

    if trimmed.is_empty() {
        return Err("资源路径为空".to_string());
    }

    // 1. 如果是绝对路径且是文件
    let abs = PathBuf::from(trimmed);
    if abs.is_absolute() && abs.is_file() {
        return Ok(abs);
    }

    // 2. 逻辑映射路径（`.trilobite/assets/...`、`.trilobite/agent-scratch/...`，
    //    以及旧笔记里的 `.inknote/...`）
    if crate::data_dir::contains_logical_prefix(trimmed) {
        let mapped = crate::data_dir::resolve_logical_inknote(vault_dir, project_dir, trimmed);
        if mapped.is_file() {
            return Ok(mapped);
        }
        for prefix in [
            crate::data_dir::PROJECT_LOGICAL_PREFIX,
            crate::data_dir::LEGACY_LOGICAL_PREFIX,
        ] {
            if let Some(rest) = trimmed.strip_prefix(prefix) {
                let app_data_cand = app_data_dir.join(rest);
                if app_data_cand.is_file() {
                    return Ok(app_data_cand);
                }
            }
        }
    }

    // 3. materials/ 路径
    if trimmed.starts_with("materials/") {
        let cand = app_data_dir.join(trimmed);
        if cand.is_file() {
            return Ok(cand);
        }
    }

    // 4. scratch/ 路径
    if let Some(rest) = trimmed.strip_prefix("scratch/") {
        let cand = project_dir.join("scratch").join(rest);
        if cand.is_file() {
            return Ok(cand);
        }
    }

    // 5. assets/ 路径
    if let Some(rest) = trimmed.strip_prefix("assets/") {
        let cand = project_dir.join("assets").join(rest);
        if cand.is_file() {
            return Ok(cand);
        }
    }

    // 6. 相对 project_dir
    let cand = project_dir.join(trimmed);
    if cand.is_file() {
        return Ok(cand);
    }

    // 7. 相对 vault_dir
    let cand = vault_dir.join(trimmed);
    if cand.is_file() {
        return Ok(cand);
    }

    Err(format!("资源文件不存在：{relative_path}"))
}

pub(crate) fn delete_resource_file_safely(
    vault_dir: &Path,
    project_dir: &Path,
    app_data_dir: &Path,
    target_file: &Path,
) -> Result<(), String> {
    let canonical = target_file
        .canonicalize()
        .map_err(|e| format!("路径解析失败: {e}"))?;

    if !canonical.is_file() {
        return Err("目标不是有效文件".to_string());
    }

    // 保护核心文件与目录
    let filename = canonical
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("");
    if filename == "trilobite.db"
        || filename == "databases.json"
        || filename == "config.json"
        || filename == "projects.db"
        || canonical.components().any(|c| c.as_os_str() == ".git")
    {
        return Err("核心系统文件禁止删除".to_string());
    }

    // 白名单根目录校验
    let mut allowed_roots = Vec::new();
    if let Ok(p) = project_dir.canonicalize() {
        allowed_roots.push(p);
    }
    if let Ok(p) = vault_dir.canonicalize() {
        allowed_roots.push(p);
    }
    let materials_dir = app_data_dir.join("materials");
    if let Ok(p) = materials_dir.canonicalize() {
        allowed_roots.push(p);
    }

    let is_safe = allowed_roots.iter().any(|root| canonical.starts_with(root));
    if !is_safe {
        return Err("目标文件超出允许的工作区或资源目录边界".to_string());
    }

    std::fs::remove_file(&canonical).map_err(|e| format!("删除文件失败: {e}"))?;
    Ok(())
}

const MAX_RESOURCE_FILES: usize = 2000;

/// 数据根下全部未删除项目（id, title），活跃优先、更新时间倒序。
fn list_project_refs(state: &AppState) -> Result<Vec<(String, String)>, String> {
    let conn = crate::commands::projects::open_projects_db(state)?;
    let mut stmt = conn
        .prepare(
            "SELECT id, title FROM projects
             WHERE status != 'deleted'
             ORDER BY is_active DESC, updated_at DESC",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map([], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, Option<String>>(1)?.unwrap_or_default(),
            ))
        })
        .map_err(|e| e.to_string())?;
    rows.collect::<Result<Vec<_>, _>>().map_err(|e| e.to_string())
}

/// `materials/{project_id}/...` → 归属项目 id。
fn material_project_id(relative_path: &str) -> Option<String> {
    let rest = relative_path.strip_prefix("materials/")?;
    let id = rest.split('/').next().unwrap_or("");
    if id.is_empty() {
        None
    } else {
        Some(id.to_string())
    }
}

fn resource_scan_roots(project_dir: &Path) -> Vec<(PathBuf, &'static str)> {
    vec![
        (project_dir.join("assets"), "assets"),
        (project_dir.join("scratch").join("data"), "agent_data"),
        (project_dir.join("scratch").join("charts"), "agent_charts"),
        (project_dir.join("scratch").join("paste"), "agent_paste"),
    ]
}

fn scan_resource_tree(
    vault_dir: &Path,
    root: PathBuf,
    category: &str,
    out: &mut Vec<VaultResource>,
) {
    if out.len() >= MAX_RESOURCE_FILES || !root.is_dir() {
        return;
    }
    collect_files(vault_dir, &root, category, out, 0);
}

fn collect_files(
    vault_dir: &Path,
    dir: &Path,
    category: &str,
    out: &mut Vec<VaultResource>,
    depth: usize,
) {
    if out.len() >= MAX_RESOURCE_FILES || depth > 12 {
        return;
    }
    let entries = match std::fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(_) => return,
    };

    for entry in entries.flatten() {
        if out.len() >= MAX_RESOURCE_FILES {
            return;
        }
        let path = entry.path();
        let file_type = match entry.file_type() {
            Ok(value) => value,
            Err(_) => continue,
        };
        if file_type.is_symlink() {
            continue;
        }
        if file_type.is_dir() {
            collect_files(vault_dir, &path, category, out, depth + 1);
            continue;
        }
        if !file_type.is_file() {
            continue;
        }

        let relative = match path.strip_prefix(vault_dir) {
            Ok(value) => value,
            Err(_) => continue,
        };
        let mut relative_path = relative.to_string_lossy().replace('\\', "/");
        if let Some(rest) = relative_path.strip_prefix("assets/") {
            relative_path = format!("{}assets/{rest}", crate::data_dir::PROJECT_LOGICAL_PREFIX);
        } else if let Some(rest) = relative_path.strip_prefix("scratch/") {
            relative_path = format!("{}scratch/{rest}", crate::data_dir::PROJECT_LOGICAL_PREFIX);
        }
        if relative_path.starts_with(".git/") || relative_path.contains("/.git/") {
            continue;
        }

        let name = path
            .file_name()
            .and_then(|value| value.to_str())
            .unwrap_or("file")
            .to_string();
        let kind = resource_kind(&path);
        if kind == "other" {
            continue;
        }

        let meta = match entry.metadata() {
            Ok(value) => value,
            Err(_) => continue,
        };
        let modified_at = meta
            .modified()
            .ok()
            .and_then(system_time_to_rfc3339)
            .unwrap_or_else(|| Utc::now().to_rfc3339());

        out.push(VaultResource {
            relative_path,
            name,
            kind,
            category: category.to_string(),
            size_bytes: meta.len(),
            modified_at,
            // 归属信息由 list_vault_resources 按扫描来源填充。
            project_id: None,
            project_title: None,
            is_active_project: false,
        });
    }
}

fn resource_kind(path: &Path) -> String {
    let ext = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    match ext.as_str() {
        "png" | "jpg" | "jpeg" | "gif" | "webp" | "svg" => "image".to_string(),
        "csv" | "tsv" | "xlsx" | "xls" | "json" | "parquet" => "dataset".to_string(),
        "pdf" | "docx" | "doc" | "md" | "txt" => "document".to_string(),
        _ => "other".to_string(),
    }
}

fn system_time_to_rfc3339(value: SystemTime) -> Option<String> {
    let datetime: DateTime<Utc> = value.into();
    Some(datetime.to_rfc3339())
}

#[cfg(test)]
mod tests {
    use std::path::Path;

    use super::resource_scan_roots;

    #[test]
    fn resource_scan_roots_include_project_materials_and_agent_pastes() {
        let roots = resource_scan_roots(Path::new("/vault"));
        let roots = roots
            .iter()
            .map(|(path, category)| (path.to_string_lossy().replace('\\', "/"), *category))
            .collect::<Vec<_>>();

        assert!(roots.contains(&("/vault/assets".to_string(), "assets")));
        assert!(roots.contains(&(
            "/vault/scratch/paste".to_string(),
            "agent_paste"
        )));
    }

    #[test]
    fn resolve_and_delete_resource_safely() {
        let temp_dir = std::env::temp_dir().join(format!("trilobite-res-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&temp_dir);
        let vault_dir = temp_dir.join("vault");
        let project_dir = temp_dir.join("project");
        let app_data_dir = temp_dir.join("app_data");

        let paste_dir = project_dir.join("scratch").join("paste");
        std::fs::create_dir_all(&paste_dir).unwrap();
        let paste_file = paste_dir.join("paste-123.png");
        std::fs::write(&paste_file, b"test-data").unwrap();

        let asset_dir = vault_dir.join("ASSETS");
        std::fs::create_dir_all(&asset_dir).unwrap();
        let asset_file = asset_dir.join("logo.png");
        std::fs::write(&asset_file, b"logo-data").unwrap();

        // 1. Resolve agent paste logical path
        let resolved = super::resolve_vault_resource_path(
            &vault_dir,
            &project_dir,
            &app_data_dir,
            ".trilobite/scratch/paste/paste-123.png",
        )
        .unwrap();
        assert_eq!(resolved, paste_file);

        // 旧笔记里的 `.inknote/` 引用仍能解析到同一文件
        let legacy = super::resolve_vault_resource_path(
            &vault_dir,
            &project_dir,
            &app_data_dir,
            ".inknote/agent-scratch/paste/paste-123.png",
        )
        .unwrap();
        assert_eq!(legacy, paste_file);

        // 2. Resolve vault ASSETS path
        let resolved_asset = super::resolve_vault_resource_path(
            &vault_dir,
            &project_dir,
            &app_data_dir,
            "ASSETS/logo.png",
        )
        .unwrap();
        assert_eq!(resolved_asset, asset_file);

        // 3. Delete safely
        assert!(paste_file.exists());
        super::delete_resource_file_safely(&vault_dir, &project_dir, &app_data_dir, &resolved)
            .unwrap();
        assert!(!paste_file.exists());

        // 4. Reject outside root
        let outside_dir = temp_dir.join("outside");
        std::fs::create_dir_all(&outside_dir).unwrap();
        let outside_file = outside_dir.join("secret.txt");
        std::fs::write(&outside_file, b"secret").unwrap();
        assert!(super::delete_resource_file_safely(
            &vault_dir,
            &project_dir,
            &app_data_dir,
            &outside_file
        )
        .is_err());
        assert!(outside_file.exists());

        // 5. Reject protected system file
        let fake_db = project_dir.join("trilobite.db");
        std::fs::write(&fake_db, b"db").unwrap();
        assert!(super::delete_resource_file_safely(
            &vault_dir,
            &project_dir,
            &app_data_dir,
            &fake_db
        )
        .is_err());
        assert!(fake_db.exists());

        let _ = std::fs::remove_dir_all(&temp_dir);
    }

    /// 同一逻辑路径在不同归属项目下解析到各自项目的文件，且删除白名单严格按归属项目。
    #[test]
    fn resolve_logical_path_follows_owner_project() {
        let temp_dir =
            std::env::temp_dir().join(format!("trilobite-res-owner-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&temp_dir);
        let vault_dir = temp_dir.join("vault");
        let app_data_dir = temp_dir.join("app_data");

        let mut resolved = Vec::new();
        for project in ["project-a", "project-b"] {
            let project_dir = app_data_dir.join("projects").join(project);
            let paste_dir = project_dir.join("scratch").join("paste");
            std::fs::create_dir_all(&paste_dir).unwrap();
            let file = paste_dir.join("same.png");
            std::fs::write(&file, project.as_bytes()).unwrap();
            let got = super::resolve_vault_resource_path(
                &vault_dir,
                &project_dir,
                &app_data_dir,
                ".trilobite/scratch/paste/same.png",
            )
            .unwrap();
            assert_eq!(got, file);
            resolved.push(got);
        }
        assert_ne!(resolved[0], resolved[1]);

        // 用「另一个项目」的白名单删除会被拒绝（越界防护仍生效）。
        assert!(super::delete_resource_file_safely(
            &vault_dir,
            &app_data_dir.join("projects").join("project-b"),
            &app_data_dir,
            &resolved[0],
        )
        .is_err());
        assert!(resolved[0].exists());

        // 用归属项目的白名单删除成功，且不影响另一个项目的同名文件。
        super::delete_resource_file_safely(
            &vault_dir,
            &app_data_dir.join("projects").join("project-a"),
            &app_data_dir,
            &resolved[0],
        )
        .unwrap();
        assert!(!resolved[0].exists());
        assert!(resolved[1].exists());

        let _ = std::fs::remove_dir_all(&temp_dir);
    }
}
