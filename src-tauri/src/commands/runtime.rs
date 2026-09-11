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
    let mut statuses = Vec::new();
    for artifact in manifest
        .artifacts
        .into_iter()
        .filter(artifact_matches_current_target)
    {
        statuses.push(artifact_status(&app, &state.app_data_dir, &artifact).await?);
    }
    Ok(statuses)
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
    let mut statuses = Vec::new();
    for artifact in manifest
        .artifacts
        .into_iter()
        .filter(artifact_matches_current_target)
    {
        statuses.push(artifact_status(&app, &state.app_data_dir, &artifact).await?);
    }
    Ok(statuses)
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
            Ok(runtime_artifact_status(&artifact, &path, true, false))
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
        return Ok(runtime_artifact_status(artifact, &path, false, false));
    }
    if has_cached_verification(&path, &artifact.sha256).await {
        return Ok(runtime_artifact_status(
            artifact,
            &path,
            is_runtime_artifact_ready(artifact, &path),
            false,
        ));
    }
    let verification_pending = queue_background_verification(app, artifact.clone(), path.clone());
    Ok(runtime_artifact_status(
        artifact,
        &path,
        false,
        verification_pending,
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
    }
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
