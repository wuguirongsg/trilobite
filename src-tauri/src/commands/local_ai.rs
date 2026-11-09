//! 本地 llama.cpp 生命周期的窄 Tauri 接口。

use trilobite_runtime::config::LlmProfile;
use tauri::{AppHandle, Emitter, Manager, State};

use crate::local_ai::LocalAiStatus;
use crate::state::AppState;

const LOCAL_AI_STATUS_EVENT: &str = "local-ai-status";

#[tauri::command]
pub async fn get_local_ai_status(state: State<'_, AppState>) -> Result<LocalAiStatus, String> {
    Ok(state.local_ai.status().await)
}

/// 只接受已签名 catalog 的 GGUF artifact ID；成功返回前已完成 health、models 与
/// 最小 completion 三段探活。这里不修改当前 LLM provider，避免启动失败半切换。
#[tauri::command]
pub async fn start_local_ai(
    model_id: String,
    context_tokens: Option<u32>,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<LocalAiStatus, String> {
    let (status, should_start) = state.local_ai.begin_start(&model_id).await?;
    let _ = app.emit(LOCAL_AI_STATUS_EVENT, status.clone());
    if !should_start {
        return Ok(status);
    }

    let app_data_dir = state.app_data_dir.clone();
    let app_for_task = app.clone();
    tauri::async_runtime::spawn(async move {
        let state = app_for_task.state::<AppState>();
        match state
            .local_ai
            .start(&app_data_dir, &model_id, context_tokens)
            .await
        {
            Ok(status) => {
                if let Err(error) = activate_local_ai(&state, &status).await {
                    state
                        .local_ai
                        .append_log(format!("服务已启动，但未能切换为当前 AI：{error}"))
                        .await;
                } else {
                    state
                        .local_ai
                        .append_log("已设为 Trilobite 当前 AI 服务")
                        .await;
                }
            }
            Err(error) => state.local_ai.fail_start(error).await,
        }
        let _ = app_for_task.emit(LOCAL_AI_STATUS_EVENT, state.local_ai.status().await);
    });
    Ok(status)
}

#[tauri::command]
pub async fn stop_local_ai(state: State<'_, AppState>) -> Result<LocalAiStatus, String> {
    state.local_ai.stop().await
}

async fn activate_local_ai(state: &AppState, status: &LocalAiStatus) -> Result<(), String> {
    let alias = status
        .alias
        .as_deref()
        .ok_or("本地 AI 未返回模型别名".to_string())?;
    let base_url = status
        .base_url
        .as_deref()
        .ok_or("本地 AI 未返回服务地址".to_string())?;
    state.update_config(|cfg| {
        cfg.llm.provider = "llamacpp".to_string();
        cfg.llm.model = alias.to_string();
        cfg.llm.base_url = Some(base_url.to_string());
        cfg.set_llm_profile(
            "llamacpp",
            LlmProfile {
                model: alias.to_string(),
                base_url: Some(base_url.to_string()),
                reasoning_effort: trilobite_runtime::config::default_reasoning_effort(),
                max_output_tokens: None,
                temperature: None,
                context_window_tokens: None,
                protocol: None,
            },
        );
    })?;
    crate::commands::sidecar::restart_sidecar_internal(state, true)
        .await
        .map(|_| ())
}
