use std::collections::HashMap;
use std::ffi::OsString;
use std::path::PathBuf;
#[cfg(unix)]
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::Duration;
use tokio::process::{Child, Command};
use tokio::sync::Mutex;

#[cfg(not(debug_assertions))]
use crate::runtime_install::resolve_installed_browser_dir;

const SIDECAR_GRACEFUL_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(3);
/// Python 导入与初始化可能较慢，端口上报覆盖首次冷启动。
const SIDECAR_PORT_REPORT_TIMEOUT: Duration = Duration::from_secs(90);
/// 端口上报后服务已开始监听，健康检查只需覆盖最后一小段初始化。
const SIDECAR_HEALTH_TIMEOUT: Duration = Duration::from_secs(30);

#[cfg(windows)]
mod windows_job {
    use std::mem::{size_of, zeroed};
    use std::ptr::null;

    use tokio::process::Child;
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct WindowsJob(HANDLE);

    // The handle is only passed back to Win32 and closed, never dereferenced.
    unsafe impl Send for WindowsJob {}
    unsafe impl Sync for WindowsJob {}

    impl WindowsJob {
        pub fn assign(child: &Child) -> Result<Self, String> {
            let process = child
                .raw_handle()
                .ok_or_else(|| "sidecar process exited before Job Object assignment".to_string())?;
            unsafe {
                let job = CreateJobObjectW(null(), null());
                if job.is_null() {
                    return Err(format!(
                        "failed to create sidecar Job Object: {}",
                        std::io::Error::last_os_error()
                    ));
                }
                let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
                limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                if SetInformationJobObject(
                    job,
                    JobObjectExtendedLimitInformation,
                    &limits as *const _ as *const _,
                    size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                ) == 0
                {
                    let error = std::io::Error::last_os_error();
                    CloseHandle(job);
                    return Err(format!("failed to configure sidecar Job Object: {error}"));
                }
                if AssignProcessToJobObject(job, process as HANDLE) == 0 {
                    let error = std::io::Error::last_os_error();
                    CloseHandle(job);
                    return Err(format!("failed to assign sidecar Job Object: {error}"));
                }
                Ok(Self(job))
            }
        }
    }

    impl Drop for WindowsJob {
        fn drop(&mut self) {
            unsafe {
                // KILL_ON_JOB_CLOSE terminates the bundled Python process and
                // every child process still assigned to this job.
                CloseHandle(self.0);
            }
        }
    }
}

pub struct SidecarHandle {
    pub port: u16,
    pid: Option<u32>,
    child: Mutex<Option<Child>>,
    #[cfg(unix)]
    process_group_id: AtomicI32,
    #[cfg(windows)]
    job: Mutex<Option<windows_job::WindowsJob>>,
}

impl SidecarHandle {
    pub fn pid(&self) -> Option<u32> {
        self.pid
    }

    /// 进程组 id（仅 Unix 有效）；未注册进程组时为 None。
    pub fn process_group_id(&self) -> Option<i32> {
        #[cfg(unix)]
        {
            let process_group_id = self.process_group_id.load(Ordering::Acquire);
            (process_group_id > 0).then_some(process_group_id)
        }
        #[cfg(not(unix))]
        {
            None
        }
    }

    pub async fn kill(&self) {
        let mut guard = self.child.lock().await;
        if let Some(mut child) = guard.take() {
            #[cfg(unix)]
            {
                let process_group_id = self.process_group_id.swap(0, Ordering::AcqRel);
                if matches!(child.try_wait(), Ok(Some(_))) {
                    return;
                }
                if process_group_id > 0 {
                    unsafe {
                        libc::kill(-process_group_id, libc::SIGTERM);
                    }
                    if tokio::time::timeout(SIDECAR_GRACEFUL_SHUTDOWN_TIMEOUT, child.wait())
                        .await
                        .is_err()
                    {
                        unsafe {
                            libc::kill(-process_group_id, libc::SIGKILL);
                        }
                        let _ = child.wait().await;
                    }
                } else {
                    let _ = child.kill().await;
                }
            }
            #[cfg(windows)]
            {
                // Closing a KILL_ON_JOB_CLOSE Job Object terminates the full
                // bundled Python process tree.
                let job = self.job.lock().await.take();
                if job.is_none() {
                    let _ = child.kill().await;
                }
                drop(job);
                if tokio::time::timeout(SIDECAR_GRACEFUL_SHUTDOWN_TIMEOUT, child.wait())
                    .await
                    .is_err()
                {
                    let _ = child.kill().await;
                }
            }
        }
    }
}

impl Drop for SidecarHandle {
    fn drop(&mut self) {
        #[cfg(unix)]
        {
            let process_group_id = self.process_group_id.swap(0, Ordering::AcqRel);
            let child_is_running = self
                .child
                .get_mut()
                .as_mut()
                .is_some_and(|child| !matches!(child.try_wait(), Ok(Some(_))));
            if process_group_id > 0 && child_is_running {
                unsafe {
                    // ExitRequested cannot await. Kill the whole isolated
                    // group instead of only dropping the bootloader child.
                    libc::kill(-process_group_id, libc::SIGKILL);
                }
            }
        }
        // On Windows, dropping `job` closes the Job Object and applies its
        // KILL_ON_JOB_CLOSE policy to the complete process tree.
    }
}

#[cfg(test)]
impl SidecarHandle {
    /// 仅测试用：包装一个已 spawn 的子进程，避免依赖真实 Python sidecar。
    pub(crate) fn from_test_child(child: Child, port: u16) -> Self {
        let pid = child.id();
        #[cfg(unix)]
        let process_group_id = pid
            .and_then(|pid| i32::try_from(pid).ok())
            .unwrap_or(0);
        Self {
            port,
            pid,
            child: Mutex::new(Some(child)),
            #[cfg(unix)]
            process_group_id: AtomicI32::new(process_group_id),
            #[cfg(windows)]
            job: Mutex::new(None),
        }
    }
}

fn source_sidecar_command(root: &std::path::Path, app_data_dir: &str) -> Result<Command, String> {
    let script = root.join("main.py");
    if !script.is_file() {
        return Err(format!("sidecar script not found: {}", script.display()));
    }
    let python = resolve_source_python(root, app_data_dir)?;
    let mut command = Command::new(python);
    command.arg(script).current_dir(root);
    Ok(command)
}

fn sidecar_raw_log_file(app_data_dir: &str) -> Option<PathBuf> {
    let dir = crate::logging::logs_root(std::path::Path::new(app_data_dir)).join("sidecar");
    if let Err(error) = std::fs::create_dir_all(&dir) {
        tracing::warn!("sidecar raw log directory unavailable: {error}");
        return None;
    }
    Some(dir.join("process.log"))
}

fn venv_python(root: &std::path::Path) -> PathBuf {
    #[cfg(windows)]
    {
        root.join(".venv/Scripts/python.exe")
    }
    #[cfg(not(windows))]
    {
        root.join(".venv/bin/python3")
    }
}

/// 解析源码 sidecar 的 Python：优先受管环境，其次随包环境，最后受管引导（uv sync）
/// 或系统解释器。受管模式首次运行没有环境时用 `uv sync` 建立到 `<self>/sidecar/.venv`。
fn resolve_source_python(root: &std::path::Path, app_data_dir: &str) -> Result<PathBuf, String> {
    let venv = venv_python(root);
    if venv.is_file() {
        return Ok(venv);
    }
    if let Ok(Some(payload)) = crate::runtime_mode::payload_source_root() {
        let payload_venv = venv_python(&payload.join("sidecar"));
        if payload_venv.is_file() {
            return Ok(payload_venv);
        }
    }
    if crate::runtime_mode::managed_source_root(std::path::Path::new(app_data_dir)).is_some() {
        if let Err(error) = ensure_uv_environment(root) {
            tracing::warn!("managed sidecar environment bootstrap failed: {error}");
        }
        if venv.is_file() {
            return Ok(venv);
        }
    }
    #[cfg(windows)]
    {
        Ok(PathBuf::from("python"))
    }
    #[cfg(not(windows))]
    {
        Ok(PathBuf::from("python3"))
    }
}

fn ensure_uv_environment(sidecar_root: &std::path::Path) -> Result<(), String> {
    if !sidecar_root.join("pyproject.toml").is_file() {
        return Err(format!(
            "sidecar pyproject.toml not found: {}",
            sidecar_root.display()
        ));
    }
    let status = std::process::Command::new("uv")
        .args(["sync", "--frozen", "--no-dev", "--project"])
        .arg(sidecar_root)
        .args(["--python", "3.11", "--managed-python"])
        .status()
        .map_err(|error| format!("启动 uv sync 失败: {error}"))?;
    if !status.success() {
        return Err(format!("uv sync 退出码 {:?}", status.code()));
    }
    Ok(())
}

fn bundled_sidecar_command(resource_dir: &std::path::Path) -> Result<Command, String> {
    let root = [
        resource_dir.join("sidecar"),
        resource_dir.join("resources").join("sidecar"),
        resource_dir.to_path_buf(),
    ]
    .into_iter()
    .find(|candidate| candidate.join("bundle-metadata.json").is_file())
    .ok_or_else(|| {
        format!(
            "bundled sidecar resources not found under {}",
            resource_dir.display()
        )
    })?;
    #[cfg(windows)]
    let python = root.join("python").join("python.exe");
    #[cfg(not(windows))]
    let python = root.join("python").join("bin").join("python3");
    let script = root.join("app").join("main.py");
    if !python.is_file() {
        return Err(format!("bundled Python not found: {}", python.display()));
    }
    if !script.is_file() {
        return Err(format!(
            "bundled sidecar script not found: {}",
            script.display()
        ));
    }
    let mut command = Command::new(python);
    command.arg(script).current_dir(root.join("app"));
    Ok(command)
}

fn key_to_env_var(key_name: &str) -> Option<&'static str> {
    // 判断模型（TypeSafe Jev）凭据单独成通道：Jev 不是对话模型，没有
    // chat/completions 契约，因此不进 TLB_LLM_KEYS，也不进聊天 Provider 目录。
    // 复用既有的 `load_all_keys()`，不新增任何 Keychain 读取路径。
    if key_name == "typesafe" {
        return Some("TLB_TYPESAFE_API_KEY");
    }
    if let Some(name) = key_name.strip_prefix("search_") {
        return match name {
            "tavily" => Some("TLB_TAVILY_API_KEY"),
            "serper" => Some("TLB_SERPER_API_KEY"),
            "google" => Some("TLB_GOOGLE_API_KEY"),
            "bing" => Some("TLB_BING_API_KEY"),
            "github" => Some("TLB_GITHUB_TOKEN"),
            "nasa" => Some("TLB_NASA_API_KEY"),
            "openalex" => Some("TLB_OPENALEX_API_KEY"),
            "unsplash" => Some("TLB_UNSPLASH_API_KEY"),
            "pexels" => Some("TLB_PEXELS_API_KEY"),
            "pixabay" => Some("TLB_PIXABAY_API_KEY"),
            _ => None,
        };
    }
    None
}

fn apply_all_api_keys(cmd: &mut Command, all_keys: &HashMap<String, String>) {
    for (key_name, value) in all_keys {
        if value.trim().is_empty() {
            continue;
        }
        if let Some(env_var) = key_to_env_var(key_name) {
            cmd.env(env_var, value.as_str());
        }
    }
}

/// LLM Provider 的 Key 名称（与 Keychain 中的裸名一致，无 `search_` / `voice_` 前缀）。
/// 对话级模型绑定需要跨 Provider 取 Key，因此把全部 LLM Key 以 JSON map
/// 一次性注入 `TLB_LLM_KEYS`，供 Python 按解析后的 Provider 取用。
///
/// 边界：复用既有 `keychain::load_all_keys()`，不新增任何 Keychain 读取路径。
///
/// 名单必须与 UI 侧 `PROVIDERS`（`ui/src/components/settings/SettingsLlmTab.tsx`）的
/// id 保持一致——Keychain 里的条目名就是这些 id。历史上这里用的是另一套命名
/// （alibaba / bytedance / moonshot / zhipu…），与 Keychain 实际写入名对不上，
/// 导致 custom、opencode 等 Provider 的 Key 进不了 `TLB_LLM_KEYS`，对话级跨
/// Provider 切换拿不到 Key（无 Key 的 custom 会被 Python 当成本地运行时，把字面量
/// `local` 当 Bearer 发出去，收到 401）。
///
/// 末尾几项是 `keychain::migrate_legacy_keys` 可能写入的历史别名，保留以免老数据失效；
/// 名单是否与 UI 目录同步由 `llm_key_filter_covers_ui_provider_catalog` 测试守住。
/// 内置 Provider id（UI 目录 + Keychain 历史别名）的**唯一**权威列表，
/// 定义在 `trilobite_runtime::config::BUILTIN_PROVIDER_IDS`，自定义平台的 slug
/// 不得与之冲突。自定义平台 id 由配置在运行时追加（见 `is_llm_key`）。
///
/// 与 UI 侧 `PROVIDERS` 的 id 必须一致——Keychain 里的条目名就是这些 id。
/// 历史上这里用过另一套命名（alibaba / bytedance / moonshot / zhipu…），与
/// Keychain 实际写入名对不上，导致 custom、opencode 等 Provider 的 Key 进不了
/// `TLB_LLM_KEYS`，对话级跨 Provider 切换拿不到 Key（无 Key 的 custom 会被 Python
/// 当成本地运行时，把字面量 `local` 当 Bearer 发出去，收到 401）。
/// 名单是否与 UI 目录同步由 `llm_key_filter_covers_ui_provider_catalog` 测试守住。
const LLM_KEY_NAMES: &[&str] = trilobite_runtime::config::BUILTIN_PROVIDER_IDS;

fn is_llm_key(key_name: &str, custom_ids: &[String]) -> bool {
    !key_name.starts_with("search_")
        && !key_name.starts_with("voice_")
        && (LLM_KEY_NAMES.contains(&key_name)
            || custom_ids.iter().any(|id| id.as_str() == key_name))
}

/// 组装注入给 Python 的 LLM Key JSON map；无可用 Key 时返回 `None`。
///
/// 自定义平台的 Key 也必须进来：它们的 id 不在内置名单里，若只按静态名单过滤，
/// 用户新加平台的 Key 会被静默丢弃（侧车表现为「未配置 Key」）。
fn llm_keys_json(all_keys: &HashMap<String, String>, custom_ids: &[String]) -> Option<String> {
    let llm_keys: HashMap<&str, &str> = all_keys
        .iter()
        .filter(|(name, value)| is_llm_key(name, custom_ids) && !value.trim().is_empty())
        .map(|(name, value)| (name.as_str(), value.as_str()))
        .collect();
    if llm_keys.is_empty() {
        return None;
    }
    serde_json::to_string(&llm_keys).ok()
}

fn apply_llm_keys(
    cmd: &mut Command,
    all_keys: &HashMap<String, String>,
    custom_ids: &[String],
) {
    if let Some(json) = llm_keys_json(all_keys, custom_ids) {
        cmd.env("TLB_LLM_KEYS", json);
    }
}

/// 下发自定义平台声明（id / 展示名 / Base URL / 默认协议 / 逐模型协议覆盖）。
///
/// 只含非敏感字段；Python 据此把「未知 provider id」解析成 Anthropic Messages
/// 或 Chat Completions，而不再只靠模型名猜协议。
fn apply_custom_providers(cmd: &mut Command, payload: &str) {
    let payload = payload.trim();
    if !payload.is_empty() && payload != "[]" {
        cmd.env("TLB_LLM_CUSTOM_PROVIDERS", payload);
    }
}

fn voice_api_key(all_keys: &HashMap<String, String>, allowed: bool) -> &str {
    if allowed { all_keys.get("voice_doubao").map(String::as_str).unwrap_or("") } else { "" }
}

/// Finder 启动的 macOS 应用不会继承用户 shell 的 PATH。sidecar 要调用用户
/// 已安装的 TeX / Pandoc 等本机工具，因此在不覆盖原 PATH 的前提下补齐系统
/// 安装路径。这里不执行或下载任何程序，只影响子进程的查找顺序。
fn sidecar_path() -> OsString {
    let mut preferred = Vec::new();
    #[cfg(target_os = "macos")]
    preferred.extend([
        PathBuf::from("/Library/TeX/texbin"),
        PathBuf::from("/opt/homebrew/bin"),
        PathBuf::from("/usr/local/bin"),
    ]);
    prepend_paths(&preferred, std::env::var_os("PATH"))
}

fn prepend_paths(preferred: &[PathBuf], inherited: Option<OsString>) -> OsString {
    let inherited_paths = inherited
        .as_ref()
        .map(|path| std::env::split_paths(path).collect::<Vec<_>>())
        .unwrap_or_default();
    let mut paths = preferred.to_vec();
    for path in inherited_paths {
        if !paths.contains(&path) {
            paths.push(path);
        }
    }
    std::env::join_paths(paths).unwrap_or_else(|_| inherited.unwrap_or_default())
}

/// Spawn Python sidecar，注入端口与 LLM 配置 + 所有 API Key（来自统一 Keychain），轮询 /health 握手。
///
/// 所有 API Key 均来自 `all_keys` 统一 Keychain 读取，不写入 Python 端任何持久存储。
pub async fn spawn_sidecar(
    provider: &str,
    model: &str,
    base_url: Option<&str>,
    api_key: Option<&str>,
    vault_path: &str,
    app_data_dir: &str,
    project_id: &str,
    resource_dir: &std::path::Path,
    host_port: u16,
    host_token: &str,
    search_engine: &str,
    google_cse_id: &str,
    image_provider: &str,
    image_model: &str,
    image_base_url: Option<&str>,
    image_api_key: Option<&str>,
    image_size: &str,
    image_quality: &str,
    vision_enabled: bool,
    vision_provider: &str,
    vision_model: &str,
    vision_base_url: Option<&str>,
    vision_api_key: Option<&str>,
    science_enabled: bool,
    solvers_enabled: bool,
    max_tool_rounds: u32,
    reflection_before_save: bool,
    all_keys: &HashMap<String, String>,
    custom_providers: &[trilobite_runtime::config::CustomProvider],
    custom_providers_payload: &str,
    voice_config: &trilobite_runtime::config::VoiceConfig,
    voice_token: &str,
    voice_allowed: bool,
) -> Result<SidecarHandle, String> {
    // 子进程自行绑定 127.0.0.1:0，并通过实例数据根内的端口文件回报实际端口。
    let port_file = crate::runtime::reset_managed_port_file(std::path::Path::new(app_data_dir), "sidecar")?;

    let mut cmd = if let Some(root) = crate::runtime_mode::source_sidecar_root(std::path::Path::new(app_data_dir))? {
        source_sidecar_command(&root, app_data_dir)?
    } else {
        bundled_sidecar_command(resource_dir)?
    };

    // Windows：所有构建都隐藏 sidecar 控制台窗口，并脱离父进程的
    // 控制台进程组，避免误收 CTRL_C_EVENT 导致 Tauri 闪退。
    #[cfg(windows)]
    {
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        cmd.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
    }

    // 自身运行身份：让 Agent 知道运行模式、源码位置与当前代际，从而能自我迭代。
    let app_data_path = std::path::Path::new(app_data_dir);
    let source_root = crate::runtime_mode::effective_source_root(app_data_path)
        .ok()
        .flatten();
    let runtime_mode = if source_root.is_some() { "source" } else { "bundled" };
    let managed_source = crate::runtime_mode::managed_source_enabled();
    let generation_id = crate::generation::load_pointer(app_data_path)
        .ok()
        .and_then(|pointer| crate::generation::resolved_active(&pointer).map(|r| r.id.clone()))
        .unwrap_or_default();

    cmd.env("TLB_PORT_FILE", &port_file)
        .env("TLB_PARENT_PID", std::process::id().to_string())
        .env("TLB_HOST_PORT", host_port.to_string())
        .env("TLB_HOST_TOKEN", host_token)
        .env("TLB_RUNTIME_MODE", runtime_mode)
        .env(
            "TLB_MANAGED_SOURCE",
            if managed_source { "true" } else { "false" },
        )
        .env(
            "TLB_SOURCE_ROOT",
            source_root
                .as_ref()
                .map(|path| path.to_string_lossy().into_owned())
                .unwrap_or_default(),
        )
        .env("TLB_GENERATION_ID", generation_id)
        .env("TLB_LLM_PROVIDER", provider)
        .env("TLB_LLM_MODEL", model)
        .env("TLB_LLM_BASE_URL", base_url.unwrap_or(""))
        .env("TLB_API_KEY", api_key.unwrap_or(""))
        .env("TLB_VAULT_PATH", vault_path)
        .env("TLB_APP_DATA_DIR", app_data_dir)
        .env("TLB_PROJECT_ID", project_id)
        .env("PYTHONNOUSERSITE", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("TLB_IMAGE_PROVIDER", image_provider)
        .env("TLB_IMAGE_MODEL", image_model)
        .env("TLB_IMAGE_BASE_URL", image_base_url.unwrap_or(""))
        .env("TLB_IMAGE_API_KEY", image_api_key.unwrap_or(""))
        .env("TLB_IMAGE_SIZE", image_size)
        .env("TLB_IMAGE_QUALITY", image_quality)
        .env(
            "TLB_VISION_ENABLED",
            if vision_enabled { "true" } else { "false" },
        )
        .env("TLB_VISION_PROVIDER", vision_provider)
        .env("TLB_VISION_MODEL", vision_model)
        .env("TLB_VISION_BASE_URL", vision_base_url.unwrap_or(""))
        .env("TLB_VISION_API_KEY", vision_api_key.unwrap_or(""))
        .env(
            "TLB_SCIENCE_ENABLED",
            if science_enabled { "true" } else { "false" },
        )
        .env(
            "TLB_SOLVERS_ENABLED",
            if solvers_enabled { "true" } else { "false" },
        )
        .env("TLB_MAX_TOOL_ROUNDS", max_tool_rounds.to_string())
        .env(
            "TLB_REFLECTION_BEFORE_SAVE",
            if reflection_before_save {
                "true"
            } else {
                "false"
            },
        )
        .env("TLB_SEARCH_ENGINE", search_engine)
        .env("TLB_GOOGLE_CSE_ID", google_cse_id)
        .env("PATH", sidecar_path())
        .kill_on_drop(true);
    #[cfg(unix)]
    cmd.process_group(0);
    #[cfg(not(debug_assertions))]
    if let Ok(browser_dir) = resolve_installed_browser_dir(std::path::Path::new(app_data_dir)).await
    {
        cmd.env("PLAYWRIGHT_BROWSERS_PATH", browser_dir);
    }
    cmd.env(
        "TLB_COMPONENTS_ROOT",
        std::path::Path::new(app_data_dir).join("components"),
    );
    if let Some(raw_log) = sidecar_raw_log_file(app_data_dir) {
        if let Ok(file) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&raw_log)
        {
            if let Ok(stderr) = file.try_clone() {
                cmd.stdout(std::process::Stdio::from(file));
                cmd.stderr(std::process::Stdio::from(stderr));
            }
        }
    }
    apply_all_api_keys(&mut cmd, all_keys);
    let custom_ids: Vec<String> = custom_providers.iter().map(|p| p.id.clone()).collect();
    apply_llm_keys(&mut cmd, all_keys, &custom_ids);
    apply_custom_providers(&mut cmd, custom_providers_payload);
    cmd.env("TLB_VOICE_CONFIG", serde_json::to_string(voice_config).map_err(|e| e.to_string())?)
        .env("TLB_VOICE_SESSION_TOKEN", voice_token)
        .env("TLB_VOICE_ALLOWED", if voice_allowed { "true" } else { "false" })
        .env("TLB_VOICE_DOUBAO_API_KEY", voice_api_key(all_keys, voice_allowed));

    let child = cmd
        .spawn()
        .map_err(|e| format!("failed to spawn sidecar: {e}"))?;

    let child_pid = child.id();
    #[cfg(unix)]
    let process_group_id = child_pid
        .and_then(|pid| i32::try_from(pid).ok())
        .ok_or_else(|| "sidecar exited before process group registration".to_string())?;
    #[cfg(windows)]
    let job = match windows_job::WindowsJob::assign(&child) {
        Ok(job) => Some(job),
        Err(error) => {
            // Some enterprise launchers place the app in a restrictive Job
            // Object that rejects nested assignment. The explicit Tauri and
            // immediate-parent PID watchers still provide a safe fallback.
            tracing::warn!("{error}; falling back to parent PID supervision");
            None
        }
    };

    let port = match crate::runtime::await_port_file(&port_file, SIDECAR_PORT_REPORT_TIMEOUT).await {
        Ok(port) => port,
        Err(error) => {
            #[cfg(unix)]
            unsafe {
                libc::kill(-process_group_id, libc::SIGKILL);
            }
            return Err(error);
        }
    };
    let handle = SidecarHandle {
        port,
        pid: child_pid,
        child: Mutex::new(Some(child)),
        #[cfg(unix)]
        process_group_id: AtomicI32::new(process_group_id),
        #[cfg(windows)]
        job: Mutex::new(job),
    };

    // 端口已上报，服务进入最后初始化；健康检查只需覆盖这一小段。
    let health_url = format!("http://127.0.0.1:{port}/health");
    let client = match reqwest::Client::builder()
        .timeout(Duration::from_millis(500))
        .build()
    {
        Ok(client) => client,
        Err(error) => {
            handle.kill().await;
            return Err(error.to_string());
        }
    };

    let health_deadline = tokio::time::Instant::now() + SIDECAR_HEALTH_TIMEOUT;
    loop {
        tokio::time::sleep(Duration::from_millis(200)).await;
        if let Ok(resp) = client.get(&health_url).send().await {
            if resp.status().is_success() {
                tracing::info!("sidecar ready on port {port}");
                return Ok(handle);
            }
        }
        if tokio::time::Instant::now() >= health_deadline {
            break;
        }
    }

    handle.kill().await;
    Err(format!(
        "sidecar reported port {port} but failed health check within {}s",
        SIDECAR_HEALTH_TIMEOUT.as_secs()
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn voice_credential_is_separate_and_candidates_receive_none() {
        let mut keys = HashMap::from([("bytedance".into(), "text-key".into())]);
        assert_eq!(voice_api_key(&keys, true), "");
        keys.insert("voice_doubao".into(), "voice-key".into());
        assert_eq!(voice_api_key(&keys, true), "voice-key");
        assert_eq!(voice_api_key(&keys, false), "");
        assert!(!is_llm_key("voice_doubao", &[]));
        assert!(is_llm_key("bytedance", &[]));
    }

    /// 防漂移：UI 的服务商目录（`id` 即 Keychain 条目名）必须全部被注入名单覆盖，
    /// 否则对话级跨 Provider 切换又会拿不到 Key（历史 bug：custom 因此发出假凭据 401）。
    #[test]
    fn llm_key_filter_covers_ui_provider_catalog() {
        const CATALOG: &str =
            include_str!("../../ui/src/components/settings/SettingsLlmTab.tsx");
        let start = CATALOG.find("const PROVIDERS").expect("找到 PROVIDERS 目录");
        let block = &CATALOG[start..];
        let end = block.find("\n];").expect("找到 PROVIDERS 结尾");
        let block = &block[..end];
        let ids: Vec<&str> = block
            .match_indices("id: \"")
            .map(|(idx, matched)| {
                let rest = &block[idx + matched.len()..];
                &rest[..rest.find('"').expect("provider id 闭合引号")]
            })
            .collect();
        assert!(ids.len() > 10, "解析到的 provider id 过少：{ids:?}");
        for id in ids {
            assert!(
                is_llm_key(id, &[]),
                "UI provider `{id}` 未纳入 TLB_LLM_KEYS 注入名单"
            );
        }
        assert!(is_llm_key("custom", &[]), "custom 必须能取到自身 Key");
        assert!(!is_llm_key("search_tavily", &[]));
        assert!(!is_llm_key("voice_doubao", &[]));
    }

    /// REQ-87：注入结果本身——custom / opencode 的 Key 进入 TLB_LLM_KEYS，
    /// 搜索与语音凭据不进，空值不注入。
    #[test]
    fn llm_keys_env_carries_custom_and_excludes_non_llm_credentials() {
        let keys = HashMap::from([
            ("custom".to_string(), "sk-custom".to_string()),
            ("opencode".to_string(), "sk-oc".to_string()),
            ("search_tavily".to_string(), "tvly-x".to_string()),
            ("voice_doubao".to_string(), "voice-x".to_string()),
            ("glm".to_string(), "   ".to_string()),
        ]);

        let json = llm_keys_json(&keys, &[]).expect("TLB_LLM_KEYS 应被注入");
        let parsed: HashMap<String, String> =
            serde_json::from_str(&json).expect("TLB_LLM_KEYS 应为 JSON map");

        assert_eq!(parsed.get("custom").map(String::as_str), Some("sk-custom"));
        assert_eq!(parsed.get("opencode").map(String::as_str), Some("sk-oc"));
        assert!(!parsed.contains_key("search_tavily"));
        assert!(!parsed.contains_key("voice_doubao"));
        assert!(!parsed.contains_key("glm"), "空值不应注入");
    }

    #[test]
    fn preferred_paths_precede_and_deduplicate_inherited_path() {
        let inherited =
            std::env::join_paths([PathBuf::from("/usr/local/bin"), PathBuf::from("/usr/bin")])
                .expect("valid test path");
        let result = prepend_paths(
            &[
                PathBuf::from("/Library/TeX/texbin"),
                PathBuf::from("/usr/local/bin"),
            ],
            Some(inherited),
        );
        assert_eq!(
            std::env::split_paths(&result).collect::<Vec<_>>(),
            vec![
                PathBuf::from("/Library/TeX/texbin"),
                PathBuf::from("/usr/local/bin"),
                PathBuf::from("/usr/bin")
            ],
        );
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn repeated_restart_terminates_every_unix_process_group() {
        for _ in 0..20 {
            let mut command = Command::new("sh");
            command
                .arg("-c")
                .arg("sleep 30 & wait")
                .process_group(0)
                .kill_on_drop(true);
            let child = command.spawn().expect("spawn isolated test process group");
            let process_group_id = child.id().expect("child pid") as i32;
            let handle = SidecarHandle::from_test_child(child, 0);

            tokio::time::sleep(Duration::from_millis(25)).await;
            handle.kill().await;

            let group_exists = unsafe { libc::kill(-process_group_id, 0) } == 0;
            assert!(!group_exists, "sidecar process group should be gone");
        }
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn dropping_handle_terminates_exit_requested_process_group() {
        let mut command = Command::new("sh");
        command
            .arg("-c")
            .arg("sleep 30 & wait")
            .process_group(0)
            .kill_on_drop(true);
        let child = command.spawn().expect("spawn isolated test process group");
        let process_group_id = child.id().expect("child pid") as i32;
        let handle = SidecarHandle::from_test_child(child, 0);

        tokio::time::sleep(Duration::from_millis(25)).await;
        drop(handle);
        tokio::time::sleep(Duration::from_millis(25)).await;

        let group_exists = unsafe { libc::kill(-process_group_id, 0) } == 0;
        assert!(
            !group_exists,
            "dropped sidecar process group should be gone"
        );
    }
    #[test]
    fn custom_provider_keys_are_injected() {
        // 自定义平台 id 不在内置名单里，但声明后 Key 必须能被注入，
        // 否则用户在设置里新加的平台会表现为「未配置 Key」。
        let mut all_keys: HashMap<String, String> = HashMap::new();
        all_keys.insert("commandcode".to_string(), "sk-live".to_string());
        all_keys.insert("search_tavily".to_string(), "tvly".to_string());

        assert!(!is_llm_key("commandcode", &[]));
        assert!(is_llm_key("commandcode", &["commandcode".to_string()]));

        let json = llm_keys_json(&all_keys, &["commandcode".to_string()]).unwrap();
        assert!(json.contains("commandcode"));
        assert!(!json.contains("search_tavily"));
        assert!(llm_keys_json(&all_keys, &[]).is_none());
    }

}
