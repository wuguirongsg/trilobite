use trilobite_legacy::{NoteMetadata, TrashNote};
use tauri::State;

use crate::state::AppState;

#[tauri::command]
pub fn list_trash(state: State<'_, AppState>) -> Result<Vec<TrashNote>, String> {
    let vault = state.vault.lock().unwrap();
    vault.fs.list_trash().map_err(|e| e.to_string())
}

#[tauri::command]
pub fn restore_from_trash(trash_id: String, state: State<'_, AppState>) -> Result<NoteMetadata, String> {
    let vault = state.vault.lock().unwrap();
    vault.fs.restore_from_trash(&trash_id).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn purge_trash_note(trash_id: String, state: State<'_, AppState>) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    vault.fs.purge_trash_note(&trash_id).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn cleanup_old_trash(state: State<'_, AppState>) -> Result<usize, String> {
    let vault = state.vault.lock().unwrap();
    vault.fs.cleanup_old_trash().map_err(|e| e.to_string())
}
