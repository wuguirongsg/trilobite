use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap};
use std::path::PathBuf;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppConfig {
    pub notes_dir: PathBuf,
    pub language: String,
    #[serde(default = "default_theme")]
    pub theme: String,
    pub git: GitConfig,
    pub llm: LlmConfig,
    /// 各 Provider 下按模型保存的非敏感配置（provider → model → profile）。
    /// API Key 始终只存系统安全存储。
    ///
    /// 键是 `(provider, model)` 而不是仅 provider：聚合网关（OpenCode / OpenRouter /
    /// 自建转发）下同一 Provider 的不同模型可能有各自的地址与推理/生成参数。
    /// 旧配置是一层 `provider → profile`，由 `deserialize_llm_profiles` 自动升级。
    #[serde(default, deserialize_with = "deserialize_llm_profiles")]
    pub llm_profiles: HashMap<String, HashMap<String, LlmProfile>>,
    /// 各 Provider 用过的模型 ID（最近使用置顶，去重，有上限）。
    /// 仅作为设置界面的输入候选，不参与运行配置。
    #[serde(default)]
    pub llm_model_history: HashMap<String, Vec<String>>,
    /// 图片生成配置（非敏感部分；API Key 存 Keychain）
    #[serde(default)]
    pub image_generation: ImageGenerationConfig,
    /// 图片识别（Vision）配置：主模型不支持视觉时，用独立模型理解附件图片
    #[serde(default)]
    pub vision: VisionConfig,
    /// 判断模型（TypeSafe Jev / System One）配置：只做结构化判定，不生成文本。
    /// 非敏感部分存配置文件；API Key 只存系统安全存储。
    #[serde(default)]
    pub judgment: JudgmentConfig,
    /// 搜索引擎配置（非敏感部分；API Key 存 Keychain）
    #[serde(default)]
    pub search: SearchConfig,
    /// 科学数据分析工具（pandas/numpy/matplotlib），默认关闭
    #[serde(default)]
    pub science_enabled: bool,
    /// 推理求解器（z3-solver / ortools），默认关闭；按需在 Settings 中安装
    #[serde(default)]
    pub solvers_enabled: bool,
    /// Agent 单轮最大工具调用次数（full 档）；tiny/light 仍有更低硬顶
    #[serde(default = "default_max_tool_rounds")]
    pub max_tool_rounds: u32,
    /// Agent 任务结束前复盘（对照用户目标是否完成）；默认开启
    #[serde(default = "default_true")]
    pub reflection_before_save: bool,
    /// 已保存 API Key 的 provider 标记。这里只存 provider 名，不存密钥内容。
    #[serde(default)]
    pub api_key_providers: BTreeSet<String>,
    /// 音频服务配置，凭据仅存系统安全存储。
    #[serde(default)]
    pub voice: VoiceConfig,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct VoiceConfig {
    pub enabled: bool,
    pub narration_enabled: bool,
    pub credential_revision: u64,
    pub asr_provider: String,
    pub tts_provider: String,
    pub doubao: DoubaoVoiceConfig,
    /// 本地引擎配置；`asr_provider` / `tts_provider` 取 `local` 时生效。
    #[serde(default)]
    pub local: LocalVoiceConfig,
}

/// 本地语音引擎（sherpa-onnx 子进程）的配置。
///
/// 路径留空表示尚未安装，此时选择 `local` 会在 sidecar 侧返回
/// `local_engine_unavailable`，而不是静默回退云端。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct LocalVoiceConfig {
    /// 语音专用解释器（独立 venv），与 sidecar 运行时分隔。
    pub engine_python: String,
    /// 模型根目录，其下按模型 key 分子目录。
    pub models_root: String,
    pub num_threads: u32,
    pub request_timeout_seconds: f64,
}

impl Default for LocalVoiceConfig {
    fn default() -> Self {
        Self {
            engine_python: String::new(),
            models_root: String::new(),
            num_threads: 2,
            request_timeout_seconds: 90.0,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct DoubaoVoiceConfig {
    pub asr_resource_id: String,
    pub tts_resource_id: String,
    pub speaker: String,
}

impl Default for DoubaoVoiceConfig {
    fn default() -> Self {
        Self {
            asr_resource_id: "volc.seedasr.sauc.duration".into(),
            tts_resource_id: "seed-tts-2.0".into(),
            speaker: "zh_female_vv_uranus_bigtts".into(),
        }
    }
}

impl Default for VoiceConfig {
    fn default() -> Self {
        Self {
            enabled: false,
            narration_enabled: false,
            credential_revision: 0,
            asr_provider: "doubao".into(),
            tts_provider: "doubao".into(),
            doubao: DoubaoVoiceConfig::default(),
            local: LocalVoiceConfig::default(),
        }
    }
}

fn default_theme() -> String {
    "system".into()
}
fn default_max_tool_rounds() -> u32 {
    100
}
fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GitConfig {
    pub remote: String,
    pub branch: String,
    pub commit_message_template: String,
    /// SSH 私钥文件路径（SSH 认证时使用），None 表示使用 SSH agent
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ssh_key_path: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LlmConfig {
    pub provider: String,
    pub model: String,
    /// 读取 API Key 的环境变量名（Keychain 优先，此为回退）
    pub api_key_env: String,
    /// 自定义 API endpoint（OpenAI 兼容的国内服务商需要填写）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_url: Option<String>,
}

/// 兼容旧配置：`llm_profiles` 曾经是 `provider → profile` 一层。
///
/// 读到旧形状时按 profile 自带的 `model` 升级为 `provider → model → profile`。
/// 反序列化只在这里发生，写入永远是嵌套形状，因此重复读取幂等。
#[derive(Deserialize)]
#[serde(untagged)]
enum LlmProfilesCompat {
    Nested(HashMap<String, HashMap<String, LlmProfile>>),
    Flat(HashMap<String, LlmProfile>),
}

fn deserialize_llm_profiles<'de, D>(
    deserializer: D,
) -> Result<HashMap<String, HashMap<String, LlmProfile>>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    let compat = LlmProfilesCompat::deserialize(deserializer)?;
    Ok(match compat {
        LlmProfilesCompat::Nested(map) => map,
        LlmProfilesCompat::Flat(map) => map
            .into_iter()
            .map(|(provider, profile)| {
                let mut per_model = HashMap::new();
                let model = profile.model.trim().to_string();
                if !model.is_empty() {
                    per_model.insert(model, profile);
                }
                (provider, per_model)
            })
            .collect(),
    })
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LlmProfile {
    pub model: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_url: Option<String>,
    /// Provider 默认值，或 none/auto/minimal/low/medium/high/xhigh/max。
    #[serde(default = "default_reasoning_effort")]
    pub reasoning_effort: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_output_tokens: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub temperature: Option<f32>,
    /// 模型可接受的上下文窗口大小。未配置时不伪造用量百分比。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub context_window_tokens: Option<u32>,
}

pub fn default_reasoning_effort() -> String {
    "provider_default".into()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ImageGenerationConfig {
    #[serde(default = "default_image_provider")]
    pub provider: String,
    #[serde(default = "default_image_model")]
    pub model: String,
    #[serde(default)]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_url: Option<String>,
    #[serde(default = "default_image_size")]
    pub size: String,
    #[serde(default = "default_image_quality")]
    pub quality: String,
}

fn default_image_provider() -> String {
    "gemini".into()
}
fn default_image_model() -> String {
    "gemini-3.1-flash-image".into()
}
fn default_image_size() -> String {
    "1K".into()
}
fn default_image_quality() -> String {
    "auto".into()
}

impl Default for ImageGenerationConfig {
    fn default() -> Self {
        ImageGenerationConfig {
            provider: default_image_provider(),
            model: default_image_model(),
            base_url: Some("https://generativelanguage.googleapis.com/v1beta".into()),
            size: default_image_size(),
            quality: default_image_quality(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VisionConfig {
    #[serde(default)]
    pub enabled: bool,
    #[serde(default = "default_vision_provider")]
    pub provider: String,
    #[serde(default = "default_vision_model")]
    pub model: String,
    #[serde(default)]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_url: Option<String>,
}

fn default_vision_provider() -> String {
    "gemini".into()
}
fn default_vision_model() -> String {
    "gemini-2.5-flash".into()
}

impl Default for VisionConfig {
    fn default() -> Self {
        VisionConfig {
            enabled: false,
            provider: default_vision_provider(),
            model: default_vision_model(),
            base_url: None,
        }
    }
}

/// 判断模型（TypeSafe Jev / System One）非敏感配置。
///
/// Jev 不是对话模型：它接受 `state` + 若干 typed question，返回概率分布，
/// 不生成文本。因此既不能塞进 `llm_profiles`（会被对话模型下拉当成可选
/// 聊天模型），也不能走 `get_llm()`，独立成一段配置。
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct JudgmentConfig {
    /// 总开关；默认关闭，关闭时语音链路行为不变。
    #[serde(default)]
    pub enabled: bool,
    /// 语义判定后端：`typesafe`（官方）/ `openai_compatible`（聚合渠道转发，暂未接入）。
    #[serde(default = "default_judgment_provider")]
    pub provider: String,
    /// 模型 id；默认别名 `jev-latest`。要锁定行为可填版本号（如 `jev-1.14.0`）。
    #[serde(default = "default_judgment_model")]
    pub model: String,
    /// 接口根地址；默认官方 `https://api.typesafe.ai/v1`。
    #[serde(default = "default_judgment_base_url")]
    pub base_url: String,
}

fn default_judgment_provider() -> String {
    "typesafe".into()
}
fn default_judgment_model() -> String {
    "jev-latest".into()
}
fn default_judgment_base_url() -> String {
    "https://api.typesafe.ai/v1".into()
}

impl Default for JudgmentConfig {
    fn default() -> Self {
        JudgmentConfig {
            enabled: false,
            provider: default_judgment_provider(),
            model: default_judgment_model(),
            base_url: default_judgment_base_url(),
        }
    }
}

/// 搜索引擎非敏感配置（API Key 只存 Keychain，不在此结构体中）
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SearchConfig {
    /// 优先使用的引擎（tavily/serper/google/bing/baidu/duckduckgo）
    #[serde(default = "default_search_engine")]
    pub engine: String,
    /// Google Custom Search Engine ID（非敏感，可存配置文件）
    #[serde(default)]
    pub google_cse_id: String,
}

fn default_search_engine() -> String {
    "duckduckgo".into()
}

impl Default for SearchConfig {
    fn default() -> Self {
        SearchConfig {
            engine: default_search_engine(),
            google_cse_id: String::new(),
        }
    }
}

impl Default for AppConfig {
    fn default() -> Self {
        AppConfig {
            notes_dir: dirs_next_default(),
            language: "zh-CN".into(),
            theme: "system".into(),
            git: GitConfig {
                remote: "origin".into(),
                branch: "main".into(),
                commit_message_template: "chore: auto-save {date} {count} notes".into(),
                ssh_key_path: None,
            },
            llm: LlmConfig {
                provider: "anthropic".into(),
                model: "claude-sonnet-4-6".into(),
                api_key_env: "ANTHROPIC_API_KEY".into(),
                base_url: None,
            },
            llm_profiles: HashMap::new(),
            llm_model_history: HashMap::new(),
            image_generation: ImageGenerationConfig::default(),
            vision: VisionConfig::default(),
            judgment: JudgmentConfig::default(),
            search: SearchConfig::default(),
            api_key_providers: BTreeSet::new(),
            voice: VoiceConfig::default(),
            science_enabled: false,
            solvers_enabled: false,
            max_tool_rounds: default_max_tool_rounds(),
            reflection_before_save: true,
        }
    }
}

fn dirs_next_default() -> PathBuf {
    std::env::var("HOME")
        .map(|h| PathBuf::from(h).join("notes"))
        .unwrap_or_else(|_| PathBuf::from("notes"))
}

impl AppConfig {
    pub fn load(path: &std::path::Path) -> Self {
        std::fs::read_to_string(path)
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, path: &std::path::Path) -> Result<(), String> {
        let json = serde_json::to_string_pretty(self).map_err(|e| e.to_string())?;
        std::fs::write(path, json).map_err(|e| e.to_string())
    }

    /// 读取某模型已保存的 profile。
    pub fn llm_profile(&self, provider: &str, model: &str) -> Option<&LlmProfile> {
        self.llm_profiles.get(provider)?.get(model.trim())
    }

    /// 写入（或覆盖）某模型的 profile；同 Provider 下其他模型不受影响。
    pub fn set_llm_profile(&mut self, provider: &str, profile: LlmProfile) {
        let model = profile.model.trim().to_string();
        self.llm_profiles
            .entry(provider.to_string())
            .or_default()
            .insert(model, profile);
    }
}

#[cfg(test)]
mod tests {
    use super::LlmProfile;

    #[test]
    fn old_llm_profile_uses_inference_defaults() {
        let profile: LlmProfile = serde_json::from_str(
            r#"{"model":"gpt-4o-mini","base_url":"https://api.openai.com/v1"}"#,
        )
        .expect("legacy profile should remain readable");

        assert_eq!(profile.reasoning_effort, "provider_default");
        assert_eq!(profile.max_output_tokens, None);
        assert_eq!(profile.temperature, None);
    }

    #[test]
    fn old_auto_sync_fields_are_ignored() {
        let config: super::AppConfig = serde_json::from_str(
            r#"{
                "notes_dir": "/tmp/notes",
                "language": "zh-CN",
                "theme": "system",
                "auto_push": true,
                "push_interval_minutes": 30,
                "auto_commit_interval_minutes": 15,
                "auto_push_interval_minutes": 30,
                "git": {
                    "remote": "origin",
                    "branch": "main",
                    "commit_message_template": "chore: auto-save"
                },
                "llm": {
                    "provider": "anthropic",
                    "model": "claude-sonnet-4-6",
                    "api_key_env": "ANTHROPIC_API_KEY"
                }
            }"#,
        )
        .expect("legacy auto-push/commit fields should remain readable");

        assert_eq!(config.git.remote, "origin");
        let serialized = serde_json::to_string(&config).unwrap();
        assert!(!serialized.contains("auto_push"));
        assert!(!serialized.contains("auto_commit_interval"));
        assert!(!serialized.contains("auto_push_interval"));
        assert!(!serialized.contains("push_interval_minutes"));
    }

    #[test]
    fn legacy_config_without_model_history_still_loads() {
        let config: super::AppConfig = serde_json::from_str(
            r#"{
                "notes_dir": "/tmp/notes",
                "language": "zh-CN",
                "theme": "system",
                "git": {
                    "remote": "origin",
                    "branch": "main",
                    "commit_message_template": "chore: auto-save"
                },
                "llm": {
                    "provider": "anthropic",
                    "model": "claude-sonnet-4-6",
                    "api_key_env": "ANTHROPIC_API_KEY"
                }
            }"#,
        )
        .expect("config without llm_model_history should remain readable");

        assert!(config.llm_model_history.is_empty());
        assert!(!config.voice.enabled);
        assert!(!config.voice.narration_enabled);
        assert_eq!(config.voice.doubao.asr_resource_id, "volc.seedasr.sauc.duration");
        assert_eq!(config.voice.doubao.tts_resource_id, "seed-tts-2.0");
        assert_eq!(config.voice.credential_revision, 0);
    }

    #[test]
    fn legacy_flat_llm_profiles_are_upgraded_per_model() {
        let config: super::AppConfig = serde_json::from_str(
            r#"{
                "notes_dir": "/tmp/notes",
                "language": "zh-CN",
                "theme": "system",
                "git": {"remote": "origin", "branch": "main", "commit_message_template": "c"},
                "llm": {
                    "provider": "opencode",
                    "model": "gemini-4-argon-contributor",
                    "api_key_env": "TLB_LLM_KEYS"
                },
                "llm_profiles": {
                    "opencode": {
                        "model": "gemini-4-argon-contributor",
                        "base_url": "https://opencode.ai/inference/go/openai/v1"
                    }
                }
            }"#,
        )
        .expect("legacy flat profiles should stay readable");

        let per_model = config.llm_profiles.get("opencode").expect("provider kept");
        assert_eq!(per_model.len(), 1);
        assert_eq!(
            per_model["gemini-4-argon-contributor"].base_url.as_deref(),
            Some("https://opencode.ai/inference/go/openai/v1"),
        );

        // 写回是嵌套形状，再次读取不变（迁移幂等）
        let json = serde_json::to_string(&config).unwrap();
        let restored: super::AppConfig = serde_json::from_str(&json).unwrap();
        assert_eq!(restored.llm_profiles, config.llm_profiles);
    }

    #[test]
    fn per_model_profiles_keep_their_own_endpoint_and_params() {
        let mut config = super::AppConfig::default();
        config.set_llm_profile(
            "opencode",
            super::LlmProfile {
                model: "gemini-4-argon-contributor".into(),
                base_url: Some("https://opencode.ai/inference/go/v1".into()),
                reasoning_effort: "high".into(),
                max_output_tokens: Some(8192),
                temperature: None,
                context_window_tokens: Some(1_000_000),
            },
        );
        config.set_llm_profile(
            "opencode",
            super::LlmProfile {
                model: "glm-5.3".into(),
                base_url: None,
                reasoning_effort: "provider_default".into(),
                max_output_tokens: None,
                temperature: Some(0.2),
                context_window_tokens: None,
            },
        );

        let gemini = config
            .llm_profile("opencode", "gemini-4-argon-contributor")
            .unwrap();
        let glm = config.llm_profile("opencode", "glm-5.3").unwrap();
        assert_eq!(gemini.reasoning_effort, "high");
        assert_eq!(gemini.max_output_tokens, Some(8192));
        assert!(gemini.base_url.is_some());
        assert_eq!(glm.reasoning_effort, "provider_default");
        assert_eq!(glm.temperature, Some(0.2));
        assert!(glm.base_url.is_none());

        let json = serde_json::to_string(&config).unwrap();
        let restored: super::AppConfig = serde_json::from_str(&json).unwrap();
        assert_eq!(restored.llm_profiles, config.llm_profiles);
    }

    #[test]
    fn model_history_round_trips() {
        let mut config = super::AppConfig::default();
        config.llm_model_history.insert(
            "deepseek".into(),
            vec!["deepseek-chat".into(), "deepseek-reasoner".into()],
        );
        let json = serde_json::to_string(&config).unwrap();
        let restored: super::AppConfig = serde_json::from_str(&json).unwrap();
        assert_eq!(
            restored.llm_model_history.get("deepseek").map(|v| v.len()),
            Some(2)
        );
    }
}
