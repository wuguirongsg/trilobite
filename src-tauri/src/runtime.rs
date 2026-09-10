//! 实例与子进程的唯一所有权边界。
//!
//! 每个应用进程对应一个 `RuntimeInstanceManager`：它登记实例身份（instance id、
//! generation、数据根、启动时间），并拥有 sidecar 子进程、登记本地 AI 子进程。
//! 端口、PID/进程组和 endpoint 只在实例内有效，不写入任何全局配置。

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::Serialize;
use tokio::sync::Mutex as AsyncMutex;

use crate::runtime_mode::SourceRuntimeConfig;
use crate::sidecar::SidecarHandle;

#[derive(Debug, Clone)]
pub struct InstanceIdentity {
    pub instance_id: String,
    pub generation: String,
    pub data_root: PathBuf,
    pub started_at_millis: u64,
}

impl InstanceIdentity {
    /// 从进程环境与数据根推导当前实例身份。
    ///
    /// source runtime 显式提供 `TRILOBITE_INSTANCE_ID` 时使用其值，generation 记为
    /// `source`；否则实例为预编译 baseline。
    pub fn for_current_process(data_root: &Path) -> Result<Self, String> {
        let source = SourceRuntimeConfig::from_env()?;
        let (instance_id, generation) = match source {
            Some(config) => (config.instance_id, "source".to_string()),
            None => ("baseline".to_string(), "baseline".to_string()),
        };
        Ok(Self {
            instance_id,
            generation,
            data_root: data_root.to_path_buf(),
            started_at_millis: now_millis(),
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ChildKind {
    Sidecar,
    LocalAi,
}

#[derive(Debug, Clone, Serialize)]
pub struct ChildRecord {
    pub kind: ChildKind,
    pub pid: Option<u32>,
    pub process_group_id: Option<i32>,
    pub port: Option<u16>,
    pub endpoint: Option<String>,
    pub started_at_millis: u64,
}

#[derive(Debug, Clone, Serialize)]
pub struct InstanceReceipt {
    pub instance_id: String,
    pub generation: String,
    pub data_root: String,
    pub started_at_millis: u64,
    pub sidecar: Option<ChildRecord>,
    pub local_ai: Option<ChildRecord>,
}

#[derive(Default)]
struct InstanceChildren {
    sidecar: Option<ChildRecord>,
    local_ai: Option<ChildRecord>,
}

/// 实例与子进程的唯一 owner。
///
/// sidecar 子进程句柄由本结构持有：销毁句柄即触发进程组清理。本地 AI 子进程由
/// `LocalAiSupervisor` 持有，但必须经本结构登记其 PID 与 endpoint。
pub struct RuntimeInstanceManager {
    identity: InstanceIdentity,
    children: Mutex<InstanceChildren>,
    sidecar: AsyncMutex<Option<SidecarHandle>>,
}

impl RuntimeInstanceManager {
    /// 创建实例管理器。同一进程内重复使用同一 `instance_id` 会被拒绝。
    pub fn new(identity: InstanceIdentity) -> Result<Self, String> {
        claim_instance_id(&identity.instance_id)?;
        Ok(Self {
            identity,
            children: Mutex::new(InstanceChildren::default()),
            sidecar: AsyncMutex::new(None),
        })
    }

    pub fn identity(&self) -> &InstanceIdentity {
        &self.identity
    }

    pub fn instance_id(&self) -> &str {
        &self.identity.instance_id
    }

    /// 安装由本管理器拥有的 sidecar 句柄；若已有句柄，旧句柄被丢弃并清理进程组。
    pub async fn install_sidecar(&self, handle: SidecarHandle) {
        let record = ChildRecord {
            kind: ChildKind::Sidecar,
            pid: handle.pid(),
            process_group_id: handle.process_group_id(),
            port: Some(handle.port),
            endpoint: Some(format!("http://127.0.0.1:{}/health", handle.port)),
            started_at_millis: now_millis(),
        };
        *self.sidecar.lock().await = Some(handle);
        self.children().sidecar = Some(record);
    }

    /// 终止并移除 sidecar；幂等。
    pub async fn kill_sidecar(&self) {
        let handle = self.sidecar.lock().await.take();
        if let Some(handle) = handle {
            handle.kill().await;
        }
        self.children().sidecar = None;
    }

    /// 退出路径专用：无法 await，直接丢弃句柄触发同步进程组清理。
    pub fn shutdown_sidecar_now(&self) {
        if let Ok(mut guard) = self.sidecar.try_lock() {
            *guard = None;
        }
        self.children().sidecar = None;
    }

    pub fn sidecar_port(&self) -> Option<u16> {
        self.children
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .sidecar
            .as_ref()
            .and_then(|record| record.port)
    }

    pub fn sidecar_online(&self) -> bool {
        self.sidecar_port().is_some()
    }

    /// 登记由 `LocalAiSupervisor` 持有的本地 AI 子进程。
    pub fn register_local_ai(&self, pid: Option<u32>, port: u16) {
        self.children().local_ai = Some(ChildRecord {
            kind: ChildKind::LocalAi,
            pid,
            process_group_id: None,
            port: Some(port),
            endpoint: Some(format!("http://127.0.0.1:{port}/v1")),
            started_at_millis: now_millis(),
        });
    }

    pub fn clear_local_ai(&self) {
        self.children().local_ai = None;
    }

    pub fn receipt(&self) -> InstanceReceipt {
        let children = self
            .children
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        InstanceReceipt {
            instance_id: self.identity.instance_id.clone(),
            generation: self.identity.generation.clone(),
            data_root: self.identity.data_root.to_string_lossy().into_owned(),
            started_at_millis: self.identity.started_at_millis,
            sidecar: children.sidecar.clone(),
            local_ai: children.local_ai.clone(),
        }
    }

    fn children(&self) -> std::sync::MutexGuard<'_, InstanceChildren> {
        self.children
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }
}

impl Drop for RuntimeInstanceManager {
    fn drop(&mut self) {
        release_instance_id(&self.identity.instance_id);
    }
}

fn now_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis() as u64)
        .unwrap_or(0)
}

/// 受管子进程回报监听端口的文件路径，位于实例数据根内，不进入全局配置。
pub fn managed_port_file(data_root: &Path, role: &str) -> PathBuf {
    data_root.join("run").join(format!("{role}.port"))
}

/// 清理上次运行遗留的端口文件并确保目录存在；返回本次实例应写入的路径。
pub fn reset_managed_port_file(data_root: &Path, role: &str) -> Result<PathBuf, String> {
    let path = managed_port_file(data_root, role);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("创建端口回报目录失败: {error}"))?;
    }
    let _ = std::fs::remove_file(&path);
    Ok(path)
}

/// 轮询等待子进程通过端口文件回报实际监听端口。
pub async fn await_port_file(path: &Path, timeout: Duration) -> Result<u16, String> {
    let deadline = tokio::time::Instant::now() + timeout;
    loop {
        if let Ok(contents) = std::fs::read_to_string(path) {
            if let Ok(port) = contents.trim().parse::<u16>() {
                if port > 0 {
                    return Ok(port);
                }
            }
        }
        if tokio::time::Instant::now() >= deadline {
            return Err(format!(
                "子进程未在 {}s 内通过 {} 上报监听端口",
                timeout.as_secs(),
                path.display()
            ));
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
}

fn active_instance_ids() -> &'static Mutex<HashSet<String>> {
    static ACTIVE: OnceLock<Mutex<HashSet<String>>> = OnceLock::new();
    ACTIVE.get_or_init(|| Mutex::new(HashSet::new()))
}

fn claim_instance_id(instance_id: &str) -> Result<(), String> {
    let mut active = active_instance_ids()
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    if !active.insert(instance_id.to_string()) {
        return Err(format!(
            "runtime instance id already active in this process: {instance_id}"
        ));
    }
    Ok(())
}

fn release_instance_id(instance_id: &str) {
    if let Ok(mut active) = active_instance_ids().lock() {
        active.remove(instance_id);
    }
}

/// 构造当前进程的实例管理器。
pub fn instance_manager_for_process(
    data_root: &Path,
) -> Result<Arc<RuntimeInstanceManager>, String> {
    let identity = InstanceIdentity::for_current_process(data_root)?;
    Ok(Arc::new(RuntimeInstanceManager::new(identity)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn identity(instance_id: &str) -> InstanceIdentity {
        InstanceIdentity {
            instance_id: instance_id.to_string(),
            generation: "test".to_string(),
            data_root: PathBuf::from("/tmp/trilobite-test"),
            started_at_millis: now_millis(),
        }
    }

    #[test]
    fn duplicate_instance_id_is_rejected_within_process() {
        let first = RuntimeInstanceManager::new(identity("test-dup")).expect("first instance");
        let second = RuntimeInstanceManager::new(identity("test-dup"));
        assert!(second.is_err(), "duplicate instance id must be rejected");
        drop(first);
        assert!(
            RuntimeInstanceManager::new(identity("test-dup")).is_ok(),
            "id is reusable after the previous instance is dropped"
        );
    }

    #[test]
    fn distinct_instance_ids_coexist() {
        let _a = RuntimeInstanceManager::new(identity("test-coexist-a")).expect("a");
        let _b = RuntimeInstanceManager::new(identity("test-coexist-b")).expect("b");
    }

    #[tokio::test]
    async fn awaits_reported_port_from_file() {
        let dir = std::env::temp_dir().join(format!("trilobite-port-test-{}", std::process::id()));
        let path = reset_managed_port_file(&dir, "sidecar").expect("reset port file");
        assert!(!path.exists(), "stale port file must be removed");

        std::fs::write(&path, "54321").expect("write port");
        let port = await_port_file(&path, Duration::from_secs(1))
            .await
            .expect("reported port");
        assert_eq!(port, 54321);

        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn receipt_tracks_registered_local_ai() {
        let manager = RuntimeInstanceManager::new(identity("test-receipt-local-ai")).expect("mgr");
        let empty = manager.receipt();
        assert!(empty.sidecar.is_none());
        assert!(empty.local_ai.is_none());

        manager.register_local_ai(Some(1234), 5000);
        let receipt = manager.receipt();
        let record = receipt.local_ai.expect("local ai record");
        assert_eq!(record.pid, Some(1234));
        assert_eq!(record.port, Some(5000));

        manager.clear_local_ai();
        assert!(manager.receipt().local_ai.is_none());
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn receipt_tracks_owned_sidecar_until_killed() {
        use std::process::Stdio;
        use tokio::process::Command;

        let mut command = Command::new("sh");
        command
            .arg("-c")
            .arg("sleep 30")
            .process_group(0)
            .kill_on_drop(true)
            .stdout(Stdio::null());
        let child = command.spawn().expect("spawn test sidecar");
        let pid = child.id();
        let handle = SidecarHandle::from_test_child(child, 0);

        let manager = RuntimeInstanceManager::new(identity("test-receipt-sidecar")).expect("mgr");
        manager.install_sidecar(handle).await;
        assert!(manager.sidecar_online());
        let record = manager.receipt().sidecar.expect("sidecar record");
        assert_eq!(record.pid, pid);

        manager.kill_sidecar().await;
        assert!(!manager.sidecar_online());
        assert!(manager.receipt().sidecar.is_none());
    }
}
