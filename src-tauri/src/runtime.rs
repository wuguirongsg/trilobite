//! Host 侧 runtime 边界适配。
//!
//! 实例与子进程所有权、端口回报与残留清理已迁移到 `trilobite-runtime`。这里只保留
//! 与具体 sidecar 句柄和环境推导相关的适配，并把 crate API 重新导出给 src-tauri 内部。

use std::future::Future;
use std::path::Path;
use std::pin::Pin;
use std::sync::Arc;

use crate::runtime_mode::SourceRuntimeConfig;
use crate::sidecar::SidecarHandle;

pub use trilobite_protocol::instance::{ChildKind, ChildRecord, InstanceReceipt};
pub use trilobite_runtime::instance::InstanceIdentity;
pub use trilobite_runtime::manager::{receipt_path, ManagedChild, RuntimeInstanceManager};
pub use trilobite_runtime::port::{await_port_file, managed_port_file, reset_managed_port_file};

impl ManagedChild for SidecarHandle {
    fn pid(&self) -> Option<u32> {
        SidecarHandle::pid(self)
    }

    fn process_group_id(&self) -> Option<i32> {
        SidecarHandle::process_group_id(self)
    }

    fn port(&self) -> u16 {
        self.port
    }

    fn kill<'a>(&'a self) -> Pin<Box<dyn Future<Output = ()> + Send + 'a>> {
        Box::pin(async move { SidecarHandle::kill(self).await })
    }
}

/// 构造当前进程的实例管理器。
pub fn instance_manager_for_process(
    data_root: &Path,
) -> Result<Arc<RuntimeInstanceManager>, String> {
    let identity = match SourceRuntimeConfig::from_env()? {
        Some(config) => InstanceIdentity::new(config.instance_id, "source", data_root),
        None => InstanceIdentity::new("baseline", "baseline", data_root),
    };
    Ok(Arc::new(RuntimeInstanceManager::new(identity)?))
}
