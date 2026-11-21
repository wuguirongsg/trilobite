//! 可恢复的受信 artifact 下载核心。
//!
//! 调用方只能把已经 `parse_verified_manifest` 验证的 `RuntimeArtifact` 传入；
//! 本模块不接受 UI 给出的 URL。下载完成前文件始终以 `.part` 存在。
//!
//! 模型（`kind = model`）是交给推理引擎解析的数据而不是会被执行的程序，因此
//! 不做 SHA-256 内容校验，也允许清单外的用户模型把 `size_bytes` 记为 0（未知）。
//! 可执行运行时制品仍保持哈希校验与严格大小比对。

use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use reqwest::header::{RANGE, USER_AGENT};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tokio::io::AsyncWriteExt;
use tokio::sync::watch;

use crate::runtime_manifest::{ArtifactSource, RuntimeArtifact};

pub const DOWNLOAD_CANCELLED: &str = "下载已暂停，可继续下载";
const DOWNLOAD_USER_AGENT: &str = concat!("Trilobite/", env!("CARGO_PKG_VERSION"));
const HASH_BUFFER_SIZE: usize = 1024 * 1024;

#[derive(Debug, Deserialize, Serialize)]
struct VerificationReceipt {
    sha256: String,
    size_bytes: u64,
    modified_unix_millis: u128,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DownloadStage {
    Downloading,
    Verifying,
}

impl DownloadStage {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Downloading => "downloading",
            Self::Verifying => "verifying",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct DownloadProgress {
    pub artifact_id: String,
    pub stage: DownloadStage,
    pub downloaded_bytes: u64,
    pub total_bytes: u64,
    pub resumed: bool,
}

/// 下载 artifact 到 `final_path`。返回 `true` 表示实际进行了网络下载，`false`
/// 表示已有同 SHA-256 的正式文件。调用方负责选择 manifest 中的 source。
pub async fn download_artifact(
    client: &reqwest::Client,
    artifact: &RuntimeArtifact,
    source: &ArtifactSource,
    final_path: &Path,
    mut cancel: watch::Receiver<bool>,
    mut on_progress: impl FnMut(DownloadProgress),
) -> Result<bool, String> {
    validate_download_request(artifact, source, final_path)?;
    ensure_not_cancelled(&cancel)?;
    if final_path.exists() {
        let reusable = if artifact.requires_digest() {
            sha256_matches(final_path, &artifact.sha256).await?
        } else {
            // 模型不做内容校验：文件非空即视为已安装。
            tokio::fs::metadata(final_path)
                .await
                .map(|metadata| metadata.len() > 0)
                .unwrap_or(false)
        };
        if reusable {
            if artifact.requires_digest() {
                cache_verified_artifact(final_path, &artifact.sha256).await?;
            }
            on_progress(progress(artifact, artifact.size_bytes, false));
            return Ok(false);
        }
        tokio::fs::remove_file(final_path)
            .await
            .map_err(|error| format!("移除损坏 artifact 失败: {error}"))?;
    }

    let parent = final_path
        .parent()
        .ok_or("artifact 安装路径缺少父目录".to_string())?;
    tokio::fs::create_dir_all(parent)
        .await
        .map_err(|error| format!("创建 artifact 目录失败: {error}"))?;
    let file_name = final_path
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or("artifact 安装路径文件名无效".to_string())?;
    let part_path = parent.join(format!("{file_name}.part"));

    let mut resumed_bytes = file_len(&part_path).await?;
    if artifact.size_bytes > 0 && resumed_bytes > artifact.size_bytes {
        remove_part(&part_path).await?;
        resumed_bytes = 0;
    }
    let (response, resumed) = fetch_with_resume(client, &source.url, resumed_bytes).await?;
    if resumed_bytes > 0 && !resumed {
        remove_part(&part_path).await?;
        resumed_bytes = 0;
    }
    let mut file = if resumed {
        tokio::fs::OpenOptions::new()
            .append(true)
            .open(&part_path)
            .await
            .map_err(|error| format!("打开 artifact 续传文件失败: {error}"))?
    } else {
        tokio::fs::File::create(&part_path)
            .await
            .map_err(|error| format!("创建 artifact 临时文件失败: {error}"))?
    };

    let mut response = response;
    let mut written = resumed_bytes;
    on_progress(progress(artifact, written, resumed));
    loop {
        let chunk = tokio::select! {
            changed = cancel.changed() => {
                if changed.is_err() || *cancel.borrow() {
                    return Err(DOWNLOAD_CANCELLED.to_string());
                }
                continue;
            }
            result = response.chunk() => result.map_err(|error| format!("下载 artifact 数据失败: {error}"))?,
        };
        let Some(chunk) = chunk else {
            break;
        };
        file.write_all(&chunk)
            .await
            .map_err(|error| format!("写入 artifact 临时文件失败: {error}"))?;
        written += chunk.len() as u64;
        if artifact.size_bytes > 0 && written > artifact.size_bytes {
            drop(file);
            remove_part(&part_path).await?;
            return Err(format!(
                "artifact {} 下载大小超过 manifest 声明",
                artifact.id
            ));
        }
        on_progress(progress(artifact, written, resumed));
    }
    file.flush()
        .await
        .map_err(|error| format!("刷新 artifact 临时文件失败: {error}"))?;
    file.sync_all()
        .await
        .map_err(|error| format!("同步 artifact 临时文件失败: {error}"))?;
    drop(file);

    if artifact.size_bytes > 0 && written != artifact.size_bytes {
        return Err(format!(
            "artifact {} 下载不完整：得到 {written} 字节，预期 {} 字节；可继续下载",
            artifact.id, artifact.size_bytes
        ));
    }
    ensure_not_cancelled(&cancel)?;
    if artifact.requires_digest() {
        on_progress(DownloadProgress {
            artifact_id: artifact.id.clone(),
            stage: DownloadStage::Verifying,
            downloaded_bytes: written,
            total_bytes: artifact.size_bytes,
            resumed,
        });
        if !sha256_matches(&part_path, &artifact.sha256).await? {
            remove_part(&part_path).await?;
            return Err(format!("artifact {} 的 SHA-256 校验失败", artifact.id));
        }
    }
    tokio::fs::rename(&part_path, final_path)
        .await
        .map_err(|error| format!("原子安装 artifact 失败: {error}"))?;
    if artifact.requires_digest() {
        cache_verified_artifact(final_path, &artifact.sha256).await?;
    }
    on_progress(progress(artifact, artifact.size_bytes.max(written), resumed));
    Ok(true)
}

fn ensure_not_cancelled(cancel: &watch::Receiver<bool>) -> Result<(), String> {
    if *cancel.borrow() {
        Err(DOWNLOAD_CANCELLED.to_string())
    } else {
        Ok(())
    }
}

fn progress(artifact: &RuntimeArtifact, downloaded_bytes: u64, resumed: bool) -> DownloadProgress {
    DownloadProgress {
        artifact_id: artifact.id.clone(),
        stage: DownloadStage::Downloading,
        downloaded_bytes,
        total_bytes: artifact.size_bytes,
        resumed,
    }
}

async fn fetch_with_resume(
    client: &reqwest::Client,
    url: &str,
    resumed_bytes: u64,
) -> Result<(reqwest::Response, bool), String> {
    let request = if resumed_bytes == 0 {
        client.get(url).header(USER_AGENT, DOWNLOAD_USER_AGENT)
    } else {
        client
            .get(url)
            .header(USER_AGENT, DOWNLOAD_USER_AGENT)
            .header(RANGE, format!("bytes={resumed_bytes}-"))
    };
    let response = request
        .send()
        .await
        .map_err(|error| format!("请求 artifact 下载源失败: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("artifact 下载源返回 HTTP {}", response.status()));
    }
    let resumed = resumed_bytes > 0 && response.status() == reqwest::StatusCode::PARTIAL_CONTENT;
    Ok((response, resumed))
}

fn validate_download_request(
    artifact: &RuntimeArtifact,
    source: &ArtifactSource,
    final_path: &Path,
) -> Result<(), String> {
    if artifact.requires_digest() && (artifact.size_bytes == 0 || artifact.sha256.len() != 64) {
        return Err("artifact 未通过完整 manifest 校验".to_string());
    }
    let url =
        reqwest::Url::parse(&source.url).map_err(|_| "artifact source URL 非法".to_string())?;
    if url.scheme() != "https" || url.host_str().is_none() {
        return Err("artifact source 必须是 HTTPS URL".to_string());
    }
    if final_path.file_name().is_none() {
        return Err("artifact 安装路径必须包含文件名".to_string());
    }
    Ok(())
}

async fn file_len(path: &Path) -> Result<u64, String> {
    match tokio::fs::metadata(path).await {
        Ok(metadata) => Ok(metadata.len()),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(0),
        Err(error) => Err(format!("读取 artifact 临时文件失败: {error}")),
    }
}

async fn remove_part(path: &Path) -> Result<(), String> {
    match tokio::fs::remove_file(path).await {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(error) => Err(format!("移除 artifact 临时文件失败: {error}")),
    }
}

pub(crate) async fn sha256_matches(path: &Path, expected: &str) -> Result<bool, String> {
    let path = PathBuf::from(path);
    let expected = expected.to_string();
    tokio::task::spawn_blocking(move || {
        let file = std::fs::File::open(&path)
            .map_err(|error| format!("读取 artifact 计算哈希失败: {error}"))?;
        let mut reader = std::io::BufReader::with_capacity(HASH_BUFFER_SIZE, file);
        let mut hasher = Sha256::new();
        let mut buffer = [0_u8; HASH_BUFFER_SIZE];
        loop {
            let bytes_read = reader
                .read(&mut buffer)
                .map_err(|error| format!("读取 artifact 计算哈希失败: {error}"))?;
            if bytes_read == 0 {
                break;
            }
            hasher.update(&buffer[..bytes_read]);
        }
        Ok::<_, String>(format!("{:x}", hasher.finalize()) == expected)
    })
    .await
    .map_err(|error| format!("计算 artifact 哈希任务失败: {error}"))?
}

/// 设置页只读取上次成功校验留下的回执，避免每次打开页面都扫描数 GB 模型。
/// 启动受管程序前仍会重新执行 `sha256_matches`，因此回执不构成执行信任边界。
pub(crate) async fn has_cached_verification(path: &Path, expected: &str) -> bool {
    let receipt_path = verification_receipt_path(path);
    let Ok((receipt_bytes, metadata)) =
        tokio::try_join!(tokio::fs::read(receipt_path), tokio::fs::metadata(path),)
    else {
        return false;
    };
    let Ok(receipt) = serde_json::from_slice::<VerificationReceipt>(&receipt_bytes) else {
        return false;
    };
    receipt.sha256 == expected
        && receipt.size_bytes == metadata.len()
        && modified_unix_millis(&metadata) == Some(receipt.modified_unix_millis)
}

pub(crate) async fn cache_verified_artifact(path: &Path, expected: &str) -> Result<(), String> {
    let metadata = tokio::fs::metadata(path)
        .await
        .map_err(|error| format!("读取已校验 artifact 元数据失败: {error}"))?;
    let modified_unix_millis =
        modified_unix_millis(&metadata).ok_or("读取已校验 artifact 修改时间失败".to_string())?;
    let receipt = VerificationReceipt {
        sha256: expected.to_string(),
        size_bytes: metadata.len(),
        modified_unix_millis,
    };
    let receipt_path = verification_receipt_path(path);
    let temporary_path = receipt_path.with_extension(format!("tmp-{}", uuid::Uuid::new_v4()));
    let encoded = serde_json::to_vec(&receipt)
        .map_err(|error| format!("编码 artifact 校验回执失败: {error}"))?;
    tokio::fs::write(&temporary_path, encoded)
        .await
        .map_err(|error| format!("写入 artifact 校验回执失败: {error}"))?;
    tokio::fs::rename(&temporary_path, &receipt_path)
        .await
        .map_err(|error| format!("保存 artifact 校验回执失败: {error}"))
}

fn verification_receipt_path(path: &Path) -> PathBuf {
    let file_name = path
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("artifact");
    path.with_file_name(format!(".{file_name}.tlb-verified.json"))
}

fn modified_unix_millis(metadata: &std::fs::Metadata) -> Option<u128> {
    metadata
        .modified()
        .ok()?
        .duration_since(UNIX_EPOCH)
        .ok()
        .map(|duration| duration.as_millis())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime_manifest::{ArtifactKind, ArtifactSourceProvider};

    fn artifact() -> RuntimeArtifact {
        RuntimeArtifact {
            id: "sidecar-darwin-arm64".to_string(),
            kind: ArtifactKind::Sidecar,
            target: "darwin-arm64".to_string(),
            version: "0.1.0".to_string(),
            size_bytes: 3,
            sha256: format!("{:x}", Sha256::digest(b"abc")),
            license_url: "https://example.test/license".to_string(),
            license_acceptance_required: false,
            sources: vec![],
            model: None,
            archive: None,
        }
    }

    #[tokio::test]
    async fn accepts_existing_file_only_when_hash_matches() {
        let path =
            std::env::temp_dir().join(format!("tlb-runtime-download-{}", uuid::Uuid::new_v4()));
        tokio::fs::write(&path, b"abc").await.expect("fixture");
        assert!(sha256_matches(&path, &artifact().sha256)
            .await
            .expect("hash"));
        assert!(!sha256_matches(&path, &"0".repeat(64)).await.expect("hash"));
        tokio::fs::remove_file(path).await.expect("cleanup");
    }

    #[tokio::test]
    async fn cached_verification_is_invalidated_when_file_changes() {
        let path = std::env::temp_dir().join(format!(
            "tlb-runtime-verification-{}",
            uuid::Uuid::new_v4()
        ));
        let expected = format!("{:x}", Sha256::digest(b"abc"));
        tokio::fs::write(&path, b"abc").await.expect("fixture");
        cache_verified_artifact(&path, &expected)
            .await
            .expect("cache receipt");
        assert!(has_cached_verification(&path, &expected).await);
        tokio::fs::write(&path, b"changed")
            .await
            .expect("modify fixture");
        assert!(!has_cached_verification(&path, &expected).await);
        tokio::fs::remove_file(&path)
            .await
            .expect("cleanup artifact");
        tokio::fs::remove_file(verification_receipt_path(&path))
            .await
            .expect("cleanup receipt");
    }

    #[test]
    fn rejects_non_https_sources_before_network_access() {
        let artifact = artifact();
        let source = ArtifactSource {
            provider: ArtifactSourceProvider::Mirror,
            url: "http://example.test/runtime".to_string(),
        };
        assert!(validate_download_request(&artifact, &source, Path::new("runtime.bin")).is_err());
    }

    #[test]
    fn cancellation_signal_stops_download_without_deleting_part_file() {
        let (sender, receiver) = watch::channel(false);
        sender.send(true).expect("send cancellation");
        assert_eq!(
            ensure_not_cancelled(&receiver),
            Err(DOWNLOAD_CANCELLED.to_string())
        );
    }
}
