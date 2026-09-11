//! Note 域剩余的 Tauri 命令：工作区资源、文档预览与全文搜索。
//!
//! 各子模块的 `#[tauri::command]` 函数在此 glob 重导出，
//! 因此 `commands::notes::xxx` 路径保持不变，lib.rs 的 invoke_handler 无需改动。
//! 用 `*` 而非具名导出，是为了一并带出 `#[tauri::command]` 生成的隐藏
//! `__cmd__<name>` 宏（generate_handler! 依赖它），具名 `pub use` 不会带出该宏。

mod assets;
mod document_preview;
mod resources;
mod search;

pub use assets::*;
pub use document_preview::*;
pub use resources::*;
pub use search::*;

pub(crate) use assets::{save_agent_asset, SavedAsset};
