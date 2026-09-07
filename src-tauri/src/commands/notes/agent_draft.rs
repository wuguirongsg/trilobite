//! Agent 通过 host API 落盘的专用逻辑（手写笔记等 Rust 单写入者路径）

use std::path::PathBuf;

use chrono::Utc;
use inknote_core::note::PaperStyle;
use inknote_core::{AnnotationStatus, FrontMatter, Note, NoteAnnotation, NoteType, SourceType};
use serde::Deserialize;

use crate::state::AppState;

use super::annotations::{atomic_write_text, is_safe_annotation_id, path_to_frontmatter_string, safe_annotation_stem};
use super::crud::{persist_note_from_input, NoteInput};

#[derive(Debug, Deserialize)]
pub struct HandwritingDraftInput {
    pub title: String,
    pub folder: Option<String>,
    pub paper: Option<String>,
    pub tags: Option<Vec<String>>,
    pub content_hash: String,
    pub annotation_json: String,
    pub annotation_svg: String,
    pub annotation_id: Option<String>,
}

#[derive(Debug, serde::Serialize)]
pub struct AgentDraftResponse {
    pub note_id: String,
    pub title: String,
}

pub(crate) fn create_handwriting_draft(
    state: &AppState,
    input: HandwritingDraftInput,
) -> Result<(Note, Vec<PathBuf>), String> {
    if input.content_hash.trim().is_empty() {
        return Err("content_hash 不能为空".to_string());
    }
    if input.annotation_json.is_empty() {
        return Err("annotation_json 不能为空".to_string());
    }
    if input.annotation_svg.is_empty() {
        return Err("annotation_svg 不能为空".to_string());
    }

    let now = Utc::now();
    let folder = input.folder.as_deref().unwrap_or("").trim_matches('/');
    let paper = match input.paper.as_deref() {
        Some("lined") => Some(PaperStyle::Lined),
        Some("dot") => Some(PaperStyle::Dot),
        Some("cornell") => Some(PaperStyle::Cornell),
        _ => Some(PaperStyle::Grid),
    };

    let initial = NoteInput {
        id: String::new(),
        target_folder: if folder.is_empty() {
            None
        } else {
            Some(folder.to_string())
        },
        front_matter: FrontMatter {
            title: input.title.clone(),
            source_type: SourceType::Manual,
            tags: input.tags.clone().unwrap_or_default(),
            auto_generated: true,
            paper: paper.clone(),
            note_type: Some(NoteType::Handwriting),
            ..Default::default()
        },
        body: String::new(),
    };
    let saved = persist_note_from_input(state, initial)?;

    let annotation_id = input
        .annotation_id
        .as_deref()
        .filter(|id| is_safe_annotation_id(id))
        .map(str::to_owned)
        .unwrap_or_else(|| format!("ann-{}", now.format("%Y%m%d%H%M%S%3f")));

    let mut ann_value: serde_json::Value = serde_json::from_str(&input.annotation_json)
        .map_err(|e| format!("annotation_json 不是有效 JSON: {e}"))?;
    if let Some(obj) = ann_value.as_object_mut() {
        obj.insert("note_id".to_string(), serde_json::json!(saved.id));
        obj.insert("annotation_id".to_string(), serde_json::json!(annotation_id));
    }
    let annotation_json = serde_json::to_string(&ann_value).map_err(|e| e.to_string())?;

    let vault = state.vault.lock().unwrap();
    let note_stem = safe_annotation_stem(&saved.id);
    let year = now.format("%Y").to_string();
    let month = now.format("%m").to_string();
    let relative_dir = PathBuf::from(".inknote")
        .join("annotations")
        .join(&year)
        .join(&month);
    let absolute_dir = crate::data_dir::project_dir(&state.app_data_dir, &vault.id)
        .join("annotations")
        .join(&year)
        .join(&month);
    drop(vault);
    std::fs::create_dir_all(&absolute_dir).map_err(|e| e.to_string())?;

    let filename_base = format!("{note_stem}-{annotation_id}");
    let json_relative = relative_dir.join(format!("{filename_base}.json"));
    let svg_relative = relative_dir.join(format!("{filename_base}.svg"));
    let json_absolute = absolute_dir.join(format!("{filename_base}.json"));
    let svg_absolute = absolute_dir.join(format!("{filename_base}.svg"));

    atomic_write_text(&json_absolute, &annotation_json)?;
    atomic_write_text(&svg_absolute, &input.annotation_svg)?;

    let annotation = NoteAnnotation {
        id: annotation_id,
        status: AnnotationStatus::Valid,
        content_hash: input.content_hash,
        json_path: path_to_frontmatter_string(&json_relative)?,
        svg_path: path_to_frontmatter_string(&svg_relative)?,
        created_at: now,
        updated_at: now,
    };

    let updated = persist_note_from_input(
        state,
        NoteInput {
            id: saved.id.clone(),
            target_folder: None,
            front_matter: FrontMatter {
                title: saved.front_matter.title.clone(),
                source_type: SourceType::Manual,
                tags: input.tags.unwrap_or_default(),
                auto_generated: true,
                paper: paper.clone(),
                note_type: Some(NoteType::Handwriting),
                annotation: Some(annotation),
                created_at: saved.front_matter.created_at,
                ..Default::default()
            },
            body: String::new(),
        },
    )?;

    let commit_paths = vec![updated.path.clone(), json_absolute, svg_absolute];
    Ok((updated, commit_paths))
}
