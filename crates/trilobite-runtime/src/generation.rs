//! UI generation 指针。
//!
//! 每个实例在自身数据根内持久化 baseline / active / previous-good 三个 generation
//! 记录，切换用临时文件 + rename 原子完成。所有路径都限定在实例数据根内，candidate
//! 不能把基线或指针写到根之外。启动时校验，损坏的指针不会阻止应用启动。

use std::hash::{Hash, Hasher};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

use crate::util::{now_millis, write_json_atomic};

pub use trilobite_protocol::generation::{GenerationPointer, GenerationRecord};

/// 构造一个限定在实例数据根内的 generation 记录。
pub fn scoped_record(
    data_root: &Path,
    id: &str,
    ui_dist: &Path,
) -> Result<GenerationRecord, String> {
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
    Ok(GenerationRecord {
        id: id.to_string(),
        ui_dist: dist,
        updated_at_millis: now_millis(),
    })
}

fn is_usable(record: &GenerationRecord) -> bool {
    record.ui_dist.join("index.html").is_file()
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

    let record = scoped_record(data_root, id, &dist)?;
    let mut pointer = load_pointer(data_root)?;
    promote(&mut pointer, record.clone());
    save_pointer(&pointer, data_root)?;
    Ok(record)
}

/// 构造 UI-only build 命令（不执行）。
///
/// `node_executable` 为受管 Node 的绝对路径；`None` 时回退 PATH 上的 `node`。
/// `vite_entry` 是实际执行的 Vite JS 入口：无工具链时来自代际源码树，有受管工具链
/// 时来自工具链的 `node_modules`。与执行分离，便于在无 Node 环境单测。
pub fn ui_build_command(
    build_root: &Path,
    out_dir: &Path,
    node_executable: Option<&Path>,
    vite_entry: &Path,
) -> Result<std::process::Command, String> {
    if !vite_entry.is_file() {
        return Err(format!(
            "未找到 Vite 入口，无法执行 UI-only build: {}",
            vite_entry.display()
        ));
    }
    let program = match node_executable {
        Some(path) => {
            if !path.is_file() {
                return Err(format!("受管 Node 可执行文件不存在: {}", path.display()));
            }
            path.to_path_buf()
        }
        None => PathBuf::from("node"),
    };
    let mut command = std::process::Command::new(program);
    command
        .arg(vite_entry)
        .arg("build")
        // 相对 base：自定义协议 URL 带 nonce 路径前缀，绝对 /assets 会丢掉 nonce。
        .arg("--base")
        .arg("./")
        .arg("--outDir")
        .arg(out_dir)
        .arg("--emptyOutDir")
        // Tailwind 相对 content glob 依赖进程工作目录，而非 Vite root。
        .current_dir(build_root);
    Ok(command)
}

/// 为一次 UI-only build 准备可用的源码根。
///
/// 无受管工具链时直接返回代际源码根（沿用其 `node_modules`）。有工具链时把源码
/// 拷贝到 `scratch_root`（排除 `node_modules`/`dist`/`.git`），再把 `node_modules`
/// 软链到受管工具链，使 Vite 与插件解析正确而代际源码树保持只读。
pub fn prepare_ui_build_root(
    ui_source_root: &Path,
    toolchain_node_modules: Option<&Path>,
    scratch_root: &Path,
) -> Result<PathBuf, String> {
    let Some(node_modules) = toolchain_node_modules else {
        return Ok(ui_source_root.to_path_buf());
    };
    if !node_modules.is_dir() {
        return Err(format!(
            "受管 UI 工具链 node_modules 不存在: {}",
            node_modules.display()
        ));
    }
    let _ = std::fs::remove_dir_all(scratch_root);
    copy_ui_source(ui_source_root, scratch_root)?;
    link_node_modules(node_modules, &scratch_root.join("node_modules"))?;
    Ok(scratch_root.to_path_buf())
}

fn copy_ui_source(source: &Path, destination: &Path) -> Result<(), String> {
    std::fs::create_dir_all(destination)
        .map_err(|error| format!("创建 UI 构建暂存目录失败: {error}"))?;
    let entries =
        std::fs::read_dir(source).map_err(|error| format!("读取 UI 源码目录失败: {error}"))?;
    for entry in entries {
        let entry = entry.map_err(|error| format!("读取 UI 源码条目失败: {error}"))?;
        let name = entry.file_name();
        if matches!(name.to_str(), Some("node_modules" | "dist" | ".git")) {
            continue;
        }
        let file_type = entry
            .file_type()
            .map_err(|error| format!("读取 UI 源码条目类型失败: {error}"))?;
        let target = destination.join(&name);
        if file_type.is_dir() {
            copy_ui_source(&entry.path(), &target)?;
        } else if file_type.is_file() {
            std::fs::copy(entry.path(), &target)
                .map_err(|error| format!("复制 UI 源码文件失败: {error}"))?;
        }
        // 软链与其他特殊文件不复制，保持构建副本自包含且安全。
    }
    Ok(())
}

fn link_node_modules(source: &Path, link: &Path) -> Result<(), String> {
    if link.symlink_metadata().is_ok() {
        let _ = std::fs::remove_file(link);
        let _ = std::fs::remove_dir_all(link);
    }
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink(source, link)
            .map_err(|error| format!("链接受管 UI 工具链失败: {error}"))?;
    }
    #[cfg(windows)]
    {
        // 目录联接（junction）不需要开发者模式或管理员权限；`mklink /J` 由 cmd 提供。
        let joined = std::process::Command::new("cmd")
            .args(["/C", "mklink", "/J"])
            .arg(link)
            .arg(source)
            .status()
            .map_err(|error| format!("创建受管 UI 工具链目录联接失败: {error}"))?;
        if !joined.success() {
            std::os::windows::fs::symlink_dir(source, link)
                .map_err(|error| format!("链接受管 UI 工具链失败: {error}"))?;
        }
    }
    Ok(())
}

/// 用受管 Node/Vite 执行 UI-only build，输出到 `out_dir`。
///
/// `toolchain_node_modules` 为受管 UI 工具链的 `node_modules` 目录；缺省时回退代际
/// 源码树的 `node_modules`。只构建 UI，不触发 Cargo。
pub fn build_ui_dist(
    ui_source_root: &Path,
    out_dir: &Path,
    node_executable: Option<&Path>,
    toolchain_node_modules: Option<&Path>,
) -> Result<(), String> {
    std::fs::create_dir_all(out_dir).map_err(|error| format!("创建 UI 输出目录失败: {error}"))?;
    let scratch = out_dir.with_file_name(format!(
        "{}.build",
        out_dir
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("ui")
    ));
    let build_root = prepare_ui_build_root(ui_source_root, toolchain_node_modules, &scratch)?;
    let vite_entry = match toolchain_node_modules {
        Some(node_modules) => node_modules.join("vite").join("bin").join("vite.js"),
        None => ui_source_root
            .join("node_modules")
            .join("vite")
            .join("bin")
            .join("vite.js"),
    };
    let result = (|| {
        let mut command = ui_build_command(&build_root, out_dir, node_executable, &vite_entry)?;
        let status = command
            .status()
            .map_err(|error| format!("启动 node/vite 失败: {error}"))?;
        if !status.success() {
            return Err(format!("UI-only build 失败，退出码 {:?}", status.code()));
        }
        Ok(())
    })();
    if toolchain_node_modules.is_some() {
        let _ = std::fs::remove_dir_all(&scratch);
    }
    result
}

/// 读取指针；不存在返回默认值，损坏返回错误（调用方可回退到默认值继续启动）。
pub fn load_pointer(data_root: &Path) -> Result<GenerationPointer, String> {
    let path = pointer_path(data_root);
    match std::fs::read(&path) {
        Ok(bytes) => {
            serde_json::from_slice(&bytes).map_err(|error| format!("读取 generation 指针失败: {error}"))
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            Ok(GenerationPointer::default())
        }
        Err(error) => Err(format!("读取 generation 指针失败: {error}")),
    }
}

pub fn save_pointer(pointer: &GenerationPointer, data_root: &Path) -> Result<(), String> {
    let path = pointer_path(data_root);
    write_json_atomic(&path, pointer);
    if path.is_file() {
        Ok(())
    } else {
        Err(format!("写入 generation 指针失败: {}", path.display()))
    }
}

/// 晋升新 active；原 active 变为 previous-good。
pub fn promote(pointer: &mut GenerationPointer, record: GenerationRecord) {
    if let Some(active) = pointer.active.take() {
        pointer.previous_good = Some(active);
    }
    pointer.active = Some(record);
}

/// 回退 active 到 previous-good；没有可回退记录时返回 false。
pub fn rollback(pointer: &mut GenerationPointer) -> bool {
    match pointer.previous_good.take() {
        Some(previous) => {
            pointer.active = Some(previous);
            true
        }
        None => false,
    }
}

pub fn set_baseline(pointer: &mut GenerationPointer, record: GenerationRecord) {
    pointer.baseline = Some(record);
}

/// 返回第一个可用的 generation：active → previous-good → baseline。
pub fn resolved_active(pointer: &GenerationPointer) -> Option<&GenerationRecord> {
    [
        pointer.active.as_ref(),
        pointer.previous_good.as_ref(),
        pointer.baseline.as_ref(),
    ]
    .into_iter()
    .flatten()
    .find(|record| is_usable(record))
}

/// 用目录内相对路径与文件大小生成稳定指纹；仅用于去重与命名，不是安全摘要。
pub fn dist_fingerprint(dist: &Path) -> String {
    let mut entries: Vec<(PathBuf, u64)> = Vec::new();
    collect_dist_files(dist, dist, &mut entries);
    entries.sort();
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    for (path, size) in entries {
        path.hash(&mut hasher);
        size.hash(&mut hasher);
    }
    format!("{:016x}", hasher.finish())
}

fn collect_dist_files(root: &Path, directory: &Path, out: &mut Vec<(PathBuf, u64)>) {
    let Ok(entries) = std::fs::read_dir(directory) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            collect_dist_files(root, &path, out);
        } else if let Ok(metadata) = entry.metadata() {
            if let Ok(relative) = path.strip_prefix(root) {
                out.push((relative.to_path_buf(), metadata.len()));
            }
        }
    }
}

fn copy_dist_tree(source: &Path, destination: &Path) -> Result<(), String> {
    std::fs::create_dir_all(destination)
        .map_err(|error| format!("创建 baseline dist 目录失败: {error}"))?;
    let entries =
        std::fs::read_dir(source).map_err(|error| format!("读取 baseline dist 失败: {error}"))?;
    for entry in entries {
        let entry = entry.map_err(|error| format!("读取 baseline dist 条目失败: {error}"))?;
        let target = destination.join(entry.file_name());
        let file_type = entry
            .file_type()
            .map_err(|error| format!("读取 baseline dist 条目类型失败: {error}"))?;
        if file_type.is_dir() {
            copy_dist_tree(&entry.path(), &target)?;
        } else if file_type.is_file() {
            std::fs::copy(entry.path(), &target)
                .map_err(|error| format!("复制 baseline dist 文件失败: {error}"))?;
        }
    }
    Ok(())
}

/// 把随包的不可变 baseline UI dist 复制进实例数据根并登记为 baseline。
///
/// 幂等：同一内容指纹且已可用时直接复用。baseline 只在 generation 服务模式的启动
/// 路径调用，运行于实例自身数据根，因此 candidate 无法覆盖它。
pub fn register_baseline(
    data_root: &Path,
    source_dist: &Path,
) -> Result<GenerationRecord, String> {
    verify_dist(source_dist)?;
    let root = data_root
        .canonicalize()
        .map_err(|error| format!("cannot resolve instance data root: {error}"))?;
    let source = source_dist
        .canonicalize()
        .map_err(|error| format!("cannot resolve baseline ui_dist: {error}"))?;
    let id = format!("baseline-{}", dist_fingerprint(&source));
    let mut pointer = load_pointer(&root)?;
    if let Some(existing) = pointer.baseline.as_ref() {
        if existing.id == id && is_usable(existing) {
            return Ok(existing.clone());
        }
    }
    let dist = root.join("generations").join(&id).join("ui").join("dist");
    if dist != source {
        let _ = std::fs::remove_dir_all(&dist);
        copy_dist_tree(&source, &dist)?;
    }
    let record = scoped_record(&root, &id, &dist)?;
    set_baseline(&mut pointer, record.clone());
    save_pointer(&pointer, &root)?;
    Ok(record)
}

/// 把一个已位于实例数据根内的 dist 登记为 active（前一个 active 变为 previous-good）。
pub fn register_active(
    data_root: &Path,
    source_dist: &Path,
) -> Result<GenerationRecord, String> {
    verify_dist(source_dist)?;
    let root = data_root
        .canonicalize()
        .map_err(|error| format!("cannot resolve instance data root: {error}"))?;
    let source = source_dist
        .canonicalize()
        .map_err(|error| format!("cannot resolve active ui_dist: {error}"))?;
    if !source.starts_with(&root) {
        return Err("active ui_dist 必须位于实例数据根内".to_string());
    }
    let id = format!("active-{}", dist_fingerprint(&source));
    let mut pointer = load_pointer(&root)?;
    if let Some(active) = pointer.active.as_ref() {
        if active.id == id && active.ui_dist == source {
            return Ok(active.clone());
        }
    }
    let record = scoped_record(&root, &id, &source)?;
    promote(&mut pointer, record.clone());
    save_pointer(&pointer, &root)?;
    Ok(record)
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
        scoped_record(data_root, id, &dist).expect("scoped record")
    }

    #[test]
    fn round_trips_pointer_across_restart() {
        let root = workspace("round-trip");
        let mut pointer = GenerationPointer::default();
        set_baseline(&mut pointer, usable_record(&root, "baseline"));
        promote(&mut pointer, usable_record(&root, "g000001"));
        save_pointer(&pointer, &root).expect("save");

        let loaded = load_pointer(&root).expect("load");
        assert_eq!(loaded, pointer);
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn promote_and_rollback_track_previous_good() {
        let root = workspace("promote");
        let mut pointer = GenerationPointer::default();
        promote(&mut pointer, usable_record(&root, "g000001"));
        promote(&mut pointer, usable_record(&root, "g000002"));
        assert_eq!(pointer.active.as_ref().unwrap().id, "g000002");
        assert_eq!(pointer.previous_good.as_ref().unwrap().id, "g000001");

        assert!(rollback(&mut pointer));
        assert_eq!(pointer.active.as_ref().unwrap().id, "g000001");
        assert!(!rollback(&mut pointer));
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn scoped_record_rejects_paths_outside_data_root() {
        let root = workspace("scoped");
        let outside = std::env::temp_dir().join("trilobite-generation-outside");
        std::fs::create_dir_all(&outside).expect("outside dir");
        assert!(scoped_record(&root, "evil", &outside).is_err());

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
        assert_eq!(resolved_active(&pointer).unwrap().id, "previous");
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn load_missing_file_returns_default() {
        let root = workspace("missing-file");
        assert_eq!(
            load_pointer(&root).expect("load"),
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
        let pointer = load_pointer(&root).expect("load");
        assert_eq!(pointer.active.as_ref().unwrap().id, "g000001");
        assert!(!root.join("generations/.staging-g000001").exists());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn failed_build_leaves_pointer_untouched() {
        let root = workspace("failed-build");
        let mut seeded = GenerationPointer::default();
        set_baseline(&mut seeded, usable_record(&root, "baseline"));
        save_pointer(&seeded, &root).expect("save seed");

        let result = promote_generation(&root, "g-bad", |_staging| Err("boom".to_string()));
        assert!(result.is_err());
        let reloaded = load_pointer(&root).expect("load");
        assert!(reloaded.active.is_none());
        assert_eq!(reloaded, seeded);
        assert!(!root.join("generations/.staging-g-bad").exists());
        let _ = std::fs::remove_dir_all(root);
    }

    fn seed_vite(root: &Path) {
        let vite = root.join("node_modules/vite/bin/vite.js");
        std::fs::create_dir_all(vite.parent().expect("vite parent")).expect("vite dir");
        std::fs::write(&vite, b"// vite").expect("vite file");
    }

    #[test]
    fn ui_build_command_rejects_missing_vite() {
        let root = workspace("no-vite");
        let out = root.join("out");
        let missing = root.join("node_modules/vite/bin/vite.js");
        assert!(ui_build_command(&root, &out, None, &missing).is_err());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn ui_build_command_prefers_managed_node() {
        let root = workspace("managed-node");
        seed_vite(&root);
        let node = root.join("managed/node");
        std::fs::create_dir_all(node.parent().expect("node parent")).expect("node dir");
        std::fs::write(&node, b"node").expect("node file");
        let out = root.join("out");
        let vite = root.join("node_modules/vite/bin/vite.js");
        let command = ui_build_command(&root, &out, Some(&node), &vite).expect("command");
        assert_eq!(command.get_program(), node.as_os_str());
        assert!(command.get_args().any(|arg| arg == vite.as_os_str()));
        assert_eq!(command.get_current_dir(), Some(root.as_path()));
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn ui_build_command_rejects_missing_managed_node() {
        let root = workspace("missing-managed-node");
        seed_vite(&root);
        let out = root.join("out");
        let missing = root.join("managed/node");
        let vite = root.join("node_modules/vite/bin/vite.js");
        assert!(ui_build_command(&root, &out, Some(&missing), &vite).is_err());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn ui_build_command_falls_back_to_path_node() {
        let root = workspace("path-node");
        seed_vite(&root);
        let out = root.join("out");
        let vite = root.join("node_modules/vite/bin/vite.js");
        let command = ui_build_command(&root, &out, None, &vite).expect("command");
        assert_eq!(command.get_program(), "node");
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn prepare_ui_build_root_copies_source_and_links_toolchain() {
        let root = workspace("toolchain-prepare");
        let source = root.join("ui");
        std::fs::create_dir_all(source.join("src")).expect("src");
        std::fs::write(source.join("src/App.tsx"), b"app").expect("app");
        std::fs::write(source.join("package.json"), b"{}").expect("pkg");
        std::fs::create_dir_all(source.join("node_modules/dep")).expect("source deps");
        std::fs::create_dir_all(source.join("dist")).expect("dist");
        std::fs::write(source.join("dist/index.html"), b"old").expect("old dist");
        let toolchain = root.join("toolchain/node_modules");
        std::fs::create_dir_all(toolchain.join("vite/bin")).expect("toolchain");
        std::fs::write(toolchain.join("vite/bin/vite.js"), b"// vite").expect("vite");
        let scratch = root.join("scratch");

        let build_root =
            prepare_ui_build_root(&source, Some(&toolchain), &scratch).expect("prepare");
        assert_eq!(build_root, scratch);
        assert!(scratch.join("src/App.tsx").is_file());
        assert!(scratch.join("package.json").is_file());
        assert!(!scratch.join("dist").exists());
        assert!(!scratch.join("node_modules/dep").exists());
        let link = scratch.join("node_modules");
        #[cfg(unix)]
        {
            assert!(link.symlink_metadata().expect("symlink").file_type().is_symlink());
            assert_eq!(std::fs::read_link(&link).expect("link target"), toolchain);
        }
        #[cfg(not(unix))]
        assert!(link.exists());
        // 代际源码树保持只读：原 node_modules 未被改动。
        assert!(source.join("node_modules/dep").is_dir());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn prepare_ui_build_root_without_toolchain_uses_source() {
        let root = workspace("no-toolchain");
        let source = root.join("ui");
        std::fs::create_dir_all(&source).expect("ui");
        let scratch = root.join("scratch");
        let build_root =
            prepare_ui_build_root(&source, None, &scratch).expect("prepare");
        assert_eq!(build_root, source);
        assert!(!scratch.exists());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn prepare_ui_build_root_rejects_missing_toolchain_node_modules() {
        let root = workspace("bad-toolchain");
        let source = root.join("ui");
        std::fs::create_dir_all(&source).expect("ui");
        let scratch = root.join("scratch");
        let missing = root.join("toolchain/node_modules");
        assert!(prepare_ui_build_root(&source, Some(&missing), &scratch).is_err());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn register_baseline_copies_and_is_idempotent() {
        let root = workspace("register-baseline");
        let source =
            std::env::temp_dir().join(format!("trilobite-baseline-src-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&source);
        std::fs::create_dir_all(source.join("assets")).expect("assets");
        std::fs::write(source.join("index.html"), b"<html>baseline</html>").expect("index");
        std::fs::write(source.join("assets/app.js"), b"app").expect("app");

        let record = register_baseline(&root, &source).expect("register");
        let canonical_root = root.canonicalize().expect("canonical root");
        assert!(record.ui_dist.starts_with(&canonical_root));
        assert!(record.ui_dist.join("index.html").is_file());
        let pointer = load_pointer(&root).expect("load");
        assert_eq!(pointer.baseline.as_ref().unwrap().id, record.id);
        assert_eq!(resolved_active(&pointer).unwrap().id, record.id);

        let again = register_baseline(&root, &source).expect("idempotent");
        assert_eq!(again, record);

        let _ = std::fs::remove_dir_all(&root);
        let _ = std::fs::remove_dir_all(&source);
    }

    #[test]
    fn register_baseline_rejects_invalid_dist() {
        let root = workspace("baseline-missing");
        assert!(register_baseline(&root, &root.join("nope")).is_err());
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn register_active_requires_data_root_and_is_idempotent() {
        let root = workspace("register-active");
        let first = usable_record(&root, "g-first");
        let record = register_active(&root, &first.ui_dist).expect("register active");
        assert_eq!(
            record.id,
            format!("active-{}", dist_fingerprint(&first.ui_dist))
        );
        let pointer = load_pointer(&root).expect("load");
        assert_eq!(pointer.active.as_ref().unwrap().id, record.id);

        let again = register_active(&root, &first.ui_dist).expect("idempotent");
        assert_eq!(again, record);

        let outside = std::env::temp_dir().join("trilobite-active-outside");
        let _ = std::fs::remove_dir_all(&outside);
        std::fs::create_dir_all(&outside).expect("outside");
        std::fs::write(outside.join("index.html"), b"x").expect("outside index");
        assert!(register_active(&root, &outside).is_err());

        let _ = std::fs::remove_dir_all(root);
        let _ = std::fs::remove_dir_all(outside);
    }
}
