//! 受信运行时 artifact 的 Tauri 命令。
//!
//! UI 只传 artifact ID；URL、目标路径和哈希均来自已验签并缓存的 manifest。

use std::path::Path;

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager, State};

use crate::runtime_download::{
    cache_verified_artifact, download_artifact, has_cached_verification, sha256_matches,
    DownloadProgress, DownloadStage, DOWNLOAD_CANCELLED,
};
use crate::runtime_hardware::{
    probe_hardware, recommend_model, HardwareProfile, ModelRecommendation, RecommendationLevel,
};
use crate::runtime_install::{
    current_target, is_runtime_artifact_ready, managed_artifact_path, prepare_runtime_artifact,
};
use crate::runtime_manifest::{
    ensure_release_manifest, load_cached_release_manifest, refresh_release_manifest, ArtifactKind,
    ArtifactSourceProvider, RuntimeArtifact,
};
use crate::state::AppState;

const RUNTIME_DOWNLOAD_EVENT: &str = "runtime-download-progress";

#[derive(Debug, Clone, Serialize)]
pub struct RuntimeArtifactStatus {
    pub id: String,
    pub kind: ArtifactKind,
    pub version: String,
    pub target: String,
    pub installed: bool,
    pub verification_pending: bool,
    pub path: Option<String>,
    pub sources: Vec<ArtifactSourceProvider>,
    pub license_url: String,
    pub license_acceptance_required: bool,
    pub model: Option<crate::runtime_manifest::LocalModelMetadata>,
    pub recommendation: Option<ModelRecommendation>,
    /// 用户自添加的模型：可以删除，且不做 SHA-256 校验。
    pub user_defined: bool,
}

#[derive(Debug, Clone, Serialize)]
struct RuntimeDownloadEvent {
    pub phase: &'static str,
    #[serde(flatten)]
    pub progress: DownloadProgress,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
struct RuntimeArtifactVerificationEvent {
    artifact_id: String,
    installed: bool,
    error: Option<String>,
}

const RUNTIME_VERIFICATION_EVENT: &str = "runtime-artifact-verification";

#[tauri::command]
pub fn prepare_bundled_runtime(app: AppHandle, state: State<'_, AppState>) -> Result<(), String> {
    // 源码运行时使用源码 sidecar，不部署发行包内嵌 Agent/Chromium；此时也不在
    // `.app` bundle 内，`resource_dir()` 会返回 unknown path。
    if crate::runtime_mode::source_sidecar_root(&state.app_data_dir)?.is_some() {
        return Ok(());
    }
    let resource_dir = app
        .path()
        .resource_dir()
        .map_err(|error| format!("读取应用资源目录失败: {error}"))?;
    crate::runtime_manifest::bootstrap_bundled_runtime(&state.app_data_dir, &resource_dir)?;
    Ok(())
}

/// 首次启动准备页使用：运行时已部署后，以允许尚未配置 API Key 的模式启动 sidecar。
#[tauri::command]
pub async fn start_bundled_sidecar(state: State<'_, AppState>) -> Result<u16, String> {
    // Host API 在应用 setup 阶段异步启动；给它一小段确定的等待时间，避免首启竞态。
    for _ in 0..100 {
        if state
            .host_port
            .lock()
            .map_err(|error| format!("读取 Host API 状态失败: {error}"))?
            .is_some()
        {
            return crate::commands::sidecar::restart_sidecar_internal(&state, false).await;
        }
        tokio::time::sleep(std::time::Duration::from_millis(100)).await;
    }
    Err("Host API 启动超时，请退出 Trilobite 后重新打开".to_string())
}

#[tauri::command]
pub async fn list_runtime_artifacts(
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<Vec<RuntimeArtifactStatus>, String> {
    let manifest = ensure_release_manifest(&state.app_data_dir).await?;
    collect_artifact_statuses(&app, &state.app_data_dir, &manifest).await
}

/// 页面上的模型列表 = 签名清单里当前平台的 artifact + 用户自添加的模型。
async fn collect_artifact_statuses(
    app: &AppHandle,
    app_data_dir: &Path,
    manifest: &crate::runtime_manifest::RuntimeManifest,
) -> Result<Vec<RuntimeArtifactStatus>, String> {
    let mut statuses = Vec::new();
    for artifact in manifest.artifacts.iter().filter(|a| artifact_matches_current_target(a)) {
        statuses.push(artifact_status(app, app_data_dir, artifact).await?);
    }
    for model in crate::user_models::load(app_data_dir)? {
        statuses.push(user_model_status(app_data_dir, &model));
    }
    Ok(statuses)
}

/// 用户模型只确认文件存在，不做内容校验。
fn user_model_status(app_data_dir: &Path, model: &crate::user_models::UserModel) -> RuntimeArtifactStatus {
    let path = crate::user_models::model_path(app_data_dir, model);
    let installed = path.is_file();
    let artifact = crate::user_models::to_artifact(model);
    RuntimeArtifactStatus {
        id: artifact.id,
        kind: artifact.kind,
        version: artifact.version,
        target: artifact.target,
        installed,
        verification_pending: false,
        path: installed.then(|| path.to_string_lossy().into_owned()),
        sources: artifact.sources.iter().map(|source| source.provider.clone()).collect(),
        license_url: String::new(),
        license_acceptance_required: false,
        model: artifact.model,
        recommendation: None,
        user_defined: true,
    }
}

#[tauri::command]
pub fn get_local_hardware_profile(state: State<'_, AppState>) -> HardwareProfile {
    probe_hardware(&state.app_data_dir)
}

/// 返回当前实例的身份与已登记子进程回执（instance id、generation、数据根、PID、endpoint）。
#[tauri::command]
pub fn get_runtime_instance_receipt(
    state: State<'_, AppState>,
) -> crate::runtime::InstanceReceipt {
    state.runtime.receipt()
}

#[tauri::command]
pub async fn list_local_model_recommendations(
    state: State<'_, AppState>,
) -> Result<Vec<ModelRecommendation>, String> {
    let manifest = ensure_release_manifest(&state.app_data_dir).await?;
    let profile = probe_hardware(&state.app_data_dir);
    Ok(manifest
        .artifacts
        .iter()
        .filter_map(|artifact| recommend_model(artifact, &profile))
        .collect())
}

#[tauri::command]
pub async fn refresh_runtime_manifest(
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<Vec<RuntimeArtifactStatus>, String> {
    // 发布清单暂时不可达（例如 draft Release 尚未上传 asset）时，保留随安装包
    // 验签并缓存的目录，不能让“刷新”把已可用的本地 AI 页面变成错误页。
    let manifest = match refresh_release_manifest(&state.app_data_dir).await {
        Ok(manifest) => manifest,
        Err(_) => load_cached_release_manifest(&state.app_data_dir)?,
    };
    collect_artifact_statuses(&app, &state.app_data_dir, &manifest).await
}

#[tauri::command]
pub async fn install_runtime_artifact(
    artifact_id: String,
    source_provider: Option<ArtifactSourceProvider>,
    license_accepted: Option<bool>,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<RuntimeArtifactStatus, String> {
    let artifact_id = artifact_id.trim().to_string();
    if artifact_id.is_empty() {
        return Err("artifact ID 不能为空".to_string());
    }
    let cancel_receiver = {
        let mut active = state
            .runtime_downloads
            .lock()
            .map_err(|error| format!("读取运行时下载状态失败: {error}"))?;
        let (cancel_sender, cancel_receiver) = tokio::sync::watch::channel(false);
        if active.insert(artifact_id.clone(), cancel_sender).is_some() {
            return Err(format!("artifact {artifact_id} 已在下载中"));
        }
        cancel_receiver
    };

    let app_data_dir = state.app_data_dir.clone();
    let result = install_artifact(
        &app_data_dir,
        &artifact_id,
        source_provider,
        license_accepted.unwrap_or(false),
        &app,
        cancel_receiver,
    )
    .await;
    if let Ok(mut active) = state.runtime_downloads.lock() {
        active.remove(&artifact_id);
    }
    result
}

#[tauri::command]
pub fn cancel_runtime_artifact_download(
    artifact_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let artifact_id = artifact_id.trim();
    let active = state
        .runtime_downloads
        .lock()
        .map_err(|error| format!("读取运行时下载状态失败: {error}"))?;
    let sender = active
        .get(artifact_id)
        .ok_or_else(|| format!("artifact {artifact_id} 当前没有下载任务"))?;
    sender
        .send(true)
        .map_err(|_| format!("artifact {artifact_id} 下载任务已结束"))
}

async fn install_artifact(
    app_data_dir: &Path,
    artifact_id: &str,
    source_provider: Option<ArtifactSourceProvider>,
    license_accepted: bool,
    app: &AppHandle,
    cancel: tokio::sync::watch::Receiver<bool>,
) -> Result<RuntimeArtifactStatus, String> {
    let manifest = ensure_release_manifest(app_data_dir).await?;
    let artifact = manifest
        .artifacts
        .iter()
        .find(|artifact| artifact.id == artifact_id)
        .cloned()
        .ok_or_else(|| format!("受信运行时清单中不存在 artifact {artifact_id}"))?;
    if !artifact_matches_current_target(&artifact) {
        return Err(format!(
            "artifact {} 的目标 {} 不支持当前平台 {}",
            artifact.id,
            artifact.target,
            current_target()
        ));
    }
    if artifact.license_acceptance_required && !license_accepted {
        return Err(format!("模型 {} 需要先确认其使用条款", artifact.id));
    }
    // 模型本身是大文件。仅在已可靠判定内存或磁盘不够时拦截；探测未知不应
    // 伪装成“够用”，也不应因此阻断用户自主安装。
    if let Some(recommendation) = recommend_model(&artifact, &probe_hardware(app_data_dir)) {
        if recommendation.level == RecommendationLevel::NotRecommended {
            return Err(format!(
                "模型 {} 不满足当前机器的安装预算：{}",
                artifact.id,
                recommendation.reasons.join("；")
            ));
        }
    }
    let canonical_source = artifact
        .sources
        .first()
        .cloned()
        .ok_or_else(|| format!("artifact {} 没有受信下载源", artifact.id))?;
    let source = match source_provider {
        Some(provider) => artifact
            .sources
            .iter()
            .find(|source| source.provider == provider)
            .cloned()
            .ok_or_else(|| format!("artifact {} 未提供所选下载源", artifact.id))?,
        None => canonical_source.clone(),
    };
    let path = managed_artifact_path(app_data_dir, &artifact, &canonical_source.url)?;
    let callback_app = app.clone();
    let callback_id = artifact.id.clone();
    let result = download_artifact(
        &reqwest::Client::new(),
        &artifact,
        &source,
        &path,
        cancel,
        move |progress| {
            let _ = callback_app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: progress.stage.as_str(),
                    progress,
                    error: None,
                },
            );
        },
    )
    .await;

    match result {
        Ok(_) => {
            if let Err(error) = prepare_runtime_artifact(&artifact, &path) {
                let _ = app.emit(
                    RUNTIME_DOWNLOAD_EVENT,
                    RuntimeDownloadEvent {
                        phase: "failed",
                        progress: complete_progress(&artifact, false),
                        error: Some(error.clone()),
                    },
                );
                return Err(format!("artifact {callback_id} 激活失败: {error}"));
            }
            let progress = complete_progress(&artifact, false);
            let _ = app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: "completed",
                    progress,
                    error: None,
                },
            );
            Ok(runtime_artifact_status(&artifact, &path, true, false, false))
        }
        Err(error) if error == DOWNLOAD_CANCELLED => {
            let _ = app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: "paused",
                    progress: complete_progress(&artifact, false),
                    error: None,
                },
            );
            artifact_status(app, app_data_dir, &artifact).await
        }
        Err(error) => {
            let _ = app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: "failed",
                    progress: complete_progress(&artifact, false),
                    error: Some(error.clone()),
                },
            );
            Err(format!("artifact {callback_id} 安装失败: {error}"))
        }
    }
}

async fn artifact_status(
    app: &AppHandle,
    app_data_dir: &Path,
    artifact: &RuntimeArtifact,
) -> Result<RuntimeArtifactStatus, String> {
    let path = managed_artifact_path(app_data_dir, artifact, &artifact.sources[0].url)?;
    if !path.is_file() {
        return Ok(runtime_artifact_status(artifact, &path, false, false, false));
    }
    if !artifact.requires_digest() {
        // 模型不做内容校验：文件存在即视为已安装。
        return Ok(runtime_artifact_status(
            artifact,
            &path,
            is_runtime_artifact_ready(artifact, &path),
            false,
            false,
        ));
    }
    if has_cached_verification(&path, &artifact.sha256).await {
        return Ok(runtime_artifact_status(
            artifact,
            &path,
            is_runtime_artifact_ready(artifact, &path),
            false,
            false,
        ));
    }
    let verification_pending = queue_background_verification(app, artifact.clone(), path.clone());
    Ok(runtime_artifact_status(
        artifact,
        &path,
        false,
        verification_pending,
        false,
    ))
}

fn queue_background_verification(
    app: &AppHandle,
    artifact: RuntimeArtifact,
    path: std::path::PathBuf,
) -> bool {
    let verification_id = artifact.id.clone();
    let state = app.state::<AppState>();
    let Ok(mut active) = state.runtime_verifications.lock() else {
        return false;
    };
    if !active.insert(verification_id.clone()) {
        return true;
    }
    drop(active);

    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let outcome = match sha256_matches(&path, &artifact.sha256).await {
            Ok(true) => cache_verified_artifact(&path, &artifact.sha256).await,
            Ok(false) => Err("artifact SHA-256 校验失败".to_string()),
            Err(error) => Err(error),
        };
        if let Ok(mut active) = app.state::<AppState>().runtime_verifications.lock() {
            active.remove(&verification_id);
        }
        let (installed, error) = match outcome {
            Ok(()) => (true, None),
            Err(error) => (false, Some(error)),
        };
        let _ = app.emit(
            RUNTIME_VERIFICATION_EVENT,
            RuntimeArtifactVerificationEvent {
                artifact_id: verification_id,
                installed,
                error,
            },
        );
    });
    true
}

fn runtime_artifact_status(
    artifact: &RuntimeArtifact,
    path: &Path,
    installed: bool,
    verification_pending: bool,
    user_defined: bool,
) -> RuntimeArtifactStatus {
    RuntimeArtifactStatus {
        id: artifact.id.clone(),
        kind: artifact.kind.clone(),
        version: artifact.version.clone(),
        target: artifact.target.clone(),
        installed,
        verification_pending,
        path: installed.then(|| path.to_string_lossy().into_owned()),
        sources: artifact
            .sources
            .iter()
            .map(|source| source.provider.clone())
            .collect(),
        license_url: artifact.license_url.clone(),
        license_acceptance_required: artifact.license_acceptance_required,
        model: artifact.model.clone(),
        recommendation: recommend_model(artifact, &probe_hardware(path.parent().unwrap_or(path))),
        user_defined,
    }
}

/// 安装用户自添加的 GGUF 模型。模型文件不做 SHA-256 校验，但只接受 HTTPS 源、
/// 单文件 `.gguf`，并且只落在受管模型目录内。
#[tauri::command]
pub async fn install_user_model(
    url: String,
    display_name: Option<String>,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<RuntimeArtifactStatus, String> {
    let source = crate::user_models::normalize_source(&url)?;
    let app_data_dir = state.app_data_dir.clone();
    let existing: Vec<String> = crate::user_models::load(&app_data_dir)?
        .into_iter()
        .map(|model| model.id)
        .collect();
    let model_id = crate::user_models::slug_from_file(&source.file_name, &existing);
    let cancel_receiver = {
        let mut active = state
            .runtime_downloads
            .lock()
            .map_err(|error| format!("读取运行时下载状态失败: {error}"))?;
        let (cancel_sender, cancel_receiver) = tokio::sync::watch::channel(false);
        if active.insert(model_id.clone(), cancel_sender).is_some() {
            return Err(format!("模型 {model_id} 已在下载中"));
        }
        cancel_receiver
    };
    let result = install_user_model_inner(
        &app_data_dir,
        &model_id,
        &source,
        display_name,
        &app,
        cancel_receiver,
    )
    .await;
    if let Ok(mut active) = state.runtime_downloads.lock() {
        active.remove(&model_id);
    }
    result
}

/// 删除用户自添加的模型（文件 + 注册表条目）。正在运行时拒绝删除。
#[tauri::command]
pub async fn remove_user_model(
    artifact_id: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let model_id = artifact_id.trim();
    if model_id.is_empty() {
        return Err("模型 ID 不能为空".to_string());
    }
    let status = state.local_ai.status().await;
    if status.model_id.as_deref() == Some(model_id)
        && status.state != crate::local_ai::LocalAiState::Stopped
    {
        return Err("该模型正在运行，请先停止本地 AI 再删除".to_string());
    }
    let app_data_dir = state.app_data_dir.clone();
    let removed = crate::user_models::remove(&app_data_dir, model_id)?
        .ok_or_else(|| format!("用户模型 {model_id} 不存在"))?;
    let directory = crate::user_models::model_dir(&app_data_dir, &removed.id);
    if directory.is_dir() {
        tokio::fs::remove_dir_all(&directory)
            .await
            .map_err(|error| format!("删除模型文件失败: {error}"))?;
    }
    Ok(())
}

async fn install_user_model_inner(
    app_data_dir: &Path,
    model_id: &str,
    source: &crate::user_models::NormalizedSource,
    display_name: Option<String>,
    app: &AppHandle,
    cancel: tokio::sync::watch::Receiver<bool>,
) -> Result<RuntimeArtifactStatus, String> {
    // 大文件下载不能设整体超时；大小探测用单次请求自己的超时。
    let client = reqwest::Client::new();
    let size_bytes = probe_content_length(&client, &source.url).await;
    let model = crate::user_models::UserModel {
        id: model_id.to_string(),
        display_name: display_name
            .map(|value| value.trim().to_string())
            .filter(|value| !value.is_empty())
            .unwrap_or_else(|| crate::user_models::display_name_from_file(&source.file_name)),
        source_url: source.url.clone(),
        file_name: source.file_name.clone(),
        size_bytes,
        max_context_tokens: crate::user_models::DEFAULT_MAX_CONTEXT_TOKENS,
        default_context_tokens: crate::user_models::DEFAULT_START_CONTEXT_TOKENS,
        added_at_unix_ms: crate::user_models::now_unix_ms(),
    };
    let artifact = crate::user_models::to_artifact(&model);
    let path = crate::user_models::model_path(app_data_dir, &model);
    if let Some(parent) = path.parent() {
        tokio::fs::create_dir_all(parent)
            .await
            .map_err(|error| format!("创建模型目录失败: {error}"))?;
    }
    let progress_app = app.clone();
    let result = download_artifact(
        &client,
        &artifact,
        &artifact.sources[0],
        &path,
        cancel,
        move |progress| {
            let _ = progress_app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: progress.stage.as_str(),
                    progress,
                    error: None,
                },
            );
        },
    )
    .await;
    match result {
        Ok(_) => {
            let installed_bytes = tokio::fs::metadata(&path)
                .await
                .map(|metadata| metadata.len())
                .unwrap_or(model.size_bytes);
            let stored = crate::user_models::UserModel {
                size_bytes: installed_bytes,
                ..model
            };
            crate::user_models::upsert(app_data_dir, stored.clone())?;
            let stored_artifact = crate::user_models::to_artifact(&stored);
            let _ = app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: "completed",
                    progress: DownloadProgress {
                        artifact_id: stored.id.clone(),
                        stage: DownloadStage::Downloading,
                        downloaded_bytes: installed_bytes,
                        total_bytes: installed_bytes,
                        resumed: false,
                    },
                    error: None,
                },
            );
            Ok(runtime_artifact_status(
                &stored_artifact,
                &path,
                true,
                false,
                true,
            ))
        }
        Err(error) if error == DOWNLOAD_CANCELLED => {
            let _ = app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: "paused",
                    progress: complete_progress(&artifact, false),
                    error: None,
                },
            );
            Err(error)
        }
        Err(error) => {
            let _ = app.emit(
                RUNTIME_DOWNLOAD_EVENT,
                RuntimeDownloadEvent {
                    phase: "failed",
                    progress: complete_progress(&artifact, false),
                    error: Some(error.clone()),
                },
            );
            Err(format!("模型下载失败: {error}"))
        }
    }
}

/// 读取下载源声明的大小；拿不到就返回 0，下载过程按未知长度处理。
async fn probe_content_length(client: &reqwest::Client, url: &str) -> u64 {
    let user_agent = format!("Trilobite/{}", env!("CARGO_PKG_VERSION"));
    let Ok(response) = client
        .head(url)
        .timeout(std::time::Duration::from_secs(20))
        .header(reqwest::header::USER_AGENT, user_agent)
        .send()
        .await
    else {
        return 0;
    };
    if !response.status().is_success() {
        return 0;
    }
    response.content_length().unwrap_or(0)
}

/// 供 Host API（agent 工具）使用的模型概览：清单里的模型 + 用户自添加的模型。
pub async fn local_model_overview(app_data_dir: &Path) -> Result<Vec<serde_json::Value>, String> {
    let mut entries = Vec::new();
    if let Ok(manifest) = ensure_release_manifest(app_data_dir).await {
        for artifact in manifest.artifacts.iter().filter(|artifact| {
            artifact.kind == ArtifactKind::Model && artifact_matches_current_target(artifact)
        }) {
            let installed = artifact
                .sources
                .first()
                .and_then(|source| managed_artifact_path(app_data_dir, artifact, &source.url).ok())
                .map(|path| path.is_file())
                .unwrap_or(false);
            entries.push(serde_json::json!({
                "id": artifact.id,
                "display_name": artifact
                    .model
                    .as_ref()
                    .map(|model| model.display_name.clone())
                    .unwrap_or_else(|| artifact.id.clone()),
                "size_bytes": artifact.size_bytes,
                "installed": installed,
                "user_defined": false,
            }));
        }
    }
    for model in crate::user_models::load(app_data_dir)? {
        let path = crate::user_models::model_path(app_data_dir, &model);
        entries.push(serde_json::json!({
            "id": model.id,
            "display_name": model.display_name,
            "size_bytes": model.size_bytes,
            "installed": path.is_file(),
            "user_defined": true,
            "source_url": model.source_url,
        }));
    }
    Ok(entries)
}

/// 后台开始安装用户模型：立即返回模型 ID，下载在后台继续，agent 可轮询进度。
pub fn spawn_user_model_install(
    app: AppHandle,
    url: &str,
    display_name: Option<String>,
) -> Result<String, String> {
    let source = crate::user_models::normalize_source(url)?;
    let state = app.state::<AppState>();
    let app_data_dir = state.app_data_dir.clone();
    let existing: Vec<String> = crate::user_models::load(&app_data_dir)?
        .into_iter()
        .map(|model| model.id)
        .collect();
    let model_id = crate::user_models::slug_from_file(&source.file_name, &existing);
    let cancel_receiver = {
        let mut active = state
            .runtime_downloads
            .lock()
            .map_err(|error| format!("读取运行时下载状态失败: {error}"))?;
        let (cancel_sender, cancel_receiver) = tokio::sync::watch::channel(false);
        if active.insert(model_id.clone(), cancel_sender).is_some() {
            return Err(format!("模型 {model_id} 已在下载中"));
        }
        cancel_receiver
    };
    let background_id = model_id.clone();
    let handle = app.clone();
    tauri::async_runtime::spawn(async move {
        let result = install_user_model_inner(
            &app_data_dir,
            &background_id,
            &source,
            display_name,
            &handle,
            cancel_receiver,
        )
        .await;
        if let Ok(mut active) = handle.state::<AppState>().runtime_downloads.lock() {
            active.remove(&background_id);
        }
        if let Err(error) = result {
            tracing::warn!(model = %background_id, "用户模型安装失败: {error}");
        }
    });
    Ok(model_id)
}

/// 删除用户模型文件与注册表条目（Host API 版本，调用方负责运行状态检查）。
pub fn remove_user_model_files(app_data_dir: &Path, model_id: &str) -> Result<(), String> {
    let removed = crate::user_models::remove(app_data_dir, model_id)?
        .ok_or_else(|| format!("用户模型 {model_id} 不存在"))?;
    let directory = crate::user_models::model_dir(app_data_dir, &removed.id);
    if directory.is_dir() {
        std::fs::remove_dir_all(&directory)
            .map_err(|error| format!("删除模型文件失败: {error}"))?;
    }
    Ok(())
}

fn artifact_matches_current_target(artifact: &RuntimeArtifact) -> bool {
    artifact.target == "any" || artifact.target == current_target()
}

fn complete_progress(artifact: &RuntimeArtifact, resumed: bool) -> DownloadProgress {
    DownloadProgress {
        artifact_id: artifact.id.clone(),
        stage: DownloadStage::Downloading,
        downloaded_bytes: artifact.size_bytes,
        total_bytes: artifact.size_bytes,
        resumed,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime_manifest::{ArtifactKind, ArtifactSource, ArtifactSourceProvider};

    fn artifact() -> RuntimeArtifact {
        RuntimeArtifact {
            id: "llama-cpp-darwin-arm64".to_string(),
            kind: ArtifactKind::LlamaCpp,
            target: "darwin-arm64".to_string(),
            version: "1.0.0".to_string(),
            size_bytes: 1,
            sha256: "0".repeat(64),
            license_url: "https://example.test/license".to_string(),
            license_acceptance_required: false,
            sources: vec![ArtifactSource {
                provider: ArtifactSourceProvider::Tlb,
                url: "https://example.test/releases/llama-server.tar.gz".to_string(),
            }],
            model: None,
            archive: None,
        }
    }

    #[test]
    fn puts_artifacts_under_versioned_runtime_directory() {
        let path = managed_artifact_path(
            Path::new("/app-data"),
            &artifact(),
            "https://example.test/releases/llama-server.tar.gz",
        )
        .expect("path");
        assert_eq!(
            path,
            Path::new(
                "/app-data/runtime/artifacts/llama-cpp-darwin-arm64/1.0.0/llama-server.tar.gz"
            )
        );
    }

    #[test]
    fn rejects_unsafe_source_file_name() {
        assert!(managed_artifact_path(
            Path::new("/app-data"),
            &artifact(),
            "https://example.test/releases/%2E%2E"
        )
        .is_err());
    }
}
