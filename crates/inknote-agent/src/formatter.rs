use chrono::Utc;
use inknote_core::{FrontMatter, Note};
use inknote_ingestion::RawContent;
use std::path::PathBuf;

/// 无 LLM 时从原始抓取内容直接构建笔记（标题/正文不经 AI 处理）
pub fn build_note_from_raw(raw: &RawContent) -> Note {
    let now = Utc::now();
    let date = now.date_naive();
    let filename = format!("{}.md", file_stem_from_title(&raw.title));
    let rel_path = PathBuf::from(&filename);

    Note {
        id: rel_path.to_string_lossy().into_owned(),
        path: rel_path,
        front_matter: FrontMatter {
            title: raw.title.clone(),
            date: Some(date),
            created_at: Some(now),
            source: Some(raw.url.clone()),
            source_type: raw.source_type.clone(),
            tags: vec![],
            auto_generated: false,
            summary: None,
            blocknote_content: None,
            ..Default::default()
        },
        body: raw.text.clone(),
        created_at: now,
        updated_at: now,
    }
}

fn file_stem_from_title(title: &str) -> String {
    let cleaned: String = title
        .trim()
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
