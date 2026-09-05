use inknote_storage::{SearchHit, SearchQuery};
use serde::Deserialize;
use tauri::State;

use crate::state::AppState;

/// 搜索参数（从前端传入）
#[derive(Debug, Deserialize)]
pub struct SearchInput {
    /// 全文关键词（可选）
    pub text: Option<String>,
    /// 标签过滤（AND 逻辑，可选）
    pub tags: Option<Vec<String>>,
    /// 开始日期（Unix 秒，可选）
    pub date_from: Option<i64>,
    /// 结束日期（Unix 秒，可选）
    pub date_to: Option<i64>,
    /// 最多返回条数（默认 50）
    pub limit: Option<usize>,
}

#[tauri::command]
pub fn search_notes(input: SearchInput, state: State<'_, AppState>) -> Result<Vec<SearchHit>, String> {
    let query = SearchQuery {
        text: input.text,
        tags: input.tags.unwrap_or_default(),
        date_from: input.date_from,
        date_to: input.date_to,
    };
    let limit = input.limit.unwrap_or(50).min(200);
    let idx = state.search.lock().unwrap();
    idx.search(&query, limit).map_err(|e| e.to_string())
}
