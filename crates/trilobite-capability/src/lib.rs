//! Trilobite 底层能力边界：文件、Git、加密、搜索与文档预览。
//!
//! 这里只承载与产品域无关的通用实现；Tauri command 只做参数反序列化与 wiring。
//! Note CRUD 及其存储仍留在 `inknote-storage` / `src-tauri`，后续迁入 legacy。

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
pub use git::{GitCommit, GitCred, GitStatus, GitStorage, NoteCommitInfo, SyncResult};
pub use preview::{preview_document, DocumentPreview};
pub use search::{SearchHit, SearchIndex, SearchQuery};
pub use workspace::{
    list_dir, read_text, resolve_for_create, resolve_in_vault, write_text, write_text_create,
    WorkspaceEntry, WorkspaceWriteResult, MAX_TEXT_BYTES,
};
