use std::path::{Path, PathBuf};

use inknote_agent::build_note_from_raw;
use inknote_core::Note;
use inknote_ingestion::extract_from_url;
use serde::Deserialize;
use tauri::State;

use crate::state::AppState;

#[derive(Debug, Deserialize)]
pub struct IngestOptions {
    /// 覆盖保存目录，默认根目录
    pub folder: Option<String>,
}

#[tauri::command]
pub async fn ingest_url(
    url: String,
    options: Option<IngestOptions>,
    state: State<'_, AppState>,
) -> Result<Note, String> {
    // 抓取网页 → 直接保存原始内容，不走 LLM（AI 处理由 Python sidecar 负责）
    let raw = extract_from_url(&url).await.map_err(|e| e.to_string())?;

    let mut note = build_note_from_raw(&raw);

    let vault = state.vault.lock().unwrap();

    // 4. 解析覆盖目录（默认根目录）
    let folder = options
        .and_then(|o| o.folder)
        .unwrap_or_default();

    // 5. 将文件名解析为绝对路径
    let filename = note
        .path
        .file_name()
        .ok_or("invalid note filename")?
        .to_os_string();
    let abs_path = unique_path(vault.fs.notes_dir.join(&folder).join(&filename));

    // 6. 确保目标目录存在
    if let Some(parent) = abs_path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }

    // 7. 更新 Note 的路径和 id
    note.path = abs_path.clone();
    note.id = vault.fs.path_to_id(&abs_path);
    if let Some(title) = abs_path.file_stem().and_then(|stem| stem.to_str()) {
        note.front_matter.title = title.to_string();
    }

    // 8. 写入文件
    vault.fs.write_note(&note).map_err(|e| e.to_string())?;

    // 9. Git commit
    let msg = format!(
        "feat: add note \"{}\" from webpage",
        note.front_matter.title
    );
    vault
        .git
        .auto_commit(&abs_path, &msg)
        .map_err(|e| e.to_string())?;

    Ok(note)
}

fn unique_path(path: PathBuf) -> PathBuf {
    if !path.exists() {
        return path;
    }

    let parent = path.parent().unwrap_or_else(|| Path::new(""));
    let stem = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("无标题");
    let extension = path.extension().and_then(|e| e.to_str()).unwrap_or("md");

    let mut index = 2usize;
    loop {
        let candidate = parent.join(format!("{stem} {index}.{extension}"));
        if !candidate.exists() {
            return candidate;
        }
        index += 1;
    }
}
