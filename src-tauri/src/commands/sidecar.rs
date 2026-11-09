use tauri::State;

use crate::keychain;
use crate::sidecar;
use crate::state::AppState;
use crate::status_telemetry;

pub(crate) fn is_local_llm_provider(provider: &str) -> bool {
    matches!(provider, "ollama" | "llamacpp" | "lmstudio" | "vllm" | "sglang")
}

fn resolve_image_api_key(
    state: &AppState,
    provider: &str,
    image_provider: &str,
    api_key: &Option<String>,
) -> Option<String> {
    if image_provider == provider {
        return api_key.clone();
    }
    let has_key = state
        .config
        .read()
        .ok()
        .map(|cfg| cfg.api_key_providers.contains(image_provider))
        .unwrap_or(false);
    if has_key {
        keychain::read_key(image_provider)
    } else {
        None
    }
}

fn resolve_vision_api_key(
    state: &AppState,
    provider: &str,
    image_provider: &str,
    vision_provider: &str,
    api_key: &Option<String>,
    image_api_key: &Option<String>,
) -> Option<String> {
    if vision_provider == provider {
        return api_key.clone();
    }
    if vision_provider == image_provider {
        return image_api_key.clone();
    }
    let has_key = state
        .config
        .read()
        .ok()
        .map(|cfg| cfg.api_key_providers.contains(vision_provider))
        .unwrap_or(false);
    if has_key {
        keychain::read_key(vision_provider)
    } else {
        None
    }
}

/// 使用当前 config + Keychain 凭据重启 sidecar。
/// `require_api_key = false` 时与启动阶段一致：云端 Provider 无 Key 也照常 spawn。
pub async fn restart_sidecar_internal(
    state: &AppState,
    require_api_key: bool,
) -> Result<u16, String> {
    let _spawn_guard = state.sidecar_spawn_lock.lock().await;
    let (provider, model, base_url, image_config, vision_config) = {
        let cfg = state.config.read().map_err(|e| e.to_string())?;
        (
            cfg.llm.provider.clone(),
            cfg.llm.model.clone(),
            cfg.llm.base_url.clone(),
            cfg.image_generation.clone(),
            cfg.vision.clone(),
        )
    };
    let all_keys = keychain::load_all_keys();
    let api_key = if is_local_llm_provider(&provider) {
        None
    } else if require_api_key {
        Some(all_keys.get(&provider).cloned().ok_or_else(|| format!("尚未保存 {provider} 的 API Key"))?)
    } else {
        all_keys.get(&provider).cloned()
    };
    let image_api_key = resolve_image_api_key(state, &provider, &image_config.provider, &api_key);
    let vision_api_key = resolve_vision_api_key(
        state,
        &provider,
        &image_config.provider,
        &vision_config.provider,
        &api_key,
        &image_api_key,
    );
    state.update_config(|cfg| {
        if api_key.is_some() {
            cfg.api_key_providers.insert(provider.clone());
        }
        if image_api_key.is_some() {
            cfg.api_key_providers.insert(image_config.provider.clone());
        }
        if vision_api_key.is_some() {
            cfg.api_key_providers.insert(vision_config.provider.clone());
        }
    })?;

    let vault_path = state
        .vault
        .lock()
        .map_err(|e| e.to_string())?
        .root
        .to_string_lossy()
        .into_owned();
    let project_id = state.active_project_id();
    let app_data_dir = state.app_data_dir.to_string_lossy().into_owned();

    let (
        search_engine,
        google_cse_id,
        science_enabled,
        solvers_enabled,
        max_tool_rounds,
        reflection_before_save,
    ) = {
        let cfg = state.config.read().map_err(|e| e.to_string())?;
        (
            cfg.search.engine.clone(),
            cfg.search.google_cse_id.clone(),
            cfg.science_enabled,
            cfg.solvers_enabled,
            cfg.max_tool_rounds,
            cfg.reflection_before_save,
        )
    };

    let host_port = state
        .host_port
        .lock()
        .map_err(|e| e.to_string())?
        .ok_or_else(|| "host api 未启动，请重启应用".to_string())?;
    let host_token = state
        .host_token
        .lock()
        .map_err(|e| e.to_string())?
        .clone()
        .ok_or_else(|| "host api token 未就绪，请重启应用".to_string())?;

    state.runtime.kill_sidecar().await;

    let (custom_providers, custom_providers_payload) = {
        let cfg = state.config.read().map_err(|e| e.to_string())?;
        (cfg.custom_providers.clone(), cfg.custom_providers_payload())
    };
    let voice_config = state.config.read().map_err(|e| e.to_string())?.voice.clone();
    let voice_token = uuid::Uuid::new_v4().to_string();
    *state.voice_token.write().map_err(|e| e.to_string())? = voice_token.clone();

    let handle = sidecar::spawn_sidecar(
        &provider,
        &model,
        base_url.as_deref(),
        api_key.as_deref(),
        &vault_path,
        &app_data_dir,
        &project_id,
        &state.resource_dir,
        host_port,
        &host_token,
        &search_engine,
        &google_cse_id,
        &image_config.provider,
        &image_config.model,
        image_config.base_url.as_deref(),
        image_api_key.as_deref(),
        &image_config.size,
        &image_config.quality,
        vision_config.enabled,
        &vision_config.provider,
        &vision_config.model,
        vision_config.base_url.as_deref(),
        vision_api_key.as_deref(),
        science_enabled,
        solvers_enabled,
        max_tool_rounds,
        reflection_before_save,
        &all_keys,
        &custom_providers,
        &custom_providers_payload,
        &voice_config,
        &voice_token,
        !state.runtime.is_candidate(),
    )
    .await?;
    let port = handle.port;
    state.runtime.install_sidecar(Box::new(handle)).await;
    Ok(port)
}

#[tauri::command]
pub async fn test_llm_endpoint(base_url: String) -> Result<(), String> {
    let endpoint = base_url.trim().trim_end_matches('/');
    if endpoint.is_empty() {
        return Err("Endpoint 不能为空".into());
    }
    let url = format!("{endpoint}/models");
    let response = reqwest::Client::new()
        .get(&url)
        .timeout(std::time::Duration::from_secs(3))
        .send()
        .await
        .map_err(|e| format!("无法连接本地模型服务：{e}"))?;
    if response.status().is_success() {
        Ok(())
    } else {
        Err(format!("本地模型服务返回 HTTP {}", response.status()))
    }
}

/// 返回 sidecar 监听端口，未启动时返回 null。
#[tauri::command]
pub async fn get_sidecar_port(state: State<'_, AppState>) -> Result<Option<u16>, String> {
    Ok(state.runtime.sidecar_port())
}

/// 向 sidecar /health 发送 ping，返回是否可达。
#[tauri::command]
pub async fn ping_sidecar(state: State<'_, AppState>) -> Result<bool, String> {
    let port = match state.runtime.sidecar_port() {
        Some(p) => p,
        None => return Ok(false),
    };
    let url = format!("http://127.0.0.1:{port}/health");
    let ok = reqwest::Client::new()
        .get(&url)
        .timeout(std::time::Duration::from_secs(2))
        .send()
        .await
        .map(|r| r.status().is_success())
        .unwrap_or(false);
    Ok(ok)
}

#[derive(serde::Serialize)]
pub struct StatusTelemetry {
    pub latency_ms: Option<u32>,
    pub sidecar_cpu_pct: Option<f32>,
    pub memory_mb: Option<u32>,
    pub error_count: u32,
    pub encoding: String,
}

#[tauri::command]
pub async fn get_status_telemetry(
    file_path: Option<String>,
    state: State<'_, AppState>,
) -> Result<StatusTelemetry, String> {
    let port = state.runtime.sidecar_port();
    let sidecar_pid = state.runtime.sidecar_pid();
    let latency_ms = match port {
        Some(port) => status_telemetry::measure_health_latency(port).await,
        None => None,
    };
    let sidecar_cpu_pct = sidecar_pid.and_then(status_telemetry::cpu_percent);
    let sidecar_rss = sidecar_pid.and_then(status_telemetry::rss_bytes).unwrap_or(0);
    let host_rss = status_telemetry::rss_bytes(std::process::id()).unwrap_or(0);
    let total_rss = host_rss.saturating_add(sidecar_rss);
    let memory_mb = if total_rss == 0 {
        None
    } else {
        Some((total_rss / (1024 * 1024)) as u32)
    };
    let error_count = crate::logging::read_recent_entries(
        &state.app_data_dir,
        None,
        Some("error"),
        None,
        200,
    )
    .map(|entries| entries.len() as u32)
    .unwrap_or(0);
    let encoding = file_path
        .as_deref()
        .and_then(status_telemetry::detect_file_encoding)
        .unwrap_or("UTF-8")
        .to_string();
    Ok(StatusTelemetry {
        latency_ms,
        sidecar_cpu_pct,
        memory_mb,
        error_count,
        encoding,
    })
}

pub async fn notify_sidecar_workspace(
    state: &AppState,
    vault_path: &str,
    project_id: &str,
) {
    let Some(port) = state.runtime.sidecar_port() else {
        return;
    };
    match reqwest::Client::new()
        .post(format!("http://127.0.0.1:{port}/workspace/activate"))
        .json(&serde_json::json!({
            "vault_path": vault_path,
            "project_id": project_id,
        }))
        .timeout(std::time::Duration::from_secs(2))
        .send()
        .await
    {
        Ok(response) if response.status().is_success() => {}
        Ok(response) => tracing::warn!(
            "sidecar workspace activate HTTP {}",
            response.status()
        ),
        Err(error) => tracing::warn!("sidecar workspace activate failed: {error}"),
    }
}

/// 使用当前 config + Keychain 凭据重启 sidecar，使 Agent 立即应用新模型。
#[tauri::command]
pub async fn restart_sidecar(state: State<'_, AppState>) -> Result<u16, String> {
    restart_sidecar_internal(&state, true).await
}
