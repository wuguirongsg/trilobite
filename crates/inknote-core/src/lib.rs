pub mod config;
pub mod error;
pub mod note;

pub use config::{AppConfig, SearchConfig};
pub use error::CoreError;
pub use note::{
    AnnotationStatus, FrontMatter, Note, NoteAnnotation, NoteColor, NoteMetadata, NoteType,
    SourceType, TrashNote,
};
