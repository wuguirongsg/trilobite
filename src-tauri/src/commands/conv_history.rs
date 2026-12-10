use serde::{Deserialize, Serialize};
use std::fs;
use tauri::{State, WebviewWindow};

use crate::state::AppState;

fn companion_transport_error(service: &str, error: reqwest::Error) -> String {
    let reason = if error.is_timeout() { "请求超时（10 秒），正在等待本地服务响应" }
        else if error.is_connect() { "无法连接本地服务，服务可能正在启动或重启" }
        else { "本地服务连接中断" };
    tracing::warn!("companion {} transport error: {}", service, error.without_url());
    format!("companion {service} service unavailable: {reason}")
}

const MAX_CONVS: usize = 200;

/// 超过 MAX_CONVS 时触发自动归档（不删除任何原始记录）。
/// 归档会话仍完整保留并参与检索，仅做轻微排序降权。
const ARCHIVE_BATCH: usize = 20;
const COMPANION_ID_PREFIX: &str = "companion:";
pub const COMPANION_HOME_ID: &str = "companion:b:home";

pub fn is_global_b(id: &str) -> bool {
    id == COMPANION_HOME_ID || id.strip_prefix("companion:b:goal:")
        .is_some_and(|suffix| suffix.len() == 32 && suffix.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()))
}

fn goal_conversation_id(goal_id: &str) -> String {
    use sha2::{Digest, Sha256};
    format!("companion:b:goal:{:.32}", format!("{:x}", Sha256::digest(goal_id.as_bytes())))
}

fn refresh_goal_title(entry: &mut ConvMetaEntry, seed: &str) -> bool {
    let refresh = (entry.title_generated != Some(true)
        || entry.auto_title_source.as_deref().is_some_and(|source| source != seed))
        && (entry.title != seed || entry.title_generated == Some(true));
    if refresh {
        entry.title = seed.to_owned();
        entry.title_generated = Some(false);
        entry.auto_title_source = None;
    }
    refresh
}

fn replace_title(entry: &mut ConvMetaEntry, title: String, expected: Option<String>) -> bool {
    if expected.as_ref().is_some_and(|old| old != &entry.title) {
        return false;
    }
    entry.title = title;
    entry.title_generated = Some(true);
    entry.auto_title_source = expected;
    true
}

pub fn ensure_goal_conversation(state: &AppState, goal_id: &str, title: &str) -> Result<ConvMetaEntry, String> {
    if goal_id.trim().is_empty() || goal_id.len() > 128 || title.trim().is_empty() || title.chars().count() > 4000 {
        return Err("invalid goal conversation".into());
    }
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let id = goal_conversation_id(goal_id);
    let existed = index.iter().any(|entry| entry.id == id);
    let pos = ensure_entry(&mut index, &id, now_ms(), ConversationOwner::Companion)?;
    let title: String = title.chars().take(120).collect();
    let refresh_title = refresh_goal_title(&mut index[pos], &title);
    if !existed || refresh_title || index[pos].project_binding.is_some() || is_archived(&index[pos]) {
        index[pos].project_binding = None;
        index[pos].project_focus = None;
        index[pos].status = None;
        index[pos].archived_at = None;
        write_index(&dir, &index)?;
    }
    Ok(index[pos].clone())
}

fn sync_goal_conversations(state: &AppState, response: &serde_json::Value) -> Result<(), String> {
    if let Some(goals) = response.pointer("/state/goal_agenda/goals").and_then(|v| v.as_array()) {
        for goal in goals.iter().filter(|g| g["conversation_id"].is_string()) {
            let id = goal["goal_id"].as_str().ok_or("invalid goal id")?;
            let title = goal["statement"].as_str().ok_or("invalid goal title")?;
            ensure_goal_conversation(state, id, title)?;
        }
    }
    Ok(())
}

static HISTORY_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

fn history_lock() -> std::sync::MutexGuard<'static, ()> {
    HISTORY_LOCK
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn atomic_write(path: &std::path::Path, bytes: &[u8]) -> Result<(), String> {
    let file_name = path
        .file_name()
        .map(|name| name.to_string_lossy().to_string())
        .ok_or_else(|| format!("invalid path: {}", path.display()))?;
    let tmp = path.with_file_name(format!("{file_name}.tmp"));
    fs::write(&tmp, bytes).map_err(|e| e.to_string())?;
    fs::rename(&tmp, path).map_err(|e| e.to_string())
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConversationProjectBinding {
    pub vault_id: String,
    pub project_id: String,
    pub bound_at: i64,
    pub binding_version: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "camelCase")]
pub struct ProjectFocusScope {
    #[serde(default)]
    pub chapter_ids: Vec<String>,
    #[serde(default)]
    pub material_ids: Vec<String>,
    #[serde(default)]
    pub context_ids: Vec<String>,
    #[serde(default)]
    pub task_ids: Vec<String>,
    #[serde(default)]
    pub scope_revision: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ConversationProjectScope {
    pub binding: Option<ConversationProjectBinding>,
    pub focus: Option<ProjectFocusScope>,
}

/// Conversation 的用户侧 owner。它不是模型角色，也不决定工具权限；仅用于
/// 强制隔离主 Research Agent 与伙伴窗口可见、可写的会话命名空间。
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ConversationOwner {
    MainAgent,
    Companion,
}

impl Default for ConversationOwner {
    fn default() -> Self {
        Self::MainAgent
    }
}

/// 执行审批档位：一次需要授权的工具调用由谁来决定。
///
/// - `User`：等用户点允许（历史默认，也是最保守的一档）
/// - `AutoReview`：由独立审查智能体逐项判定，无法确认即拒绝
/// - `Full`：跳过审批直接执行。**它不是沙箱**：凭据与监督层硬边界仍由
///   独立于本字段的检查拒绝，本字段只影响“要不要先问人”。
///
/// 只由真实用户界面经 Tauri 命令写入；模型输出、网页内容、请求体与 A/B
/// 内部指令都不能改档，sidecar 只有只读通道。
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "snake_case")]
pub enum ApprovalMode {
    #[default]
    User,
    AutoReview,
    Full,
}

/// 对话级模型绑定：该对话后续回合使用的模型配置（内联快照）。
///
/// 为什么内联快照而非只存 profileKey：设置页的 profile 可以被再次编辑或删除，
/// 而对话一旦绑定就应当稳定复现当时的模型与地址；内联快照语义确定、可回退。
/// 代价是设置页改 profile 后旧对话不自动跟随——这是刻意设计：对话绑定的
/// 就是当时那个模型。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ConversationLlmOverride {
    pub provider: String,
    pub model: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_url: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reasoning_effort: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub max_output_tokens: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub temperature: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub context_window_tokens: Option<u32>,
    pub updated_at: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConvMetaEntry {
    pub id: String,
    /// 老索引没有该字段时默认归属主 Agent，保证迁移兼容。
    #[serde(default)]
    pub owner: ConversationOwner,
    pub title: String,
    #[serde(rename = "createdAt")]
    pub created_at: i64,
    #[serde(rename = "updatedAt")]
    pub updated_at: i64,
    #[serde(rename = "titleGenerated", skip_serializing_if = "Option::is_none")]
    pub title_generated: Option<bool>,
    /// Seed used for an automatic title; absent on manual renames.
    #[serde(rename = "autoTitleSource", default, skip_serializing_if = "Option::is_none")]
    pub auto_title_source: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub compressed: Option<bool>,
    #[serde(rename = "projectBinding", skip_serializing_if = "Option::is_none")]
    pub project_binding: Option<ConversationProjectBinding>,
    #[serde(rename = "projectFocus", skip_serializing_if = "Option::is_none")]
    pub project_focus: Option<ProjectFocusScope>,
    /// New B conversations keep their body in the sidecar ledger. Once the
    /// first user message is accepted, project binding must be frozen here too.
    #[serde(default, rename = "companionBStarted", skip_serializing_if = "Option::is_none")]
    pub companion_b_started: Option<bool>,
    /// 用户手写的会话备注（便利贴）。仅用户可写，不参与模型自动推理。
    /// 空串等价于删除（序列化时省略）。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub note: Option<String>,
    #[serde(rename = "noteUpdatedAt", skip_serializing_if = "Option::is_none")]
    pub note_updated_at: Option<i64>,
    /// 生命周期状态：`active`（缺省）/ `archived`。
    /// 归档只是状态，不删除、不移动原始文件；归档会话仍参与历史检索。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub status: Option<String>,
    #[serde(rename = "archivedAt", skip_serializing_if = "Option::is_none")]
    pub archived_at: Option<i64>,
    /// 对话级模型绑定（内联快照）。缺省 = 回落全局 cfg.llm。
    /// Option + skip_serializing_if 保证老索引反序列化不受影响。
    #[serde(rename = "llmOverride", skip_serializing_if = "Option::is_none")]
    pub llm_override: Option<ConversationLlmOverride>,
    /// 用户标星（列表置顶）。只影响列表排序，不参与模型推理。
    /// 缺省/`None` 表示未标星，老索引反序列化不受影响。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub starred: Option<bool>,
}

fn history_dir(state: &State<'_, AppState>) -> std::path::PathBuf {
    let dest = history_dir_from_state(state);
    migrate_project_histories_once(&state.app_data_dir, &dest);
    dest
}

fn index_path(dir: &std::path::Path) -> std::path::PathBuf {
    dir.join("_index.json")
}

fn read_index(dir: &std::path::Path) -> Vec<ConvMetaEntry> {
    let path = index_path(dir);
    let Ok(raw) = fs::read_to_string(&path) else {
        return vec![];
    };
    serde_json::from_str(&raw).unwrap_or_default()
}

fn write_index(dir: &std::path::Path, index: &[ConvMetaEntry]) -> Result<(), String> {
    fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let json = serde_json::to_string(index).map_err(|e| e.to_string())?;
    atomic_write(&index_path(dir), json.as_bytes())
}

// ---- 执行审批档位（会话级） ----
//
// 用独立文件而不是塞进 `_index.json`：老索引不必迁移即可解释为 `user`，
// 读档位也只是一次小文件读，不牵动会话列表的写路径。
fn approval_modes_path(dir: &std::path::Path) -> std::path::PathBuf {
    dir.join("_approval_modes.json")
}

fn read_approval_modes(
    dir: &std::path::Path,
) -> std::collections::BTreeMap<String, ApprovalMode> {
    let Ok(raw) = fs::read_to_string(approval_modes_path(dir)) else {
        return std::collections::BTreeMap::new();
    };
    serde_json::from_str(&raw).unwrap_or_default()
}

fn write_approval_modes(
    dir: &std::path::Path,
    modes: &std::collections::BTreeMap<String, ApprovalMode>,
) -> Result<(), String> {
    fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let json = serde_json::to_string(modes).map_err(|e| e.to_string())?;
    atomic_write(&approval_modes_path(dir), json.as_bytes())
}

/// 新会话默认审批档位（`_approval_default.json`）。
///
/// 缺文件时按「帮我批准」解释——这是产品默认：需要授权时不再打断用户，
/// 由独立审查智能体逐项判断，无法确认即拒绝。它**不是**"全部放行"。
///
/// 只由用户界面经 Tauri 命令写；sidecar 与模型都只有只读通道。
fn approval_default_path(dir: &std::path::Path) -> std::path::PathBuf {
    dir.join("_approval_default.json")
}

fn read_approval_default(dir: &std::path::Path) -> ApprovalMode {
    fs::read_to_string(approval_default_path(dir))
        .ok()
        .and_then(|raw| serde_json::from_str::<ApprovalMode>(&raw).ok())
        .unwrap_or(ApprovalMode::AutoReview)
}

fn write_approval_default(dir: &std::path::Path, mode: ApprovalMode) -> Result<(), String> {
    fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let json = serde_json::to_string(&mode).map_err(|e| e.to_string())?;
    atomic_write(&approval_default_path(dir), json.as_bytes())
}

/// 生效档位：会话自己的设置优先，其次新会话默认，最后才回落到最保守值。
fn resolve_approval_mode(dir: &std::path::Path, id: &str) -> ApprovalMode {
    read_approval_modes(dir)
        .get(id)
        .copied()
        .unwrap_or_else(|| read_approval_default(dir))
}

fn now_ms() -> i64 {
    use std::time::{SystemTime, UNIX_EPOCH};
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

fn conversation_has_user_messages(dir: &std::path::Path, id: &str) -> bool {
    let path = dir.join(format!("{id}.json"));
    let Ok(raw) = fs::read_to_string(path) else {
        return false;
    };
    let Ok(messages) = serde_json::from_str::<Vec<serde_json::Value>>(&raw) else {
        return false;
    };
    messages.iter().any(|m| m.get("role").and_then(|r| r.as_str()) == Some("user"))
}

fn conversation_has_bound_messages(dir: &std::path::Path, entry: &ConvMetaEntry) -> bool {
    entry.companion_b_started.unwrap_or(false) || conversation_has_user_messages(dir, &entry.id)
}

fn apply_project_bind(
    entry: &mut ConvMetaEntry,
    vault_id: &str,
    project_id: &str,
    focus: Option<ProjectFocusScope>,
    has_user_messages: bool,
    now: i64,
) -> Result<(), String> {
    if let Some(existing) = &entry.project_binding {
        if existing.project_id != project_id {
            if has_user_messages {
                return Err(
                    "conversation already has messages; cannot rebind to another project".into(),
                );
            }
        } else if existing.vault_id == vault_id {
            // same project: refresh focus if provided, keep binding version
            if let Some(mut next_focus) = focus {
                let rev = entry
                    .project_focus
                    .as_ref()
                    .map(|f| f.scope_revision)
                    .unwrap_or(0)
                    .saturating_add(1);
                next_focus.scope_revision = rev.max(1);
                entry.project_focus = Some(next_focus);
            }
            entry.updated_at = now;
            return Ok(());
        }
    }

    entry.project_binding = Some(ConversationProjectBinding {
        vault_id: vault_id.to_string(),
        project_id: project_id.to_string(),
        bound_at: now,
        binding_version: 1,
    });
    let mut next_focus = focus.unwrap_or_default();
    if next_focus.scope_revision == 0 {
        next_focus.scope_revision = 1;
    }
    entry.project_focus = Some(next_focus);
    entry.updated_at = now;
    Ok(())
}

fn requested_owner(owner: Option<ConversationOwner>, id: &str) -> Result<ConversationOwner, String> {
    let owner = owner.unwrap_or_default();
    let is_companion_id = id.starts_with(COMPANION_ID_PREFIX);
    match (owner, is_companion_id) {
        (ConversationOwner::Companion, true) | (ConversationOwner::MainAgent, false) => Ok(owner),
        (ConversationOwner::Companion, false) => Err("companion conversation id must start with companion:".into()),
        (ConversationOwner::MainAgent, true) => Err("companion conversation is not accessible from main_agent".into()),
    }
}

fn entry_belongs_to(entry: &ConvMetaEntry, owner: ConversationOwner) -> bool {
    entry.owner == owner
}

fn companion_entry<'a>(index: &'a [ConvMetaEntry], id: &str) -> Result<&'a ConvMetaEntry, String> {
    requested_owner(Some(ConversationOwner::Companion), id)?;
    index
        .iter()
        .find(|entry| entry.id == id && entry.owner == ConversationOwner::Companion)
        .ok_or_else(|| "companion conversation not found".into())
}

fn companion_scope_from_index(
    index: &[ConvMetaEntry],
    id: &str,
) -> Result<ConversationProjectScope, String> {
    let entry = companion_entry(index, id)?;
    Ok(ConversationProjectScope {
        binding: entry.project_binding.clone(),
        focus: entry.project_focus.clone(),
    })
}

fn require_companion_window(window: &WebviewWindow, state: &AppState) -> Result<(), String> {
    if window.label() != "companion-control" {
        return Err("companion message unavailable in this window".into());
    }
    crate::commands::voice::require_voice_window(window, state)
}

/// The only UI entry for a new user→B message. The Host stamps its source and
/// project binding; the client cannot provide sender, channel or task state.
#[tauri::command]
pub async fn submit_companion_user_message(
    id: String,
    content: String,
    request_id: String,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    submit_companion_message_inner(&state, id, content, request_id).await
}

pub(crate) async fn submit_companion_message_inner(
    state: &AppState, id: String, content: String, request_id: String,
) -> Result<serde_json::Value, String> {
    if content.trim().is_empty() || content.chars().count() > 65_536 {
        return Err("invalid companion message content".into());
    }
    uuid::Uuid::parse_str(&request_id).map_err(|_| "invalid companion request id".to_string())?;
    let (project_id, binding_version) = {
        let _guard = history_lock();
        let dir = history_dir_from_state(state);
        migrate_project_histories_once(&state.app_data_dir, &dir);
        let index = read_index(&dir);
        let entry = companion_entry(&index, &id)?;
        (
            entry.project_binding.as_ref().map(|binding| binding.project_id.clone()),
            entry.project_binding.as_ref().map(|binding| binding.binding_version),
        )
    };
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .post(format!("http://127.0.0.1:{port}/internal/companion/messages/user"))
        .header("x-tlb-host-token", token)
        .json(&serde_json::json!({
            "conversation_id": id,
            "content": content,
            "idempotency_key": request_id,
            "project_id": project_id,
            "binding_version": binding_version,
        }))
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("message", error))?;
    if !response.status().is_success() {
        return Err(format!("companion message rejected ({})", response.status()));
    }
    let receipt = response.json().await.map_err(|_| "invalid companion message receipt".to_string())?;
    {
        let _guard = history_lock();
        let dir = history_dir_from_state(state);
        let mut index = read_index(&dir);
        let entry = index.iter_mut().find(|entry| entry.id == id && entry.owner == ConversationOwner::Companion)
            .ok_or("companion conversation not found")?;
        if id.starts_with("companion:b:") {
            entry.companion_b_started = Some(true);
            entry.updated_at = now_ms();
            index.sort_by(|a, b| b.updated_at.cmp(&a.updated_at));
            write_index(&dir, &index)?;
        }
    }
    Ok(receipt)
}

/// Register one durable voice delegation, never the global goal/home history.
pub(crate) fn register_voice_conversation(
    data_root: &std::path::Path, id: &str, project_id: Option<&str>, title: &str,
) -> Result<(), String> {
    let suffix = id.strip_prefix("companion:b:voice:").ok_or("invalid voice conversation")?;
    uuid::Uuid::parse_str(suffix).map_err(|_| "invalid voice conversation")?;
    if let Some(project) = project_id {
        let conn = crate::commands::projects::open_trilobite_db(data_root)?;
        if crate::commands::projects::project_workspace_path(&conn, project).is_none() {
            return Err("project not found".into());
        }
    }
    let _guard = history_lock();
    let dir = crate::data_dir::conversations_dir(data_root);
    migrate_project_histories_once(data_root, &dir);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    if let Some(entry) = index.iter().find(|entry| entry.id == id) {
        companion_entry(&index, id)?;
        if entry.project_binding.as_ref().map(|b| b.project_id.as_str()) != project_id {
            return Err("voice conversation project conflict".into());
        }
        return Ok(());
    }
    let now = now_ms();
    let pos = ensure_entry(&mut index, id, now, ConversationOwner::Companion)?;
    index[pos].title = format!("语音委托：{}", title.chars().take(40).collect::<String>());
    if let Some(project) = project_id {
        apply_project_bind(&mut index[pos], project, project, None, false, now)?;
    }
    write_index(&dir, &index)
}

/// Register a new B conversation without storing its dialogue in legacy JSON.
#[tauri::command]
pub fn create_companion_b_conversation(
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    require_companion_window(&window, &state)?;
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let id = format!("companion:b:{}", uuid::Uuid::new_v4());
    let now = now_ms();
    let pos = ensure_entry(&mut index, &id, now, ConversationOwner::Companion)?;
    index[pos].title = "新对话".into();
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

/// The durable B home exists before the user starts a chat. The sidecar may
/// request it through the authenticated Host API during startup.
pub fn ensure_companion_home(state: &AppState) -> Result<ConvMetaEntry, String> {
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    migrate_project_histories_once(&state.app_data_dir, &dir);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    if let Some(entry) = index.iter_mut().find(|entry| entry.id == COMPANION_HOME_ID) {
        if is_archived(entry) {
            entry.status = None;
            entry.archived_at = None;
            let revived = entry.clone();
            write_index(&dir, &index)?;
            return Ok(revived);
        }
        return Ok(entry.clone());
    }
    let pos = ensure_entry(&mut index, COMPANION_HOME_ID, now_ms(), ConversationOwner::Companion)?;
    index[pos].title = "B 的自主对话".into();
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

pub fn mark_companion_home_started(state: &AppState) -> Result<(), String> {
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    let mut index = read_index(&dir);
    let entry = index.iter_mut().find(|entry| entry.id == COMPANION_HOME_ID
        && entry.owner == ConversationOwner::Companion)
        .ok_or("companion home not found")?;
    if entry.companion_b_started != Some(true) {
        entry.companion_b_started = Some(true);
        write_index(&dir, &index)?;
    }
    Ok(())
}

#[tauri::command]
pub fn ensure_companion_b_home(
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    require_companion_window(&window, &state)?;
    ensure_companion_home(&state)
}

#[tauri::command]
pub async fn get_companion_desire(
    id: String,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    if !is_global_b(&id) {
        return Err("desire is only available in B home".into());
    }
    ensure_companion_home(&state)?;
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .get(format!("http://127.0.0.1:{port}/internal/companion/desire"))
        .header("x-tlb-host-token", token)
        .query(&[("conversation_id", id)])
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("desire", error))?;
    if !response.status().is_success() {
        return Err(format!("companion desire read rejected ({})", response.status()));
    }
    let data: serde_json::Value = response.json().await.map_err(|_| "invalid companion desire state".to_string())?;
    sync_goal_conversations(&state, &data)?;
    Ok(data)
}

#[tauri::command]
pub async fn control_companion_desire(
    id: String,
    action: String,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    if id != COMPANION_HOME_ID || !matches!(action.as_str(), "pause" | "resume") {
        return Err("invalid companion desire control".into());
    }
    ensure_companion_home(&state)?;
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .post(format!("http://127.0.0.1:{port}/internal/companion/desire/control"))
        .header("x-tlb-host-token", token)
        .json(&serde_json::json!({"conversation_id": id, "action": action}))
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("desire", error))?;
    if !response.status().is_success() {
        return Err(format!("companion desire control rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion desire receipt".into())
}

/// Trusted UI settings, independent of conversation control and model tools.
#[tauri::command]
pub async fn companion_runtime_settings(
    max_parallel_a_per_goal: Option<i64>,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    crate::commands::voice::require_voice_window(&window, &state)?;
    if max_parallel_a_per_goal.is_some_and(|n| !(1..=i32::MAX as i64).contains(&n)) {
        return Err("每目标并发任务数必须为正整数".into());
    }
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let url = format!("http://127.0.0.1:{port}/internal/companion/settings");
    let client = reqwest::Client::new();
    let request = match max_parallel_a_per_goal {
        Some(value) => client.post(url).json(&serde_json::json!({"max_parallel_a_per_goal": value})),
        None => client.get(url),
    };
    let response = request.header("x-tlb-host-token", token)
        .timeout(std::time::Duration::from_secs(10)).send().await
        .map_err(|error| companion_transport_error("settings", error))?;
    if !response.status().is_success() {
        return Err(format!("伙伴设置失败（{}）：{}", response.status(), response.text().await.unwrap_or_default()));
    }
    response.json().await.map_err(|_| "invalid companion settings receipt".into())
}

#[tauri::command]
pub async fn mutate_companion_goal(
    payload: serde_json::Value,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    ensure_companion_home(&state)?;
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .post(format!("http://127.0.0.1:{port}/internal/companion/goals"))
        .header("x-tlb-host-token", token)
        .json(&payload)
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("goal", error))?;
    if !response.status().is_success() {
        return Err(format!("目标变更失败（{}）：{}", response.status(), response.text().await.unwrap_or_default()));
    }
    let data: serde_json::Value = response.json().await.map_err(|_| "invalid companion goal receipt".to_string())?;
    sync_goal_conversations(&state, &data)?;
    Ok(data)
}

#[tauri::command]
pub async fn list_companion_messages(
    id: String,
    thread_id: String,
    after_seq: u64,
    limit: u16,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    {
        let _guard = history_lock();
        let index = read_index(&history_dir(&state));
        companion_entry(&index, &id)?;
    }
    if limit == 0 || limit > 500 {
        return Err("invalid companion message limit".into());
    }
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .get(format!("http://127.0.0.1:{port}/internal/companion/messages"))
        .header("x-tlb-host-token", token)
        .query(&[
            ("conversation_id", id.as_str()),
            ("thread_id", thread_id.as_str()),
            ("after_seq", &after_seq.to_string()),
            ("limit", &limit.to_string()),
        ])
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("message", error))?;
    if !response.status().is_success() {
        return Err(format!("companion message read rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion message page".into())
}

/// Host-gated A→B messages across this companion conversation's tasks.
#[tauri::command]
pub async fn list_companion_a_replies(
    id: String,
    after_cursor: u64,
    limit: u16,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    {
        let _guard = history_lock();
        companion_entry(&read_index(&history_dir(&state)), &id)?;
    }
    if limit == 0 || limit > 500 {
        return Err("invalid companion message limit".into());
    }
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .get(format!("http://127.0.0.1:{port}/internal/companion/messages/a-replies"))
        .header("x-tlb-host-token", token)
        .query(&[
            ("conversation_id", id.as_str()),
            ("after_cursor", &after_cursor.to_string()),
            ("limit", &limit.to_string()),
        ])
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("A reply", error))?;
    if !response.status().is_success() {
        return Err(format!("companion A reply read rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion A reply page".into())
}

#[tauri::command]
pub async fn list_companion_tasks(
    id: String,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    {
        let _guard = history_lock();
        companion_entry(&read_index(&history_dir(&state)), &id)?;
    }
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .get(format!("http://127.0.0.1:{port}/internal/companion/tasks"))
        .header("x-tlb-host-token", token)
        .query(&[("conversation_id", id.as_str())])
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("task", error))?;
    if !response.status().is_success() {
        return Err(format!("companion task read rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion task page".into())
}

/// Host-gated replay of B or selected A execution runs. Run events remain
/// separate from the ordinary user/B and B/A message ledger.
#[tauri::command]
pub async fn list_companion_runs(
    id: String,
    lane: String,
    task_id: Option<String>,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    {
        let _guard = history_lock();
        companion_entry(&read_index(&history_dir(&state)), &id)?;
    }
    let valid_lane = match (lane.as_str(), task_id.as_deref()) {
        ("a", Some(value)) => value.starts_with("companion-task:") && value.len() <= 128,
        ("b", None) => true,
        _ => false,
    };
    if !valid_lane {
        return Err("invalid companion run lane".into());
    }
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let mut query = vec![("conversation_id", id), ("lane", lane)];
    if let Some(task_id) = task_id { query.push(("task_id", task_id)); }
    let response = reqwest::Client::new()
        .get(format!("http://127.0.0.1:{port}/internal/companion/runs"))
        .header("x-tlb-host-token", token)
        .query(&query)
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("run", error))?;
    if !response.status().is_success() {
        return Err(format!("companion run read rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion run page".into())
}

#[tauri::command]
pub async fn list_companion_run_events(
    id: String,
    run_id: String,
    after_seq: u64,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    {
        let _guard = history_lock();
        companion_entry(&read_index(&history_dir(&state)), &id)?;
    }
    uuid::Uuid::parse_str(&run_id).map_err(|_| "invalid companion run id".to_string())?;
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .get(format!("http://127.0.0.1:{port}/internal/companion/runs/{run_id}/events"))
        .header("x-tlb-host-token", token)
        .query(&[("conversation_id", id), ("after_seq", after_seq.to_string())])
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("run event", error))?;
    if !response.status().is_success() {
        return Err(format!("companion run events rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion run events".into())
}

/// Pause or resume one A/B task under the Host-owned conversation binding.
#[tauri::command]
pub async fn control_companion_task(
    id: String,
    task_id: String,
    action: String,
    window: WebviewWindow,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    require_companion_window(&window, &state)?;
    if action != "pause" && action != "resume" {
        return Err("invalid companion task action".into());
    }
    if !task_id.starts_with("companion-task:") || task_id.len() > 128 {
        return Err("invalid companion task id".into());
    }
    let (project_id, binding_version) = {
        let _guard = history_lock();
        let index = read_index(&history_dir(&state));
        let entry = companion_entry(&index, &id)?;
        (
            entry.project_binding.as_ref().map(|binding| binding.project_id.clone()),
            entry.project_binding.as_ref().map(|binding| binding.binding_version),
        )
    };
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state.host_token.lock().map_err(|e| e.to_string())?
        .clone().ok_or("host token is not ready")?;
    let response = reqwest::Client::new()
        .post(format!("http://127.0.0.1:{port}/internal/companion/tasks/{action}"))
        .header("x-tlb-host-token", token)
        .json(&serde_json::json!({
            "conversation_id": id,
            "task_id": task_id,
            "project_id": project_id,
            "binding_version": binding_version,
        }))
        .timeout(std::time::Duration::from_secs(10))
        .send().await.map_err(|error| companion_transport_error("task", error))?;
    if !response.status().is_success() {
        return Err(format!("companion task control rejected ({})", response.status()));
    }
    response.json().await.map_err(|_| "invalid companion task control receipt".into())
}

fn ensure_entry(
    index: &mut Vec<ConvMetaEntry>,
    id: &str,
    now: i64,
    owner: ConversationOwner,
) -> Result<usize, String> {
    if let Some(pos) = index.iter().position(|c| c.id == id) {
        if entry_belongs_to(&index[pos], owner) {
            return Ok(pos);
        }
        return Err("conversation belongs to a different owner".into());
    }
    index.insert(
        0,
        ConvMetaEntry {
            id: id.to_string(),
            owner,
            title: "New conversation".into(),
            created_at: now,
            updated_at: now,
            title_generated: Some(false),
            auto_title_source: None,
            compressed: None,
            project_binding: None,
            project_focus: None,
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        },
    );
    Ok(0)
}

/// `save_conv` 重建索引条目时必须原样继承的「用户侧元数据」。
///
/// 漏掉任何一个字段，都会在每次对话落盘时被静默清空——REQ-175 的星标消失就是这么来的
/// （保存消息时把 `starred` 写成了固定 `None`）。抽成独立函数是为了让单元测试直接复用
/// 同一份逻辑，而不是各写一遍：新增字段时测试会跟着编译失败，而不是悄悄漏掉。
type InheritedConvMeta = (
    Option<ConversationProjectBinding>,
    Option<ProjectFocusScope>,
    Option<bool>,
    Option<String>,
    Option<i64>,
    Option<bool>,
    Option<String>,
    Option<i64>,
    Option<ConversationLlmOverride>,
);

fn inherited_conv_meta(entry: Option<&ConvMetaEntry>) -> InheritedConvMeta {
    match entry {
        Some(c) => (
            c.project_binding.clone(),
            c.project_focus.clone(),
            c.companion_b_started,
            c.note.clone(),
            c.note_updated_at,
            c.starred,
            c.status.clone(),
            c.archived_at,
            c.llm_override.clone(),
        ),
        None => (None, None, None, None, None, None, None, None, None),
    }
}

fn is_archived(entry: &ConvMetaEntry) -> bool {
    entry.status.as_deref() == Some("archived")
}

/// 活跃会话数超过 MAX_CONVS 时，把最旧的活跃会话标记为归档。
/// 只改状态，不删除文件、不移除索引条目——归档会话仍参与历史检索。
fn auto_archive_overflow(index: &mut [ConvMetaEntry], archived_at: i64) {
    let active_count = index.iter().filter(|c| !is_archived(c)).count();
    if active_count <= MAX_CONVS {
        return;
    }
    let to_archive = (active_count - MAX_CONVS).min(ARCHIVE_BATCH);
    // index 已按 updated_at 降序，末尾是最旧的活跃会话。
    let mut archived = 0;
    for entry in index.iter_mut().rev() {
        if archived >= to_archive {
            break;
        }
        if !is_archived(entry) && !is_global_b(&entry.id) {
            entry.status = Some("archived".into());
            entry.archived_at = Some(archived_at);
            archived += 1;
        }
    }
}

/// 列出全部对话（按 updatedAt 降序）。会话与当前项目工作区无关。
#[tauri::command]
pub fn list_convs(
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<Vec<ConvMetaEntry>, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let owner = owner.unwrap_or_default();
    let mut entries: Vec<ConvMetaEntry> = read_index(&dir)
        .into_iter()
        .filter(|entry| entry_belongs_to(entry, owner))
        .collect();
    // 列表是界面读取「本对话绑定哪个模型」的通道，窗口必须与
    // /conversations/{id}/llm 用同一口径补全，否则界面分母和运行期会分叉。
    // 只补返回值，不写回 _index.json：设置再改一次，下次读仍然跟得上。
    if let Ok(cfg) = state.config.read() {
        for entry in &mut entries {
            if let Some(override_) = entry.llm_override.as_mut() {
                let window = cfg
                    .llm_profile(&override_.provider, &override_.model)
                    .and_then(|profile| profile.context_window_tokens);
                apply_profile_context_window(override_, window);
            }
        }
    }
    Ok(entries)
}

/// 读取单条对话的消息数组（原始 JSON 字符串）
#[tauri::command]
pub fn load_conv(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let owner = requested_owner(owner, &id)?;
    let index = read_index(&dir);
    if let Some(entry) = index.iter().find(|entry| entry.id == id) {
        if !entry_belongs_to(entry, owner) {
            return Err("conversation belongs to a different owner".into());
        }
    } else if owner != ConversationOwner::MainAgent {
        return Err("companion conversation not found".into());
    }
    let path = dir.join(format!("{id}.json"));
    fs::read_to_string(&path).map_err(|e| format!("load_conv failed: {e}"))
}

/// 保存对话（新建或覆盖）。保留已有 projectBinding / projectFocus。
#[tauri::command]
pub fn save_conv(
    id: String,
    title: String,
    created_at: i64,
    updated_at: i64,
    title_generated: Option<bool>,
    compressed: Option<bool>,
    messages_json: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;

    let mut index = read_index(&dir);
    let owner = requested_owner(owner, &id)?;
    if let Some(existing) = index.iter().find(|entry| entry.id == id) {
        if !entry_belongs_to(existing, owner) {
            return Err("conversation belongs to a different owner".into());
        }
    }
    atomic_write(&dir.join(format!("{id}.json")), messages_json.as_bytes())?;
    let (project_binding, project_focus, companion_b_started, note, note_updated_at, starred, status, archived_at, llm_override) =
        inherited_conv_meta(index.iter().find(|c| c.id == id));

    let entry = ConvMetaEntry {
        id: id.clone(),
        owner,
        title,
        created_at,
        updated_at,
        title_generated,
        auto_title_source: index.iter().find(|c| c.id == id).and_then(|c| c.auto_title_source.clone()),
        compressed,
        project_binding,
        project_focus,
        companion_b_started,
        note,
        note_updated_at,
        starred,
        status,
        archived_at,
        llm_override,
    };

    if let Some(pos) = index.iter().position(|c| c.id == id) {
        index[pos] = entry;
    } else {
        index.insert(0, entry);
    }

    index.sort_by(|a, b| b.updated_at.cmp(&a.updated_at));
    // 超过上限时自动归档最旧的活跃会话（不删除原始记录）；
    // 归档会话仍完整保留并参与历史检索，仅做轻微排序降权。
    auto_archive_overflow(&mut index, updated_at);

    write_index(&dir, &index)
}

/// 绑定或改绑对话的项目 scope（空对话可改绑；有用户消息后禁止换项目）
#[tauri::command]
pub fn bind_conversation_project(
    id: String,
    project_id: String,
    focus: Option<ProjectFocusScope>,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    if is_global_b(&id) {
        return Err("B autonomous home is global; bind a regular B conversation instead".into());
    }
    if project_id.trim().is_empty() {
        return Err("project_id is required".into());
    }
    // vault 概念已移除：绑定记录的就是「绑定项目」本身，字段名保留以兼容旧数据读取。
    let vault_id = project_id.trim().to_string();
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;

    let mut index = read_index(&dir);
    let now = now_ms();
    let pos = ensure_entry(&mut index, &id, now, requested_owner(owner, &id)?)?;
    let has_messages = conversation_has_bound_messages(&dir, &index[pos]);
    apply_project_bind(
        &mut index[pos],
        &vault_id,
        project_id.trim(),
        focus,
        has_messages,
        now,
    )?;
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

/// 解除对话项目绑定。仅允许尚无用户消息的对话（有消息后请新建全局对话）。
#[tauri::command]
pub fn unbind_conversation_project(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let now = now_ms();
    let pos = ensure_entry(&mut index, &id, now, requested_owner(owner, &id)?)?;
    if conversation_has_bound_messages(&dir, &index[pos]) {
        return Err(
            "conversation already has messages; cannot unbind project — start a new chat".into(),
        );
    }
    index[pos].project_binding = None;
    index[pos].project_focus = None;
    index[pos].updated_at = now;
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

/// 设置/清除对话备注（便利贴）。`note` 为空串或纯空白等价于删除。
/// 备注由用户手写、按单个对话绑定，随会话生命周期增删（删除会话时一并消失）。
#[tauri::command]
pub fn set_conv_note(
    id: String,
    note: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let now = now_ms();
    let pos = ensure_entry(&mut index, &id, now, requested_owner(owner, &id)?)?;

    let trimmed = note.trim();
    if trimmed.is_empty() {
        index[pos].note = None;
        index[pos].note_updated_at = Some(now);
    } else {
        index[pos].note = Some(trimmed.to_string());
        index[pos].note_updated_at = Some(now);
    }
    // 备注变更不改变消息内容，因此不更新 updated_at（避免影响列表排序语义）。
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

/// 设置/取消对话标星（列表内置顶）。只写会话索引，**不**更新 `updated_at`：
/// 标星只影响排序，取消后按时间序自然回落原位，无需额外记录「原位置」。
#[tauri::command]
pub fn set_conv_starred(
    id: String,
    starred: bool,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let now = now_ms();
    let pos = ensure_entry(&mut index, &id, now, requested_owner(owner, &id)?)?;

    index[pos].starred = if starred { Some(true) } else { None };
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

/// 设置/清除对话级模型绑定。只写会话索引，不影响正在运行的回合（下一轮生效）。
/// 传 `None` 表示清除绑定，回落全局默认模型。
#[tauri::command]
pub fn set_conv_llm(
    id: String,
    llm_override: Option<ConversationLlmOverride>,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let now = now_ms();
    let pos = ensure_entry(&mut index, &id, now, requested_owner(owner, &id)?)?;

    index[pos].llm_override = llm_override.map(|mut ov| {
        if ov.updated_at == 0 {
            ov.updated_at = now;
        }
        ov
    });
    // 模型绑定变更不改变消息内容，不更新 updated_at，避免影响列表排序语义。
    let entry = index[pos].clone();
    write_index(&dir, &index)?;
    Ok(entry)
}

/// 设置对话的执行审批档位。
///
/// 只写会话级配置：正在运行的回合继续用它启动时冻结的档位，下一次运行才生效。
/// 这是唯一写入口，预期由真实用户界面调用；sidecar 只有只读通道。
#[tauri::command]
pub fn set_conv_approval_mode(
    id: String,
    mode: ApprovalMode,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ApprovalMode, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let index = read_index(&dir);
    let owner = requested_owner(owner, &id)?;
    if !index.iter().any(|c| c.id == id && entry_belongs_to(c, owner)) {
        return Err(format!("conversation not found: {id}"));
    }
    let mut modes = read_approval_modes(&dir);
    // 三档都落盘。不能省略"恰好等于默认值"的那一档：新会话默认以后可能被改，
    // 一旦省略写入，用户在这里显式选的 user 会被新的默认值悄悄覆盖。
    modes.insert(id, mode);
    write_approval_modes(&dir, &modes)?;
    Ok(mode)
}

/// 一次读取结果里的 scope：这个档位属于谁。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ApprovalScope {
    /// 该对话自己的设置（会话已落库）
    Conversation,
    /// 会话还没落库，读的是「新会话默认」
    Default,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ConvApprovalState {
    pub mode: ApprovalMode,
    pub scope: ApprovalScope,
}

/// 读取对话当前的审批档位与归属（供界面初始化、切页或重连后校准）。
///
/// 会话还没落库时（刚点"新对话"、尚未发第一条消息）不报错，而是返回
/// 「新会话默认」并标明 `scope=default`：界面据此把用户的选择写进默认档，
/// 而不是伪造一个空的会话条目，也不会因为报错把按钮禁用。
#[tauri::command]
pub fn get_conv_approval_state(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvApprovalState, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let index = read_index(&dir);
    let owner = requested_owner(owner, &id)?;
    let exists = index
        .iter()
        .any(|c| c.id == id && entry_belongs_to(c, owner));
    if !exists {
        return Ok(ConvApprovalState {
            mode: read_approval_default(&dir),
            scope: ApprovalScope::Default,
        });
    }
    Ok(ConvApprovalState {
        mode: resolve_approval_mode(&dir, &id),
        scope: ApprovalScope::Conversation,
    })
}

/// 读取「新会话默认」审批档位。
#[tauri::command]
pub fn get_default_approval_mode(state: State<'_, AppState>) -> ApprovalMode {
    let _guard = history_lock();
    let dir = history_dir(&state);
    read_approval_default(&dir)
}

/// 设置「新会话默认」审批档位。
///
/// 只影响尚未显式设置过的会话（含刚开的新对话与伙伴自驱会话）；已经自带
/// 档位的会话不受影响，也不追溯正在运行的回合。
#[tauri::command]
pub fn set_default_approval_mode(
    mode: ApprovalMode,
    state: State<'_, AppState>,
) -> Result<ApprovalMode, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    write_approval_default(&dir, mode)?;
    Ok(mode)
}

/// 更新对话 FocusScope（同项目内），自动递增 scopeRevision
#[tauri::command]
pub fn update_conversation_project_focus(
    id: String,
    focus: ProjectFocusScope,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ProjectFocusScope, String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let mut index = read_index(&dir);
    let owner = requested_owner(owner, &id)?;
    let entry = index
        .iter_mut()
        .find(|c| c.id == id && entry_belongs_to(c, owner))
        .ok_or_else(|| format!("conversation not found: {id}"))?;
    if entry.project_binding.is_none() {
        return Err("conversation has no project binding".into());
    }
    let mut next = focus;
    let rev = entry
        .project_focus
        .as_ref()
        .map(|f| f.scope_revision)
        .unwrap_or(0)
        .saturating_add(1);
    next.scope_revision = rev.max(1);
    entry.project_focus = Some(next.clone());
    entry.updated_at = now_ms();
    write_index(&dir, &index)?;
    Ok(next)
}

/// 读取对话的权威 project binding/focus
#[tauri::command]
pub fn get_conversation_project_scope(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConversationProjectScope, String> {
    let owner = requested_owner(owner, &id)?;
    let scope = read_conversation_project_scope(&state, &id);
    let _guard = history_lock();
    let dir = history_dir(&state);
    let entry = read_index(&dir)
        .into_iter()
        .find(|entry| entry.id == id && entry_belongs_to(entry, owner));
    if entry.is_none() && owner == ConversationOwner::Companion {
        return Err("companion conversation not found".into());
    }
    Ok(scope)
}

/// 读取对话的权威模型绑定（供 Python 回合开始时解析）。
/// 本地运行时（llama.cpp / Ollama 等）的监听端口是动态分配的，会话绑定里存的
/// `baseUrl` 一遇到本地模型重启就会失效——切回该对话就只剩 Connection error。
/// 因此本地 Provider 一律以 config 中当前 profile 的地址为准，会话绑定只当作
/// provider/model 的选择；只有在拿不到最新地址时（本地模型未运行）才退回快照。
/// 云端 Provider 的地址是用户固定配置，必须保留快照原值。
fn resolve_override_base_url(
    provider: &str,
    snapshot: Option<String>,
    latest: Option<String>,
) -> Option<String> {
    if crate::commands::sidecar::is_local_llm_provider(provider) {
        latest.or(snapshot)
    } else {
        snapshot
    }
}

/// 用设置页里该模型 profile 的当前窗口补全会话绑定快照。
///
/// 快照冻结的是「这一轮用哪个模型」，而上下文窗口是这个模型的属性：用户在设置里
/// 把窗口从 128K 改成 1M 再回到旧对话，如果仍按快照里的旧值（或快照里根本没有
/// 这个字段）走，压缩阈值与界面分母就会一直停在旧值/默认 128K，看起来就像
/// 「改了设置没生效」。profile 留空表示「未设置」，此时保留快照值，交给运行时
/// 探测/模型目录/默认值兜底——不能把空值当成 0 传下去。
fn apply_profile_context_window(override_: &mut ConversationLlmOverride, latest: Option<u32>) {
    if let Some(tokens) = latest.filter(|tokens| *tokens > 0) {
        override_.context_window_tokens = Some(tokens);
    }
}

/// 返回原始 JSON value；无绑定时为 null。
pub(crate) fn read_conversation_llm_override(
    state: &AppState,
    id: &str,
) -> Option<ConversationLlmOverride> {
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    migrate_project_histories_once(&state.app_data_dir, &dir);
    let index = read_index(&dir);
    index
        .iter()
        .find(|c| c.id == id)
        .and_then(|c| c.llm_override.clone())
        .map(|mut override_| {
            let profile = state.config.read().ok().and_then(|cfg| {
                cfg.llm_profile(&override_.provider, &override_.model)
                    .map(|profile| (profile.base_url.clone(), profile.context_window_tokens))
            });
            let (latest_base_url, latest_window) = profile.unwrap_or((None, None));
            override_.base_url = resolve_override_base_url(
                &override_.provider,
                override_.base_url.clone(),
                latest_base_url,
            );
            apply_profile_context_window(&mut override_, latest_window);
            override_
        })
}

/// 读取对话的权威审批档位（供 Python 回合开始时解析）。
///
/// 优先级：会话自己的设置 → 新会话默认 → 最保守值。伙伴自驱会话
/// （`companion:*`）通常没有自己的条目，因此直接跟随新会话默认。
pub(crate) fn read_conversation_approval_mode(state: &AppState, id: &str) -> ApprovalMode {
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    migrate_project_histories_once(&state.app_data_dir, &dir);
    resolve_approval_mode(&dir, id)
}

/// Host API / 内部：按 session_id 读取权威 scope。
pub(crate) fn read_conversation_project_scope(
    state: &AppState,
    id: &str,
) -> ConversationProjectScope {
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    migrate_project_histories_once(&state.app_data_dir, &dir);
    let index = read_index(&dir);
    let entry = index.iter().find(|c| c.id == id);
    ConversationProjectScope {
        binding: entry.and_then(|c| c.project_binding.clone()),
        focus: entry.and_then(|c| c.project_focus.clone()),
    }
}

/// Host API: reject missing/main conversations before a companion lane runs.
pub(crate) fn read_companion_project_scope(
    state: &AppState,
    id: &str,
) -> Result<ConversationProjectScope, String> {
    let _guard = history_lock();
    let dir = history_dir_from_state(state);
    migrate_project_histories_once(&state.app_data_dir, &dir);
    companion_scope_from_index(&read_index(&dir), id)
}

fn history_dir_from_state(state: &AppState) -> std::path::PathBuf {
    crate::data_dir::conversations_dir(&state.app_data_dir)
}

const HISTORY_MIGRATE_MARKER: &str = ".migrated-from-projects";

fn migrate_project_histories_once(data_root: &std::path::Path, dest: &std::path::Path) {
    let marker = dest.join(HISTORY_MIGRATE_MARKER);
    if marker.exists() {
        return;
    }
    let mut index = read_index(dest);
    if let Ok(entries) = fs::read_dir(data_root.join("projects")) {
        for entry in entries.flatten() {
            let src = entry.path().join("history");
            if src.is_dir() {
                merge_history_dir(&src, dest, &mut index);
            }
        }
    }
    let _ = write_index(dest, &index);
    let _ = atomic_write(&marker, b"ok\n");
}

fn merge_history_dir(
    src: &std::path::Path,
    dest: &std::path::Path,
    index: &mut Vec<ConvMetaEntry>,
) {
    for meta in read_index(src) {
        let newer = index
            .iter()
            .find(|existing| existing.id == meta.id)
            .map(|existing| meta.updated_at > existing.updated_at)
            .unwrap_or(true);
        if !newer {
            continue;
        }
        let file_name = format!("{}.json", meta.id);
        let src_file = src.join(&file_name);
        if src_file.is_file() {
            let _ = fs::copy(&src_file, dest.join(&file_name));
        }
        index.retain(|existing| existing.id != meta.id);
        index.push(meta);
    }
    index.sort_by(|a, b| b.updated_at.cmp(&a.updated_at));
    // 合并后可能超出上限：自动归档最旧活跃会话，而非丢弃索引条目。
    auto_archive_overflow(index, now_ms());
}

/// 更新对话标题（仅改索引，不动消息文件）
#[tauri::command]
pub fn update_conv_title(
    id: String,
    title: String,
    owner: Option<ConversationOwner>,
    expected_title: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let mut index = read_index(&dir);
    let owner = requested_owner(owner, &id)?;
    if let Some(entry) = index.iter_mut().find(|c| c.id == id && entry_belongs_to(c, owner)) {
        if !replace_title(entry, title, expected_title) {
            return Ok(());
        }
    }
    write_index(&dir, &index)
}

/// 标记对话历史已压缩
#[tauri::command]
pub fn mark_conv_compressed(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let _guard = history_lock();
    let dir = history_dir(&state);
    let mut index = read_index(&dir);
    let owner = requested_owner(owner, &id)?;
    if let Some(entry) = index.iter_mut().find(|c| c.id == id && entry_belongs_to(c, owner)) {
        entry.compressed = Some(true);
    }
    write_index(&dir, &index)
}

/// 归档单条对话：只改生命周期状态，保留原始记录并继续参与历史检索。
#[tauri::command]
pub fn archive_conv(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    set_conv_archived(&id, true, owner, &state)
}

/// 取消归档，恢复为活跃。
#[tauri::command]
pub fn unarchive_conv(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    set_conv_archived(&id, false, owner, &state)
}

fn set_conv_archived(
    id: &str,
    archived: bool,
    owner: Option<ConversationOwner>,
    state: &State<'_, AppState>,
) -> Result<ConvMetaEntry, String> {
    if archived && is_global_b(&id) {
        return Err("B 的自主会话不能归档；请暂停长期目标".into());
    }
    let _guard = history_lock();
    let dir = history_dir(state);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let mut index = read_index(&dir);
    let now = now_ms();
    let pos = ensure_entry(&mut index, id, now, requested_owner(owner, id)?)?;
    if archived {
        index[pos].status = Some("archived".into());
        index[pos].archived_at = Some(now);
    } else {
        index[pos].status = None;
        index[pos].archived_at = None;
    }
    write_index(&dir, &index)?;
    Ok(index[pos].clone())
}

/// 永久删除单条对话：级联清理原始消息文件、索引条目与派生记录。
/// 这是唯一会真正移除原始会话的入口；归档不会。
#[tauri::command]
pub fn delete_conv(
    id: String,
    owner: Option<ConversationOwner>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    if is_global_b(&id) {
        return Err("B 的自主会话不能删除；请暂停长期目标".into());
    }
    let _guard = history_lock();
    let dir = history_dir(&state);
    let owner = requested_owner(owner, &id)?;
    let mut index = read_index(&dir);
    let Some(entry) = index.iter().find(|entry| entry.id == id) else {
        return Ok(());
    };
    if !entry_belongs_to(entry, owner) {
        return Err("conversation belongs to a different owner".into());
    }
    // 级联：原始消息文件 + 该会话的压缩产物（若存在）
    super::context_cleanup::purge_compaction_data(&state.app_data_dir, &id)?;
    let _ = fs::remove_file(dir.join(format!("{id}.json")));
    let _ = fs::remove_file(dir.join(format!("{id}.compressed.json")));
    index.retain(|c| c.id != id);
    write_index(&dir, &index)?;
    // 撤销该会话未结束的任务委派（feat-124）
    let _ = crate::commands::project_delegation::revoke_grants_for_session(&state, &id);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};

    static TEMP_SEQ: AtomicU64 = AtomicU64::new(0);

    #[test]
    fn goal_conversations_have_stable_host_owned_global_ids() {
        let id = goal_conversation_id("companion:system-improvement");
        assert_eq!(id.len(), "companion:b:goal:".len() + 32);
        assert!(is_global_b(&id));
        assert_eq!(id, goal_conversation_id("companion:system-improvement"));
        assert_ne!(id, goal_conversation_id("user-goal"));
        assert!(!is_global_b("companion:b:goal:../../main"));
        assert!(!is_global_b("companion:b:ordinary"));
        assert!(companion_entry(&[], &id).is_err());
    }

    #[test]
    fn automatic_goal_title_survives_refresh_and_changes_with_its_seed() {
        let mut entries = Vec::new();
        let id = goal_conversation_id("title-goal");
        let pos = ensure_entry(&mut entries, &id, 1, ConversationOwner::Companion).unwrap();
        let entry = &mut entries[pos];
        assert!(refresh_goal_title(entry, "实现终端客户端并核验所有交互"));
        let seed = entry.title.clone();
        assert!(replace_title(entry, "终端客户端开发".into(), Some(seed)));
        let saved: ConvMetaEntry = serde_json::from_str(&serde_json::to_string(entry).unwrap()).unwrap();
        *entry = saved;
        assert!(!refresh_goal_title(entry, "实现终端客户端并核验所有交互"));
        assert_eq!(entry.title, "终端客户端开发");
        assert!(refresh_goal_title(entry, "改为研究另一个目标"));
        assert_eq!(entry.title_generated, Some(false));
        assert_eq!(entry.title, "改为研究另一个目标");
    }

    #[test]
    fn late_automatic_title_cannot_overwrite_manual_rename() {
        let mut entries = Vec::new();
        let pos = ensure_entry(&mut entries, "companion:b:title", 1, ConversationOwner::Companion).unwrap();
        let entry = &mut entries[pos];
        let original = entry.title.clone();
        assert!(replace_title(entry, "我的研究".into(), None));
        assert!(!replace_title(entry, "迟到的自动标题".into(), Some(original)));
        assert!(!refresh_goal_title(entry, "目标原文"));
        assert_eq!(entry.title, "我的研究");
        assert!(entry.auto_title_source.is_none());
    }

    #[test]
    fn voice_registration_is_independent_idempotent_and_project_bound() {
        let root = temp_dir();
        let conn = crate::commands::projects::open_trilobite_db(&root).unwrap();
        conn.execute("INSERT INTO projects(id,title,kind,created_at,updated_at) VALUES('p1','项目一','software','now','now')", []).unwrap();
        let id = format!("companion:b:voice:{}", uuid::Uuid::new_v4());
        register_voice_conversation(&root, &id, Some("p1"), "只检查日志").unwrap();
        register_voice_conversation(&root, &id, Some("p1"), "补充要求").unwrap();
        let index = read_index(&crate::data_dir::conversations_dir(&root));
        assert_eq!(index.len(), 1);
        assert_eq!(index[0].owner, ConversationOwner::Companion);
        assert_eq!(index[0].project_binding.as_ref().unwrap().project_id, "p1");
        assert!(index[0].title.contains("只检查日志"));
        assert!(!is_global_b(&id));
        assert!(register_voice_conversation(&root, &id, None, "不能改范围").is_err());
        assert!(register_voice_conversation(&root, COMPANION_HOME_ID, None, "不能写首页").is_err());
        assert!(register_voice_conversation(&root, &goal_conversation_id("g"), None, "不能写目标").is_err());
        let other = format!("companion:b:voice:{}", uuid::Uuid::new_v4());
        assert!(register_voice_conversation(&root, &other, Some("missing"), "不能猜项目").is_err());
        drop(conn);
        fs::remove_dir_all(root).unwrap();
    }

    fn temp_dir() -> PathBuf {
        let seq = TEMP_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "tlb-conv-history-{}-{}-{}",
            std::process::id(),
            now_ms(),
            seq
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write_user_message(dir: &std::path::Path, id: &str) {
        let msgs = serde_json::json!([{ "role": "user", "content": "hello" }]);
        fs::write(dir.join(format!("{id}.json")), msgs.to_string()).unwrap();
    }

    fn entry(id: &str, title: &str, updated_at: i64) -> ConvMetaEntry {
        ConvMetaEntry {
            id: id.into(),
            owner: ConversationOwner::MainAgent,
            title: title.into(),
            created_at: 1,
            updated_at,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: None,
            project_focus: None,
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        }
    }

    #[test]
    fn companion_message_lookup_rejects_main_and_missing_conversations() {
        let main = entry("main-one", "main", 1);
        let mut companion = entry("companion:one", "companion", 2);
        companion.owner = ConversationOwner::Companion;
        let mut wrong_owner = entry("companion:wrong", "wrong", 3);
        wrong_owner.owner = ConversationOwner::MainAgent;
        let index = vec![main, companion, wrong_owner];
        assert_eq!(companion_entry(&index, "companion:one").unwrap().title, "companion");
        assert!(companion_entry(&index, "main-one").is_err());
        assert!(companion_entry(&index, "companion:wrong").is_err());
        assert!(companion_entry(&index, "companion:missing").is_err());
        assert!(companion_scope_from_index(&index, "main-one").is_err());
        assert!(companion_scope_from_index(&index, "companion:wrong").is_err());
        assert!(companion_scope_from_index(&index, "companion:one").unwrap().binding.is_none());
    }

    #[test]
    fn companion_b_ledger_message_freezes_project_binding_without_legacy_chat_json() {
        let dir = std::env::temp_dir().join(format!("tlb-companion-b-bind-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        let mut companion = entry("companion:b:one", "B", 1);
        companion.owner = ConversationOwner::Companion;
        companion.project_binding = Some(ConversationProjectBinding {
            vault_id: "p1".into(), project_id: "p1".into(),
            bound_at: 1, binding_version: 1,
        });
        assert!(!conversation_has_bound_messages(&dir, &companion));
        companion.companion_b_started = Some(true);
        assert!(conversation_has_bound_messages(&dir, &companion));
        let blocked = conversation_has_bound_messages(&dir, &companion);
        assert!(apply_project_bind(&mut companion, "p2", "p2", None, blocked, 2).is_err());
        assert_eq!(companion.project_binding.unwrap().project_id, "p1");
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn auto_archive_marks_oldest_active_without_deleting() {
        let mut index: Vec<ConvMetaEntry> =
            (0..(MAX_CONVS + 5)).map(|i| entry(&format!("c{i}"), "t", i as i64)).collect();
        index.sort_by(|a, b| b.updated_at.cmp(&a.updated_at));
        auto_archive_overflow(&mut index, 999);
        // 条目总数不变（没有物理删除）
        assert_eq!(index.len(), MAX_CONVS + 5);
        // 活跃数收敛到上限
        assert_eq!(index.iter().filter(|c| !is_archived(c)).count(), MAX_CONVS);
        // 最旧的被归档
        assert!(is_archived(index.last().unwrap()));
    }

    #[test]
    fn auto_archive_noop_below_limit() {
        let mut index: Vec<ConvMetaEntry> =
            (0..5).map(|i| entry(&format!("c{i}"), "t", i as i64)).collect();
        auto_archive_overflow(&mut index, 999);
        assert!(index.iter().all(|c| !is_archived(c)));
    }

    #[test]
    fn archived_status_round_trips_and_legacy_defaults_active() {
        let mut e = entry("c1", "t", 10);
        e.status = Some("archived".into());
        e.archived_at = Some(123);
        let raw = serde_json::to_string(&e).unwrap();
        let back: ConvMetaEntry = serde_json::from_str(&raw).unwrap();
        assert_eq!(back.status.as_deref(), Some("archived"));
        assert_eq!(back.archived_at, Some(123));
        // 旧数据无 status 字段 → 视为活跃
        let legacy = r#"[{"id":"c1","title":"t","createdAt":1,"updatedAt":2}]"#;
        let parsed: Vec<ConvMetaEntry> = serde_json::from_str(legacy).unwrap();
        assert!(!is_archived(&parsed[0]));
        assert_eq!(parsed[0].owner, ConversationOwner::MainAgent);
    }

    #[test]
    fn companion_owner_requires_prefixed_id_and_isolated_entry() {
        assert_eq!(
            requested_owner(Some(ConversationOwner::Companion), "companion:abc").unwrap(),
            ConversationOwner::Companion
        );
        assert!(requested_owner(Some(ConversationOwner::Companion), "abc").is_err());
        assert!(requested_owner(Some(ConversationOwner::MainAgent), "companion:abc").is_err());

        let mut index = vec![entry("main-1", "main", 1)];
        let pos = ensure_entry(
            &mut index,
            "companion:1",
            2,
            ConversationOwner::Companion,
        )
        .unwrap();
        assert_eq!(index[pos].owner, ConversationOwner::Companion);
        assert!(!entry_belongs_to(
            index.iter().find(|entry| entry.id == "main-1").unwrap(),
            ConversationOwner::Companion,
        ));
        assert!(ensure_entry(
            &mut index,
            "main-1",
            3,
            ConversationOwner::Companion,
        )
        .is_err());
    }

    #[test]
    fn concurrent_index_updates_do_not_lose_entries() {
        let dir = temp_dir();
        let spawn_writer = |prefix: &'static str, dir: PathBuf| {
            std::thread::spawn(move || {
                for i in 0..50 {
                    let _guard = history_lock();
                    let mut index = read_index(&dir);
                    let id = format!("{prefix}-{i}");
                    index.retain(|entry| entry.id != id);
                    index.push(entry(&id, prefix, i as i64));
                    write_index(&dir, &index).unwrap();
                }
            })
        };
        let first = spawn_writer("t1", dir.clone());
        let second = spawn_writer("t2", dir.clone());
        first.join().unwrap();
        second.join().unwrap();

        let index = read_index(&dir);
        assert_eq!(index.len(), 100);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn atomic_write_replaces_file_without_leaving_temp() {
        let dir = temp_dir();
        let path = dir.join("data.json");
        atomic_write(&path, b"first").unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), "first");
        atomic_write(&path, b"second").unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), "second");
        let leftovers = fs::read_dir(&dir)
            .unwrap()
            .flatten()
            .filter(|entry| entry.file_name().to_string_lossy().ends_with(".tmp"))
            .count();
        assert_eq!(leftovers, 0);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn write_index_is_atomic_and_round_trips() {
        let dir = temp_dir();
        let index = vec![entry("c1", "first", 10), entry("c2", "second", 20)];
        write_index(&dir, &index).unwrap();
        let loaded = read_index(&dir);
        assert_eq!(loaded.len(), 2);
        assert_eq!(loaded[0].id, "c1");
        assert_eq!(loaded[1].id, "c2");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn legacy_index_without_binding_deserializes() {
        let raw = r#"[{"id":"c1","title":"t","createdAt":1,"updatedAt":2}]"#;
        let index: Vec<ConvMetaEntry> = serde_json::from_str(raw).unwrap();
        assert_eq!(index.len(), 1);
        assert!(index[0].project_binding.is_none());
        assert!(index[0].project_focus.is_none());
        assert!(index[0].llm_override.is_none());
    }

    #[test]
    fn local_provider_override_uses_latest_runtime_url() {
        // 本地模型重启后端口会变：必须用 config 的最新地址，否则切回该对话只剩连接失败
        assert_eq!(
            resolve_override_base_url(
                "llamacpp",
                Some("http://127.0.0.1:61431/v1".into()),
                Some("http://127.0.0.1:63046/v1".into()),
            ),
            Some("http://127.0.0.1:63046/v1".into())
        );
        // 本地模型未运行、config 里也没有地址时退回快照，保持原有报错语义
        assert_eq!(
            resolve_override_base_url(
                "llamacpp",
                Some("http://127.0.0.1:61431/v1".into()),
                None,
            ),
            Some("http://127.0.0.1:61431/v1".into())
        );
        // 云端地址是用户固定配置，不能被其它来源覆盖
        assert_eq!(
            resolve_override_base_url(
                "custom",
                Some("https://gw.example.com/v1".into()),
                Some("https://other.example.com/v1".into()),
            ),
            Some("https://gw.example.com/v1".into())
        );
    }

    #[test]
    fn llm_override_round_trips_with_camel_case_keys() {
        let mut entry = ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "t".into(),
            created_at: 1,
            updated_at: 2,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: None,
            project_focus: None,
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: Some(ConversationLlmOverride {
                provider: "openai".into(),
                model: "gpt-4o".into(),
                base_url: Some("https://api.openai.com/v1".into()),
                reasoning_effort: Some("high".into()),
                max_output_tokens: Some(4096),
                temperature: Some(0.3),
                context_window_tokens: Some(128000),
                updated_at: 123,
            }),
        };
        let json = serde_json::to_string(&entry).unwrap();
        assert!(json.contains("\"llmOverride\""), "missing llmOverride: {json}");
        assert!(json.contains("\"baseUrl\""), "missing baseUrl: {json}");
        assert!(json.contains("\"contextWindowTokens\""), "missing contextWindowTokens: {json}");
        assert!(json.contains("\"updatedAt\":123"), "missing updatedAt: {json}");
        let back: ConvMetaEntry = serde_json::from_str(&json).unwrap();
        assert_eq!(back.llm_override, entry.llm_override);

        entry.llm_override = None;
        let json_none = serde_json::to_string(&entry).unwrap();
        assert!(!json_none.contains("llmOverride"), "should be omitted: {json_none}");
    }

    #[test]
    fn profile_window_overrides_snapshot_and_falls_back_when_unset() {
        fn snapshot(window: Option<u32>) -> ConversationLlmOverride {
            ConversationLlmOverride {
                provider: "commandcode".into(),
                model: "amazon/ergo-1.0".into(),
                base_url: Some("https://api.commandcode.ai/provider/v1/".into()),
                reasoning_effort: None,
                max_output_tokens: None,
                temperature: None,
                context_window_tokens: window,
                updated_at: 1,
            }
        }

        // 设置页改了窗口：以 profile 为准，快照里的旧值必须被覆盖，否则
        // 「改了设置没生效」会一直复现。
        let mut override_ = snapshot(Some(128_000));
        apply_profile_context_window(&mut override_, Some(1_000_000));
        assert_eq!(override_.context_window_tokens, Some(1_000_000));

        // 老快照里压根没有窗口字段：同样补上。
        let mut override_ = snapshot(None);
        apply_profile_context_window(&mut override_, Some(1_000_000));
        assert_eq!(override_.context_window_tokens, Some(1_000_000));

        // profile 清空窗口：保留快照，交给探测/目录/默认兜底，不能落成 0。
        let mut override_ = snapshot(Some(200_000));
        apply_profile_context_window(&mut override_, None);
        assert_eq!(override_.context_window_tokens, Some(200_000));

        let mut override_ = snapshot(Some(200_000));
        apply_profile_context_window(&mut override_, Some(0));
        assert_eq!(override_.context_window_tokens, Some(200_000));
    }

    #[test]
    fn empty_conversation_can_rebind_project() {
        let mut entry = ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "t".into(),
            created_at: 1,
            updated_at: 1,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: Some(ConversationProjectBinding {
                vault_id: "v1".into(),
                project_id: "p1".into(),
                bound_at: 1,
                binding_version: 1,
            }),
            project_focus: Some(ProjectFocusScope {
                scope_revision: 1,
                ..Default::default()
            }),
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        };
        apply_project_bind(&mut entry, "v1", "p2", None, false, 99).unwrap();
        assert_eq!(entry.project_binding.as_ref().unwrap().project_id, "p2");
        assert_eq!(entry.project_binding.as_ref().unwrap().bound_at, 99);
    }

    #[test]
    fn started_companion_can_bind_its_first_project_but_cannot_switch_afterward() {
        let mut entry = ConvMetaEntry {
            id: "companion:b:one".into(),
            owner: ConversationOwner::Companion,
            title: "t".into(),
            created_at: 1,
            updated_at: 1,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: None,
            project_focus: None,
            companion_b_started: Some(true),
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        };
        apply_project_bind(&mut entry, "p1", "p1", None, true, 99).unwrap();
        assert_eq!(entry.project_binding.as_ref().unwrap().project_id, "p1");
        assert!(apply_project_bind(&mut entry, "p2", "p2", None, true, 100).is_err());
        assert_eq!(entry.project_binding.as_ref().unwrap().project_id, "p1");
    }

    #[test]
    fn conversation_with_messages_cannot_rebind_project() {
        let mut entry = ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "t".into(),
            created_at: 1,
            updated_at: 1,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: Some(ConversationProjectBinding {
                vault_id: "v1".into(),
                project_id: "p1".into(),
                bound_at: 1,
                binding_version: 1,
            }),
            project_focus: None,
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        };
        let err = apply_project_bind(&mut entry, "v1", "p2", None, true, 99).unwrap_err();
        assert!(err.contains("cannot rebind"));
        assert_eq!(entry.project_binding.as_ref().unwrap().project_id, "p1");
    }

    #[test]
    fn same_project_bind_updates_focus_revision() {
        let mut entry = ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "t".into(),
            created_at: 1,
            updated_at: 1,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: Some(ConversationProjectBinding {
                vault_id: "v1".into(),
                project_id: "p1".into(),
                bound_at: 1,
                binding_version: 1,
            }),
            project_focus: Some(ProjectFocusScope {
                chapter_ids: vec!["ch1".into()],
                scope_revision: 2,
                ..Default::default()
            }),
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        };
        let focus = ProjectFocusScope {
            material_ids: vec!["m1".into()],
            scope_revision: 0,
            ..Default::default()
        };
        apply_project_bind(&mut entry, "v1", "p1", Some(focus), true, 50).unwrap();
        let f = entry.project_focus.unwrap();
        assert_eq!(f.material_ids, vec!["m1".to_string()]);
        assert_eq!(f.scope_revision, 3);
    }

    #[test]
    fn detects_user_messages_in_file() {
        let dir = temp_dir();
        assert!(!conversation_has_user_messages(&dir, "missing"));
        write_user_message(&dir, "c1");
        assert!(conversation_has_user_messages(&dir, "c1"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn unbind_clears_binding_on_empty_conversation() {
        let dir = temp_dir();
        let mut index = vec![ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "t".into(),
            created_at: 1,
            updated_at: 1,
            title_generated: None,
            auto_title_source: None,
            compressed: None,
            project_binding: Some(ConversationProjectBinding {
                vault_id: "v1".into(),
                project_id: "p1".into(),
                bound_at: 1,
                binding_version: 1,
            }),
            project_focus: Some(ProjectFocusScope {
                task_ids: vec!["t1".into()],
                scope_revision: 1,
                ..Default::default()
            }),
            companion_b_started: None,
            note: None,
            note_updated_at: None,
            starred: None,
            status: None,
            archived_at: None,
            llm_override: None,
        }];
        write_index(&dir, &index).unwrap();
        assert!(!conversation_has_user_messages(&dir, "c1"));
        index[0].project_binding = None;
        index[0].project_focus = None;
        write_index(&dir, &index).unwrap();
        let loaded = read_index(&dir);
        assert!(loaded[0].project_binding.is_none());
        assert!(loaded[0].project_focus.is_none());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn save_preserves_binding_fields_roundtrip() {
        let dir = temp_dir();
        let mut index = vec![ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "old".into(),
            created_at: 1,
            updated_at: 1,
            title_generated: Some(false),
            auto_title_source: None,
            compressed: None,
            project_binding: Some(ConversationProjectBinding {
                vault_id: "v1".into(),
                project_id: "p1".into(),
                bound_at: 10,
                binding_version: 1,
            }),
            project_focus: Some(ProjectFocusScope {
                task_ids: vec!["t1".into()],
                scope_revision: 4,
                ..Default::default()
            }),
            companion_b_started: None,
            note: Some("便利贴".into()),
            note_updated_at: Some(2),
            starred: Some(true),
            status: None,
            archived_at: None,
            llm_override: None,
        }];
        write_index(&dir, &index).unwrap();

        // 直接复用 save_conv 的继承函数：测试各写一份的话，实现里漏字段时它反而发现不了。
        let existing = read_index(&dir);
        let (
            binding,
            focus,
            companion_b_started,
            note,
            note_updated_at,
            starred,
            status,
            archived_at,
            llm_override,
        ) = inherited_conv_meta(existing.iter().find(|c| c.id == "c1"));
        index[0] = ConvMetaEntry {
            id: "c1".into(),
            owner: ConversationOwner::MainAgent,
            title: "new".into(),
            created_at: 1,
            updated_at: 2,
            title_generated: Some(true),
            auto_title_source: None,
            compressed: None,
            project_binding: binding,
            project_focus: focus,
            companion_b_started,
            note,
            note_updated_at,
            starred,
            status,
            archived_at,
            llm_override,
        };
        write_index(&dir, &index).unwrap();
        let loaded = read_index(&dir);
        assert_eq!(loaded[0].title, "new");
        assert_eq!(loaded[0].project_binding.as_ref().unwrap().project_id, "p1");
        assert_eq!(loaded[0].project_focus.as_ref().unwrap().scope_revision, 4);
        // REQ-175 回归点：保存消息（落盘）不得把标星与备注清掉
        assert_eq!(loaded[0].starred, Some(true));
        assert_eq!(loaded[0].note.as_deref(), Some("便利贴"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn merge_history_prefers_newer_copy() {
        let dest = temp_dir();
        let src = temp_dir();
        let mut index = vec![entry("shared", "dest", 10)];
        write_index(&dest, &index).unwrap();
        fs::write(dest.join("shared.json"), b"dest-body").unwrap();
        write_index(
            &src,
            &[entry("shared", "src", 20), entry("only-src", "only", 2)],
        )
        .unwrap();
        fs::write(src.join("shared.json"), b"src-body").unwrap();
        fs::write(src.join("only-src.json"), b"only-body").unwrap();

        merge_history_dir(&src, &dest, &mut index);
        assert_eq!(index.len(), 2);
        assert_eq!(index[0].id, "shared");
        assert_eq!(index[0].title, "src");
        assert_eq!(fs::read_to_string(dest.join("shared.json")).unwrap(), "src-body");
        assert_eq!(fs::read_to_string(dest.join("only-src.json")).unwrap(), "only-body");
        let _ = fs::remove_dir_all(&dest);
        let _ = fs::remove_dir_all(&src);
    }

    #[test]
    fn migrate_project_histories_is_idempotent() {
        let data_root = temp_dir();
        let dest = crate::data_dir::conversations_dir(&data_root);
        let project_history = crate::data_dir::project_subdir(&data_root, "p1", "history");
        write_index(&project_history, &[entry("from-project", "project", 3)]).unwrap();
        fs::write(project_history.join("from-project.json"), b"body").unwrap();

        migrate_project_histories_once(&data_root, &dest);
        migrate_project_histories_once(&data_root, &dest);
        let index = read_index(&dest);
        assert_eq!(index.len(), 1);
        assert_eq!(index[0].id, "from-project");
        assert!(dest.join(HISTORY_MIGRATE_MARKER).exists());
        let _ = fs::remove_dir_all(&data_root);
    }

    #[test]
    fn migrate_merges_histories_from_multiple_projects() {
        let data_root = temp_dir();
        let dest = crate::data_dir::conversations_dir(&data_root);
        let p1 = crate::data_dir::project_subdir(&data_root, "p1", "history");
        let p2 = crate::data_dir::project_subdir(&data_root, "p2", "history");
        write_index(&p1, &[entry("c1", "from-p1", 5)]).unwrap();
        fs::write(p1.join("c1.json"), b"p1").unwrap();
        write_index(&p2, &[entry("c2", "from-p2", 9)]).unwrap();
        fs::write(p2.join("c2.json"), b"p2").unwrap();

        migrate_project_histories_once(&data_root, &dest);
        let index = read_index(&dest);
        assert_eq!(index.len(), 2);
        assert_eq!(index[0].id, "c2");
        assert_eq!(index[1].id, "c1");
        assert_eq!(fs::read_to_string(dest.join("c1.json")).unwrap(), "p1");
        assert_eq!(fs::read_to_string(dest.join("c2.json")).unwrap(), "p2");
        let _ = fs::remove_dir_all(&data_root);
    }
}
