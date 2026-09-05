pub mod encryption;
pub mod error;
pub mod fs;
pub mod git;
pub mod search;

pub use encryption::{decrypt, decrypt_with_key, derive_key_from_salt_b64, encrypt, encrypt_with_raw_key, EncryptedPayload};
pub use error::StorageError;
pub use fs::FsStorage;
pub use git::{GitCommit, GitCred, GitStatus, GitStorage, NoteCommitInfo, SyncResult};
pub use inknote_core::TrashNote;
pub use search::{SearchHit, SearchIndex, SearchQuery};
