use chrono::{DateTime, NaiveDate, NaiveDateTime, Utc};
use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Note {
    pub id: String,
    pub path: PathBuf,
    pub front_matter: FrontMatter,
    pub body: String,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct FrontMatter {
    #[serde(default)]
    pub title: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub date: Option<NaiveDate>,
    /// 笔记创建时间，持久化到 front matter 以防文件系统时间丢失
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "de_optional_dt"
    )]
    pub created_at: Option<DateTime<Utc>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source: Option<String>,
    #[serde(default)]
    pub source_type: SourceType,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tags: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub color: Option<NoteColor>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub paper: Option<PaperStyle>,
    #[serde(default)]
    pub auto_generated: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary: Option<String>,
    /// BlockNote 编辑器的完整 JSON 块数据，用于无损保存富文本样式
    #[serde(skip_serializing_if = "Option::is_none")]
    pub blocknote_content: Option<String>,
    /// 当前笔记的手写批注层元数据。批注内容保存为 Vault 内的 JSON/SVG 资源。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub annotation: Option<NoteAnnotation>,
    /// 回收站：原始 notes_dir 相对路径（仅回收站文件使用）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub trash_original_id: Option<String>,
    /// 回收站：删除时间戳
    #[serde(skip_serializing_if = "Option::is_none")]
    pub deleted_at_trash: Option<DateTime<Utc>>,
    /// 笔记是否已加密
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub encrypted: bool,
    /// AES-GCM nonce（base64，12字节，仅加密笔记有值）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub encrypted_nonce: Option<String>,
    /// Argon2id salt（base64，16字节，仅加密笔记有值）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub encrypted_salt: Option<String>,
    /// 笔记布局模式：None / Single = 连续滚动；Multi = A4 多页视图
    #[serde(skip_serializing_if = "Option::is_none")]
    pub page_mode: Option<PageMode>,
    /// 笔记类型：None = 普通笔记；Handwriting = 纯手写画布
    #[serde(skip_serializing_if = "Option::is_none")]
    pub note_type: Option<NoteType>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(rename_all = "snake_case")]
pub enum PageMode {
    #[default]
    Single,
    Multi,
}

/// 回收站笔记元数据（传给前端）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrashNote {
    pub trash_id: String,
    pub original_id: String,
    pub title: String,
    pub deleted_at: DateTime<Utc>,
    pub tags: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum SourceType {
    #[default]
    Manual,
    Webpage,
    Video,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum NoteColor {
    Red,
    Orange,
    Yellow,
    Green,
    Cyan,
    Blue,
    Purple,
    Gray,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum PaperStyle {
    Lined,
    Grid,
    Dot,
    Cornell,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum NoteType {
    Handwriting,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum AnnotationStatus {
    Valid,
    Invalid,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NoteAnnotation {
    pub id: String,
    pub status: AnnotationStatus,
    pub content_hash: String,
    pub json_path: String,
    pub svg_path: String,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

/// 传入前端或 IPC 的轻量元数据（不含正文）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NoteMetadata {
    pub id: String,
    pub title: String,
    pub path: PathBuf,
    pub tags: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub color: Option<NoteColor>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub paper: Option<PaperStyle>,
    pub updated_at: DateTime<Utc>,
    /// 摘要：优先取 front_matter.summary，否则从 body 首段截取；加密笔记不暴露
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary: Option<String>,
    /// 笔记是否已加密（前端用于显示锁图标）
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub encrypted: bool,
    /// 笔记类型（前端用于显示专属图标）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub note_type: Option<NoteType>,
    /// 手写批注 SVG 绝对路径（仅手写笔记有值，由 fs.rs 注入，用于 Gallery 预览）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub annotation_svg_path: Option<String>,
}

/// 容错 deserializer：先尝试 RFC3339（含时区），回退到无时区格式（视为 UTC）。
/// 用于兼容 Python agent 早期生成的 `created_at: "2026-06-12T15:12:00"` 格式。
fn de_optional_dt<'de, D>(deserializer: D) -> Result<Option<DateTime<Utc>>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    use serde::Deserialize;
    let s: Option<String> = Option::deserialize(deserializer)?;
    Ok(s.and_then(|s| {
        if let Ok(dt) = DateTime::parse_from_rfc3339(&s) {
            return Some(dt.with_timezone(&Utc));
        }
        if let Ok(ndt) = NaiveDateTime::parse_from_str(&s, "%Y-%m-%dT%H:%M:%S") {
            return Some(ndt.and_utc());
        }
        None
    }))
}

fn extract_body_preview(body: &str) -> Option<String> {
    body.lines()
        .map(str::trim)
        .find(|l| !l.is_empty() && !l.starts_with('#'))
        .map(|l| {
            let stripped = l.trim_start_matches(|c| matches!(c, '*' | '-' | '>' | ' '));
            let s: String = stripped.chars().take(100).collect();
            s
        })
        .filter(|s| !s.is_empty())
}

impl From<&Note> for NoteMetadata {
    fn from(note: &Note) -> Self {
        let summary = if note.front_matter.encrypted {
            None
        } else {
            note.front_matter
                .summary
                .clone()
                .or_else(|| extract_body_preview(&note.body))
        };
        NoteMetadata {
            id: note.id.clone(),
            title: note.front_matter.title.clone(),
            path: note.path.clone(),
            tags: note.front_matter.tags.clone(),
            color: note.front_matter.color.clone(),
            paper: note.front_matter.paper.clone(),
            updated_at: note.updated_at,
            summary,
            encrypted: note.front_matter.encrypted,
            note_type: note.front_matter.note_type.clone(),
            annotation_svg_path: None, // 由 fs.rs 注入绝对路径
        }
    }
}
