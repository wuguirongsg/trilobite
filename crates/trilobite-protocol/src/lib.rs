//! Trilobite 版本化协议与 DTO。
//!
//! 这里只放可跨 runtime、Host、UI 与 sidecar 边界共享的纯数据结构和协议版本，
//! 不承载任何进程、文件或数据库行为，因此可以被各层安全依赖。

pub mod generation;
pub mod instance;
pub mod version;

pub use version::PROTOCOL_VERSION;
