//! UI generation 的构建、晋升与回退命令。

use std::path::PathBuf;

use tauri::{AppHandle, Manager, State};

use crate::generation::{self, GenerationRecord};
use crate::state::AppState;

/// 对指定 generation 的 `ui/` 源码执行 UI-only build，校验后原子晋升为 active。
#[tauri::command]
pub async fn promote_ui_generation(
    source_ui_root: String,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<GenerationRecord, String> {
    let ui_root = PathBuf::from(source_ui_root.trim());
    if !ui_root.is_absolute() || !ui_root.is_dir() {
        return Err("source_ui_root 必须是存在的绝对路径".to_string());
    }
    let data_root = state.app_data_dir.clone();
    let id = generation::next_generation_id();
    let build_root = ui_root.clone();
    // 受管 Node/工具链优先；缺省时回退源码 node_modules 与系统 node。
    let managed_node = crate::runtime_install::resolve_managed_node(&data_root).await;
    let toolchain = crate::runtime_install::resolve_installed_ui_toolchain(&data_root)
        .await
        .ok()
        .map(|root| root.join("node_modules"));
    let record = tauri::async_runtime::spawn_blocking(move || {
        generation::promote_generation(&data_root, &id, |staging| {
            generation::build_ui_dist(
                &build_root,
                staging,
                managed_node.as_deref(),
                toolchain.as_deref(),
            )
        })
    })
    .await
    .map_err(|error| format!("UI-only build 任务失败: {error}"))??;

    apply_serving_root(&state, &record)?;
    reload_main_window(&app);
    Ok(record)
}

/// 显式回退 active 到 previous-good；没有可回退记录时返回 null。
#[tauri::command]
pub async fn rollback_ui_generation(
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<Option<GenerationRecord>, String> {
    let data_root = state.app_data_dir.clone();
    let mut pointer = generation::load_pointer(&data_root)?;
    if !generation::rollback(&mut pointer) {
        return Ok(None);
    }
    generation::save_pointer(&pointer, &data_root)?;
    let record = pointer.active.clone();
    if let Some(active) = record.as_ref() {
        apply_serving_root(&state, active)?;
    }
    reload_main_window(&app);
    Ok(record)
}

fn apply_serving_root(state: &AppState, record: &GenerationRecord) -> Result<(), String> {
    let serving = state
        .ui_serving
        .lock()
        .map_err(|error| error.to_string())?
        .clone();
    if let Some(serving) = serving {
        serving.set_dist_root(&record.ui_dist)?;
    }
    Ok(())
}

fn reload_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.eval("window.location.reload()");
    }
}
