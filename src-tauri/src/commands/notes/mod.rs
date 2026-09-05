//! 笔记相关 Tauri 命令，按职责拆分为子模块。
//!
//! 各子模块的 `#[tauri::command]` 函数在此 glob 重导出，
//! 因此 `commands::notes::xxx` 路径保持不变，lib.rs 的 invoke_handler 无需改动。
//! 用 `*` 而非具名导出，是为了一并带出 `#[tauri::command]` 生成的隐藏
//! `__cmd__<name>` 宏（generate_handler! 依赖它），具名 `pub use` 不会带出该宏。

mod agent_draft;
mod annotations;
mod assets;
mod crud;
mod document_preview;
mod encryption;
mod export;
mod git_history;
mod links;
mod resources;
mod search;
mod trash;

pub use annotations::*;
pub use assets::*;
pub use crud::*;
pub use document_preview::*;
pub use encryption::*;
pub use export::*;
pub use git_history::*;
pub use links::*;
pub use resources::*;
pub use search::*;
pub use trash::*;

pub(crate) use agent_draft::{create_handwriting_draft, AgentDraftResponse, HandwritingDraftInput};
pub(crate) use assets::{save_agent_asset, SavedAsset};
pub(crate) use crud::{persist_note_from_input, NoteInput};
