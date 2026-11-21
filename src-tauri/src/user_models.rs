//! 用户自添加的本地 GGUF 模型注册表。
//!
//! 与签名运行时清单不同，这里登记的是用户提供的下载地址：GGUF 不是可执行
//! 代码，模型文件不再做 SHA-256 校验。仍然保留的边界是：只接受 HTTPS 源、
//! 只接受单文件 `.gguf`、文件只能落在受管模型目录内，启动时也只从注册表
//! 解析出的路径取模型，不接受 UI 传入的任意磁盘路径。

use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use crate::runtime_manifest::{
    ArtifactKind, ArtifactSource, ArtifactSourceProvider, LocalModelCapability,
    LocalModelMetadata, RuntimeArtifact,
};

const REGISTRY_FILE: &str = "user-models.json";
/// 用户模型的 artifact 版本固定为 `user`，未安装状态与已安装状态共享同一路径。
pub const USER_MODEL_VERSION: &str = "user";
/// 用户模型默认上限：多数社区 GGUF 支持 32K 上下文，拉得更高要先确认模型能力。
pub const DEFAULT_MAX_CONTEXT_TOKENS: u32 = 32768;
pub const DEFAULT_START_CONTEXT_TOKENS: u32 = 8192;
const MIB: u64 = 1024 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UserModel {
    pub id: String,
    pub display_name: String,
    /// 规范化后的 HTTPS 下载地址（HuggingFace 的 `blob` 链接会被改写为 `resolve`）。
    pub source_url: String,
    pub file_name: String,
    pub size_bytes: u64,
    #[serde(default = "default_max_context")]
    pub max_context_tokens: u32,
    #[serde(default = "default_start_context")]
    pub default_context_tokens: u32,
    #[serde(default)]
    pub added_at_unix_ms: u64,
}

fn default_max_context() -> u32 {
    DEFAULT_MAX_CONTEXT_TOKENS
}

fn default_start_context() -> u32 {
    DEFAULT_START_CONTEXT_TOKENS
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
struct Registry {
    #[serde(default)]
    models: Vec<UserModel>,
}

/// 规范化后的用户模型下载源。
#[derive(Debug, Clone)]
pub struct NormalizedSource {
    pub url: String,
    pub file_name: String,
    pub provider: ArtifactSourceProvider,
}

pub fn registry_path(app_data_dir: &Path) -> PathBuf {
    app_data_dir.join(REGISTRY_FILE)
}

pub fn load(app_data_dir: &Path) -> Result<Vec<UserModel>, String> {
    let path = registry_path(app_data_dir);
    let raw = match std::fs::read(&path) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => return Err(format!("读取用户模型注册表失败: {error}")),
    };
    let registry: Registry = serde_json::from_slice(&raw)
        .map_err(|error| format!("用户模型注册表 JSON 无效: {error}"))?;
    Ok(registry.models)
}

fn save(app_data_dir: &Path, models: &[UserModel]) -> Result<(), String> {
    let path = registry_path(app_data_dir);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("创建用户模型注册表目录失败: {error}"))?;
    }
    let encoded = serde_json::to_vec_pretty(&Registry {
        models: models.to_vec(),
    })
    .map_err(|error| format!("编码用户模型注册表失败: {error}"))?;
    let temporary = path.with_extension(format!("tmp-{}", uuid::Uuid::new_v4()));
    std::fs::write(&temporary, encoded)
        .map_err(|error| format!("写入用户模型注册表失败: {error}"))?;
    std::fs::rename(&temporary, &path).map_err(|error| format!("保存用户模型注册表失败: {error}"))
}

pub fn upsert(app_data_dir: &Path, model: UserModel) -> Result<(), String> {
    let mut models = load(app_data_dir)?;
    match models.iter().position(|item| item.id == model.id) {
        Some(index) => models[index] = model,
        None => models.push(model),
    }
    save(app_data_dir, &models)
}

pub fn remove(app_data_dir: &Path, id: &str) -> Result<Option<UserModel>, String> {
    let mut models = load(app_data_dir)?;
    let removed = models.iter().position(|item| item.id == id).map(|index| models.remove(index));
    if removed.is_some() {
        save(app_data_dir, &models)?;
    }
    Ok(removed)
}

pub fn find(app_data_dir: &Path, id: &str) -> Result<Option<UserModel>, String> {
    Ok(load(app_data_dir)?.into_iter().find(|model| model.id == id))
}

pub fn model_dir(app_data_dir: &Path, id: &str) -> PathBuf {
    app_data_dir.join("runtime").join("models").join(id)
}

pub fn model_path(app_data_dir: &Path, model: &UserModel) -> PathBuf {
    model_dir(app_data_dir, &model.id).join(&model.file_name)
}

/// 用户模型的内存预算按文件体积估算，只用于 UI 提示与拦截明显跑不动的组合。
fn memory_budget(size_bytes: u64) -> (u64, u64) {
    let min = size_bytes + size_bytes / 4 + 512 * MIB;
    let recommended = size_bytes + size_bytes / 2 + 1024 * MIB;
    (min, recommended)
}

fn capability_for(parameter_count_billions: u32) -> LocalModelCapability {
    if parameter_count_billions >= 7 {
        LocalModelCapability::AgentBasic
    } else {
        LocalModelCapability::Light
    }
}

/// 尽力从文件名推断参数量（`Qwen3.5-9B-Q4_K_M.gguf` → 9），推断不到就记 0，
/// 参数量只用于界面展示。
fn parameter_count_from_name(file_name: &str) -> u32 {
    let stem = file_name.trim_end_matches(".gguf").trim_end_matches(".GGUF");
    let chars: Vec<char> = stem.chars().collect();
    let mut index = 0;
    while index < chars.len() {
        if !chars[index].is_ascii_digit() {
            index += 1;
            continue;
        }
        let start = index;
        // `3.5` 的小数部分不是参数量。
        let preceded_by_dot = start > 0 && chars[start - 1] == '.';
        while index < chars.len() && chars[index].is_ascii_digit() {
            index += 1;
        }
        let followed_by_b = index < chars.len()
            && (chars[index] == 'B' || chars[index] == 'b')
            && chars
                .get(index + 1)
                .map(|next| {
                    !next.is_ascii_digit() && *next != 'B' && *next != 'b' && *next != '.'
                })
                .unwrap_or(true);
        if !preceded_by_dot && followed_by_b {
            return chars[start..index]
                .iter()
                .collect::<String>()
                .parse::<u32>()
                .unwrap_or(0);
        }
    }
    0
}

pub fn metadata(model: &UserModel) -> LocalModelMetadata {
    let (min_free_memory_bytes, recommended_free_memory_bytes) = memory_budget(model.size_bytes);
    let parameter_count_billions = parameter_count_from_name(&model.file_name);
    LocalModelMetadata {
        display_name: model.display_name.clone(),
        parameter_count_billions,
        min_free_memory_bytes,
        recommended_free_memory_bytes,
        max_context_tokens: model.max_context_tokens,
        default_context_tokens: model.default_context_tokens,
        capability: capability_for(parameter_count_billions),
    }
}

/// 把注册表条目转成与签名清单同构的 artifact，让下载、状态展示和启动共用一条链路。
pub fn to_artifact(model: &UserModel) -> RuntimeArtifact {
    RuntimeArtifact {
        id: model.id.clone(),
        kind: ArtifactKind::Model,
        target: "any".to_string(),
        version: USER_MODEL_VERSION.to_string(),
        size_bytes: model.size_bytes,
        // 用户模型不做内容校验，哈希留空。
        sha256: String::new(),
        license_url: String::new(),
        license_acceptance_required: false,
        sources: vec![ArtifactSource {
            provider: ArtifactSourceProvider::HuggingFace,
            url: model.source_url.clone(),
        }],
        model: Some(metadata(model)),
        archive: None,
    }
}

pub fn display_name_from_file(file_name: &str) -> String {
    file_name
        .trim_end_matches(".gguf")
        .trim_end_matches(".GGUF")
        .to_string()
}

/// 把用户输入规范成可下载的 HTTPS URL。
///
/// 支持三种写法：
/// - `https://.../xxx.gguf` 直链；
/// - `https://huggingface.co/<repo>/blob/<rev>/<file>.gguf`（自动改写 `blob` → `resolve`）；
/// - 简写 `<owner>/<repo>/<file>.gguf`（补成 HuggingFace `resolve/main`）。
pub fn normalize_source(raw: &str) -> Result<NormalizedSource, String> {
    let value = raw.trim();
    if value.is_empty() {
        return Err("请填写模型下载地址".to_string());
    }
    if !value.contains("://") {
        let segments: Vec<&str> = value.split('/').filter(|part| !part.is_empty()).collect();
        if segments.len() != 3 || !segments[2].to_ascii_lowercase().ends_with(".gguf") {
            return Err(
                "简写格式应为 <owner>/<repo>/<文件名>.gguf，或直接粘贴完整的 HTTPS 地址".to_string(),
            );
        }
        let url = format!(
            "https://huggingface.co/{}/{}/resolve/main/{}",
            segments[0], segments[1], segments[2]
        );
        return normalized_from_url(&url);
    }
    let mut url = value.to_string();
    if let Some(rest) = url.strip_prefix("https://huggingface.co/") {
        if let Some(blob_at) = rest.find("/blob/") {
            let rewritten = format!(
                "https://huggingface.co/{}/resolve/{}",
                &rest[..blob_at],
                &rest[blob_at + "/blob/".len()..]
            );
            url = rewritten;
        }
    }
    normalized_from_url(&url)
}

fn normalized_from_url(url: &str) -> Result<NormalizedSource, String> {
    let parsed = reqwest::Url::parse(url).map_err(|_| "模型下载地址不是合法的 URL".to_string())?;
    if parsed.scheme() != "https" || parsed.host_str().is_none() {
        return Err("模型下载地址必须是 HTTPS".to_string());
    }
    let file_name = parsed
        .path_segments()
        .and_then(|segments| segments.last())
        .filter(|name| !name.is_empty())
        .ok_or("模型下载地址缺少文件名")?
        .to_string();
    if !file_name.to_ascii_lowercase().ends_with(".gguf") {
        return Err("只支持单个 .gguf 模型文件；分片模型请提供最大分片的直链".to_string());
    }
    if !file_name
        .bytes()
        .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
    {
        return Err("模型文件名包含不安全字符".to_string());
    }
    let host = parsed.host_str().unwrap_or_default();
    let provider = if host.ends_with("huggingface.co") {
        ArtifactSourceProvider::HuggingFace
    } else if host.ends_with("modelscope.cn") {
        ArtifactSourceProvider::ModelScope
    } else {
        ArtifactSourceProvider::Mirror
    };
    Ok(NormalizedSource {
        url: parsed.to_string(),
        file_name,
        provider,
    })
}

/// 由文件名生成稳定、可读的 artifact id，冲突时追加序号。
pub fn slug_from_file(file_name: &str, existing: &[String]) -> String {
    let stem = display_name_from_file(file_name).to_ascii_lowercase();
    let mut slug = String::from("user-");
    let mut last_dash = true;
    for ch in stem.chars() {
        if ch.is_ascii_alphanumeric() {
            slug.push(ch);
            last_dash = false;
        } else if !last_dash {
            slug.push('-');
            last_dash = true;
        }
        if slug.len() >= 48 {
            break;
        }
    }
    while slug.ends_with('-') {
        slug.pop();
    }
    if slug == "user-" {
        slug = "user-model".to_string();
    }
    if !existing.iter().any(|id| id == &slug) {
        return slug;
    }
    for suffix in 2..1000 {
        let candidate = format!("{slug}-{suffix}");
        if !existing.iter().any(|id| id == &candidate) {
            return candidate;
        }
    }
    format!("{slug}-{}", uuid::Uuid::new_v4())
}

pub fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_huggingface_short_form() {
        let source =
            normalize_source("unsloth/Qwen3.5-9B-GGUF/Qwen3.5-9B-Q4_K_M.gguf").expect("source");
        assert_eq!(source.file_name, "Qwen3.5-9B-Q4_K_M.gguf");
        assert!(source
            .url
            .starts_with("https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/main/"));
        assert_eq!(source.provider, ArtifactSourceProvider::HuggingFace);
    }

    #[test]
    fn rewrites_blob_links_and_rejects_non_gguf() {
        let source = normalize_source(
            "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/blob/main/Qwen3.5-4B-Q4_K_M.gguf",
        )
        .expect("source");
        assert!(source.url.contains("/resolve/main/"));
        assert!(normalize_source("https://example.com/model.safetensors").is_err());
        assert!(normalize_source("http://example.com/model.gguf").is_err());
    }

    #[test]
    fn slug_is_stable_and_unique() {
        let existing = vec!["user-qwen3-5-9b-q4-k-m".to_string()];
        assert_eq!(
            slug_from_file("Qwen3.5-9B-Q4_K_M.gguf", &existing),
            "user-qwen3-5-9b-q4-k-m-2"
        );
        assert_eq!(slug_from_file("Qwen3.5-4B-Q4_K_M.gguf", &[]), "user-qwen3-5-4b-q4-k-m");
    }

    #[test]
    fn parameter_count_is_read_from_file_name() {
        assert_eq!(parameter_count_from_name("Qwen3.5-9B-Q4_K_M.gguf"), 9);
        assert_eq!(parameter_count_from_name("Qwen3.5-35B-A3B-Q4_K_M.gguf"), 35);
        assert_eq!(parameter_count_from_name("custom-model.gguf"), 0);
    }

    #[test]
    fn registry_round_trip_keeps_user_models() {
        let dir = std::env::temp_dir().join(format!("tlb-user-models-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).expect("temp dir");
        assert!(load(&dir).expect("empty registry").is_empty());
        let model = UserModel {
            id: "user-test".to_string(),
            display_name: "Test".to_string(),
            source_url: "https://example.test/test.gguf".to_string(),
            file_name: "test.gguf".to_string(),
            size_bytes: 1024,
            max_context_tokens: DEFAULT_MAX_CONTEXT_TOKENS,
            default_context_tokens: DEFAULT_START_CONTEXT_TOKENS,
            added_at_unix_ms: now_unix_ms(),
        };
        upsert(&dir, model.clone()).expect("upsert");
        assert_eq!(load(&dir).expect("load").len(), 1);
        let removed = remove(&dir, &model.id).expect("remove");
        assert!(removed.is_some());
        assert!(load(&dir).expect("load").is_empty());
        std::fs::remove_dir_all(dir).ok();
    }
}
