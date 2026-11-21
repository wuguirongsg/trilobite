//! 受信运行时制品清单。
//!
//! 该模块只负责定义并验证“允许下载什么”。下载、解压和进程启动分别由
//! 后续的 feat-032 / feat-115 / feat-116 实现，避免任意 URL 穿透到下载层。

use std::fs;
use std::path::{Path, PathBuf};

use base64::{engine::general_purpose::STANDARD, Engine as _};
use ring::signature::{UnparsedPublicKey, ED25519};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

pub const MANIFEST_SCHEMA_VERSION: u32 = 1;
const CACHE_FILE_NAME: &str = "runtime-manifest.json";
const EMBEDDED_PUBLIC_KEY_B64: Option<&str> =
    option_env!("TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64");
const EMBEDDED_MANIFEST_URL: Option<&str> = option_env!("TLB_RUNTIME_MANIFEST_URL");

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ArtifactKind {
    Sidecar,
    LlamaCpp,
    Model,
    Chromium,
    /// 按需下载的受管 Node 运行时，只在首次 UI 进化构建时使用；baseline 不携带。
    Node,
    /// 按需下载的受管 UI 构建工具链（裁剪的 node_modules + lock），只在 UI 进化时使用。
    UiToolchain,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ArtifactSourceProvider {
    #[serde(rename = "tlb", alias = "ink_note")]
    Tlb,
    HuggingFace,
    ModelScope,
    Mirror,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum LocalModelCapability {
    Light,
    AgentBasic,
    AgentFull,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct LocalModelMetadata {
    pub display_name: String,
    /// 参数量仅用于 UI 展示，不能用于替代内存预算。
    pub parameter_count_billions: u32,
    pub min_free_memory_bytes: u64,
    pub recommended_free_memory_bytes: u64,
    pub max_context_tokens: u32,
    /// 低风险的启动默认值；实际启动会再按设备预算收敛，用户可在 UI 覆盖。
    #[serde(default = "default_context_tokens")]
    pub default_context_tokens: u32,
    pub capability: LocalModelCapability,
}

fn default_context_tokens() -> u32 {
    8192
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RuntimeArchiveFormat {
    Zip,
    TarGz,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct RuntimeArchive {
    pub format: RuntimeArchiveFormat,
    /// archive 内待执行文件的相对路径，和 archive 一起被 manifest 签名。
    pub entrypoint: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ArtifactSource {
    pub provider: ArtifactSourceProvider,
    /// 该 URL 只能是本清单指定 artifact 的一个镜像，不能由 UI 任意提供。
    pub url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct RuntimeArtifact {
    /// 稳定逻辑 ID，例如 `llama-cpp-darwin-arm64`。
    pub id: String,
    pub kind: ArtifactKind,
    /// 发布平台目标；模型可使用 `any`。
    pub target: String,
    pub version: String,
    pub size_bytes: u64,
    /// 小写、无分隔符的 SHA-256。
    pub sha256: String,
    pub license_url: String,
    /// Gemma 等受特殊上游条款约束的模型，首次下载需由 UI 明确确认。
    #[serde(default)]
    pub license_acceptance_required: bool,
    pub sources: Vec<ArtifactSource>,
    /// 仅 `kind = model` 使用。与 artifact 一同签名，避免 UI/sidecar 硬编码模型能力。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub model: Option<LocalModelMetadata>,
    /// 仅受管 runtime 使用；GGUF 始终是单文件，不允许 archive。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub archive: Option<RuntimeArchive>,
}

impl RuntimeArtifact {
    /// 是否必须通过 SHA-256 内容校验。
    ///
    /// 模型文件是要交给推理引擎解析的数据，不是会被执行的程序；用户自行添加
    /// 的模型也不带可信清单里的哈希。可执行运行时（sidecar / llama.cpp /
    /// chromium / node / UI 工具链）仍保留校验。
    pub fn requires_digest(&self) -> bool {
        self.kind != ArtifactKind::Model
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct RuntimeManifest {
    pub schema_version: u32,
    /// ISO-8601 时间戳，仅作显示和缓存更新判断，不能替代签名。
    pub generated_at: String,
    pub artifacts: Vec<RuntimeArtifact>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SignedRuntimeManifest {
    #[serde(flatten)]
    pub manifest: RuntimeManifest,
    /// 对 canonical_payload() 的 Ed25519 签名（标准 base64）。
    pub signature: String,
}

impl SignedRuntimeManifest {
    /// 签名载荷只包含有序 struct 字段，禁止 Map，保证发布端和客户端序列化稳定。
    pub fn canonical_payload(&self) -> Result<Vec<u8>, String> {
        serde_json::to_vec(&self.manifest).map_err(|error| format!("序列化运行时清单失败: {error}"))
    }

    pub fn verify(&self, public_key: &[u8]) -> Result<(), String> {
        validate_manifest(&self.manifest)?;
        if public_key.len() != 32 {
            return Err("运行时清单公钥必须是 32 字节 Ed25519 公钥".to_string());
        }
        let signature = STANDARD
            .decode(&self.signature)
            .map_err(|_| "运行时清单签名不是有效 base64".to_string())?;
        UnparsedPublicKey::new(&ED25519, public_key)
            .verify(&self.canonical_payload()?, &signature)
            .map_err(|_| "运行时清单签名校验失败".to_string())
    }
}

/// 解析、校验签名并返回可供下载层使用的清单。
pub fn parse_verified_manifest(json: &str, public_key: &[u8]) -> Result<RuntimeManifest, String> {
    let signed: SignedRuntimeManifest =
        serde_json::from_str(json).map_err(|error| format!("运行时清单 JSON 无效: {error}"))?;
    signed.verify(public_key)?;
    Ok(signed.manifest)
}

/// 读取由构建流程嵌入应用的发行公钥。开发构建若未设置公钥会安全地拒绝
/// 远程 catalog；release 构建则会在 build.rs 阶段直接失败。
pub fn embedded_public_key() -> Result<[u8; 32], String> {
    let value = EMBEDDED_PUBLIC_KEY_B64
        .filter(|value| !value.trim().is_empty())
        .ok_or("此构建未配置运行时清单公钥，已禁用远程运行时下载".to_string())?;
    decode_public_key(value)
}

pub fn parse_release_manifest(json: &str) -> Result<RuntimeManifest, String> {
    let public_key = embedded_public_key()?;
    parse_verified_manifest(json, &public_key)
}

/// 发行构建内嵌的、不可由 UI 或网络响应重定向的 manifest 地址。
pub fn embedded_manifest_url() -> Result<&'static str, String> {
    let value = EMBEDDED_MANIFEST_URL
        .filter(|value| !value.trim().is_empty())
        .ok_or("此构建未配置运行时清单地址，已禁用远程运行时下载".to_string())?;
    let url = reqwest::Url::parse(value).map_err(|_| "内嵌运行时清单地址无效".to_string())?;
    if url.scheme() != "https" || url.host_str().is_none() {
        return Err("内嵌运行时清单地址必须使用 HTTPS".to_string());
    }
    Ok(value)
}

/// 读取可信缓存；首次安装或旧缓存由另一把密钥签名时，从构建内嵌 HTTPS
/// 地址获取新清单并在写盘前验签。网络失败不会接受旧的无效缓存。
pub async fn ensure_release_manifest(app_data_dir: &Path) -> Result<RuntimeManifest, String> {
    if let Ok(manifest) = load_cached_release_manifest(app_data_dir) {
        return Ok(manifest);
    }
    refresh_release_manifest(app_data_dir).await
}

/// 显式刷新当前发行构建固定的 runtime manifest。
pub async fn refresh_release_manifest(app_data_dir: &Path) -> Result<RuntimeManifest, String> {
    let url = embedded_manifest_url()?;
    let response = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(30))
        .build()
        .map_err(|error| format!("创建运行时清单请求失败: {error}"))?
        .get(url)
        .send()
        .await
        .map_err(|error| format!("下载运行时清单失败: {error}"))?
        .error_for_status()
        .map_err(|error| format!("下载运行时清单失败: {error}"))?;
    let payload = response
        .bytes()
        .await
        .map_err(|error| format!("读取运行时清单失败: {error}"))?;
    if payload.len() > 2 * 1024 * 1024 {
        return Err("运行时清单超过 2 MiB 安全上限".to_string());
    }
    let signed: SignedRuntimeManifest = serde_json::from_slice(&payload)
        .map_err(|error| format!("运行时清单 JSON 无效: {error}"))?;
    let public_key = embedded_public_key()?;
    cache_verified_manifest(app_data_dir, &signed, &public_key)?;
    Ok(signed.manifest)
}

pub fn bootstrap_bundled_runtime(app_data_dir: &Path, resource_dir: &Path) -> Result<bool, String> {
    // macOS 的 Tauri bundler 会将 `resources/runtime/*` 平铺到
    // `Contents/Resources/`；其他打包器则可能保留目录层级。
    let root = [
        resource_dir.to_path_buf(),
        resource_dir.join("runtime"),
        resource_dir.join("resources/runtime"),
    ]
    .into_iter()
    .find(|path| path.join(CACHE_FILE_NAME).is_file());
    let Some(root) = root else { return Ok(false) };
    let signed: SignedRuntimeManifest = serde_json::from_slice(&fs::read(root.join(CACHE_FILE_NAME)).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    let key = embedded_public_key()?;
    cache_verified_manifest(app_data_dir, &signed, &key)?;
    for artifact in signed.manifest.artifacts.iter().filter(|a| a.target == crate::runtime_install::current_target()) {
        // Python sidecar 已作为源码 + CPython 资源随安装包部署；这里只激活
        // Chromium archive。llama.cpp 与模型仍按需下载。
        if !matches!(artifact.kind, ArtifactKind::Chromium) {
            continue;
        }
        let url = artifact.sources.first().ok_or("bundled artifact missing source")?.url.as_str();
        let parsed_url = reqwest::Url::parse(url).map_err(|_| "bundled source invalid")?;
        let name = parsed_url.path_segments().and_then(|mut p| p.next_back()).ok_or("bundled source missing name")?;
        let source = root.join(name);
        let destination = crate::runtime_install::managed_artifact_path(app_data_dir, artifact, url)?;
        // 已完成的部署无需每次启动都重新解压 Chromium；但中断过的部署不能只因
        // archive 文件存在就被视为完成。
        // 同一 beta 版本被重新打包时，旧文件可能仍“可执行”但不再匹配新 manifest。
        // 只有可用且哈希一致才能跳过；否则必须用包内的受信副本覆盖。
        let installed_hash_matches = fs::read(&destination)
            .map(|bytes| format!("{:x}", Sha256::digest(&bytes)) == artifact.sha256)
            .unwrap_or(false);
        if installed_hash_matches
            && crate::runtime_install::is_runtime_artifact_ready(artifact, &destination)
        {
            continue;
        }
        fs::create_dir_all(destination.parent().ok_or("bundled artifact missing parent")?).map_err(|e| e.to_string())?;
        let bytes = fs::read(&source).map_err(|e| format!("read bundled artifact failed: {e}"))?;
        if format!("{:x}", Sha256::digest(&bytes)) != artifact.sha256 { return Err(format!("bundled artifact {} SHA-256 failed", artifact.id)); }
        fs::write(&destination, bytes).map_err(|e| e.to_string())?;
        crate::runtime_install::prepare_runtime_artifact(artifact, &destination)?;
    }
    Ok(true)
}

/// 将已验证的清单落盘。调用方必须先调用 `parse_verified_manifest`，本函数刻意不
/// 接受原始 JSON，避免未来下载层意外缓存未验签输入。
pub fn cache_verified_manifest(
    app_data_dir: &Path,
    signed_manifest: &SignedRuntimeManifest,
    public_key: &[u8],
) -> Result<PathBuf, String> {
    signed_manifest.verify(public_key)?;
    let catalog_dir = app_data_dir.join("runtime-catalog");
    fs::create_dir_all(&catalog_dir).map_err(|error| format!("创建运行时清单目录失败: {error}"))?;
    let final_path = catalog_dir.join(CACHE_FILE_NAME);
    let temp_path = catalog_dir.join(format!("{CACHE_FILE_NAME}.part"));
    let payload = serde_json::to_vec_pretty(signed_manifest)
        .map_err(|error| format!("序列化运行时清单失败: {error}"))?;
    fs::write(&temp_path, payload)
        .map_err(|error| format!("写入运行时清单临时文件失败: {error}"))?;
    fs::rename(&temp_path, &final_path)
        .map_err(|error| format!("原子安装运行时清单失败: {error}"))?;
    Ok(final_path)
}

pub fn load_cached_manifest(
    app_data_dir: &Path,
    public_key: &[u8],
) -> Result<RuntimeManifest, String> {
    let path = app_data_dir.join("runtime-catalog").join(CACHE_FILE_NAME);
    let json = fs::read_to_string(&path).map_err(|error| format!("读取运行时清单失败: {error}"))?;
    parse_verified_manifest(&json, public_key)
}

/// 读取发行构建所信任的本地缓存清单。这里不允许调用方提供公钥，避免
/// Tauri 命令层误把 UI 输入当成信任根。
pub fn load_cached_release_manifest(app_data_dir: &Path) -> Result<RuntimeManifest, String> {
    let public_key = embedded_public_key()?;
    load_cached_manifest(app_data_dir, &public_key)
}

/// 开发版的本机测试入口。文件位置固定在仓库内、且只在 debug 构建读取；文件
/// 仍必须由本次构建内嵌的公钥验签，不能借此绕过 catalog 信任边界。
#[cfg(any(debug_assertions, feature = "source-runtime"))]
pub fn cache_development_manifest_if_present(app_data_dir: &Path) -> Result<bool, String> {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join(".runtime-manifest-dev.json");
    if !path.is_file() {
        return Ok(false);
    }
    let json = fs::read_to_string(&path)
        .map_err(|error| format!("读取开发测试运行时清单失败: {error}"))?;
    let signed: SignedRuntimeManifest = serde_json::from_str(&json)
        .map_err(|error| format!("开发测试运行时清单 JSON 无效: {error}"))?;
    let public_key = embedded_public_key()?;
    cache_verified_manifest(app_data_dir, &signed, &public_key)?;
    Ok(true)
}

fn validate_manifest(manifest: &RuntimeManifest) -> Result<(), String> {
    if manifest.schema_version != MANIFEST_SCHEMA_VERSION {
        return Err(format!(
            "不支持的运行时清单版本 {}（当前仅支持 {}）",
            manifest.schema_version, MANIFEST_SCHEMA_VERSION
        ));
    }
    if manifest.generated_at.trim().is_empty() {
        return Err("运行时清单缺少 generated_at".to_string());
    }
    if manifest.artifacts.is_empty() {
        return Err("运行时清单不能没有 artifact".to_string());
    }

    let mut ids = std::collections::HashSet::new();
    for artifact in &manifest.artifacts {
        if artifact.id.is_empty()
            || !artifact.id.bytes().all(|byte| {
                byte.is_ascii_lowercase() || byte.is_ascii_digit() || matches!(byte, b'-' | b'_')
            })
        {
            return Err(format!("artifact id 非法: {}", artifact.id));
        }
        if !ids.insert(&artifact.id) {
            return Err(format!("artifact id 重复: {}", artifact.id));
        }
        if artifact.target.trim().is_empty() || artifact.version.trim().is_empty() {
            return Err(format!("artifact {} 缺少 target 或 version", artifact.id));
        }
        if artifact.size_bytes == 0 {
            return Err(format!("artifact {} 的 size_bytes 必须大于 0", artifact.id));
        }
        if artifact.sha256.len() != 64
            || !artifact
                .sha256
                .bytes()
                .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
        {
            return Err(format!(
                "artifact {} 的 sha256 必须是 64 位小写十六进制",
                artifact.id
            ));
        }
        validate_https_url(&artifact.license_url, "license_url", &artifact.id)?;
        if artifact.sources.is_empty() {
            return Err(format!("artifact {} 至少需要一个下载源", artifact.id));
        }
        for source in &artifact.sources {
            validate_https_url(&source.url, "source url", &artifact.id)?;
        }
        if artifact.kind == ArtifactKind::Model && artifact.model.is_none() {
            return Err(format!(
                "模型 artifact {} 缺少受信 model 元数据",
                artifact.id
            ));
        }
        if artifact.kind != ArtifactKind::Model && artifact.model.is_some() {
            return Err(format!(
                "非模型 artifact {} 不能包含 model 元数据",
                artifact.id
            ));
        }
        if artifact.kind == ArtifactKind::Model && artifact.archive.is_some() {
            return Err(format!("模型 artifact {} 不能使用 archive", artifact.id));
        }
        if let Some(archive) = &artifact.archive {
            if !matches!(
                artifact.kind,
                ArtifactKind::LlamaCpp
                    | ArtifactKind::Chromium
                    | ArtifactKind::Node
                    | ArtifactKind::UiToolchain
            ) || !safe_relative_path(&archive.entrypoint)
            {
                return Err(format!(
                    "artifact {} 的 archive/entrypoint 无效",
                    artifact.id
                ));
            }
        }
        if let Some(model) = &artifact.model {
            if model.display_name.trim().is_empty()
                || model.parameter_count_billions == 0
                || model.min_free_memory_bytes == 0
                || model.recommended_free_memory_bytes < model.min_free_memory_bytes
                || model.max_context_tokens == 0
                || model.default_context_tokens == 0
                || model.default_context_tokens > model.max_context_tokens
            {
                return Err(format!("模型 artifact {} 的元数据无效", artifact.id));
            }
        }
        if artifact.kind == ArtifactKind::UiToolchain && artifact.archive.is_none() {
            return Err(format!(
                "UI 工具链 artifact {} 必须声明 archive",
                artifact.id
            ));
        }
    }
    Ok(())
}

fn safe_relative_path(value: &str) -> bool {
    let path = Path::new(value);
    !value.is_empty()
        && path
            .components()
            .all(|component| matches!(component, std::path::Component::Normal(_)))
}

fn validate_https_url(value: &str, field: &str, artifact_id: &str) -> Result<(), String> {
    let parsed = reqwest::Url::parse(value)
        .map_err(|_| format!("artifact {artifact_id} 的 {field} 不是合法 URL"))?;
    if parsed.scheme() != "https" || parsed.host_str().is_none() {
        return Err(format!(
            "artifact {artifact_id} 的 {field} 必须是 HTTPS URL"
        ));
    }
    Ok(())
}

fn decode_public_key(value: &str) -> Result<[u8; 32], String> {
    let bytes = STANDARD
        .decode(value)
        .map_err(|_| "运行时清单公钥不是有效 base64".to_string())?;
    bytes
        .try_into()
        .map_err(|_| "运行时清单公钥必须解码为 32 字节 Ed25519 公钥".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::rand::SystemRandom;
    use ring::signature::{Ed25519KeyPair, KeyPair};

    fn signed_fixture() -> (SignedRuntimeManifest, Vec<u8>) {
        let manifest = RuntimeManifest {
            schema_version: MANIFEST_SCHEMA_VERSION,
            generated_at: "2026-07-23T14:00:00Z".to_string(),
            artifacts: vec![RuntimeArtifact {
                id: "llama-cpp-darwin-arm64".to_string(),
                kind: ArtifactKind::LlamaCpp,
                target: "darwin-arm64".to_string(),
                version: "b9999".to_string(),
                size_bytes: 42,
                sha256: "a".repeat(64),
                license_url: "https://github.com/ggml-org/llama.cpp/blob/master/LICENSE"
                    .to_string(),
                license_acceptance_required: false,
                sources: vec![ArtifactSource {
                    provider: ArtifactSourceProvider::Tlb,
                    url: "https://downloads.inknote.app/runtime/llama-cpp-darwin-arm64.tar.gz"
                        .to_string(),
                }],
                model: None,
                archive: None,
            }],
        };
        let rng = SystemRandom::new();
        let pkcs8 = Ed25519KeyPair::generate_pkcs8(&rng).expect("test key");
        let key_pair = Ed25519KeyPair::from_pkcs8(pkcs8.as_ref()).expect("test key pair");
        let unsigned = SignedRuntimeManifest {
            manifest,
            signature: String::new(),
        };
        let signature =
            STANDARD.encode(key_pair.sign(&unsigned.canonical_payload().expect("payload")));
        let public_key = key_pair.public_key().as_ref().to_vec();
        (
            SignedRuntimeManifest {
                signature,
                ..unsigned
            },
            public_key,
        )
    }

    #[test]
    fn accepts_signed_manifest_and_round_trips_cache() {
        let (signed, public_key) = signed_fixture();
        signed.verify(&public_key).expect("signature should verify");

        let app_dir =
            std::env::temp_dir().join(format!("tlb-runtime-manifest-{}", uuid::Uuid::new_v4()));
        let cached =
            cache_verified_manifest(&app_dir, &signed, &public_key).expect("cache manifest");
        assert!(cached.exists());
        let loaded = load_cached_manifest(&app_dir, &public_key).expect("load cached manifest");
        assert_eq!(loaded, signed.manifest);
        fs::remove_dir_all(app_dir).expect("remove temp dir");
    }

    #[test]
    fn rejects_tampered_manifest() {
        let (mut signed, public_key) = signed_fixture();
        signed.manifest.artifacts[0].version = "b10000".to_string();
        assert!(signed.verify(&public_key).is_err());
    }

    #[test]
    fn accepts_managed_node_archive_and_rejects_unsafe_entrypoint() {
        let mut artifact = RuntimeArtifact {
            id: "node-darwin-arm64".to_string(),
            kind: ArtifactKind::Node,
            target: "darwin-arm64".to_string(),
            version: "v20.11.0".to_string(),
            size_bytes: 42,
            sha256: "b".repeat(64),
            license_url: "https://nodejs.org/en/about/previous-releases".to_string(),
            license_acceptance_required: false,
            sources: vec![ArtifactSource {
                provider: ArtifactSourceProvider::Tlb,
                url: "https://downloads.trilobite.app/runtime/node-darwin-arm64.tar.gz".to_string(),
            }],
            model: None,
            archive: Some(RuntimeArchive {
                format: RuntimeArchiveFormat::TarGz,
                entrypoint: "node-v20.11.0-darwin-arm64/bin/node".to_string(),
            }),
        };
        let manifest = RuntimeManifest {
            schema_version: MANIFEST_SCHEMA_VERSION,
            generated_at: "2026-09-11T00:00:00Z".to_string(),
            artifacts: vec![artifact.clone()],
        };
        assert!(validate_manifest(&manifest).is_ok());

        artifact.archive.as_mut().unwrap().entrypoint = "../bin/node".to_string();
        let tampered = RuntimeManifest {
            artifacts: vec![artifact],
            ..manifest
        };
        assert!(validate_manifest(&tampered).is_err());
    }

    #[test]
    fn requires_archive_for_ui_toolchain() {
        let mut artifact = RuntimeArtifact {
            id: "ui-toolchain-darwin-arm64".to_string(),
            kind: ArtifactKind::UiToolchain,
            target: "darwin-arm64".to_string(),
            version: "v20.11.0".to_string(),
            size_bytes: 42,
            sha256: "c".repeat(64),
            license_url: "https://nodejs.org/en/about/previous-releases".to_string(),
            license_acceptance_required: false,
            sources: vec![ArtifactSource {
                provider: ArtifactSourceProvider::Tlb,
                url: "https://downloads.trilobite.app/runtime/ui-toolchain-darwin-arm64.tar.gz"
                    .to_string(),
            }],
            model: None,
            archive: None,
        };
        let manifest = RuntimeManifest {
            schema_version: MANIFEST_SCHEMA_VERSION,
            generated_at: "2026-09-11T00:00:00Z".to_string(),
            artifacts: vec![artifact.clone()],
        };
        assert!(validate_manifest(&manifest).is_err());

        artifact.archive = Some(RuntimeArchive {
            format: RuntimeArchiveFormat::TarGz,
            entrypoint: "toolchain.json".to_string(),
        });
        let manifest = RuntimeManifest {
            artifacts: vec![artifact],
            ..manifest
        };
        assert!(validate_manifest(&manifest).is_ok());
    }

    #[test]
    fn rejects_archive_on_non_archivable_kinds() {
        let (mut signed, _public_key) = signed_fixture();
        signed.manifest.artifacts[0].kind = ArtifactKind::Sidecar;
        signed.manifest.artifacts[0].archive = Some(RuntimeArchive {
            format: RuntimeArchiveFormat::TarGz,
            entrypoint: "bin/sidecar".to_string(),
        });
        assert!(validate_manifest(&signed.manifest).is_err());
    }

    #[test]
    fn decodes_only_32_byte_release_public_keys() {
        assert!(decode_public_key(&STANDARD.encode([7_u8; 32])).is_ok());
        assert!(decode_public_key(&STANDARD.encode([7_u8; 31])).is_err());
        assert!(decode_public_key("not-base64").is_err());
    }

    #[test]
    fn rejects_insecure_or_invalid_artifacts_even_when_signed() {
        let (mut signed, _public_key) = signed_fixture();
        signed.manifest.artifacts[0].sources[0].url =
            "http://example.test/runtime.tar.gz".to_string();
        // Re-sign so this is specifically a schema validation failure, not merely tampering.
        let rng = SystemRandom::new();
        let pkcs8 = Ed25519KeyPair::generate_pkcs8(&rng).expect("test key");
        let key_pair = Ed25519KeyPair::from_pkcs8(pkcs8.as_ref()).expect("test key pair");
        signed.signature =
            STANDARD.encode(key_pair.sign(&signed.canonical_payload().expect("payload")));
        let public_key = key_pair.public_key().as_ref().to_vec();
        assert!(signed.verify(&public_key).is_err());
    }
}
