//! UI generation 指针。
//!
//! 每个实例在自身数据根内持久化 baseline / active / previous-good 三个 generation
//! 记录，切换用临时文件 + rename 原子完成。所有路径都限定在实例数据根内，candidate
//! 不能把基线或指针写到根之外。启动时校验，损坏的指针不会阻止应用启动。

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::runtime::{now_millis, write_json_atomic};

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct GenerationRecord {
    pub id: String,
    pub ui_dist: PathBuf,
    pub updated_at_millis: u64,
}

impl GenerationRecord {
    /// 构造一个限定在实例数据根内的 generation 记录。
    pub fn scoped(data_root: &Path, id: &str, ui_dist: &Path) -> Result<Self, String> {
        if id.trim().is_empty() {
            return Err("generation id 不能为空".to_string());
        }
        let root = data_root
            .canonicalize()
            .map_err(|error| format!("cannot resolve instance data root: {error}"))?;
        let dist = ui_dist
            .canonicalize()
            .map_err(|error| format!("cannot resolve generation ui_dist: {error}"))?;
        if !dist.starts_with(&root) {
            return Err(format!(
                "generation ui_dist escapes the instance data root: {}",
                dist.display()
            ));
        }
        Ok(Self {
            id: id.to_string(),
            ui_dist: dist,
            updated_at_millis: now_millis(),
        })
    }

    fn is_usable(&self) -> bool {
        self.ui_dist.join("index.html").is_file()
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct GenerationPointer {
    pub baseline: Option<GenerationRecord>,
    pub active: Option<GenerationRecord>,
    pub previous_good: Option<GenerationRecord>,
}

pub fn pointer_path(data_root: &Path) -> PathBuf {
    data_root.join("run").join("generation-pointer.json")
}

impl GenerationPointer {
    /// 读取指针；不存在返回默认值，损坏返回错误（调用方可回退到默认值继续启动）。
    pub fn load(data_root: &Path) -> Result<Self, String> {
        let path = pointer_path(data_root);
        match std::fs::read(&path) {
            Ok(bytes) => serde_json::from_slice(&bytes)
                .map_err(|error| format!("读取 generation 指针失败: {error}")),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(error) => Err(format!("读取 generation 指针失败: {error}")),
        }
    }

    pub fn save(&self, data_root: &Path) -> Result<(), String> {
        let path = pointer_path(data_root);
        write_json_atomic(&path, self);
        if path.is_file() {
            Ok(())
        } else {
            Err(format!("写入 generation 指针失败: {}", path.display()))
        }
    }

    /// 晋升新 active；原 active 变为 previous-good。
    pub fn promote(&mut self, record: GenerationRecord) {
        if let Some(active) = self.active.take() {
            self.previous_good = Some(active);
        }
        self.active = Some(record);
    }

    /// 回退 active 到 previous-good；没有可回退记录时返回 false。
    pub fn rollback(&mut self) -> bool {
        match self.previous_good.take() {
            Some(previous) => {
                self.active = Some(previous);
                true
            }
            None => false,
        }
    }

    pub fn set_baseline(&mut self, record: GenerationRecord) {
        self.baseline = Some(record);
    }

    /// 返回第一个可用的 generation：active → previous-good → baseline。
    pub fn resolved_active(&self) -> Option<&GenerationRecord> {
        [self.active.as_ref(), self.previous_good.as_ref(), self.baseline.as_ref()]
            .into_iter()
            .flatten()
            .find(|record| record.is_usable())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn workspace(tag: &str) -> PathBuf {
        let root = std::env::temp_dir().join(format!("trilobite-generation-{tag}"));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).expect("data root");
        root
    }

    fn usable_record(data_root: &Path, id: &str) -> GenerationRecord {
        let dist = data_root.join("generations").join(id).join("ui").join("dist");
        std::fs::create_dir_all(&dist).expect("dist dir");
        std::fs::write(dist.join("index.html"), b"<html></html>").expect("index");
        GenerationRecord::scoped(data_root, id, &dist).expect("scoped record")
    }

    #[test]
    fn round_trips_pointer_across_restart() {
        let root = workspace("round-trip");
        let mut pointer = GenerationPointer::default();
        pointer.set_baseline(usable_record(&root, "baseline"));
        pointer.promote(usable_record(&root, "g000001"));
        pointer.save(&root).expect("save");

        let loaded = GenerationPointer::load(&root).expect("load");
        assert_eq!(loaded, pointer);
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn promote_and_rollback_track_previous_good() {
        let root = workspace("promote");
        let mut pointer = GenerationPointer::default();
        pointer.promote(usable_record(&root, "g000001"));
        pointer.promote(usable_record(&root, "g000002"));
        assert_eq!(pointer.active.as_ref().unwrap().id, "g000002");
        assert_eq!(pointer.previous_good.as_ref().unwrap().id, "g000001");

        assert!(pointer.rollback());
        assert_eq!(pointer.active.as_ref().unwrap().id, "g000001");
        assert!(!pointer.rollback());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn scoped_record_rejects_paths_outside_data_root() {
        let root = workspace("scoped");
        let outside = std::env::temp_dir().join("trilobite-generation-outside");
        std::fs::create_dir_all(&outside).expect("outside dir");
        assert!(GenerationRecord::scoped(&root, "evil", &outside).is_err());

        let inside = usable_record(&root, "ok");
        let canonical_root = root.canonicalize().expect("canonical root");
        assert!(inside.ui_dist.starts_with(&canonical_root));
        let _ = std::fs::remove_dir_all(root);
        let _ = std::fs::remove_dir_all(outside);
    }

    #[test]
    fn resolved_active_falls_back_when_active_missing() {
        let root = workspace("fallback");
        let mut pointer = GenerationPointer::default();
        let missing = GenerationRecord {
            id: "missing".to_string(),
            ui_dist: root.join("generations/missing/ui/dist"),
            updated_at_millis: 0,
        };
        pointer.active = Some(missing);
        pointer.previous_good = Some(usable_record(&root, "previous"));
        assert_eq!(pointer.resolved_active().unwrap().id, "previous");
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn load_missing_file_returns_default() {
        let root = workspace("missing-file");
        assert_eq!(
            GenerationPointer::load(&root).expect("load"),
            GenerationPointer::default()
        );
        let _ = std::fs::remove_dir_all(root);
    }
}
