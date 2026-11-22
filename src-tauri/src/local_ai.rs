//! llama.cpp 本地服务的唯一生命周期 owner。
//!
//! llama.cpp 运行器只从签名清单解析并复核 SHA-256；GGUF 模型来自签名清单或
//! 用户自添加的模型注册表，模型文件不做内容校验。这里不接受 UI 提供的可执行
//! 路径、host 或端口。Python sidecar 只在服务探活成功后才应被切换到本 endpoint
//! （切换事务由后续 Settings 流程负责）。

use std::fs::OpenOptions;
use std::path::Path;
use std::process::Stdio;
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::Serialize;
use tokio::process::{Child, Command};
use tokio::sync::Mutex;

use crate::runtime::RuntimeInstanceManager;
use crate::runtime_install::{resolve_installed_artifact, resolve_installed_model, runtime_executable_path};
use crate::runtime_manifest::ArtifactKind;
use crate::runtime_hardware::{probe_hardware, recommended_context_tokens};

const START_TIMEOUT: Duration = Duration::from_secs(20);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(3);
const MAX_RECENT_LOGS: usize = 40;
/// 物理内存低于该值时按「紧张」处理：量化 KV cache 并压低 prompt cache 上限。
const TIGHT_MEMORY_THRESHOLD: u64 = 24 * 1024 * 1024 * 1024;

/// 本地服务的偏好监听端口。
///
/// 原先一律用 `--port 0` 让子进程随机绑定，于是每次重启端口都变，会话绑定或
/// 外部客户端里缓存的地址必然失效（表现为 Connection error）。这里按模型 id
/// 散列出一个稳定端口并先探测可用性，冲突则顺延；全不可用才退回 0。
fn preferred_port(model_id: &str) -> u16 {
    const BASE: u16 = 17_000;
    const SPAN: u16 = 1_000;
    let mut hash: u32 = 2_166_136_261;
    for byte in model_id.as_bytes() {
        hash ^= u32::from(*byte);
        hash = hash.wrapping_mul(16_777_619);
    }
    let base = BASE + (hash % u32::from(SPAN)) as u16;
    for offset in 0..20u16 {
        let candidate = base.saturating_add(offset);
        // 探到即返回，监听器随作用域结束释放；极小的竞争窗口由启动超时兜住。
        if std::net::TcpListener::bind(("127.0.0.1", candidate)).is_ok() {
            return candidate;
        }
    }
    0
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum LocalAiState {
    Stopped,
    Starting,
    Ready,
    Failed,
    Crashed,
}

#[derive(Debug, Clone, Serialize)]
pub struct LocalAiStatus {
    pub state: LocalAiState,
    pub model_id: Option<String>,
    pub alias: Option<String>,
    pub base_url: Option<String>,
    pub error: Option<String>,
    /// 最近的启动进度。仅保存在应用内存中，不包含模型请求内容或密钥。
    pub recent_logs: Vec<String>,
}

impl LocalAiStatus {
    fn stopped() -> Self {
        Self {
            state: LocalAiState::Stopped,
            model_id: None,
            alias: None,
            base_url: None,
            error: None,
            recent_logs: Vec::new(),
        }
    }

    fn starting(model_id: &str, alias: &str, port: Option<u16>) -> Self {
        Self {
            state: LocalAiState::Starting,
            model_id: Some(model_id.to_string()),
            alias: Some(alias.to_string()),
            base_url: port.map(base_url),
            error: None,
            recent_logs: vec!["已加入启动队列".to_string()],
        }
    }
}

struct RunningServer {
    child: Child,
}

struct LocalAiInner {
    running: Option<RunningServer>,
    status: LocalAiStatus,
}

pub struct LocalAiSupervisor {
    inner: Mutex<LocalAiInner>,
    client: reqwest::Client,
    runtime: Arc<RuntimeInstanceManager>,
}

impl LocalAiSupervisor {
    pub fn new(runtime: Arc<RuntimeInstanceManager>) -> Result<Self, String> {
        let client = reqwest::Client::builder()
            .timeout(REQUEST_TIMEOUT)
            .build()
            .map_err(|error| format!("创建本地模型 HTTP 客户端失败: {error}"))?;
        Ok(Self {
            inner: Mutex::new(LocalAiInner {
                running: None,
                status: LocalAiStatus::stopped(),
            }),
            client,
            runtime,
        })
    }

    pub async fn status(&self) -> LocalAiStatus {
        let mut inner = self.inner.lock().await;
        refresh_crash_state(&mut inner, &self.runtime);
        inner.status.clone()
    }

    /// 立刻公开“正在启动”状态，实际的 SHA-256 复核和探活由调用方放到后台执行。
    /// 该状态存放在 supervisor 内，因此设置页卸载或重新进入都不会丢失。
    pub async fn begin_start(&self, model_id: &str) -> Result<(LocalAiStatus, bool), String> {
        let model_id = model_id.trim();
        if model_id.is_empty() {
            return Err("模型 ID 不能为空".to_string());
        }
        {
            let inner = self.inner.lock().await;
            if inner.status.state == LocalAiState::Ready
                && inner.status.model_id.as_deref() == Some(model_id)
            {
                return Ok((inner.status.clone(), false));
            }
            if inner.status.state == LocalAiState::Starting
                && inner.status.model_id.as_deref() == Some(model_id)
            {
                return Ok((inner.status.clone(), false));
            }
        }
        self.stop().await?;
        let alias = model_alias(model_id);
        let mut inner = self.inner.lock().await;
        inner.status = LocalAiStatus::starting(model_id, &alias, None);
        Ok((inner.status.clone(), true))
    }

    pub async fn append_log(&self, message: impl Into<String>) {
        let mut inner = self.inner.lock().await;
        inner.status.recent_logs.push(message.into());
        let overflow = inner.status.recent_logs.len().saturating_sub(MAX_RECENT_LOGS);
        if overflow > 0 {
            inner.status.recent_logs.drain(0..overflow);
        }
    }

    pub async fn fail_start(&self, error: impl Into<String>) {
        let error = error.into();
        let mut inner = self.inner.lock().await;
        if inner.status.state != LocalAiState::Starting {
            return;
        }
        inner.status.state = LocalAiState::Failed;
        inner.status.error = Some(error.clone());
        inner.status.recent_logs.push(format!("启动失败：{error}"));
    }

    pub async fn start(
        &self,
        app_data_dir: &Path,
        model_id: &str,
        requested_context_tokens: Option<u32>,
    ) -> Result<LocalAiStatus, String> {
        let model_id = model_id.trim();
        if model_id.is_empty() {
            return Err("模型 ID 不能为空".to_string());
        }
        if !self.is_start_requested(model_id).await {
            return Err("本地 AI 启动已取消或已切换模型".to_string());
        }

        self.append_log("正在验证本地 AI 运行程序…").await;
        let (runtime_artifact, runtime_archive) =
            resolve_installed_artifact_by_kind(app_data_dir, ArtifactKind::LlamaCpp).await?;
        let runtime = runtime_executable_path(&runtime_artifact, &runtime_archive)?;
        self.append_log("正在验证本地模型文件…").await;
        let (model, model_path) = resolve_installed_model(app_data_dir, model_id).await?;
        if model.kind != ArtifactKind::Model {
            return Err(format!("artifact {model_id} 不是本地 GGUF 模型"));
        }
        let model_metadata = model.model.as_ref().ok_or("本地模型缺少上下文元数据")?;
        let hardware = probe_hardware(app_data_dir);
        let default_context = recommended_context_tokens(&model, &hardware)
            .unwrap_or(model_metadata.default_context_tokens);
        let context_tokens = requested_context_tokens.unwrap_or(default_context);
        if context_tokens < 1024 || context_tokens > model_metadata.max_context_tokens {
            return Err(format!(
                "上下文长度必须在 1K 到 {}K 之间",
                model_metadata.max_context_tokens / 1024
            ));
        }
        let alias = model_alias(&model.id);
        if !self.is_start_requested(&model.id).await {
            return Err("本地 AI 启动已取消或已切换模型".to_string());
        }
        self.append_log("正在启动本地 AI 服务…").await;
        let log_path = log_path(app_data_dir, &model.id);
        let (stdout, stderr) = open_log_streams(&log_path)?;

        let port_hint = preferred_port(&model.id);
        let mut command = Command::new(&runtime);
        command
            .arg("--host")
            .arg("127.0.0.1")
            .arg("--port")
            .arg(port_hint.to_string())
            .arg("--model")
            .arg(&model_path)
            .arg("--alias")
            .arg(&alias)
            .arg("--parallel")
            .arg("1")
            .arg("--ctx-size")
            .arg(context_tokens.to_string())
            .stdout(Stdio::from(stdout))
            .stderr(Stdio::from(stderr))
            .kill_on_drop(true);

        // 内存预算：32K 上下文的 fp16 KV cache 约占 4.7GB，再叠加 llama-server
        // 默认 8GB 的 prompt cache 上限，16GB 机器会把模型权重页挤进 swap——实测
        // swap 用到 8.1GB、llama-server RSS 只剩 297MB、生成跌到 20 tok/s。
        // 内存不宽裕时改用 q8_0 的 KV cache（省一半、质量近乎无损）并压低
        // prompt cache 上限，把内存还给权重本身。
        let tight_memory = hardware
            .total_memory_bytes
            .map(|total| total < TIGHT_MEMORY_THRESHOLD)
            .unwrap_or(true);
        // 量化 KV cache 需要 Flash Attention；显式打开，避免依赖各版本默认值。
        command.arg("--flash-attn").arg("on");
        if tight_memory {
            command
                .arg("--cache-type-k")
                .arg("q8_0")
                .arg("--cache-type-v")
                .arg("q8_0")
                .arg("--cache-ram")
                .arg("2048");
        }
        if let Some(template) = chat_template_override(&model.id) {
            command.arg("--chat-template").arg(template);
        }
        // 让 llama-server 成为进程组组长，便于退出/残留清理时整组回收。
        #[cfg(unix)]
        command.process_group(0);
        let mut child = command
            .spawn()
            .map_err(|error| format!("启动受管 llama-server 失败: {error}"))?;
        let child_pid = child.id();

        {
            let mut inner = self.inner.lock().await;
            let recent_logs = std::mem::take(&mut inner.status.recent_logs);
            inner.status = LocalAiStatus {
                recent_logs,
                ..LocalAiStatus::starting(&model.id, &alias, None)
            };
        }

        // 端口优先用 preferred_port 的稳定值；实际端口始终以子进程日志回报为准，
        // 不在此处推测——日志才是权威来源。
        self.append_log("正在等待本地 AI 服务上报端口…").await;
        let port = match await_reported_port(&log_path, START_TIMEOUT).await {
            Ok(port) => port,
            Err(error) => {
                let _ = child.kill().await;
                self.fail_start(error.clone()).await;
                return Err(error);
            }
        };
        {
            let mut inner = self.inner.lock().await;
            let recent_logs = std::mem::take(&mut inner.status.recent_logs);
            inner.status = LocalAiStatus {
                recent_logs,
                ..LocalAiStatus::starting(&model.id, &alias, Some(port))
            };
        }

        self.append_log("正在检查本地 AI 服务是否可用…").await;
        let probe_result = self.probe(port, &alias).await;
        if let Err(error) = probe_result {
            let _ = child.kill().await;
            let mut inner = self.inner.lock().await;
            inner.status = LocalAiStatus {
                state: LocalAiState::Failed,
                model_id: Some(model.id),
                alias: Some(alias),
                base_url: Some(base_url(port)),
                error: Some(error.clone()),
                recent_logs: std::mem::take(&mut inner.status.recent_logs),
            };
            inner.status.recent_logs.push(format!("启动失败：{error}"));
            return Err(error);
        }

        let mut status = LocalAiStatus {
            state: LocalAiState::Ready,
            model_id: Some(model.id),
            alias: Some(alias),
            base_url: Some(base_url(port)),
            error: None,
            recent_logs: Vec::new(),
        };
        let mut inner = self.inner.lock().await;
        status.recent_logs = std::mem::take(&mut inner.status.recent_logs);
        status.recent_logs.push("本地 AI 服务已准备就绪".to_string());
        self.runtime.register_local_ai(child_pid, port);
        inner.running = Some(RunningServer { child });
        inner.status = status.clone();
        Ok(status)
    }

    async fn is_start_requested(&self, model_id: &str) -> bool {
        let inner = self.inner.lock().await;
        inner.status.state == LocalAiState::Starting
            && inner.status.model_id.as_deref() == Some(model_id)
    }

    pub async fn stop(&self) -> Result<LocalAiStatus, String> {
        let running = {
            let mut inner = self.inner.lock().await;
            inner.running.take()
        };
        if let Some(mut running) = running {
            running
                .child
                .kill()
                .await
                .map_err(|error| format!("停止受管 llama-server 失败: {error}"))?;
            let _ = running.child.wait().await;
        }
        self.runtime.clear_local_ai();
        let mut inner = self.inner.lock().await;
        inner.status = LocalAiStatus::stopped();
        Ok(inner.status.clone())
    }

    async fn probe(&self, port: u16, alias: &str) -> Result<(), String> {
        let health = format!("http://127.0.0.1:{port}/health");
        let deadline = tokio::time::Instant::now() + START_TIMEOUT;
        loop {
            if let Ok(response) = self.client.get(&health).send().await {
                if response.status().is_success() {
                    break;
                }
            }
            if tokio::time::Instant::now() >= deadline {
                return Err("llama-server 未能在 20 秒内通过 /health 探活".to_string());
            }
            tokio::time::sleep(Duration::from_millis(200)).await;
        }

        let endpoint = format!("http://127.0.0.1:{port}/v1");
        let models = self
            .client
            .get(format!("{endpoint}/models"))
            .send()
            .await
            .map_err(|error| format!("llama-server /v1/models 探活失败: {error}"))?;
        if !models.status().is_success() {
            return Err(format!(
                "llama-server /v1/models 返回 HTTP {}",
                models.status()
            ));
        }
        let completion = self
            .client
            .post(format!("{endpoint}/chat/completions"))
            .json(&serde_json::json!({
                "model": alias,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
                "stream": false,
            }))
            .send()
            .await
            .map_err(|error| format!("llama-server 最小 completion 探活失败: {error}"))?;
        if completion.status().is_success() {
            Ok(())
        } else {
            Err(format!(
                "llama-server 最小 completion 返回 HTTP {}",
                completion.status()
            ))
        }
    }
}

async fn resolve_installed_artifact_by_kind(
    app_data_dir: &Path,
    kind: ArtifactKind,
) -> Result<(crate::runtime_manifest::RuntimeArtifact, std::path::PathBuf), String> {
    let manifest = crate::runtime_manifest::load_cached_release_manifest(app_data_dir)?;
    let artifact = manifest
        .artifacts
        .iter()
        .find(|artifact| {
            artifact.kind == kind
                && (artifact.target == "any"
                    || artifact.target == crate::runtime_install::current_target())
        })
        .ok_or_else(|| format!("当前平台没有已发布的 {kind:?} artifact"))?;
    resolve_installed_artifact(app_data_dir, &artifact.id).await
}

fn refresh_crash_state(inner: &mut LocalAiInner, runtime: &RuntimeInstanceManager) {
    let crash = match inner.running.as_mut() {
        Some(running) => match running.child.try_wait() {
            Ok(Some(exit_status)) => Some(format!("llama-server 意外退出：{exit_status}")),
            Ok(None) => None,
            Err(error) => Some(format!("检查 llama-server 状态失败: {error}")),
        },
        None => None,
    };
    if let Some(error) = crash {
        inner.running = None;
        inner.status.state = LocalAiState::Crashed;
        inner.status.error = Some(error);
        runtime.clear_local_ai();
    }
}

/// 从 llama-server 自身日志解析实际监听的 loopback 端口。
fn parse_reported_port(contents: &str) -> Option<u16> {
    const MARKER: &str = "server is listening on http://";
    for line in contents.lines().rev() {
        let Some(index) = line.find(MARKER) else {
            continue;
        };
        let address = line[index + MARKER.len()..]
            .split_whitespace()
            .next()
            .unwrap_or("");
        if let Some(port) = address.rsplit(':').next().and_then(|port| port.parse::<u16>().ok()) {
            if port > 0 {
                return Some(port);
            }
        }
    }
    None
}

/// 轮询等待 llama-server 在其日志中回报实际监听端口。
async fn await_reported_port(path: &Path, timeout: Duration) -> Result<u16, String> {
    let deadline = tokio::time::Instant::now() + timeout;
    loop {
        if let Ok(contents) = std::fs::read_to_string(path) {
            if let Some(port) = parse_reported_port(&contents) {
                return Ok(port);
            }
        }
        if tokio::time::Instant::now() >= deadline {
            return Err(format!(
                "llama-server 未能在 {}s 内上报监听端口",
                timeout.as_secs()
            ));
        }
        tokio::time::sleep(Duration::from_millis(200)).await;
    }
}

fn open_log_streams(path: &Path) -> Result<(std::fs::File, std::fs::File), String> {
    let parent = path
        .parent()
        .ok_or("llama-server 日志路径无父目录".to_string())?;
    std::fs::create_dir_all(parent)
        .map_err(|error| format!("创建本地模型日志目录失败: {error}"))?;
    let stdout = OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .map_err(|error| format!("创建 llama-server 日志失败: {error}"))?;
    let stderr = stdout
        .try_clone()
        .map_err(|error| format!("打开 llama-server 错误日志失败: {error}"))?;
    Ok((stdout, stderr))
}

/// 每次启动使用独立日志文件：既保留历史，又避免从旧日志读到过期端口。
fn log_path(app_data_dir: &Path, model_id: &str) -> std::path::PathBuf {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis())
        .unwrap_or(0);
    app_data_dir
        .join("local-ai")
        .join("logs")
        .join(format!("llama-server-{model_id}-{stamp}.log"))
}

fn base_url(port: u16) -> String {
    format!("http://127.0.0.1:{port}/v1")
}

fn model_alias(model_id: &str) -> String {
    format!("tlb-{model_id}")
}

/// Gemma 3 GGUF 附带的模板只允许 user/model 交替。Trilobite 的 Agent 会在首条
/// 用户消息前附带系统提示和上下文，因此使用 llama.cpp 自带的通用 ChatML 模板，
/// 以保留 OpenAI 兼容接口中的 system 消息。
fn chat_template_override(model_id: &str) -> Option<&'static str> {
    model_id.starts_with("gemma3-").then_some("chatml")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn model_alias_is_not_a_disk_path() {
        assert_eq!(model_alias("demo-4b-q4"), "tlb-demo-4b-q4");
    }

    #[test]
    fn preferred_port_is_stable_and_stays_in_its_own_range() {
        // 0 表示探测全失败、退回系统分配；否则必须落在偏好的高位端口段内，
        // 避免和系统临时端口段（约 49152 起）抢位。
        for model in ["qwen3-5-4b-q4km", "gemma3-4b-q4km", "qwen3-8b-q4km"] {
            let port = preferred_port(model);
            assert!(
                port == 0 || (17_000..=18_019).contains(&port),
                "{model} 得到意外端口 {port}"
            );
        }
        // 同一模型重复调用必须得到同一端口，否则会话绑定与外部客户端缓存的
        // 地址会随重启失效（Connection error 的直接来源）。探测到占用时会顺延，
        // 故这两个调用必须排在本测试内部、不被并发探测打断。
        let first = preferred_port("qwen3-5-4b-q4km");
        let second = preferred_port("qwen3-5-4b-q4km");
        assert_eq!(first, second, "同一模型应得到稳定端口");
    }

    #[test]
    fn status_endpoint_is_always_loopback() {
        assert_eq!(base_url(1234), "http://127.0.0.1:1234/v1");
    }

    #[test]
    fn gemma_uses_a_system_message_compatible_template() {
        assert_eq!(chat_template_override("gemma3-4b-q4km"), Some("chatml"));
        assert_eq!(chat_template_override("gemma3-12b-q4km"), Some("chatml"));
        assert_eq!(chat_template_override("qwen3-8b-q4km"), None);
    }

    #[test]
    fn parses_actual_port_from_llama_log() {
        let log = "0.00 I srv start: binding port with default address family\n\
                   0.03 I srv llama_server: server is listening on http://127.0.0.1:65492\n";
        assert_eq!(parse_reported_port(log), Some(65492));
        assert_eq!(parse_reported_port("no port here"), None);
        assert_eq!(
            parse_reported_port("server is listening on http://127.0.0.1:0"),
            None
        );
    }

    #[tokio::test]
    async fn begin_start_persists_starting_status() {
        let manager = Arc::new(
            RuntimeInstanceManager::new(crate::runtime::InstanceIdentity {
                instance_id: "test-local-ai-start".to_string(),
                generation: "test".to_string(),
                data_root: std::env::temp_dir()
                    .join("trilobite-runtime-test")
                    .join("test-local-ai-start"),
                started_at_millis: 0,
            })
            .expect("runtime manager"),
        );
        let supervisor = LocalAiSupervisor::new(manager).expect("supervisor");
        let (status, should_start) = supervisor.begin_start("demo-model").await.expect("start");
        assert!(should_start);
        assert_eq!(status.state, LocalAiState::Starting);
        assert_eq!(supervisor.status().await.model_id.as_deref(), Some("demo-model"));
    }
}
