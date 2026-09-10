//! UI generation 指针的版本化 schema。

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct GenerationRecord {
    pub id: String,
    pub ui_dist: PathBuf,
    pub updated_at_millis: u64,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct GenerationPointer {
    pub baseline: Option<GenerationRecord>,
    pub active: Option<GenerationRecord>,
    pub previous_good: Option<GenerationRecord>,
}
