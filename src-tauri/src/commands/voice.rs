use tauri::{Emitter, Manager, State, WebviewWindow};
use trilobite_runtime::config::VoiceConfig;
use crate::state::AppState;

#[cfg(debug_assertions)]
fn configured_dev_origin_matches(url: &tauri::Url, configured: Option<&tauri::Url>) -> bool {
    configured.is_some_and(|expected| {
        matches!(expected.scheme(), "http" | "https")
            && matches!(expected.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"))
            && url.origin() == expected.origin()
    })
}

pub(crate) fn require_voice_window(window: &WebviewWindow, state: &AppState) -> Result<(), String> {
    if !matches!(window.label(), "main" | "companion-control" | "observation-preview") {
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
    if configured_dev_origin_matches(&url, window.app_handle().config().build.dev_url.as_ref()) {
        return Ok(());
    }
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
    window_visible: bool,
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
        window_visible: window.is_visible().unwrap_or(false) && !window.is_minimized().unwrap_or(true),
    })
}

#[tauri::command]
pub fn set_voice_config(config: VoiceConfig, window: WebviewWindow, state: State<'_, AppState>) -> Result<(), String> {
    require_voice_window(&window, &state)?;
    const PROVIDERS: [&str; 2] = ["doubao", "local"];
    if !PROVIDERS.contains(&config.asr_provider.as_str())
        || !PROVIDERS.contains(&config.tts_provider.as_str())
    {
        return Err("unsupported voice provider".into());
    }
    if !matches!(config.doubao.asr_resource_id.as_str(), "volc.seedasr.sauc.duration" | "volc.seedasr.sauc.concurrent")
        || config.doubao.tts_resource_id != "seed-tts-2.0"
        || config.doubao.speaker.trim().is_empty() || config.doubao.speaker.len() > 128 {
        return Err("unsupported voice configuration".into());
    }
    if config.local.engine_python.len() > 1024 || config.local.models_root.len() > 1024 {
        return Err("local voice path too long".into());
    }
    if !(1..=8).contains(&config.local.num_threads) {
        return Err("local voice num_threads out of range".into());
    }
    if !(config.local.request_timeout_seconds > 0.0 && config.local.request_timeout_seconds <= 600.0) {
        return Err("local voice timeout out of range".into());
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

#[cfg(all(test, debug_assertions))]
mod tests {
    use super::configured_dev_origin_matches;
    use tauri::Url;

    #[test]
    fn voice_accepts_current_configured_development_origin() {
        let config: serde_json::Value = serde_json::from_str(include_str!("../../tauri.conf.json")).unwrap();
        let dev_url = Url::parse(config["build"]["devUrl"].as_str().unwrap()).unwrap();
        for page in ["/", "/companion.html", "/settings"] {
            assert!(configured_dev_origin_matches(&dev_url.join(page).unwrap(), Some(&dev_url)));
        }
    }

    #[test]
    fn voice_tracks_configured_port_and_rejects_other_origins() {
        let configured = Url::parse("http://localhost:31420").unwrap();
        for untrusted in ["http://localhost:1420", "http://localhost:31421", "https://localhost:31420",
                          "http://127.0.0.1:31420", "http://example.com:31420"] {
            assert!(!configured_dev_origin_matches(&Url::parse(untrusted).unwrap(), Some(&configured)));
        }
        let changed = Url::parse("http://127.0.0.1:45678").unwrap();
        assert!(configured_dev_origin_matches(&changed.join("/companion.html").unwrap(), Some(&changed)));
        assert!(!configured_dev_origin_matches(&configured, Some(&changed)));
        assert!(!configured_dev_origin_matches(&configured, None));
        let remote = Url::parse("https://example.com:31420").unwrap();
        assert!(!configured_dev_origin_matches(&remote, Some(&remote)));
    }
}
