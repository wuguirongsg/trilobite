//! Trilobite 底层能力边界：文件、Git、加密、搜索与文档预览。
//!
//! 这里只承载与产品域无关的通用实现；Tauri command 只做参数反序列化与 wiring。
//! Host 配置位于 `trilobite-runtime`。

pub mod encryption;
pub mod error;
pub mod git;
pub mod preview;
pub mod search;
pub mod workspace;

pub use encryption::{
    decrypt, decrypt_with_key, derive_key_from_salt_b64, encrypt, encrypt_with_raw_key,
    EncryptedPayload,
};
pub use error::{CapabilityError, Result};
pub use git::{
    GitCommit, GitCred, GitFileDiff, GitStatus, GitStorage, NoteCommitInfo, SyncResult,
};
pub use preview::{preview_document, DocumentPreview};
pub use search::{SearchHit, SearchIndex, SearchQuery};
pub use workspace::{
    copy_entry, create_directory, create_text_file, delete_entry, import_external_entry, list_dir,
    move_entry, read_text, rename_entry, resolve_for_create, resolve_in_vault, resolve_in_roots,
    search_file_names, write_text, write_text_create, write_text_in_roots, TrustedRootSpec,
    WorkspaceEntry, WorkspaceWriteResult, MAX_TEXT_BYTES,
};
