use tauri::State;

use crate::logging::UiLogEntry;
use crate::state::AppState;

/// Append forwarded UI console entries to the unified UI JSONL log.
#[tauri::command]
pub fn write_ui_logs(entries: Vec<UiLogEntry>, state: State<'_, AppState>) -> Result<(), String> {
    crate::logging::append_ui_entries(&state.app_data_dir, &entries)
}

/// Read-only, bounded lookup over the unified host/sidecar/ui logs.
#[tauri::command]
pub fn read_logs(
    source: Option<String>,
    level: Option<String>,
    pattern: Option<String>,
    limit: Option<usize>,
    state: State<'_, AppState>,
) -> Result<Vec<serde_json::Value>, String> {
    crate::logging::read_recent_entries(
        &state.app_data_dir,
        source.as_deref(),
        level.as_deref(),
        pattern.as_deref(),
        limit.unwrap_or(50),
    )
}
