use std::path::{Component, Path, PathBuf};

use chrono::Utc;
use trilobite_legacy::{AnnotationStatus, NoteAnnotation};
use serde::{Deserialize, Serialize};
use tauri::State;

use crate::state::AppState;

use trilobite_capability::encrypt_with_raw_key;

use super::encryption::{try_decrypt_annotation_content, ANNOTATION_ENC_PREFIX};

const MAX_ANNOTATION_JSON_BYTES: usize = 5 * 1024 * 1024;
const MAX_ANNOTATION_SVG_BYTES: usize = 5 * 1024 * 1024;

#[derive(Debug, Deserialize)]
pub struct SaveAnnotationInput {
    pub note_id: String,
    pub annotation_id: Option<String>,
    pub content_hash: String,
    pub json: String,
    pub svg: String,
    pub status: Option<AnnotationStatus>,
}

#[derive(Debug, Serialize)]
pub struct NoteAnnotationPayload {
    pub annotation: NoteAnnotation,
    pub json: String,
}

#[tauri::command]
pub fn save_note_annotation(
    input: SaveAnnotationInput,
    state: State<'_, AppState>,
) -> Result<NoteAnnotation, String> {
    if input.note_id.trim().is_empty() {
        return Err("请先保存笔记后再添加批注".to_string());
    }
    if input.content_hash.trim().is_empty() {
        return Err("批注缺少正文指纹".to_string());
    }
    if input.json.is_empty() || input.json.len() > MAX_ANNOTATION_JSON_BYTES {
        return Err("批注数据为空或超过 5 MB".to_string());
    }
    if input.svg.is_empty() || input.svg.len() > MAX_ANNOTATION_SVG_BYTES {
        return Err("批注预览为空或超过 5 MB".to_string());
    }

    let now = Utc::now();
    let vault = state.vault.lock().unwrap();
    let note_path = vault.fs.id_to_path(&input.note_id);
    let mut note = vault.fs.read_note(&note_path).map_err(|e| e.to_string())?;
    // 加密笔记：用内存 key 将内容加密后再落盘，避免明文覆盖密文
    let (json_to_write, svg_to_write) = if note.front_matter.encrypted {
        let key = state.encryption_keys.lock().unwrap().get(&input.note_id).copied()
            .ok_or("加密笔记未解锁，请先解锁后再保存批注")?;
        let (json_ct, json_nonce) = encrypt_with_raw_key(&input.json, &key, &input.note_id)
            .map_err(|e| e.to_string())?;
        let (svg_ct, svg_nonce) = encrypt_with_raw_key(&input.svg, &key, &input.note_id)
            .map_err(|e| e.to_string())?;
        (
            format!("{ANNOTATION_ENC_PREFIX}{json_nonce}\n{json_ct}"),
            format!("{ANNOTATION_ENC_PREFIX}{svg_nonce}\n{svg_ct}"),
        )
    } else {
        (input.json.clone(), input.svg.clone())
    };

    let annotation_id = input
        .annotation_id
        .as_deref()
        .filter(|id| is_safe_annotation_id(id))
        .map(str::to_owned)
        .unwrap_or_else(|| format!("ann-{}", now.format("%Y%m%d%H%M%S%3f")));
    let note_stem = safe_annotation_stem(&input.note_id);
    let year = now.format("%Y").to_string();
    let month = now.format("%m").to_string();
    let logical_dir = PathBuf::from(".inknote")
        .join("annotations")
        .join(&year)
        .join(&month);
    let store_dir = crate::data_dir::project_dir(&state.app_data_dir, &vault.id)
        .join("annotations")
        .join(&year)
        .join(&month);
    std::fs::create_dir_all(&store_dir).map_err(|e| e.to_string())?;

    let filename_base = format!("{note_stem}-{annotation_id}");
    let json_relative = logical_dir.join(format!("{filename_base}.json"));
    let svg_relative = logical_dir.join(format!("{filename_base}.svg"));
    let json_absolute = store_dir.join(format!("{filename_base}.json"));
    let svg_absolute = store_dir.join(format!("{filename_base}.svg"));
    atomic_write_text(&json_absolute, &json_to_write)?;
    atomic_write_text(&svg_absolute, &svg_to_write)?;

    let previous_created_at = note
        .front_matter
        .annotation
        .as_ref()
        .filter(|annotation| annotation.id == annotation_id)
        .map(|annotation| annotation.created_at)
        .unwrap_or(now);
    let annotation = NoteAnnotation {
        id: annotation_id,
        status: input.status.unwrap_or(AnnotationStatus::Valid),
        content_hash: input.content_hash,
        json_path: path_to_frontmatter_string(&json_relative)?,
        svg_path: path_to_frontmatter_string(&svg_relative)?,
        created_at: previous_created_at,
        updated_at: now,
    };
    note.front_matter.annotation = Some(annotation.clone());
    vault.fs.write_note(&note).map_err(|e| e.to_string())?;

    Ok(annotation)
}

#[tauri::command]
pub fn get_note_annotation(
    note_id: String,
    state: State<'_, AppState>,
) -> Result<Option<NoteAnnotationPayload>, String> {
    if note_id.trim().is_empty() {
        return Ok(None);
    }
    let vault = state.vault.lock().unwrap();
    let note_path = vault.fs.id_to_path(&note_id);
    let note = vault.fs.read_note(&note_path).map_err(|e| e.to_string())?;
    let Some(annotation) = note.front_matter.annotation else {
        return Ok(None);
    };
    let relative_path = validate_annotation_relative_path(Path::new(&annotation.json_path))?;
    let project_data = crate::data_dir::project_dir(&state.app_data_dir, &vault.id);
    let json_path = crate::data_dir::resolve_logical_inknote(
        &vault.fs.notes_dir,
        &project_data,
        &relative_path.to_string_lossy(),
    );
    drop(vault);

    let mut json = std::fs::read_to_string(&json_path).map_err(|e| e.to_string())?;

    if note.front_matter.encrypted {
        let keys = state.encryption_keys.lock().unwrap();
        match keys.get(&note_id) {
            Some(key) => {
                if let Some(plain) = try_decrypt_annotation_content(&json, key, &note_id)? {
                    json = plain;
                }
            }
            None => return Err("笔记已加密但未解锁，请先解锁".to_string()),
        }
    }

    Ok(Some(NoteAnnotationPayload { annotation, json }))
}

#[tauri::command]
pub fn get_annotation_svg_content(
    svg_abs_path: String,
    state: State<'_, AppState>,
) -> Result<Option<String>, String> {
    let vault = state.vault.lock().unwrap();
    let path = Path::new(&svg_abs_path);
    if !path.starts_with(&vault.fs.notes_dir) {
        return Err("Path is outside the vault directory".to_string());
    }
    if !path.exists() {
        return Ok(None);
    }
    std::fs::read_to_string(path).map(Some).map_err(|e| e.to_string())
}

/// 通过 noteId 读取手写笔记的 SVG 批注内容（PNG 导出时前端调用）
#[tauri::command]
pub fn get_hw_svg_content(
    note_id: String,
    state: State<'_, AppState>,
) -> Result<Option<String>, String> {
    let vault = state.vault.lock().unwrap();
    let note_path = vault.fs.id_to_path(&note_id);
    let note = vault.fs.read_note(&note_path).map_err(|e| e.to_string())?;
    let Some(annotation) = note.front_matter.annotation else {
        return Ok(None);
    };
    let svg_abs = vault.fs.notes_dir.join(Path::new(&annotation.svg_path));
    drop(vault);
    if !svg_abs.exists() {
        return Ok(None);
    }
    std::fs::read_to_string(&svg_abs).map(Some).map_err(|e| e.to_string())
}

pub(super) fn atomic_write_text(path: &Path, content: &str) -> Result<(), String> {
    let extension = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("tmp");
    let temporary_path = path.with_extension(format!("{extension}.tmp"));
    std::fs::write(&temporary_path, content).map_err(|e| e.to_string())?;
    std::fs::rename(&temporary_path, path).map_err(|e| {
        let _ = std::fs::remove_file(&temporary_path);
        e.to_string()
    })
}

pub(super) fn path_to_frontmatter_string(path: &Path) -> Result<String, String> {
    path.to_str()
        .map(|value| value.replace('\\', "/"))
        .ok_or_else(|| "批注资源路径不是有效 UTF-8".to_string())
}

pub(super) fn is_safe_annotation_id(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 80
        && id
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || matches!(character, '-' | '_'))
}

pub(super) fn safe_annotation_stem(note_id: &str) -> String {
    let raw = Path::new(note_id)
        .file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("note");
    let cleaned: String = raw
        .chars()
        .map(|character| {
            if character.is_ascii_alphanumeric() || matches!(character, '-' | '_') {
                character
            } else {
                '-'
            }
        })
        .collect();
    let shortened: String = cleaned.trim_matches('-').chars().take(48).collect();
    if shortened.is_empty() {
        "note".to_string()
    } else {
        shortened
    }
}

fn validate_annotation_relative_path(path: &Path) -> Result<PathBuf, String> {
    let mut components = path.components();
    match (components.next(), components.next()) {
        (Some(Component::Normal(first)), Some(Component::Normal(second)))
            if first == ".inknote" && second == "annotations" => {}
        _ => return Err("无效的批注资源路径".to_string()),
    }
    if components.any(|component| !matches!(component, Component::Normal(_))) {
        return Err("无效的批注资源路径".to_string());
    }
    Ok(path.to_path_buf())
}
