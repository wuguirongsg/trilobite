use thiserror::Error;

/// 底层能力（文件、Git、加密、搜索、预览）的统一错误类型。
#[derive(Debug, Error)]
pub enum CapabilityError {
    #[error("IO error: {0}")]
    Io(#[from] std::io::Error),

    #[error("YAML error: {0}")]
    Yaml(String),

    #[error("Git error: {0}")]
    Git(#[from] git2::Error),

    #[error("not found: {0}")]
    NotFound(String),

    #[error("{0}")]
    Other(String),
}

pub type Result<T> = std::result::Result<T, CapabilityError>;
