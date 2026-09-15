use tauri::State;

use crate::logging::UiLogEntry;
use crate::state::AppState;

/// Append forwarded UI console entries to the unified UI JSONL log.
#[tauri::command]
pub fn write_ui_logs(entries: Vec<UiLogEntry>, state: State<'_, AppState>) -> Result<(), String> {
    crate::logging::append_ui_entries(&state.app_data_dir, &entries)
}
