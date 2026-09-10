//! Trilobite legacy 兼容层：尚未迁走或被淘汰的 Note 域模型与存储。
//!
//! 这里承载 Note/FrontMatter 模型与 `FsStorage`（Markdown + front matter、回收站、
//! 手写批注元数据）。它属于待淘汰的旧产品域，不是稳定能力边界；迁移完成后应删除。

pub mod error;
pub mod fs;
pub mod note;

pub use error::{Result, StorageError};
pub use fs::FsStorage;
pub use note::{
    AnnotationStatus, FrontMatter, Note, NoteAnnotation, NoteColor, NoteMetadata, NoteType,
    PageMode, PaperStyle, SourceType, TrashNote,
};
