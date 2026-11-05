use std::collections::HashMap;

use tauri::State;
use trilobite_runtime::config::{ImageGenerationConfig, JudgmentConfig, LlmProfile, VisionConfig};
use trilobite_runtime::{AppConfig, SearchConfig};

use crate::keychain;
use crate::state::AppState;

/// 每个 Provider 保留的历史模型条数上限。
const MAX_MODEL_HISTORY: usize = 10;

/// 记录一个用过的模型到对应 Provider 的历史列表：去重、最近使用置顶、截断。
/// 仅用于设置界面的输入候选，不影响运行配置。
fn remember_model(cfg: &mut AppConfig, provider: &str, model: &str) {
    let model = model.trim();
    if provider.trim().is_empty() || model.is_empty() {
        return;
    }
    let list = cfg.llm_model_history.entry(provider.to_string()).or_default();
    list.retain(|existing| existing != model);
    list.insert(0, model.to_string());
    list.truncate(MAX_MODEL_HISTORY);
}

/// 更新 Git 相关配置并持久化
#[tauri::command]
pub fn set_git_config(
    remote: Option<String>,
    branch: Option<String>,
    ssh_key_path: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        if let Some(r) = remote {
            cfg.git.remote = r;
        }
        if let Some(b) = branch {
            cfg.git.branch = b;
        }
        cfg.git.ssh_key_path = ssh_key_path;
    })
}

/// 将 API Key 写入统一 Keychain 存储（JSON 格式，单次密码弹窗）
#[tauri::command]
pub fn set_api_key(
    provider: String,
    key: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    keychain::write_key(&provider, &key)?;
    state.update_config(|cfg| {
        if provider == "voice_doubao" { cfg.voice.credential_revision += 1; }
        cfg.api_key_providers.insert(provider);
    })
}

/// 删除 Keychain 中的 API Key
#[tauri::command]
pub fn delete_api_key(provider: String, state: State<'_, AppState>) -> Result<(), String> {
    keychain::delete_key(&provider)?;
    state.update_config(|cfg| {
        if provider == "voice_doubao" { cfg.voice.credential_revision += 1; }
        cfg.api_key_providers.remove(&provider);
    })
}

/// 只返回凭据是否已保存过，避免读取 Keychain 内容触发 macOS 授权弹窗。
#[tauri::command]
pub fn has_api_key(provider: String, state: State<'_, AppState>) -> Result<bool, String> {
    Ok(state
        .config
        .read()
        .map_err(|e| e.to_string())?
        .api_key_providers
        .contains(&provider))
}

/// 读取当前应用配置（notes_dir 反映当前活跃 vault 路径）
#[tauri::command]
pub fn get_config(state: State<'_, AppState>) -> AppConfig {
    let mut config = state.config.read().unwrap().clone();
    config.notes_dir = state.vault.lock().unwrap().root.clone();
    config
}

/// 将激活的 LLM provider 配置持久化（config 文件为权威来源 + Keychain 兼容备份）
#[tauri::command]
pub fn set_active_llm(
    provider: String,
    model: String,
    base_url: Option<String>,
    reasoning_effort: Option<String>,
    max_output_tokens: Option<u32>,
    temperature: Option<f32>,
    context_window_tokens: Option<u32>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    // 写入 config 文件（供 sidecar spawn 读取，不依赖 Keychain）
    let base_clone = base_url.clone();
    state.update_config(|cfg| {
        cfg.llm.provider = provider.clone();
        cfg.llm.model = model.clone();
        cfg.llm.base_url = base_clone.filter(|s| !s.is_empty());
        let profile_base_url = cfg.llm.base_url.clone();
        cfg.set_llm_profile(
            &provider,
            LlmProfile {
                model: model.clone(),
                base_url: profile_base_url,
                reasoning_effort: reasoning_effort
                    .clone()
                    .unwrap_or_else(trilobite_runtime::config::default_reasoning_effort),
                max_output_tokens,
                temperature,
                context_window_tokens,
            },
        );
        remember_model(cfg, &provider, &model);
    })?;
    Ok(())
}

/// 读取激活的 LLM provider 配置
#[tauri::command]
pub fn get_active_llm(state: State<'_, AppState>) -> ActiveLlm {
    let cfg = state.config.read().unwrap();
    let profile = cfg.llm_profile(&cfg.llm.provider, &cfg.llm.model);
    ActiveLlm {
        provider: cfg.llm.provider.clone(),
        model: cfg.llm.model.clone(),
        base_url: cfg.llm.base_url.clone(),
        reasoning_effort: profile
            .map(|value| value.reasoning_effort.clone())
            .unwrap_or_else(trilobite_runtime::config::default_reasoning_effort),
        max_output_tokens: profile.and_then(|value| value.max_output_tokens),
        temperature: profile.and_then(|value| value.temperature),
        context_window_tokens: profile.and_then(|value| value.context_window_tokens),
    }
}

/// 返回全部已保存的按模型配置：`provider → model → profile`。
#[tauri::command]
pub fn get_llm_profiles(
    state: State<'_, AppState>,
) -> HashMap<String, HashMap<String, LlmProfile>> {
    state.config.read().unwrap().llm_profiles.clone()
}

/// 单个 Provider 的目录项，供 UI 对话级模型下拉渲染。
#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LlmCatalogEntry {
    pub provider: String,
    /// 该 Provider 下已保存的模型配置（模型 ID → profile）。
    /// 地址与生成参数挂在模型上，因此同一 Provider 的不同模型互不覆盖。
    pub profiles: HashMap<String, LlmProfile>,
    /// 该 Provider 的模型候选（历史模型 + 已保存模型，最近使用置顶）。
    pub models: Vec<String>,
    /// 是否已保存 API Key（不读取 Keychain 内容，仅看配置标记）。
    pub api_key_configured: bool,
    /// 是否为本地 Provider（无需 API Key）。
    pub is_local: bool,
}

/// 返回全部已配置 Provider 的模型目录：profile + 历史模型 + 是否配 key。
///
/// UI 据此渲染对话级模型下拉；`apiKeyConfigured=false` 且非本地的项应置灰。
/// 不读取 Keychain 内容，避免触发 macOS 授权弹窗。
#[tauri::command]
pub fn get_llm_catalog(state: State<'_, AppState>) -> Vec<LlmCatalogEntry> {
    let cfg = state.config.read().unwrap();
    let mut providers: std::collections::HashSet<String> = std::collections::HashSet::new();
    providers.insert(cfg.llm.provider.clone());
    providers.extend(cfg.llm_profiles.keys().cloned());
    providers.extend(cfg.llm_model_history.keys().cloned());
    providers.extend(cfg.api_key_providers.iter().cloned());

    let mut entries: Vec<LlmCatalogEntry> = providers
        .into_iter()
        .filter(|p| !p.trim().is_empty() && !p.starts_with("voice_"))
        .map(|provider| {
            let profiles = cfg.llm_profiles.get(&provider).cloned().unwrap_or_default();
            let mut models = cfg
                .llm_model_history
                .get(&provider)
                .cloned()
                .unwrap_or_default();
            for model in profiles.keys() {
                if !model.trim().is_empty() && !models.contains(model) {
                    models.push(model.clone());
                }
            }
            LlmCatalogEntry {
                api_key_configured: cfg.api_key_providers.contains(&provider),
                is_local: crate::commands::sidecar::is_local_llm_provider(&provider),
                provider,
                profiles,
                models,
            }
        })
        .collect();
    entries.sort_by(|a, b| a.provider.cmp(&b.provider));
    entries
}

/// 读取各 Provider 的历史模型列表（最近使用置顶），供设置界面点选。
#[tauri::command]
pub fn get_llm_model_history(state: State<'_, AppState>) -> HashMap<String, Vec<String>> {
    state.config.read().unwrap().llm_model_history.clone()
}

/// 删除某个 Provider 历史记录中的单个模型。仅影响历史候选，不改动已保存的 profile。
#[tauri::command]
pub fn forget_llm_model(
    provider: String,
    model: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        if let Some(list) = cfg.llm_model_history.get_mut(&provider) {
            list.retain(|existing| existing != &model);
            if list.is_empty() {
                cfg.llm_model_history.remove(&provider);
            }
        }
    })
}

#[tauri::command]
pub fn save_llm_profile(
    provider: String,
    model: String,
    base_url: Option<String>,
    reasoning_effort: Option<String>,
    max_output_tokens: Option<u32>,
    temperature: Option<f32>,
    context_window_tokens: Option<u32>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        remember_model(cfg, &provider, &model);
        cfg.set_llm_profile(
            &provider,
            LlmProfile {
                model,
                base_url: base_url.filter(|s| !s.is_empty()),
                reasoning_effort: reasoning_effort
                    .unwrap_or_else(trilobite_runtime::config::default_reasoning_effort),
                max_output_tokens,
                temperature,
                context_window_tokens,
            },
        );
    })
}

#[derive(serde::Serialize)]
pub struct ActiveLlm {
    pub provider: String,
    pub model: String,
    pub base_url: Option<String>,
    pub reasoning_effort: String,
    pub max_output_tokens: Option<u32>,
    pub temperature: Option<f32>,
    pub context_window_tokens: Option<u32>,
}

#[tauri::command]
pub fn get_image_generation_config(state: State<'_, AppState>) -> ImageGenerationConfig {
    state.config.read().unwrap().image_generation.clone()
}

#[tauri::command]
pub fn set_image_generation_config(
    provider: String,
    model: String,
    base_url: Option<String>,
    size: String,
    quality: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.image_generation.provider = provider;
        cfg.image_generation.model = model;
        cfg.image_generation.base_url = base_url.filter(|s| !s.trim().is_empty());
        cfg.image_generation.size = size;
        cfg.image_generation.quality = quality;
    })
}

#[tauri::command]
pub fn get_vision_config(state: State<'_, AppState>) -> VisionConfig {
    state.config.read().unwrap().vision.clone()
}

#[tauri::command]
pub fn set_vision_config(
    enabled: bool,
    provider: String,
    model: String,
    base_url: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.vision.enabled = enabled;
        cfg.vision.provider = provider;
        cfg.vision.model = model;
        cfg.vision.base_url = base_url.filter(|s| !s.trim().is_empty());
    })
}

/// 读取判断模型（TypeSafe Jev）配置
#[tauri::command]
pub fn get_judgment_config(state: State<'_, AppState>) -> JudgmentConfig {
    state.config.read().unwrap().judgment.clone()
}

/// 保存判断模型配置（非敏感部分；API Key 仍只写 Keychain）
#[tauri::command]
pub fn set_judgment_config(
    enabled: bool,
    provider: String,
    model: String,
    base_url: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.judgment.enabled = enabled;
        cfg.judgment.provider = provider;
        cfg.judgment.model = model;
        cfg.judgment.base_url = base_url
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| trilobite_runtime::config::JudgmentConfig::default().base_url);
    })
}

/// 读取搜索引擎非敏感配置
#[tauri::command]
pub fn get_search_config(state: State<'_, AppState>) -> SearchConfig {
    state.config.read().unwrap().search.clone()
}

/// 保存搜索引擎非敏感配置（engine 选择 + google_cse_id）
#[tauri::command]
pub fn set_search_config(
    engine: String,
    google_cse_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.search.engine = engine;
        if let Some(cse) = google_cse_id {
            cfg.search.google_cse_id = cse;
        }
    })
}

/// 读取科学数据分析工具开关
#[tauri::command]
pub fn get_science_config(state: State<'_, AppState>) -> bool {
    state.config.read().unwrap().science_enabled
}

/// 设置科学数据分析工具开关
#[tauri::command]
pub fn set_science_config(enabled: bool, state: State<'_, AppState>) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.science_enabled = enabled;
    })
}

/// 读取推理求解器开关（Z3 + OR-Tools）
#[tauri::command]
pub fn get_solvers_config(state: State<'_, AppState>) -> bool {
    state.config.read().unwrap().solvers_enabled
}

/// 设置推理求解器开关（Z3 + OR-Tools）
#[tauri::command]
pub fn set_solvers_config(enabled: bool, state: State<'_, AppState>) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.solvers_enabled = enabled;
    })
}

/// 读取 Agent 单轮最大工具调用次数
#[tauri::command]
pub fn get_max_tool_rounds(state: State<'_, AppState>) -> u32 {
    state.config.read().unwrap().max_tool_rounds
}

/// 设置 Agent 单轮最大工具调用次数（5..=100）
#[tauri::command]
pub fn set_max_tool_rounds(rounds: u32, state: State<'_, AppState>) -> Result<(), String> {
    let clamped = rounds.clamp(5, 100);
    state.update_config(|cfg| {
        cfg.max_tool_rounds = clamped;
    })
}

/// 读取保存前反思开关
#[tauri::command]
pub fn get_reflection_before_save(state: State<'_, AppState>) -> bool {
    state.config.read().unwrap().reflection_before_save
}

/// 设置保存前反思开关
#[tauri::command]
pub fn set_reflection_before_save(enabled: bool, state: State<'_, AppState>) -> Result<(), String> {
    state.update_config(|cfg| {
        cfg.reflection_before_save = enabled;
    })
}
