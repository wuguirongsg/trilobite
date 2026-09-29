use tauri::{Emitter, Manager, State, WebviewWindow};
use trilobite_runtime::config::VoiceConfig;
use crate::state::AppState;

fn require_voice_window(window: &WebviewWindow, state: &AppState) -> Result<(), String> {
    if !matches!(window.label(), "main" | "companion-control") {
        return Err("voice unavailable in this window".into());
    }
    let url = window.url().map_err(|e| e.to_string())?;
    if let Some(ui) = state.ui_serving.lock().map_err(|e| e.to_string())?.as_ref() {
        if url.scheme() == ui.scheme() && url.host_str() == Some("localhost")
            && url.path().starts_with(&format!("/{}/", ui.nonce())) {
            return Ok(());
        }
        return Err("untrusted voice UI".into());
    }
    if let Some(source) = crate::runtime_mode::SourceRuntimeConfig::from_env()? {
        if let Some(expected) = source.ui_url {
            if url.origin() == expected.origin() { return Ok(()); }
            return Err("untrusted voice UI".into());
        }
    }
    if url.scheme() == "tauri" && url.host_str() == Some("localhost")
        || matches!(url.scheme(), "http" | "https") && url.host_str() == Some("tauri.localhost") {
        return Ok(());
    }
    #[cfg(debug_assertions)]
    if url.scheme() == "http" && matches!(url.host_str(), Some("localhost" | "127.0.0.1"))
        && url.port() == Some(1420) { return Ok(()); }
    Err("untrusted voice UI".into())
}

#[derive(serde::Serialize)]
pub struct VoiceContext {
    token: String,
    window_id: String,
    config: VoiceConfig,
    allowed: bool,
    key_saved: bool,
    sidecar_port: Option<u16>,
}

#[tauri::command]
pub async fn get_voice_context(window: WebviewWindow, state: State<'_, AppState>) -> Result<VoiceContext, String> {
    require_voice_window(&window, &state)?;
    let _spawn_guard = state.sidecar_spawn_lock.lock().await;
    let config = state.config.read().map_err(|e| e.to_string())?;
    Ok(VoiceContext {
        token: state.voice_token.read().map_err(|e| e.to_string())?.clone(),
        window_id: window.label().into(),
        config: config.voice.clone(),
        allowed: !state.runtime.is_candidate(),
        key_saved: config.api_key_providers.contains("voice_doubao"),
        sidecar_port: state.runtime.sidecar_port(),
    })
}

#[tauri::command]
pub fn set_voice_config(config: VoiceConfig, window: WebviewWindow, state: State<'_, AppState>) -> Result<(), String> {
    require_voice_window(&window, &state)?;
    if config.asr_provider != "doubao" || config.tts_provider != "doubao"
        || !matches!(config.doubao.asr_resource_id.as_str(), "volc.seedasr.sauc.duration" | "volc.seedasr.sauc.concurrent")
        || config.doubao.tts_resource_id != "seed-tts-2.0"
        || config.doubao.speaker.trim().is_empty() || config.doubao.speaker.len() > 128 {
        return Err("unsupported voice configuration".into());
    }
    state.update_config(|cfg| {
        let revision = cfg.voice.credential_revision;
        cfg.voice = config;
        cfg.voice.credential_revision = revision;
    })?;
    window.app_handle().emit("voice-config-changed", ()).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn claim_voice(window: WebviewWindow, state: State<'_, AppState>) -> Result<(), String> {
    require_voice_window(&window, &state)?;
    window.app_handle().emit("voice-owner-changed", window.label()).map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn apply_voice_config(window: WebviewWindow, state: State<'_, AppState>) -> Result<u16, String> {
    require_voice_window(&window, &state)?;
    if state.runtime.is_candidate() { return Err("候选实例未开放语音，请在主实例测试".into()); }
    if let Some(port) = state.runtime.sidecar_port() {
        let response = reqwest::Client::new().get(format!("http://127.0.0.1:{port}/chat/runs"))
            .timeout(std::time::Duration::from_secs(3)).send().await
            .map_err(|_| "无法确认运行状态，请稍后应用".to_string())?;
        let data: serde_json::Value = response.error_for_status()
            .map_err(|_| "无法确认运行状态".to_string())?.json().await.map_err(|_| "运行状态无效".to_string())?;
        let runs = data.get("runs").and_then(|v| v.as_array()).ok_or("运行状态无效")?;
        if !runs.is_empty() { return Err("请等待当前任务结束后应用语音配置".into()); }
    }
    window.app_handle().emit("voice-config-changed", ()).map_err(|e| e.to_string())?;
    crate::commands::sidecar::restart_sidecar_internal(&state, false).await
}
