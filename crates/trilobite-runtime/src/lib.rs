//! Trilobite 稳定运行时边界。
//!
//! 承载实例身份、子进程所有权、端口回报、代际指针与残留清理。这里不依赖 Tauri、
//! 具体 sidecar 实现或 UI，因此可以被 Host 与其他上层安全复用与单独测试。

pub mod config;
pub mod generation;
pub mod instance;
pub mod manager;
pub mod port;
pub mod util;

pub use config::{AppConfig, SearchConfig};
pub use instance::InstanceIdentity;
pub use manager::{ManagedChild, RuntimeInstanceManager};
pub use port::{await_port_file, managed_port_file, reset_managed_port_file};
