//! 事件日志的读取命令（发布端的查询面）。
//!
//! 这里只读不写：事件的写入发生在真实动作的落点（文件写入、设置保存、
//! 项目实体落库），不提供「手工造事件」的入口——那会让日志失去可信度。

use serde_json::Value;
use tauri::State;

use crate::app_event_log::{self, AppEvent, EventFilter};
use crate::state::AppState;

fn open_events_db(state: &AppState) -> Result<rusqlite::Connection, String> {
    state.open_db()
}

/// 按条件读事件。前端面板用 `order="desc"` 取最新，订阅者用 `afterSeq` 增量拉取。
#[tauri::command]
pub fn list_app_events(
    filter: Option<EventFilter>,
    state: State<'_, AppState>,
) -> Result<Vec<AppEvent>, String> {
    let conn = open_events_db(&state)?;
    app_event_log::list(&conn, &filter.unwrap_or_default())
}

/// 日志尾部 seq：订阅者首次接入时用来决定从哪开始。
#[tauri::command]
pub fn app_events_latest_seq(state: State<'_, AppState>) -> Result<i64, String> {
    let conn = open_events_db(&state)?;
    app_event_log::latest_seq(&conn)
}

/// 总量与按类型计数：用来确认「发布真的在通」，而不是只看一张正在写入的表。
#[tauri::command]
pub fn app_events_stats(state: State<'_, AppState>) -> Result<Value, String> {
    let conn = open_events_db(&state)?;
    app_event_log::stats(&conn)
}

/// 已知事件类型白名单，供前端做筛选项而不用在前端硬编码一份。
#[tauri::command]
pub fn app_event_kinds() -> Vec<&'static str> {
    app_event_log::KNOWN_KINDS.to_vec()
}


/// 归档超过保留期的热日志：先按天追加 NDJSON，校验后再从热表删除。
///
/// 这是唯一会删除事件数据的入口。`retention_days` 只能调整窗口大小，
/// 不能绕过「先落盘再删」的顺序。
#[tauri::command]
pub fn archive_app_events(
    state: State<'_, AppState>,
    retention_days: Option<i64>,
) -> Result<Value, String> {
    let conn = open_events_db(&state)?;
    let days = retention_days.unwrap_or(app_event_log::DEFAULT_RETENTION_DAYS);
    let dir = state.app_data_dir.join("events").join("archive");
    let mut rounds_stats: Vec<app_event_log::ArchiveStats> = Vec::new();
    loop {
        let stats = app_event_log::archive(&conn, &dir, days)?;
        let archived = stats.archived;
        rounds_stats.push(stats);
        if archived == 0 || rounds_stats.len() >= 20 {
            break;
        }
    }
    let archived_total: usize = rounds_stats.iter().map(|stats| stats.archived).sum();
    let rounds = rounds_stats.len();
    let cutoff = rounds_stats.last().map(|stats| stats.cutoff).unwrap_or(0);
    let files: Vec<String> = rounds_stats
        .into_iter()
        .flat_map(|stats| stats.files)
        .collect();
    Ok(serde_json::json!({
        "archived": archived_total,
        "rounds": rounds,
        "cutoff": cutoff,
        "files": files,
        "retentionDays": days,
    }))
}
