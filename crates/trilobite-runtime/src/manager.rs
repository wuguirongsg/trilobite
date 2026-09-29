//! 实例与子进程的唯一所有权边界。

use std::collections::HashSet;
use std::future::Future;
use std::path::{Path, PathBuf};
use std::pin::Pin;
use std::sync::{Mutex, OnceLock};

#[cfg(unix)]
use std::time::Duration;

use tokio::sync::Mutex as AsyncMutex;

use crate::instance::InstanceIdentity;
use crate::util::{now_millis, write_json_atomic};
use trilobite_protocol::instance::{ChildKind, ChildRecord, InstanceReceipt};

/// 由实例管理器拥有并登记的子进程句柄。
///
/// 上层（例如 Host）为具体进程类型实现本 trait，从而让 runtime 不依赖 Tauri、
/// sidecar 或平台细节。
pub trait ManagedChild: Send {
    fn pid(&self) -> Option<u32>;
    fn process_group_id(&self) -> Option<i32>;
    fn port(&self) -> u16;
    fn kill<'a>(&'a self) -> Pin<Box<dyn Future<Output = ()> + Send + 'a>>;
}

#[derive(Default)]
struct InstanceChildren {
    sidecar: Option<ChildRecord>,
    local_ai: Option<ChildRecord>,
}

/// 实例与子进程的唯一 owner。
///
/// sidecar 子进程句柄由本结构持有：销毁句柄即触发进程组清理。本地 AI 子进程由上层
/// supervisor 持有，但必须经本结构登记其 PID 与 endpoint。
pub struct RuntimeInstanceManager {
    identity: InstanceIdentity,
    receipt_path: PathBuf,
    children: Mutex<InstanceChildren>,
    sidecar: AsyncMutex<Option<Box<dyn ManagedChild>>>,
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
    pub async fn install_sidecar(&self, child: Box<dyn ManagedChild>) {
        let record = ChildRecord {
            kind: ChildKind::Sidecar,
            pid: child.pid(),
            process_group_id: child.process_group_id(),
            port: Some(child.port()),
            endpoint: Some(format!("http://127.0.0.1:{}/health", child.port())),
            started_at_millis: now_millis(),
        };
        *self.sidecar.lock().await = Some(child);
        self.children().sidecar = Some(record);
        self.persist_receipt();
    }

    /// 终止并移除 sidecar；幂等。
    pub async fn kill_sidecar(&self) {
        let child = self.sidecar.lock().await.take();
        if let Some(child) = child {
            child.kill().await;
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

    pub fn sidecar_pid(&self) -> Option<u32> {
        self.children
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .sidecar
            .as_ref()
            .and_then(|record| record.pid)
    }

    pub fn sidecar_online(&self) -> bool {
        self.sidecar_port().is_some()
    }

    /// 登记由上层 supervisor 持有的本地 AI 子进程。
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

/// instance receipt 的持久化路径，位于实例数据根内。
pub fn receipt_path(data_root: &Path) -> PathBuf {
    data_root.join("run").join("instance-receipt.json")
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

#[cfg(windows)]
mod win32 {
    pub type Handle = *mut core::ffi::c_void;
    pub const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    pub const STILL_ACTIVE: u32 = 259;
    pub const ERROR_ACCESS_DENIED: u32 = 5;

    #[link(name = "kernel32")]
    extern "system" {
        pub fn OpenProcess(dw_desired_access: u32, b_inherit_handle: i32, dw_process_id: u32) -> Handle;
        pub fn GetExitCodeProcess(h_process: Handle, lp_exit_code: *mut u32) -> i32;
        pub fn CloseHandle(h_object: Handle) -> i32;
        pub fn GetLastError() -> u32;
    }
}

// Windows 不做跨进程残留子进程回收（由 Job Object 与句柄销毁保证），但必须真实
// 判断宿主是否存活，否则崩溃残留的 receipt 会永久阻塞同一数据根的下次启动。
#[cfg(windows)]
fn host_process_alive(pid: u32) -> bool {
    if pid == 0 {
        return false;
    }
    unsafe {
        let handle = win32::OpenProcess(win32::PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            // 打不开通常意味着进程已不存在；仅当权限不足时才判定仍存活。
            return win32::GetLastError() == win32::ERROR_ACCESS_DENIED;
        }
        let mut exit_code: u32 = 0;
        let ok = win32::GetExitCodeProcess(handle, &mut exit_code);
        win32::CloseHandle(handle);
        ok != 0 && exit_code == win32::STILL_ACTIVE
    }
}

#[cfg(not(any(unix, windows)))]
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Stdio;

    fn identity(instance_id: &str) -> InstanceIdentity {
        InstanceIdentity::new(
            instance_id,
            "test",
            std::env::temp_dir()
                .join("trilobite-runtime-test")
                .join(instance_id),
        )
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
    struct FakeChild {
        child: tokio::sync::Mutex<Option<tokio::process::Child>>,
        port: u16,
        pid: Option<u32>,
        pgid: i32,
    }

    #[cfg(unix)]
    impl ManagedChild for FakeChild {
        fn pid(&self) -> Option<u32> {
            self.pid
        }
        fn process_group_id(&self) -> Option<i32> {
            (self.pgid > 0).then_some(self.pgid)
        }
        fn port(&self) -> u16 {
            self.port
        }
        fn kill<'a>(&'a self) -> Pin<Box<dyn Future<Output = ()> + Send + 'a>> {
            Box::pin(async move {
                unsafe {
                    libc::kill(-self.pgid, libc::SIGKILL);
                }
                if let Some(mut child) = self.child.lock().await.take() {
                    let _ = child.wait().await;
                }
            })
        }
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn receipt_tracks_owned_sidecar_until_killed() {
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
        let pgid = pid.map(|pid| pid as i32).unwrap_or(0);
        let fake = FakeChild {
            child: tokio::sync::Mutex::new(Some(child)),
            port: 0,
            pid,
            pgid,
        };

        let manager = RuntimeInstanceManager::new(identity("test-receipt-sidecar")).expect("mgr");
        manager.install_sidecar(Box::new(fake)).await;
        assert!(manager.sidecar_online());
        assert_eq!(manager.sidecar_pid(), pid);
        let record = manager.receipt().sidecar.expect("sidecar record");
        assert_eq!(record.pid, pid);

        manager.kill_sidecar().await;
        assert!(!manager.sidecar_online());
        assert!(manager.receipt().sidecar.is_none());
    }
}
