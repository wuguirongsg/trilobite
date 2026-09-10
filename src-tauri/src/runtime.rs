//! 实例与子进程的唯一所有权边界。
//!
//! 每个应用进程对应一个 `RuntimeInstanceManager`：它登记实例身份（instance id、
//! generation、数据根、启动时间），并拥有 sidecar 子进程、登记本地 AI 子进程。
//! 端口、PID/进程组和 endpoint 只在实例内有效，不写入任何全局配置。

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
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

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ChildKind {
    Sidecar,
    LocalAi,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChildRecord {
    pub kind: ChildKind,
    pub pid: Option<u32>,
    pub process_group_id: Option<i32>,
    pub port: Option<u16>,
    pub endpoint: Option<String>,
    pub started_at_millis: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InstanceReceipt {
    pub instance_id: String,
    pub generation: String,
    pub data_root: String,
    pub host_pid: u32,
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
    receipt_path: PathBuf,
    children: Mutex<InstanceChildren>,
    sidecar: AsyncMutex<Option<SidecarHandle>>,
}

impl RuntimeInstanceManager {
    /// 创建实例管理器。
    ///
    /// 创建前会回收同一数据根中上次崩溃残留的子进程（依据 instance receipt）。
    /// 同一进程内重复使用同一 `instance_id`，或同一数据根仍被存活进程持有时，会被拒绝。
    pub fn new(identity: InstanceIdentity) -> Result<Self, String> {
        let receipt_path = receipt_path(&identity.data_root);
        cleanup_stale_receipt(&receipt_path)?;
        claim_instance_id(&identity.instance_id)?;
        let manager = Self {
            identity,
            receipt_path,
            children: Mutex::new(InstanceChildren::default()),
            sidecar: AsyncMutex::new(None),
        };
        manager.persist_receipt();
        Ok(manager)
    }

    pub fn identity(&self) -> &InstanceIdentity {
        &self.identity
    }

    pub fn instance_id(&self) -> &str {
        &self.identity.instance_id
    }

    /// candidate/source 实例：需要禁用托盘、全局快捷键和默认外部副作用。
    pub fn is_candidate(&self) -> bool {
        self.identity.generation == "source"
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
        self.persist_receipt();
    }

    /// 终止并移除 sidecar；幂等。
    pub async fn kill_sidecar(&self) {
        let handle = self.sidecar.lock().await.take();
        if let Some(handle) = handle {
            handle.kill().await;
        }
        self.children().sidecar = None;
        self.persist_receipt();
    }

    /// 退出路径专用：无法 await，直接丢弃句柄触发同步进程组清理。
    pub fn shutdown_sidecar_now(&self) {
        if let Ok(mut guard) = self.sidecar.try_lock() {
            *guard = None;
        }
        self.children().sidecar = None;
        self.persist_receipt();
    }

    /// 退出路径专用：同步终止本地 AI 进程组；其句柄随 supervisor 析构回收。
    pub fn shutdown_local_ai_now(&self) {
        let record = self.children().local_ai.take();
        #[cfg(unix)]
        if let Some(record) = record {
            if let Some(pgid) = record.process_group_id.filter(|pgid| *pgid > 0) {
                unsafe {
                    libc::kill(-pgid, libc::SIGKILL);
                }
            }
        }
        #[cfg(not(unix))]
        let _ = record;
        self.persist_receipt();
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
    ///
    /// 该子进程以自身为进程组组长启动，因此 Unix 下进程组 id 等于其 PID。
    pub fn register_local_ai(&self, pid: Option<u32>, port: u16) {
        #[cfg(unix)]
        let process_group_id = pid.and_then(|pid| i32::try_from(pid).ok());
        #[cfg(not(unix))]
        let process_group_id: Option<i32> = None;
        self.children().local_ai = Some(ChildRecord {
            kind: ChildKind::LocalAi,
            pid,
            process_group_id,
            port: Some(port),
            endpoint: Some(format!("http://127.0.0.1:{port}/v1")),
            started_at_millis: now_millis(),
        });
        self.persist_receipt();
    }

    pub fn clear_local_ai(&self) {
        self.children().local_ai = None;
        self.persist_receipt();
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
            host_pid: std::process::id(),
            started_at_millis: self.identity.started_at_millis,
            sidecar: children.sidecar.clone(),
            local_ai: children.local_ai.clone(),
        }
    }

    /// 将当前 receipt 原子写入数据根，供下次启动诊断与清理残留子进程。
    fn persist_receipt(&self) {
        write_json_atomic(&self.receipt_path, &self.receipt());
    }

    fn children(&self) -> std::sync::MutexGuard<'_, InstanceChildren> {
        self.children
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }
}

impl Drop for RuntimeInstanceManager {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.receipt_path);
        release_instance_id(&self.identity.instance_id);
    }
}

pub(crate) fn now_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis() as u64)
        .unwrap_or(0)
}

/// instance receipt 的持久化路径，位于实例数据根内。
pub fn receipt_path(data_root: &Path) -> PathBuf {
    data_root.join("run").join("instance-receipt.json")
}

pub(crate) fn write_json_atomic(path: &Path, value: &impl Serialize) {
    let Some(parent) = path.parent() else {
        return;
    };
    if std::fs::create_dir_all(parent).is_err() {
        return;
    }
    let Ok(bytes) = serde_json::to_vec_pretty(value) else {
        return;
    };
    let tmp = path.with_extension("json.tmp");
    if std::fs::write(&tmp, bytes).is_err() {
        return;
    }
    let _ = std::fs::rename(&tmp, path);
}

/// 启动时回收上次崩溃残留的子进程。
///
/// 若 receipt 的宿主进程仍存活，说明数据根正在被另一个实例使用，直接拒绝启动，
/// 避免两个宿主共享同一数据根与子进程。否则尽力终止其记录的进程组。
fn cleanup_stale_receipt(path: &Path) -> Result<(), String> {
    let Ok(contents) = std::fs::read_to_string(path) else {
        return Ok(());
    };
    let Ok(receipt) = serde_json::from_str::<InstanceReceipt>(&contents) else {
        // 损坏的 receipt 无法用于清理，直接丢弃。
        let _ = std::fs::remove_file(path);
        return Ok(());
    };
    if receipt.host_pid != 0 && host_process_alive(receipt.host_pid) {
        return Err(format!(
            "data root {} is already owned by running host pid {}",
            receipt.data_root, receipt.host_pid
        ));
    }
    if let Some(record) = &receipt.sidecar {
        terminate_recorded_child(record);
    }
    if let Some(record) = &receipt.local_ai {
        terminate_recorded_child(record);
    }
    let _ = std::fs::remove_file(path);
    Ok(())
}

#[cfg(unix)]
fn host_process_alive(pid: u32) -> bool {
    if pid == 0 || pid > i32::MAX as u32 {
        return false;
    }
    unsafe {
        if libc::kill(pid as i32, 0) == 0 {
            return true;
        }
        std::io::Error::last_os_error().raw_os_error() == Some(libc::EPERM)
    }
}

// 非 Unix 平台暂不做跨进程残留回收：子进程由 Job Object 与句柄销毁保证清理。
#[cfg(not(unix))]
fn host_process_alive(pid: u32) -> bool {
    let _ = pid;
    true
}

#[cfg(unix)]
fn terminate_recorded_child(record: &ChildRecord) {
    if let Some(pgid) = record.process_group_id.filter(|pgid| *pgid > 0) {
        unsafe {
            if libc::kill(-pgid, 0) == 0 {
                libc::kill(-pgid, libc::SIGTERM);
                std::thread::sleep(Duration::from_millis(200));
                libc::kill(-pgid, libc::SIGKILL);
            }
        }
        return;
    }
    if let Some(pid) = record.pid.filter(|pid| *pid > 0 && *pid <= i32::MAX as u32) {
        unsafe {
            if libc::kill(pid as i32, 0) == 0 {
                libc::kill(pid as i32, libc::SIGTERM);
                std::thread::sleep(Duration::from_millis(200));
                libc::kill(pid as i32, libc::SIGKILL);
            }
        }
    }
}

#[cfg(not(unix))]
fn terminate_recorded_child(record: &ChildRecord) {
    let _ = record;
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
            data_root: std::env::temp_dir()
                .join("trilobite-runtime-test")
                .join(instance_id),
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

    #[test]
    fn stale_receipt_from_dead_host_is_reclaimed() {
        let id = "test-stale-receipt";
        let dir = std::env::temp_dir().join("trilobite-runtime-test").join(id);
        let path = receipt_path(&dir);
        std::fs::create_dir_all(dir.join("run")).expect("create run dir");
        let stale = InstanceReceipt {
            instance_id: id.to_string(),
            generation: "test".to_string(),
            data_root: dir.to_string_lossy().into_owned(),
            host_pid: i32::MAX as u32,
            started_at_millis: 0,
            sidecar: None,
            local_ai: None,
        };
        std::fs::write(&path, serde_json::to_vec(&stale).expect("serialize")).expect("write");

        let manager = RuntimeInstanceManager::new(identity(id)).expect("mgr");
        let written: InstanceReceipt =
            serde_json::from_slice(&std::fs::read(&path).expect("read")).expect("parse");
        assert_eq!(written.host_pid, std::process::id());
        drop(manager);
        assert!(!path.exists(), "receipt is removed on clean shutdown");
    }

    #[test]
    fn live_host_blocks_second_manager_on_same_data_root() {
        let id = "test-live-host";
        let first = RuntimeInstanceManager::new(identity(id)).expect("first");
        let second = RuntimeInstanceManager::new(identity(id));
        assert!(
            second.is_err(),
            "a live host must block another host from the same data root"
        );
        drop(first);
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
