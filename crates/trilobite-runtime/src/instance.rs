use std::path::{Path, PathBuf};

use crate::util::now_millis;

/// 一个不可复用的实例身份：instance id、generation、数据根与启动时间。
#[derive(Debug, Clone)]
pub struct InstanceIdentity {
    pub instance_id: String,
    pub generation: String,
    pub data_root: PathBuf,
    pub started_at_millis: u64,
}

impl InstanceIdentity {
    pub fn new(
        instance_id: impl Into<String>,
        generation: impl Into<String>,
        data_root: impl Into<PathBuf>,
    ) -> Self {
        Self {
            instance_id: instance_id.into(),
            generation: generation.into(),
            data_root: data_root.into(),
            started_at_millis: now_millis(),
        }
    }

    pub fn data_root(&self) -> &Path {
        &self.data_root
    }
}
