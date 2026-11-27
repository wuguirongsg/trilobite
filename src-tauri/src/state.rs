use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, RwLock};

use rusqlite::OptionalExtension;

use trilobite_capability::{GitStorage, SearchIndex};
use trilobite_runtime::AppConfig;

use crate::generation::GenerationPointer;
use crate::local_ai::LocalAiSupervisor;
use crate::onboarding::ensure_getting_started_guide;
use crate::runtime::RuntimeInstanceManager;
use crate::ui_serving::UiServingConfig;
use crate::commands::projects::ProjectRef;

/// 当前活跃 vault 的根路径与 Git 存储（可整体替换以实现 vault 切换）
///
/// REQ-62：自工作区根随对话绑定后，本结构只是**默认工作区**（未显式指定 project_id
/// 时的回落），数据访问的权威来源是「对话绑定项目」。
pub struct ActiveVault {
    pub root: PathBuf,
    pub git: GitStorage,
    pub id: String,
    pub name: String,
}

/// Tauri 全局共享状态
pub struct AppState {
    /// 活跃 vault 的存储层，Mutex 保护以支持热切换
    pub vault: Mutex<ActiveVault>,
    /// 应用配置（RwLock 支持热更新）
    pub config: RwLock<AppConfig>,
    /// config.json 持久化路径
    pub config_path: PathBuf,
    /// 应用数据目录（config.json / vaults.json / zim-library.json 等）
    pub app_data_dir: PathBuf,
    /// Tauri 安装资源目录；发行版从这里启动随包部署的 CPython + sidecar 源码。
    pub resource_dir: PathBuf,
    /// 内存中的加密密钥：note_id → AES-256 key（32字节）
    pub encryption_keys: Mutex<HashMap<String, [u8; 32]>>,
    /// Rust host API 端口（供 Python sidecar 回调落盘）
    pub host_port: Mutex<Option<u16>>,
    /// Rust host API bearer token（spawn sidecar 时注入，不落盘）
    pub host_token: Mutex<Option<String>>,
    /// 仅用于语音路由，独立于高权限 Host token，每次 sidecar 重启轮换。
    pub voice_token: RwLock<String>,
    /// 首次启动、onboarding 与设置重启共享一个启动锁，端口与令牌一起更新。
    pub sidecar_spawn_lock: tokio::sync::Mutex<()>,
    /// 实例与子进程唯一 owner：登记 instance id、数据根与 sidecar/本地 AI 子进程。
    pub runtime: Arc<RuntimeInstanceManager>,
    /// UI generation 指针（baseline/active/previous-good），启动时校验。
    pub generations: GenerationPointer,
    /// 当前实例的 UI 自定义协议服务；仅在提供外部 dist 时存在。
    pub ui_serving: Mutex<Option<Arc<UiServingConfig>>>,
    /// tantivy 全文搜索索引
    pub search: Mutex<SearchIndex>,
    /// Agent 本对话对用户表的行写授权：key = "session_id\0db_id\0table"
    pub db_row_grants: Mutex<HashSet<String>>,
    /// 正在下载 artifact 的取消信号；Map 的存在本身也作为应用进程内写锁，防止并发写同一 `.part` 文件。
    pub runtime_downloads: Mutex<HashMap<String, tokio::sync::watch::Sender<bool>>>,
    /// 正在后台复核已下载 artifact 的 ID；避免反复进入设置页时重复扫描大模型。
    pub runtime_verifications: Mutex<HashSet<String>>,
    /// llama.cpp 进程唯一 owner；不允许 Python sidecar 或 UI 直接 spawn。
    pub local_ai: LocalAiSupervisor,
    /// 应用动作协议：Host API 与 React Bridge 共享同一 store。
    pub app_control: crate::app_control::AppControlStore,
}

impl AppState {
    pub fn init(app_data_dir: PathBuf, resource_dir: PathBuf) -> Result<Self, String> {
        let config_path = app_data_dir.join("config.json");
        let config = AppConfig::load(&config_path);

        // 受管模式：首次运行把随包源码引导进 `<数据根>/self`，作为演进的自身源码。
        if let Ok(Some(payload_root)) = crate::runtime_mode::payload_source_root() {
            match crate::runtime_mode::bootstrap_managed_source(&app_data_dir, &payload_root) {
                Ok(true) => tracing::info!("managed self source bootstrapped into <data>/self"),
                Ok(false) => {}
                Err(error) => tracing::warn!("managed self source bootstrap failed: {error}"),
            }
        }
        ensure_self_guidance(&app_data_dir);

        // 初始化全局权威数据库 trilobite.db 并执行冷启动迁移（吸收旧 vaults.json / .inknote/projects.db）
        let db_conn = crate::commands::projects::open_trilobite_db(&app_data_dir)?;
        crate::commands::projects::auto_migrate_legacy_data(
            &app_data_dir,
            &db_conn,
            &default_workspace_path(&app_data_dir, &config),
        );
        // 受管模式：把历史上指向随包源码根（仓库）的项目迁移到 `<数据根>/self`。
        if crate::runtime_mode::managed_source_enabled() {
            if let Some(self_root) = crate::runtime_mode::managed_source_root(&app_data_dir) {
                if let Ok(Some(payload_root)) = crate::runtime_mode::payload_source_root() {
                    match crate::commands::projects::migrate_legacy_source_project(
                        &db_conn,
                        &payload_root,
                        &self_root,
                    ) {
                        Ok(count) if count > 0 => tracing::info!(
                            "migrated {count} legacy source project(s) to <data>/self"
                        ),
                        Ok(_) => {}
                        Err(error) => {
                            tracing::warn!("legacy source project migration failed: {error}")
                        }
                    }
                }
            }
        }

        // vault 概念移除：权限根 = 已添加项目路径集合 + 数据根（docs/design/remove-vault-concept.md）
        crate::data_dir::sync_project_trusted_roots(&app_data_dir);

        // 获取当前在数据库中处于活跃状态的项目工作空间
        let active = crate::commands::projects::get_active_workspace_entry(&db_conn)
            .ok_or("no workspace configured in trilobite.db")?;

        let vault = build_active_vault(&active)?;
        let project_data = crate::data_dir::migrate_vault_inknote(
            &active.path,
            &app_data_dir,
            &active.id,
        )?;
        let onboard_marker = project_data.join("onboarding-guide-initialized");
        ensure_getting_started_guide(
            &vault.root,
            &vault.git,
            &resource_dir,
            &config.language,
            &onboard_marker,
        )?;

        let index_dir =
            crate::data_dir::project_subdir(&app_data_dir, &active.id, "retrieval/lexical-v1");
        let mut search = SearchIndex::open_or_create(&index_dir)
            .map_err(|e| format!("failed to init search index: {e}"))?;

        // 全文搜索是可重建的项目派生索引，覆盖安全的 UTF-8 文本与代码文件。
        let _ = search.rebuild_workspace(&vault.root);

        let app_control = crate::app_control::AppControlStore::open(
            crate::commands::projects::open_trilobite_db(&app_data_dir)?,
        )?;
        let runtime = crate::runtime::instance_manager_for_process(&app_data_dir)?;
        let generations = crate::generation::load_pointer(&app_data_dir).unwrap_or_else(|error| {
            tracing::warn!("generation pointer ignored: {error}");
            GenerationPointer::default()
        });

        Ok(AppState {
            vault: Mutex::new(vault),
            config: RwLock::new(config),
            config_path,
            app_data_dir: app_data_dir.clone(),
            resource_dir,
            encryption_keys: Mutex::new(HashMap::new()),
            host_port: Mutex::new(None),
            host_token: Mutex::new(None),
            voice_token: RwLock::new(uuid::Uuid::new_v4().to_string()),
            sidecar_spawn_lock: tokio::sync::Mutex::new(()),
            runtime: runtime.clone(),
            generations,
            ui_serving: Mutex::new(None),
            search: Mutex::new(search),
            db_row_grants: Mutex::new(HashSet::new()),
            runtime_downloads: Mutex::new(HashMap::new()),
            runtime_verifications: Mutex::new(HashSet::new()),
            local_ai: LocalAiSupervisor::new(runtime)?,
            app_control,
        })
    }

    pub fn db_grant_key(session_id: &str, db_id: &str, table: &str) -> String {
        format!("{session_id}\0{db_id}\0{table}")
    }

    pub fn has_db_row_grant(&self, session_id: &str, db_id: &str, table: &str) -> bool {
        let key = Self::db_grant_key(session_id, db_id, table);
        self.db_row_grants
            .lock()
            .map(|g| g.contains(&key))
            .unwrap_or(false)
    }

    pub fn grant_db_row_access(&self, session_id: &str, db_id: &str, table: &str) {
        let key = Self::db_grant_key(session_id, db_id, table);
        if let Ok(mut g) = self.db_row_grants.lock() {
            g.insert(key);
        }
    }

    /// 读取配置并持久化（用户动作：比对前后快照，记一条设置变更事件）。
    pub fn update_config<F>(&self, f: F) -> Result<(), String>
    where
        F: FnOnce(&mut AppConfig),
    {
        let mut cfg = self.config.write().map_err(|e| e.to_string())?;
        let before = serde_json::to_value(&*cfg).ok();
        f(&mut cfg);
        let after = serde_json::to_value(&*cfg).ok();
        let saved = cfg.save(&self.config_path);
        // 事件是旁路观测：记录失败只留日志，不能影响设置是否保存成功。
        // 只记变更的 key 与脱敏后的 before→after，不进模型、不落任何密钥明文。
        if let (Some(before), Some(after)) = (before, after) {
            match self.open_db() {
                Ok(conn) => {
                    if let Err(err) =
                        crate::app_event_log::record_settings_change(&conn, &before, &after)
                    {
                        tracing::warn!("记录设置变更事件失败: {err}");
                    }
                }
                Err(err) => tracing::warn!("记录设置变更事件失败（打开事件库）: {err}"),
            }
        }
        saved
    }

    /// 不产生设置变更事件的配置写入：启动初始化、迁移等非用户动作走这里，
    /// 否则每次启动都会凭空多出一条「用户修改了设置」。
    pub fn update_config_quiet<F>(&self, f: F) -> Result<(), String>
    where
        F: FnOnce(&mut AppConfig),
    {
        let mut cfg = self.config.write().map_err(|e| e.to_string())?;
        f(&mut cfg);
        cfg.save(&self.config_path)
    }

    pub fn open_db(&self) -> Result<rusqlite::Connection, String> {
        crate::commands::projects::open_trilobite_db(&self.app_data_dir)
    }

    /// 解析目标工作区根（REQ-62）。
    ///
    /// 显式 ``project_id`` → 该项目在 trilobite.db 中登记的路径（前端只传 id，不传路径，
    /// 避免任意路径越权）；未传/空 → 当前活跃工作区。自 REQ-60/61 起「活跃工作区」只是
    /// 默认值，不再是唯一权威。
    pub fn resolve_workspace_root(&self, project_id: Option<&str>) -> Result<PathBuf, String> {
        let wanted = project_id.map(str::trim).filter(|value| !value.is_empty());
        let Some(id) = wanted else {
            return Ok(self.vault.lock().map_err(|e| e.to_string())?.root.clone());
        };
        let conn = self.open_db()?;
        let path: Option<String> = conn
            .query_row(
                "SELECT path FROM projects WHERE id=?1 AND status != 'deleted'",
                rusqlite::params![id],
                |row| row.get(0),
            )
            .optional()
            .map_err(|e| e.to_string())?;
        path.map(PathBuf::from)
            .ok_or_else(|| format!("项目不存在: {id}"))
    }

    /// 目标根是否就是当前活跃工作区（决定能否复用已打开的索引 / Git 实例）。
    pub fn is_active_workspace_root(&self, root: &Path) -> bool {
        self.vault
            .lock()
            .map(|vault| vault.root == root)
            .unwrap_or(false)
    }

    /// 目标项目的检索索引目录（与启动时 ``state.search`` 使用的 layout 一致）。
    pub fn project_index_dir(&self, project_id: &str) -> Result<PathBuf, String> {
        let dir = crate::data_dir::ensure_project_dir(&self.app_data_dir, project_id)?;
        Ok(dir.join("retrieval").join("lexical-v1"))
    }

    pub fn active_project_id(&self) -> String {
        self.vault.lock().unwrap().id.clone()
    }

    pub fn project_data_dir(&self) -> PathBuf {
        crate::data_dir::project_dir(&self.app_data_dir, &self.active_project_id())
    }

    pub fn project_subdir(&self, name: &str) -> PathBuf {
        crate::data_dir::project_subdir(&self.app_data_dir, &self.active_project_id(), name)
    }
}

/// 首个默认项目路径。
///
/// 源码运行时以实际演进源码根作为第一个项目，让 Agent 的初始工作区就是自身源码：
/// 受管模式为 `<数据根>/self`，否则为随包的 `TRILOBITE_SOURCE_ROOT`（开发态为仓库）。
/// 都没有时回退 `config.notes_dir`。
fn default_workspace_path(app_data_dir: &PathBuf, config: &AppConfig) -> PathBuf {
    crate::runtime_mode::effective_source_root(app_data_dir)
        .ok()
        .flatten()
        .filter(|root| root.is_dir())
        .unwrap_or_else(|| config.notes_dir.clone())
}

/// 用户指导 Agent 自我进化的可编辑文件；不存在时写入模板，之后不覆盖。
const SELF_GUIDANCE_TEMPLATE: &str = "\
# 对 Trilobite 自我进化的指导

在这里写下你希望智能体遵守的长期指导（例如：优先改哪些方面、禁止改哪些、风格要求、
验收标准）。智能体每次对话都会读取本文件并按其约束行动；留空表示无额外约束。

- 允许：提示词、技能、工具路由、记忆策略、Agent 编排、UI 与 Python 源码。
- 不允许：凭据/Keychain 读取边界、generation 指针与回退实现、评测基线与晋升规则、
  监督器自身、外部不可逆副作用的授权边界。
";

fn ensure_self_guidance(app_data_dir: &std::path::Path) {
    let path = app_data_dir.join("self-guidance.md");
    if path.exists() {
        return;
    }
    if let Err(error) = std::fs::write(&path, SELF_GUIDANCE_TEMPLATE) {
        tracing::warn!("failed to write self guidance template: {error}");
    }
}

/// 根据项目引用初始化工作区根路径 + GitStorage
pub fn build_active_vault(entry: &ProjectRef) -> Result<ActiveVault, String> {
    std::fs::create_dir_all(&entry.path).map_err(|e| {
        format!(
            "failed to init vault dir \"{}\": {e}",
            entry.path.display()
        )
    })?;

    let git = GitStorage::open_or_init(&entry.path)
        .map_err(|e| format!("failed to init git repo \"{}\": {e}", entry.path.display()))?;

    Ok(ActiveVault {
        root: entry.path.clone(),
        git,
        id: entry.id.clone(),
        name: entry.name.clone(),
    })
}
