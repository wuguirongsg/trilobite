use std::path::{Path, PathBuf};

use chrono::Utc;
use trilobite_legacy::{FrontMatter, Note, NoteMetadata};
use trilobite_capability::encrypt_with_raw_key;
use serde::{Deserialize, Serialize};
use tauri::State;

use crate::state::AppState;

use super::assets::{asset_markdown_prefix, note_directory};
use super::encryption::decrypt_note_with_key_inner;

/// 前端提交的笔记输入（id 为空表示新建）
#[derive(Debug, Deserialize)]
pub struct NoteInput {
    pub id: String,
    pub target_folder: Option<String>,
    pub front_matter: FrontMatter,
    pub body: String,
}

/// get_note 返回类型：携带 is_locked 标志
#[derive(Debug, Serialize)]
pub struct LockedAwareNote {
    #[serde(flatten)]
    pub note: Note,
    pub is_locked: bool,
}

#[tauri::command]
pub fn list_notes(
    folder: Option<String>,
    state: State<'_, AppState>,
) -> Result<Vec<NoteMetadata>, String> {
    let vault = state.vault.lock().unwrap();
    let folder_path = folder.as_deref().map(Path::new);
    vault.fs.list_notes(folder_path).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_note(id: String, state: State<'_, AppState>) -> Result<LockedAwareNote, String> {
    let vault = state.vault.lock().unwrap();
    let path = vault.fs.id_to_path(&id);
    let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;

    if !note.front_matter.encrypted {
        return Ok(LockedAwareNote { note, is_locked: false });
    }

    // 尝试从内存密钥自动解密
    let key_copy = state.encryption_keys.lock().unwrap().get(&id).copied();
    if let Some(key) = key_copy {
        drop(vault);
        return decrypt_note_with_key_inner(note, &key, &id).map(|n| LockedAwareNote { note: n, is_locked: false });
    }

    // 无内存密钥：返回锁定状态（body 为空）
    Ok(LockedAwareNote { note, is_locked: true })
}

#[tauri::command]
pub fn save_note(note: NoteInput, state: State<'_, AppState>) -> Result<LockedAwareNote, String> {
    // Keep the IPC response shape consistent with get_note.  A successfully
    // saved note is necessarily editable, so returning the explicit flag
    // prevents the frontend from mistaking `false -> undefined` for a lock
    // state change and reloading the editor mid-selection.
    persist_note_from_input(&state, note).map(|note| LockedAwareNote {
        note,
        is_locked: false,
    })
}

/// 笔记落盘 + 全文/语义索引（Tauri command 与 host API 共用）
pub(crate) fn persist_note_from_input(state: &AppState, note: NoteInput) -> Result<Note, String> {
    let now = Utc::now();
    let vault = state.vault.lock().unwrap();

    let requested_title = normalize_note_title(&note.front_matter.title);
    let (old_path, path, created_at, existing_annotation) = if note.id.is_empty() {
        // 新建笔记：created_at = 当前时间
        let target_folder = note.target_folder.as_deref().unwrap_or("");
        (
            None,
            new_note_path(&vault.fs.notes_dir, target_folder, &requested_title, None),
            now,
            None,
        )
    } else {
        let old_path = vault.fs.id_to_path(&note.id);
        // 更新已有笔记：从磁盘读取原始 created_at / annotation，防止晚到的正文自动保存
        // 覆盖刚保存的手写批注元数据。
        let existing_note = vault.fs.read_note(&old_path).ok();
        let orig_created_at = existing_note
            .as_ref()
            .and_then(|n| n.front_matter.created_at)
            .unwrap_or(now);
        let existing_annotation = existing_note.and_then(|n| n.front_matter.annotation);
        let parent = old_path
            .strip_prefix(&vault.fs.notes_dir)
            .ok()
            .and_then(|p| p.parent())
            .and_then(|p| p.to_str())
            .unwrap_or("");
        (
            Some(old_path.clone()),
            new_note_path(&vault.fs.notes_dir, parent, &requested_title, Some(&old_path)),
            orig_created_at,
            existing_annotation,
        )
    };

    // 改名/移动会改变路径（即笔记 id）：记下旧 id 以便从全文索引删除残留文档
    let old_id = old_path.as_ref().map(|p| vault.fs.path_to_id(p));

    let mut front_matter = note.front_matter;
    front_matter.title = path
        .file_stem()
        .and_then(|stem| stem.to_str())
        .map(str::to_owned)
        .unwrap_or(requested_title);
    front_matter.created_at = Some(created_at);
    if let Some(existing_annotation) = existing_annotation {
        let should_preserve_existing = front_matter
            .annotation
            .as_ref()
            .map(|incoming| incoming.updated_at < existing_annotation.updated_at)
            .unwrap_or(true);
        if should_preserve_existing {
            front_matter.annotation = Some(existing_annotation);
        }
    }

    let note_id_for_save = vault.fs.path_to_id(&path);
    let mut saved = Note {
        id: note_id_for_save.clone(),
        path: path.clone(),
        front_matter,
        body: note.body,
        created_at,
        updated_at: now,
    };

    // 若笔记已加密，用内存中的 key 重新加密 body，防止明文覆盖密文
    if saved.front_matter.encrypted {
        let key_copy = state.encryption_keys.lock().unwrap().get(&note_id_for_save).copied();
        let key = key_copy.ok_or("笔记已加密但密钥不在内存中，请先解锁后再保存")?;
        let plaintext = serde_json::to_string(&serde_json::json!({
            "body": saved.body,
            "blocknote_content": saved.front_matter.blocknote_content,
        }))
        .map_err(|e| e.to_string())?;
        let (ciphertext_b64, nonce_b64) =
            encrypt_with_raw_key(&plaintext, &key, &note_id_for_save).map_err(|e| e.to_string())?;
        saved.body = ciphertext_b64;
        saved.front_matter.encrypted_nonce = Some(nonce_b64);
        saved.front_matter.blocknote_content = None;
    }

    if let Some(old_path) = old_path {
        if old_path != path {
            vault
                .fs
                .move_note(&old_path, &path)
                .map_err(|e| e.to_string())?;
        }
    }
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|e| format!("创建笔记目录失败 {}: {e}", parent.display()))?;
    }
    vault.fs.write_note(&saved).map_err(|e| e.to_string())?;
    drop(vault);

    // 更新 tantivy 全文索引（feat-027）
    if let Ok(mut idx) = state.search.lock() {
        // 标题改名导致 id（路径）变化时，先删除旧 id 的残留文档，避免搜索出现重复
        if let Some(ref old_id) = old_id {
            if *old_id != saved.id {
                let _ = idx.delete_document(old_id);
            }
        }
        let _ = idx.index_document(
            &saved.id,
            &saved.front_matter.title,
            &saved.body,
            &saved.front_matter.tags,
            saved.updated_at.timestamp(),
            saved.front_matter.encrypted,
        );
    }

    // 语义索引按工作区相对路径维护；改名或改为加密笔记时清理旧投影。
    if let Some(ref previous_id) = old_id {
        if *previous_id != saved.id {
            crate::commands::workspace_fs::schedule_semantic_delete(&state, previous_id.clone());
        }
    }
    if saved.front_matter.encrypted {
        crate::commands::workspace_fs::schedule_semantic_delete(&state, saved.id.clone());
    } else {
        crate::commands::workspace_fs::schedule_semantic_index(
            &state,
            saved.id.clone(),
            saved.body.clone(),
        );
    }

    // 加密笔记：返回明文内容（key 在内存中），避免前端持有密文
    if saved.front_matter.encrypted {
        let key_copy = state.encryption_keys.lock().unwrap().get(&saved.id).copied();
        if let Some(key) = key_copy {
            if let Ok(plain) = decrypt_note_with_key_inner(saved.clone(), &key, &saved.id) {
                return Ok(plain);
            }
        }
    }

    Ok(saved)
}

#[tauri::command]
pub fn delete_note(id: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let path = vault.fs.id_to_path(&id);
    vault.fs.trash_note(&path).map_err(|e| e.to_string())?;
    drop(vault);

    // 从全文索引删除（feat-027）
    if let Ok(mut idx) = state.search.lock() {
        let _ = idx.delete_document(&id);
    }
    crate::commands::workspace_fs::schedule_semantic_delete(&state, id);
    Ok(())
}

#[tauri::command]
pub fn list_folders(state: State<'_, AppState>) -> Result<Vec<String>, String> {
    let vault = state.vault.lock().unwrap();
    vault.fs.list_folders().map_err(|e| e.to_string())
}

#[tauri::command]
pub fn delete_folder(path: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    vault.fs.delete_folder(&path).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn move_note(
    id: String,
    target_folder: String,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let vault = state.vault.lock().unwrap();
    let from = vault.fs.id_to_path(&id);
    let filename = from.file_name().ok_or("invalid note path")?;
    let to = vault.fs.notes_dir.join(&target_folder).join(filename);

    vault.fs.move_note(&from, &to).map_err(|e| e.to_string())?;

    let old_directory = note_directory(Some(&id), None)?;
    let new_id = vault.fs.path_to_id(&to);
    let new_directory = note_directory(Some(&new_id), None)?;
    if old_directory != new_directory {
        let old_prefix = asset_markdown_prefix(&old_directory);
        let new_prefix = asset_markdown_prefix(&new_directory);
        let mut moved_note = vault.fs.read_note(&to).map_err(|e| e.to_string())?;
        moved_note.body = moved_note.body.replace(&old_prefix, &new_prefix);
        moved_note.front_matter.blocknote_content = moved_note
            .front_matter
            .blocknote_content
            .map(|content| content.replace(&old_prefix, &new_prefix));
        vault
            .fs
            .write_note(&moved_note)
            .map_err(|e| e.to_string())?;
    }

    // 更新全文索引：移动改变路径（即 id），删除旧 id 残留并按新 id 重新索引，
    // 否则全局搜索会保留旧路径的副本（移动后此前完全未更新索引）。
    let moved = vault.fs.read_note(&to).ok();
    drop(vault);
    if let Ok(mut idx) = state.search.lock() {
        let _ = idx.delete_document(&id);
        if let Some(ref n) = moved {
            let _ = idx.index_document(
                &n.id,
                &n.front_matter.title,
                &n.body,
                &n.front_matter.tags,
                n.updated_at.timestamp(),
                n.front_matter.encrypted,
            );
        }
    }
    crate::commands::workspace_fs::schedule_semantic_delete(&state, id);
    if let Some(n) = moved.filter(|note| !note.front_matter.encrypted) {
        crate::commands::workspace_fs::schedule_semantic_index(&state, n.id, n.body);
    }

    Ok(new_id)
}

#[tauri::command]
pub fn create_folder(path: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let folder_path = vault
        .fs
        .notes_dir
        .join(path.trim_matches('/'));
    std::fs::create_dir_all(&folder_path).map_err(|e| e.to_string())
}

/// 重命名文件夹（仅改末级目录名，不改层级）
#[tauri::command]
pub fn rename_folder(
    old_path: String,
    new_name: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let new_name = new_name.trim().to_string();
    if new_name.is_empty() || new_name.contains('/') || new_name.contains('\\') {
        return Err("无效的文件夹名".to_string());
    }
    let vault = state.vault.lock().unwrap();
    let old_abs = vault.fs.notes_dir.join(old_path.trim_matches('/'));
    let new_abs = old_abs
        .parent()
        .ok_or("无法确定父目录")?
        .join(&new_name);
    if new_abs.exists() {
        return Err(format!("目标文件夹已存在：{new_name}"));
    }
    std::fs::rename(&old_abs, &new_abs)
        .map_err(|e| format!("重命名失败：{e}"))
}

/// 把文件夹移入另一个文件夹（或移到根目录）
#[tauri::command]
pub fn move_folder(
    folder_path: String,
    target_parent: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let folder_path = folder_path.trim_matches('/').to_string();
    let target_parent = target_parent.trim_matches('/').to_string();

    // 防止移入自身或子目录
    if folder_path == target_parent
        || target_parent.starts_with(&format!("{folder_path}/"))
    {
        return Err("不能把文件夹移入自身或其子目录".to_string());
    }

    let vault = state.vault.lock().unwrap();
    let old_abs = vault.fs.notes_dir.join(&folder_path);
    let folder_name = old_abs
        .file_name()
        .ok_or("无效的文件夹路径")?
        .to_string_lossy()
        .to_string();

    let new_abs = if target_parent.is_empty() {
        vault.fs.notes_dir.join(&folder_name)
    } else {
        vault.fs.notes_dir.join(&target_parent).join(&folder_name)
    };

    if new_abs.exists() {
        return Err(format!("目标位置已存在同名文件夹：{folder_name}"));
    }
    std::fs::rename(&old_abs, &new_abs)
        .map_err(|e| format!("移动失败：{e}"))
}

/// 为笔记生成与标题一致的 <title>.md 路径，重名时追加序号。
pub(crate) fn new_note_path(
    notes_dir: &Path,
    folder: &str,
    title: &str,
    current_path: Option<&Path>,
) -> PathBuf {
    let folder = folder.trim_matches('/');
    let base_dir = if folder.is_empty() {
        notes_dir.to_path_buf()
    } else {
        notes_dir.join(folder)
    };
    let stem = file_stem_from_title(title);
    let mut path = base_dir.join(format!("{stem}.md"));
    if current_path.map_or(false, |current| current == path) {
        return path;
    }

    let mut index = 2usize;
    while path.exists() {
        if current_path.map_or(false, |current| current == path) {
            break;
        }
        path = base_dir.join(format!("{stem} {index}.md"));
        index += 1;
    }
    path
}

fn normalize_note_title(title: &str) -> String {
    let title = title.trim();
    if title.is_empty() {
        "无标题".to_string()
    } else {
        title.to_string()
    }
}

fn file_stem_from_title(title: &str) -> String {
    let cleaned: String = normalize_note_title(title)
        .chars()
        .map(|c| {
            if c.is_control() || matches!(c, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|') {
                '-'
            } else {
                c
            }
        })
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");

    let stem: String = cleaned.chars().take(80).collect();
    let stem = stem.trim_matches([' ', '.', '-']);
    if stem.is_empty() {
        "无标题".to_string()
    } else {
        stem.to_string()
    }
}
