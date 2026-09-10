//! UI generation 指针。
//!
//! 每个实例在自身数据根内持久化 baseline / active / previous-good 三个 generation
//! 记录，切换用临时文件 + rename 原子完成。所有路径都限定在实例数据根内，candidate
//! 不能把基线或指针写到根之外。启动时校验，损坏的指针不会阻止应用启动。

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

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

/// 生成一个可用于路径的 generation id。
pub fn next_generation_id() -> String {
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    let sequence = COUNTER.fetch_add(1, Ordering::Relaxed);
    format!("g{}-{sequence}", now_millis())
}

/// 校验 UI dist 可用：必须是目录且含非空 index.html。
pub fn verify_dist(dist: &Path) -> Result<(), String> {
    if !dist.is_dir() {
        return Err(format!("UI dist 不是目录: {}", dist.display()));
    }
    let index = dist.join("index.html");
    if !index.is_file() {
        return Err(format!("UI dist 缺少 index.html: {}", dist.display()));
    }
    let size = std::fs::metadata(&index)
        .map_err(|error| format!("读取 index.html 失败: {error}"))?
        .len();
    if size == 0 {
        return Err("UI dist 的 index.html 为空".to_string());
    }
    Ok(())
}

/// UI-only build 到临时目录 → 校验 → 原子切换继承为 active。
///
/// `build` 负责把产物写入传入的 staging 目录。构建或校验失败时清理 staging 并保持
/// 指针不变，从而自动停留在 previous-good / baseline。
pub fn promote_generation<F>(
    data_root: &Path,
    id: &str,
    build: F,
) -> Result<GenerationRecord, String>
where
    F: FnOnce(&Path) -> Result<(), String>,
{
    if id.trim().is_empty() || id.contains(['/', '\\', '.']) {
        return Err("generation id 含非法字符".to_string());
    }
    let generations = data_root.join("generations");
    let staging = generations.join(format!(".staging-{id}"));
    let dist = generations.join(id).join("ui").join("dist");

    let _ = std::fs::remove_dir_all(&staging);
    std::fs::create_dir_all(&staging)
        .map_err(|error| format!("创建 UI 构建暂存目录失败: {error}"))?;

    let build_result = build(&staging).and_then(|_| verify_dist(&staging));
    if let Err(error) = build_result {
        let _ = std::fs::remove_dir_all(&staging);
        return Err(error);
    }

    if let Some(parent) = dist.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("创建 generation 目录失败: {error}"))?;
    }
    let _ = std::fs::remove_dir_all(&dist);
    std::fs::rename(&staging, &dist).map_err(|error| {
        let _ = std::fs::remove_dir_all(&staging);
        format!("切换 UI dist 失败: {error}")
    })?;

    let record = GenerationRecord::scoped(data_root, id, &dist)?;
    let mut pointer = GenerationPointer::load(data_root)?;
    pointer.promote(record.clone());
    pointer.save(data_root)?;
    Ok(record)
}

/// 用可用的本地 Node/Vite 执行 UI-only build，输出到 `out_dir`。
///
/// 只构建 UI，不触发 Cargo。Node 与依赖恢复属于发布运行时职责，缺失时明确报错。
pub fn build_ui_dist(ui_source_root: &Path, out_dir: &Path) -> Result<(), String> {
    let vite = ui_source_root
        .join("node_modules")
        .join("vite")
        .join("bin")
        .join("vite.js");
    if !vite.is_file() {
        return Err(format!(
            "未找到本地 Vite，无法执行 UI-only build: {}",
            vite.display()
        ));
    }
    std::fs::create_dir_all(out_dir)
        .map_err(|error| format!("创建 UI 输出目录失败: {error}"))?;
    let status = std::process::Command::new("node")
        .arg(&vite)
        .arg("build")
        // 相对 base：自定义协议 URL 带 nonce 路径前缀，绝对 /assets 会丢掉 nonce。
        .arg("--base")
        .arg("./")
        .arg("--outDir")
        .arg(out_dir)
        .arg("--emptyOutDir")
        .current_dir(ui_source_root)
        .status()
        .map_err(|error| format!("启动 node/vite 失败: {error}"))?;
    if !status.success() {
        return Err(format!("UI-only build 失败，退出码 {:?}", status.code()));
    }
    Ok(())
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

    #[test]
    fn verify_dist_requires_non_empty_index() {
        let root = workspace("verify");
        let dist = root.join("dist");
        std::fs::create_dir_all(&dist).expect("dist");
        assert!(verify_dist(&dist).is_err());
        std::fs::write(dist.join("index.html"), b"").expect("empty index");
        assert!(verify_dist(&dist).is_err());
        std::fs::write(dist.join("index.html"), b"<html></html>").expect("index");
        assert!(verify_dist(&dist).is_ok());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn promote_generation_builds_and_switches() {
        let root = workspace("promote-build");
        let record = promote_generation(&root, "g000001", |staging| {
            std::fs::create_dir_all(staging).map_err(|error| error.to_string())?;
            std::fs::write(staging.join("index.html"), b"<html>v1</html>")
                .map_err(|error| error.to_string())
        })
        .expect("promote");
        assert!(record.ui_dist.join("index.html").is_file());
        let pointer = GenerationPointer::load(&root).expect("load");
        assert_eq!(pointer.active.as_ref().unwrap().id, "g000001");
        assert!(!root.join("generations/.staging-g000001").exists());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn failed_build_leaves_pointer_untouched() {
        let root = workspace("failed-build");
        let mut seeded = GenerationPointer::default();
        seeded.set_baseline(usable_record(&root, "baseline"));
        seeded.save(&root).expect("save seed");

        let result = promote_generation(&root, "g-bad", |_staging| Err("boom".to_string()));
        assert!(result.is_err());
        let reloaded = GenerationPointer::load(&root).expect("load");
        assert!(reloaded.active.is_none());
        assert_eq!(reloaded, seeded);
        assert!(!root.join("generations/.staging-g-bad").exists());
        let _ = std::fs::remove_dir_all(root);
    }
}
