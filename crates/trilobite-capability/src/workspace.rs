use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::SystemTime;

use serde::Serialize;

pub const MAX_TEXT_BYTES: u64 = 2 * 1024 * 1024;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceEntry {
    pub name: String,
    pub relative_path: String,
    pub kind: String,
    pub size: u64,
    pub modified: Option<i64>,
    /// 命中仓库生效的 ignore 规则（.gitignore / info/exclude / 全局 excludes）。
    /// 仅用于文件树弱化显示，不改变列出与打开行为。
    pub ignored: bool,
}

fn is_root_ref(relative: Option<&str>) -> bool {
    matches!(relative.map(str::trim), None | Some("") | Some("."))
}

/// 拒绝「有根但不出现在 `is_absolute()` 里」的路径形态。
///
/// Windows 上 `is_absolute()` 只认「盘符 + 根」或 UNC：`/etc/passwd` 既不是绝对
/// 路径、也不含 `..`，会被当成工作区相对路径拼成 `<vault>/etc/passwd`，也就是把
/// 宿主根路径静默解释成工作区内文件。这里用 `has_root()` 补齐根目录分量，
/// 用 `Component::Prefix` 补齐盘符相对（`C:foo`）与设备前缀（`\\?\`、`\\server\share`）。
fn reject_rooted_or_prefixed(path: &Path) -> Result<(), String> {
    if path.is_absolute() || path.has_root() {
        return Err("invalid path".into());
    }
    if path.components().any(|c| matches!(c, Component::Prefix(_))) {
        return Err("invalid path".into());
    }
    Ok(())
}

/// 将工作区相对路径解析为真实绝对路径，拒绝绝对路径、有根路径、盘符、`..` 逃逸。
pub fn resolve_in_vault(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    let trimmed = relative.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Ok(vault_root.to_path_buf());
    }
    reject_rooted_or_prefixed(Path::new(trimmed))?;
    let mut joined = PathBuf::new();
    for raw in trimmed.replace('\\', "/").split('/') {
        if raw.is_empty() || raw == "." {
            continue;
        }
        if raw == ".." {
            return Err("invalid path".into());
        }
        if raw.contains(':') {
            return Err("invalid path".into());
        }
        joined.push(raw);
    }
    if joined.as_os_str().is_empty() {
        return Ok(vault_root.to_path_buf());
    }
    let candidate = vault_root.join(&joined);
    let root_canon = vault_root
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    if !candidate.exists() {
        return Err("not found".into());
    }
    let canon = candidate.canonicalize().map_err(|_| "not found".to_string())?;
    if !canon.starts_with(&root_canon) {
        return Err("path escapes vault".into());
    }
    Ok(candidate)
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceWriteResult {
    pub path: String,
    pub created: bool,
    pub bytes: usize,
}

/// 一条可信工作根（由 Python 侧配置注入）。
#[derive(Debug, Clone)]
pub struct TrustedRootSpec {
    pub path: PathBuf,
    pub writable: bool,
}

fn canonical_or_join(path: &Path) -> PathBuf {
    path.canonicalize().unwrap_or_else(|_| path.to_path_buf())
}

/// 在 vault 或可写可信根内解析一个可覆盖写入的路径。
///
/// 与 `resolve_in_vault` 的差别：作用域扩展为 vault ∪ 可信根；仅 `writable`
/// 的可信根允许写入。返回是否为 vault 内路径（供调用方决定是否索引）。
pub fn resolve_in_roots(
    vault_root: &Path,
    trusted_roots: &[TrustedRootSpec],
    absolute: &str,
) -> Result<(PathBuf, bool), String> {
    let candidate = Path::new(absolute);
    if !candidate.is_absolute() {
        // 非绝对路径仍按 vault 相对路径处理
        let resolved = resolve_in_vault(vault_root, absolute)?;
        return Ok((resolved, true));
    }
    let vault_canon = canonical_or_join(vault_root);
    let target = canonical_or_join(candidate);
    if target == vault_canon || target.starts_with(&vault_canon) {
        return Ok((candidate.to_path_buf(), true));
    }
    for root in trusted_roots {
        if !root.writable {
            continue;
        }
        let root_canon = canonical_or_join(&root.path);
        if target == root_canon || target.starts_with(&root_canon) {
            return Ok((candidate.to_path_buf(), false));
        }
    }
    Err("path outside vault and writable trusted roots".into())
}

/// 在 vault 或可写可信根内写入文本。返回 (是否 vault 内, 是否新建, 字节数)。
///
/// 调用方须据「是否 vault 内」决定是否触发索引：外部可信根写入**不索引**。
pub fn write_text_in_roots(
    vault_root: &Path,
    trusted_roots: &[TrustedRootSpec],
    absolute: &str,
    content: &str,
) -> Result<(bool, bool, usize), String> {
    let bytes = content.as_bytes();
    if bytes.len() as u64 > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let (path, in_vault) = resolve_in_roots(vault_root, trusted_roots, absolute)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    let created = !path.is_file();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    fs::write(&path, bytes).map_err(|e| e.to_string())?;
    Ok((in_vault, created, bytes.len()))
}

fn parse_relative_parts(relative: &str) -> Result<Vec<String>, String> {
    let trimmed = relative.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Err("invalid path".into());
    }
    reject_rooted_or_prefixed(Path::new(trimmed))?;
    let mut parts = Vec::new();
    for raw in trimmed.replace('\\', "/").split('/') {
        if raw.is_empty() || raw == "." {
            continue;
        }
        if raw == ".." || raw.contains(':') {
            return Err("invalid path".into());
        }
        parts.push(raw.to_string());
    }
    if parts.is_empty() {
        return Err("invalid path".into());
    }
    Ok(parts)
}

/// 解析一个允许新建的路径（不要求目标已存在），逐级校验不逃逸工作区。
pub fn resolve_for_create(vault_root: &Path, relative: &str) -> Result<PathBuf, String> {
    let parts = parse_relative_parts(relative)?;
    let root_canon = vault_root
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    let mut cursor = vault_root.to_path_buf();
    for (i, part) in parts.iter().enumerate() {
        let next = cursor.join(part);
        let is_last = i + 1 == parts.len();
        if next.exists() {
            if is_last && next.is_dir() {
                return Err("is a directory".into());
            }
            if !is_last && !next.is_dir() {
                return Err("not a directory".into());
            }
            let canon = next.canonicalize().map_err(|_| "not found".to_string())?;
            if !canon.starts_with(&root_canon) {
                return Err("path escapes vault".into());
            }
        }
        cursor = next;
    }
    if cursor.exists() {
        let canon = cursor.canonicalize().map_err(|_| "not found".to_string())?;
        if !canon.starts_with(&root_canon) {
            return Err("path escapes vault".into());
        }
    }
    Ok(cursor)
}

/// 写入文本，必要时创建父目录；返回新建标记与字节数。
pub fn write_text_create(
    vault_root: &Path,
    relative: &str,
    content: &str,
) -> Result<WorkspaceWriteResult, String> {
    let bytes = content.as_bytes();
    if bytes.len() as u64 > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let path = resolve_for_create(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    let created = !path.is_file();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    fs::write(&path, bytes).map_err(|e| e.to_string())?;
    Ok(WorkspaceWriteResult {
        path: to_unix_rel(Path::new(relative.trim().trim_start_matches('/'))),
        created,
        bytes: bytes.len(),
    })
}

/// 创建新文件并写入；目标已存在则报错，不覆盖。必要时创建父目录。
pub fn create_text_file(
    vault_root: &Path,
    relative: &str,
    content: &str,
) -> Result<WorkspaceWriteResult, String> {
    let path = resolve_for_create(vault_root, relative)?;
    if path.exists() {
        return Err("exists".into());
    }
    write_text_create(vault_root, relative, content)
}

/// 新建目录（父目录一并创建），返回规范化后的相对路径（REQ-131）。
///
/// 目标已存在时报 `exists`，不覆盖；路径逃出工作区由 `resolve_for_create` 拒绝。
pub fn create_directory(vault_root: &Path, relative: &str) -> Result<String, String> {
    // `resolve_for_create` 对「最后一段已是目录」报的是 `is a directory`；
    // 对新建目录的调用方，这就是「已存在」，统一成 `exists` 便于前端提示。
    let path = match resolve_for_create(vault_root, relative) {
        Ok(path) => path,
        Err(err) if err == "is a directory" => return Err("exists".into()),
        Err(err) => return Err(err),
    };
    if path.exists() {
        return Err("exists".into());
    }
    fs::create_dir_all(&path).map_err(|e| e.to_string())?;
    Ok(to_unix_rel(Path::new(
        relative.trim().trim_start_matches('/'),
    )))
}

fn to_unix_rel(path: &Path) -> String {
    path.iter()
        .map(|c| c.to_string_lossy().into_owned())
        .collect::<Vec<_>>()
        .join("/")
}

fn modified_millis(meta: &fs::Metadata) -> Option<i64> {
    meta.modified().ok().and_then(|t| {
        t.duration_since(SystemTime::UNIX_EPOCH)
            .ok()
            .map(|d| d.as_millis() as i64)
    })
}

/// Git 忽略判定：复用 libgit2，使 .gitignore、.git/info/exclude 与全局 excludes
/// 的语义与 `git check-ignore` 一致；不在仓库内或路径超出工作树时一律视为未忽略。
struct GitIgnoreContext {
    repo: git2::Repository,
    workdir: PathBuf,
}

impl GitIgnoreContext {
    fn discover(path: &Path) -> Option<Self> {
        let root = path.canonicalize().ok()?;
        let repo = git2::Repository::discover(&root).ok()?;
        let workdir = repo.workdir()?.canonicalize().ok()?;
        Some(Self { repo, workdir })
    }

    fn is_ignored(&self, absolute: &Path) -> bool {
        let relative = match absolute.strip_prefix(&self.workdir) {
            Ok(relative) => relative.to_path_buf(),
            Err(_) => match absolute.canonicalize() {
                Ok(canonical) => match canonical.strip_prefix(&self.workdir) {
                    Ok(relative) => relative.to_path_buf(),
                    Err(_) => return false,
                },
                Err(_) => return false,
            },
        };
        self.repo.is_path_ignored(relative).unwrap_or(false)
    }
}

/// 列出目录项，目录在前，名称大小写不敏感排序。
pub fn list_dir(vault_root: &Path, relative: Option<&str>) -> Result<Vec<WorkspaceEntry>, String> {
    let dir = if is_root_ref(relative) {
        resolve_in_vault(vault_root, ".")?
    } else {
        resolve_in_vault(vault_root, relative.unwrap_or(""))?
    };
    if !dir.is_dir() {
        return Err("not found".into());
    }
    let prefix = if is_root_ref(relative) {
        PathBuf::new()
    } else {
        PathBuf::from(relative.unwrap().replace('\\', "/").trim_matches('/'))
    };
    let mut entries = Vec::new();
    let ignore = GitIgnoreContext::discover(&dir);
    for item in fs::read_dir(&dir).map_err(|e| e.to_string())? {
        let item = item.map_err(|e| e.to_string())?;
        let name = item.file_name().to_string_lossy().into_owned();
        let meta = item.metadata().map_err(|e| e.to_string())?;
        let kind = if meta.is_dir() { "dir" } else { "file" };
        let rel = if prefix.as_os_str().is_empty() {
            name.clone()
        } else {
            format!("{}/{}", to_unix_rel(&prefix), name)
        };
        let ignored = ignore
            .as_ref()
            .is_some_and(|ctx| ctx.is_ignored(&item.path()));
        entries.push(WorkspaceEntry {
            name,
            relative_path: rel,
            kind: kind.into(),
            size: if meta.is_file() { meta.len() } else { 0 },
            modified: modified_millis(&meta),
            ignored,
        });
    }
    entries.sort_by(|a, b| {
        let dir_cmp = (a.kind != "dir").cmp(&(b.kind != "dir"));
        if dir_cmp != std::cmp::Ordering::Equal {
            return dir_cmp;
        }
        a.name.to_lowercase().cmp(&b.name.to_lowercase())
    });
    Ok(entries)
}

/// 按相对路径片段查找文件，独立于正文索引与文件类型。不跟随符号链接。
pub fn search_file_names(
    vault_root: &Path,
    query: &str,
    limit: usize,
) -> Result<Vec<WorkspaceEntry>, String> {
    let query = query.trim().replace('\\', "/").to_lowercase();
    if query.is_empty() || limit == 0 {
        return Ok(Vec::new());
    }
    let root = vault_root.canonicalize().map_err(|e| e.to_string())?;
    let mut hits = Vec::new();
    let walker = walkdir::WalkDir::new(&root)
        .follow_links(false)
        .sort_by_file_name()
        .into_iter()
        .filter_entry(|entry| entry.depth() == 0 || entry.file_name() != ".git");
    for entry in walker {
        let entry = match entry {
            Ok(entry) => entry,
            Err(error) if error.depth() == 0 => return Err(error.to_string()),
            Err(_) => continue,
        };
        if !entry.file_type().is_file() {
            continue;
        }
        let relative_path = to_unix_rel(
            entry
                .path()
                .strip_prefix(&root)
                .map_err(|e| e.to_string())?,
        );
        if !relative_path.to_lowercase().contains(&query) {
            continue;
        }
        // 与目录浏览和后续读取复用同一工作区边界。
        let Ok(absolute) = resolve_in_vault(&root, &relative_path) else {
            continue;
        };
        let Ok(meta) = fs::metadata(absolute) else {
            continue;
        };
        hits.push(WorkspaceEntry {
            name: entry.file_name().to_string_lossy().into_owned(),
            relative_path,
            kind: "file".into(),
            size: meta.len(),
            modified: modified_millis(&meta),
            // 名称搜索结果不参与忽略标记（文件树之外不弱化显示）。
            ignored: false,
        });
        if hits.len() >= limit {
            break;
        }
    }
    Ok(hits)
}

/// 读取安全 UTF-8 文本，拒绝目录、超过 2MB 和非 UTF-8。
pub fn read_text(vault_root: &Path, relative: &str) -> Result<String, String> {
    let path = resolve_in_vault(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    if !path.is_file() {
        return Err("not a file".into());
    }
    let meta = fs::metadata(&path).map_err(|_| "not found".to_string())?;
    if meta.len() > MAX_TEXT_BYTES {
        return Err("too large".into());
    }
    let bytes = fs::read(&path).map_err(|e| e.to_string())?;
    String::from_utf8(bytes).map_err(|_| "not utf-8".to_string())
}

/// 覆盖已有文本文件，不创建新文件。
pub fn write_text(vault_root: &Path, relative: &str, content: &str) -> Result<(), String> {
    let path = resolve_in_vault(vault_root, relative)?;
    if path.is_dir() {
        return Err("is a directory".into());
    }
    if !path.is_file() {
        return Err("not a file".into());
    }
    fs::write(&path, content).map_err(|e| e.to_string())
}

// ── 条目操作（重命名 / 删除 / 复制 / 移动，REQ-96）─────────────────
//
// 边界与读写一致：目标必须落在工作区根内（`resolve_in_vault` 的 canonical
// 前缀校验），工作区根本身既不能被重命名也不能被删除。所有入口都先经
// `parse_relative_parts` 拒绝空路径、绝对路径与 `..` 逃逸。

/// 递归复制时的条目数上限：防止一次误操作把巨型目录（如 node_modules）
/// 复制到工作区里长时间阻塞 Host。超限中止，且不静默跳过。
const COPY_ENTRY_BUDGET: usize = 20_000;

/// 校验单个条目名（单段，不含路径分隔符，不是 `.` / `..`）。
fn validate_entry_name(name: &str) -> Result<String, String> {
    let trimmed = name.trim();
    if trimmed.is_empty() || trimmed == "." || trimmed == ".." {
        return Err("invalid name".into());
    }
    if trimmed.contains('/') || trimmed.contains('\\') || trimmed.contains(':') {
        return Err("invalid name".into());
    }
    Ok(trimmed.to_string())
}

/// 规范化「目录引用」：空串与 `.` 都表示工作区根。
fn normalize_dir_ref(dir: &str) -> Result<String, String> {
    let trimmed = dir.trim();
    if trimmed.is_empty() || trimmed == "." {
        return Ok(String::new());
    }
    Ok(parse_relative_parts(trimmed)?.join("/"))
}

/// 解析目录引用为绝对路径（空串 = 工作区根）。
fn resolve_dir_ref(vault_root: &Path, dir_rel: &str) -> Result<PathBuf, String> {
    if dir_rel.is_empty() {
        return resolve_in_vault(vault_root, ".");
    }
    resolve_in_vault(vault_root, dir_rel)
}

fn join_relative(dir_rel: &str, name: &str) -> String {
    if dir_rel.is_empty() {
        name.to_string()
    } else {
        format!("{dir_rel}/{name}")
    }
}

/// 拒绝把目录复制/移动到它自己内部（用 canonical 路径比较，符号链接不绕过）。
fn guard_not_inside_self(source: &Path, dir_abs: &Path) -> Result<(), String> {
    if !source.is_dir() {
        return Ok(());
    }
    let source_canon = source
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    let dir_canon = dir_abs
        .canonicalize()
        .map_err(|_| "not found".to_string())?;
    if dir_canon == source_canon || dir_canon.starts_with(&source_canon) {
        return Err("cannot move into itself".into());
    }
    Ok(())
}

fn copy_path(source: &Path, dest: &Path, budget: &mut usize) -> Result<(), String> {
    if *budget == 0 {
        return Err("too many entries".into());
    }
    *budget -= 1;
    let meta = fs::symlink_metadata(source).map_err(|e| e.to_string())?;
    let file_type = meta.file_type();
    if file_type.is_symlink() {
        // 符号链接一律跳过：既避免复制出环，也避免把工作区外的目标带进来。
        return Ok(());
    }
    if file_type.is_dir() {
        fs::create_dir_all(dest).map_err(|e| e.to_string())?;
        for entry in fs::read_dir(source).map_err(|e| e.to_string())? {
            let entry = entry.map_err(|e| e.to_string())?;
            copy_path(&entry.path(), &dest.join(entry.file_name()), budget)?;
        }
        return Ok(());
    }
    fs::copy(source, dest).map_err(|e| e.to_string())?;
    Ok(())
}

/// 同目录内重命名文件或目录，返回规范化后的新相对路径。
pub fn rename_entry(vault_root: &Path, relative: &str, new_name: &str) -> Result<String, String> {
    let name = validate_entry_name(new_name)?;
    let parts = parse_relative_parts(relative)?;
    let source = resolve_in_vault(vault_root, relative)?;
    let parent = if parts.len() > 1 {
        parts[..parts.len() - 1].join("/")
    } else {
        String::new()
    };
    let target_rel = join_relative(&parent, &name);
    let target = resolve_dir_ref(vault_root, &parent)?.join(&name);
    if target == source {
        return Ok(target_rel);
    }
    if fs::symlink_metadata(&target).is_ok() {
        return Err("exists".into());
    }
    fs::rename(&source, &target).map_err(|e| e.to_string())?;
    Ok(target_rel)
}

/// 删除文件或目录（目录递归删除）。工作区根不可删除。
pub fn delete_entry(vault_root: &Path, relative: &str) -> Result<(), String> {
    parse_relative_parts(relative)?;
    let target = resolve_in_vault(vault_root, relative)?;
    let meta = fs::symlink_metadata(&target).map_err(|_| "not found".to_string())?;
    if meta.file_type().is_dir() {
        fs::remove_dir_all(&target).map_err(|e| e.to_string())
    } else {
        fs::remove_file(&target).map_err(|e| e.to_string())
    }
}

/// 目标目录内取一个不冲突的条目名：冲突时按 `name 2.ext` 递增，绝不覆盖既有条目。
fn unique_entry_name(dir_abs: &Path, name: &str) -> String {
    if fs::symlink_metadata(dir_abs.join(name)).is_err() {
        return name.to_string();
    }
    let (stem, ext) = match name.rfind('.') {
        Some(index) if index > 0 => (&name[..index], &name[index..]),
        _ => (name, ""),
    };
    for n in 2..=999 {
        let candidate = format!("{stem} {n}{ext}");
        if fs::symlink_metadata(dir_abs.join(&candidate)).is_err() {
            return candidate;
        }
    }
    let stamp = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    format!("{stem} {stamp}{ext}")
}

/// 把工作区外部的文件/目录（如从 Finder 复制的条目）复制进目标目录（REQ-131）。
///
/// - 目标目录必须在工作区内（`resolve_dir_ref` 校验），根目录用空串；
/// - 同名时自动改用 `name 2.ext`，不覆盖任何既有条目；
/// - 源只接受普通文件或目录：符号链接等其它类型直接拒绝；
/// - 目录递归复制受 `COPY_ENTRY_BUDGET` 约束，且拒绝把目录复制进自身内部。
pub fn import_external_entry(
    vault_root: &Path,
    source: &Path,
    target_dir: &str,
) -> Result<String, String> {
    let name = source
        .file_name()
        .map(|value| value.to_string_lossy().into_owned())
        .filter(|value| !value.trim().is_empty())
        .ok_or_else(|| "invalid source".to_string())?;
    let meta = fs::symlink_metadata(source).map_err(|_| "not found".to_string())?;
    let file_type = meta.file_type();
    if !file_type.is_file() && !file_type.is_dir() {
        return Err("unsupported source".into());
    }
    let dir_rel = normalize_dir_ref(target_dir)?;
    let dir_abs = resolve_dir_ref(vault_root, &dir_rel)?;
    if !dir_abs.is_dir() {
        return Err("not a directory".into());
    }
    guard_not_inside_self(source, &dir_abs)?;
    let target_name = unique_entry_name(&dir_abs, &name);
    let mut budget = COPY_ENTRY_BUDGET;
    copy_path(source, &dir_abs.join(&target_name), &mut budget)?;
    Ok(join_relative(&dir_rel, &target_name))
}

/// 复制条目到目标目录（目录递归复制，跳过符号链接），返回新相对路径。
pub fn copy_entry(vault_root: &Path, relative: &str, target_dir: &str) -> Result<String, String> {
    let parts = parse_relative_parts(relative)?;
    let name = parts.last().cloned().unwrap_or_default();
    let source = resolve_in_vault(vault_root, relative)?;
    let dir_rel = normalize_dir_ref(target_dir)?;
    let dir_abs = resolve_dir_ref(vault_root, &dir_rel)?;
    if !dir_abs.is_dir() {
        return Err("not a directory".into());
    }
    guard_not_inside_self(&source, &dir_abs)?;
    let dest = dir_abs.join(&name);
    if fs::symlink_metadata(&dest).is_ok() {
        return Err("exists".into());
    }
    let mut budget = COPY_ENTRY_BUDGET;
    copy_path(&source, &dest, &mut budget)?;
    Ok(join_relative(&dir_rel, &name))
}

/// 移动条目到目标目录，返回新相对路径。目标在源目录内部时拒绝。
pub fn move_entry(vault_root: &Path, relative: &str, target_dir: &str) -> Result<String, String> {
    let parts = parse_relative_parts(relative)?;
    let name = parts.last().cloned().unwrap_or_default();
    let source = resolve_in_vault(vault_root, relative)?;
    let dir_rel = normalize_dir_ref(target_dir)?;
    let dir_abs = resolve_dir_ref(vault_root, &dir_rel)?;
    if !dir_abs.is_dir() {
        return Err("not a directory".into());
    }
    guard_not_inside_self(&source, &dir_abs)?;
    let dest = dir_abs.join(&name);
    if dest == source {
        return Ok(join_relative(&dir_rel, &name));
    }
    if fs::symlink_metadata(&dest).is_ok() {
        return Err("exists".into());
    }
    fs::rename(&source, &dest).map_err(|e| e.to_string())?;
    Ok(join_relative(&dir_rel, &name))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn temp_vault(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("trilobite-wsfs-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn resolve_rejects_parent_and_absolute() {
        let vault = temp_vault("resolve");
        assert_eq!(resolve_in_vault(&vault, "..").unwrap_err(), "invalid path");
        assert_eq!(
            resolve_in_vault(&vault, "a/../b").unwrap_err(),
            "invalid path"
        );
        assert_eq!(
            resolve_in_vault(&vault, "/etc/passwd").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn resolve_accepts_nested_relative() {
        let vault = temp_vault("ok");
        fs::create_dir_all(vault.join("docs")).unwrap();
        fs::write(vault.join("docs/hi.md"), "hi").unwrap();
        let resolved = resolve_in_vault(&vault, "docs/hi.md").unwrap();
        assert_eq!(resolved, vault.join("docs/hi.md"));
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn list_sorts_dirs_first_case_insensitive() {
        let vault = temp_vault("list");
        fs::create_dir_all(vault.join("Zebra")).unwrap();
        fs::write(vault.join("alpha.md"), "a").unwrap();
        fs::write(vault.join("Beta.md"), "b").unwrap();
        let entries = list_dir(&vault, None).unwrap();
        let names: Vec<_> = entries.iter().map(|e| e.name.as_str()).collect();
        assert_eq!(names, vec!["Zebra", "alpha.md", "Beta.md"]);
        assert_eq!(entries[0].kind, "dir");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn list_marks_git_ignored_entries() {
        let vault = temp_vault("ignored");
        git2::Repository::init(&vault).unwrap();
        fs::write(vault.join(".gitignore"), "dist/\nsecret.log\n").unwrap();
        fs::create_dir_all(vault.join("dist")).unwrap();
        fs::write(vault.join("dist/bundle.js"), "x").unwrap();
        fs::write(vault.join("secret.log"), "x").unwrap();
        fs::write(vault.join("keep.md"), "x").unwrap();

        let entries = list_dir(&vault, None).unwrap();
        let ignored = |name: &str| {
            entries
                .iter()
                .find(|entry| entry.name == name)
                .unwrap()
                .ignored
        };
        assert!(ignored("dist"));
        assert!(ignored("secret.log"));
        assert!(!ignored("keep.md"));
        assert!(!ignored(".gitignore"));

        // 已忽略目录的子项也继承忽略标记。
        let nested = list_dir(&vault, Some("dist")).unwrap();
        assert!(nested.iter().all(|entry| entry.ignored));
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn list_without_git_repo_marks_nothing_ignored() {
        let vault = temp_vault("no-repo");
        fs::write(vault.join(".gitignore"), "dist/\n").unwrap();
        fs::create_dir_all(vault.join("dist")).unwrap();
        let entries = list_dir(&vault, None).unwrap();
        assert!(entries.iter().all(|entry| !entry.ignored));
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn read_rejects_too_large_and_non_utf8() {
        let vault = temp_vault("read");
        fs::write(vault.join("ok.md"), "hello").unwrap();
        assert_eq!(read_text(&vault, "ok.md").unwrap(), "hello");

        let mut big = fs::File::create(vault.join("big.md")).unwrap();
        big.write_all(&vec![b'x'; (MAX_TEXT_BYTES as usize) + 1])
            .unwrap();
        assert_eq!(read_text(&vault, "big.md").unwrap_err(), "too large");

        fs::write(vault.join("bin.md"), [0xff, 0xfe, 0xfd]).unwrap();
        assert_eq!(read_text(&vault, "bin.md").unwrap_err(), "not utf-8");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_does_not_create_or_overwrite_dir() {
        let vault = temp_vault("write");
        fs::create_dir_all(vault.join("folder")).unwrap();
        assert_eq!(
            write_text(&vault, "missing.md", "x").unwrap_err(),
            "not found"
        );
        assert_eq!(
            write_text(&vault, "folder", "x").unwrap_err(),
            "is a directory"
        );
        fs::write(vault.join("exist.md"), "old").unwrap();
        write_text(&vault, "exist.md", "new").unwrap();
        assert_eq!(fs::read_to_string(vault.join("exist.md")).unwrap(), "new");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn resolve_for_create_rejects_parent_and_absolute() {
        let vault = temp_vault("create-resolve");
        assert_eq!(resolve_for_create(&vault, "..").unwrap_err(), "invalid path");
        assert_eq!(
            resolve_for_create(&vault, "a/../b.txt").unwrap_err(),
            "invalid path"
        );
        assert_eq!(
            resolve_for_create(&vault, "/etc/passwd").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    /// Windows 上 `/etc/passwd` 有根但没有盘符：`is_absolute()` 判 false，
    /// 旧实现会把它静默解析成 `<vault>/etc/passwd`。这里覆盖根目录分量、
    /// 盘符相对（`C:foo`）与 UNC/设备前缀三类形态。
    #[test]
    fn rejects_rooted_and_prefixed_paths() {
        let vault = temp_vault("rooted");
        for bad in [
            "/etc/passwd",
            "/",
            "C:foo",
            r"\\?\C:\Windows\win.ini",
            r"\\server\share\x.txt",
        ] {
            assert_eq!(
                resolve_in_vault(&vault, bad).unwrap_err(),
                "invalid path",
                "resolve_in_vault 应拒绝 {bad}"
            );
            assert_eq!(
                resolve_for_create(&vault, bad).unwrap_err(),
                "invalid path",
                "resolve_for_create 应拒绝 {bad}"
            );
        }
        // 普通相对路径不受新契约影响。
        fs::write(vault.join("ok.md"), "x").unwrap();
        assert!(resolve_in_vault(&vault, "ok.md").is_ok());
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_text_create_makes_parents_and_reports_created() {
        let vault = temp_vault("create-write");
        let out = write_text_create(&vault, "a/b/c.txt", "hello").unwrap();
        assert_eq!(out.path, "a/b/c.txt");
        assert!(out.created);
        assert_eq!(out.bytes, 5);
        assert_eq!(fs::read_to_string(vault.join("a/b/c.txt")).unwrap(), "hello");
        let again = write_text_create(&vault, "a/b/c.txt", "world").unwrap();
        assert!(!again.created);
        assert_eq!(fs::read_to_string(vault.join("a/b/c.txt")).unwrap(), "world");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_text_create_rejects_dir_and_too_large() {
        let vault = temp_vault("create-err");
        fs::create_dir_all(vault.join("folder")).unwrap();
        assert_eq!(
            write_text_create(&vault, "folder", "x").unwrap_err(),
            "is a directory"
        );
        fs::write(vault.join("blocker"), "f").unwrap();
        assert_eq!(
            write_text_create(&vault, "blocker/x.txt", "x").unwrap_err(),
            "not a directory"
        );
        let big = "x".repeat((MAX_TEXT_BYTES as usize) + 1);
        assert_eq!(
            write_text_create(&vault, "big.txt", &big).unwrap_err(),
            "too large"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn write_workspace_file_still_does_not_create() {
        let vault = temp_vault("ui-write");
        assert_eq!(
            write_text(&vault, "missing.md", "x").unwrap_err(),
            "not found"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn create_text_file_refuses_to_overwrite_existing() {
        let vault = temp_vault("create-only");
        let first = create_text_file(&vault, "inbox/note.md", "one").unwrap();
        assert_eq!(first.path, "inbox/note.md");
        assert!(first.created);
        assert_eq!(
            create_text_file(&vault, "inbox/note.md", "two").unwrap_err(),
            "exists"
        );
        assert_eq!(fs::read_to_string(vault.join("inbox/note.md")).unwrap(), "one");
        assert_eq!(
            create_text_file(&vault, "inbox", "x").unwrap_err(),
            "is a directory"
        );
        fs::remove_dir_all(&vault).ok();
    }

    /// 绝对路径判定要与 `write_text_in_roots` 的 canonicalize 结果同形态：Windows 下
    /// `canonicalize` 返回 `\\?\` 扩展长度路径，用未规范化的临时短路径做前缀比较会不等。
    fn temp_canonical_root(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("trilobite-roots-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir.canonicalize().unwrap()
    }

    #[test]
    fn resolve_in_roots_rejects_paths_outside_every_writable_root() {
        let vault = temp_canonical_root("reject-vault");
        let outside = temp_canonical_root("reject-outside");
        let target = outside.join("secret.md");

        assert_eq!(
            resolve_in_roots(&vault, &[], target.to_str().unwrap()).unwrap_err(),
            "path outside vault and writable trusted roots"
        );

        // 只读可信根不放行写入（REQ-26/27）。
        let readonly = vec![TrustedRootSpec {
            path: outside.clone(),
            writable: false,
        }];
        assert_eq!(
            resolve_in_roots(&vault, &readonly, target.to_str().unwrap()).unwrap_err(),
            "path outside vault and writable trusted roots"
        );

        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&outside).ok();
    }

    #[test]
    fn resolve_in_roots_allows_writable_root_and_flags_vault_membership() {
        let vault = temp_canonical_root("allow-vault");
        let root = temp_canonical_root("allow-root");
        let specs = vec![TrustedRootSpec {
            path: root.clone(),
            writable: true,
        }];

        // 可写信根内：放行，且**不是** vault 内路径（调用方据此决定不索引）。
        let external = root.join("models/readme.md");
        let (resolved, in_vault) =
            resolve_in_roots(&vault, &specs, external.to_str().unwrap()).unwrap();
        assert_eq!(resolved, external);
        assert!(!in_vault);

        // vault 内：放行且标记为 vault 内（需要索引）。
        let inside = vault.join("notes/a.md");
        let (resolved, in_vault) =
            resolve_in_roots(&vault, &specs, inside.to_str().unwrap()).unwrap();
        assert_eq!(resolved, inside);
        assert!(in_vault);

        // 相对路径仍按 vault 解析（resolve_in_vault 要求目标已存在）。
        let notes = vault.join("notes");
        fs::create_dir_all(&notes).unwrap();
        fs::write(notes.join("a.md"), "hi").unwrap();
        let (_, in_vault) = resolve_in_roots(&vault, &specs, "notes/a.md").unwrap();
        assert!(in_vault);

        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn write_text_in_roots_writes_external_root_and_denies_the_rest() {
        let vault = temp_canonical_root("write-vault");
        let root = temp_canonical_root("write-root");
        let specs = vec![TrustedRootSpec {
            path: root.clone(),
            writable: true,
        }];
        let target = root.join("models/deep/note.md");

        let (in_vault, created, bytes) =
            write_text_in_roots(&vault, &specs, target.to_str().unwrap(), "hello").unwrap();
        assert!(!in_vault);
        assert!(created);
        assert_eq!(bytes, 5);
        assert_eq!(fs::read_to_string(&target).unwrap(), "hello");

        // 二次写入是覆盖，不再报新建。
        let (_, created, _) =
            write_text_in_roots(&vault, &specs, target.to_str().unwrap(), "hello2").unwrap();
        assert!(!created);

        // 任何可信根之外：拒绝，且不落盘。
        let outside = temp_canonical_root("write-outside");
        let denied = outside.join("nope.md");
        assert_eq!(
            write_text_in_roots(&vault, &specs, denied.to_str().unwrap(), "x").unwrap_err(),
            "path outside vault and writable trusted roots"
        );
        assert!(!denied.exists());

        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&root).ok();
        fs::remove_dir_all(&outside).ok();
    }

    fn temp_entry_vault(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("trilobite-entry-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn rename_entry_renames_within_directory_and_rejects_bad_names() {
        let vault = temp_entry_vault("rename");
        fs::create_dir_all(vault.join("docs")).unwrap();
        fs::write(vault.join("docs/a.md"), "hi").unwrap();

        assert_eq!(
            rename_entry(&vault, "docs/a.md", "b.md").unwrap(),
            "docs/b.md"
        );
        assert!(vault.join("docs/b.md").is_file());
        assert!(!vault.join("docs/a.md").exists());

        assert_eq!(
            rename_entry(&vault, "docs/b.md", "  ").unwrap_err(),
            "invalid name"
        );
        assert_eq!(
            rename_entry(&vault, "docs/b.md", "../x").unwrap_err(),
            "invalid name"
        );
        assert_eq!(
            rename_entry(&vault, "docs/b.md", "a/b").unwrap_err(),
            "invalid name"
        );
        fs::write(vault.join("docs/c.md"), "c").unwrap();
        assert_eq!(
            rename_entry(&vault, "docs/b.md", "c.md").unwrap_err(),
            "exists"
        );

        // 工作区根既不能重命名，也不能被 `..` 逃逸
        assert_eq!(rename_entry(&vault, "", "x").unwrap_err(), "invalid path");
        assert_eq!(
            rename_entry(&vault, "../x", "y").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn delete_entry_removes_files_and_dirs_but_not_the_root() {
        let vault = temp_entry_vault("delete");
        fs::create_dir_all(vault.join("keep/inner")).unwrap();
        fs::write(vault.join("keep/inner/a.md"), "a").unwrap();
        fs::write(vault.join("top.md"), "t").unwrap();

        delete_entry(&vault, "top.md").unwrap();
        assert!(!vault.join("top.md").exists());

        delete_entry(&vault, "keep").unwrap();
        assert!(!vault.join("keep").exists());

        assert_eq!(delete_entry(&vault, "").unwrap_err(), "invalid path");
        assert_eq!(delete_entry(&vault, "..").unwrap_err(), "invalid path");
        assert!(vault.exists());
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn copy_entry_copies_a_tree_and_refuses_existing_targets() {
        let vault = temp_entry_vault("copy");
        fs::create_dir_all(vault.join("src/deep")).unwrap();
        fs::write(vault.join("src/deep/a.md"), "a").unwrap();
        fs::create_dir_all(vault.join("dst")).unwrap();

        assert_eq!(copy_entry(&vault, "src", "dst").unwrap(), "dst/src");
        assert!(vault.join("dst/src/deep/a.md").is_file());
        assert!(vault.join("src/deep/a.md").is_file());

        assert_eq!(copy_entry(&vault, "src", "dst").unwrap_err(), "exists");
        assert_eq!(
            copy_entry(&vault, "src", "src/deep").unwrap_err(),
            "cannot move into itself"
        );
        assert_eq!(copy_entry(&vault, "src", "nope").unwrap_err(), "not found");
        assert_eq!(copy_entry(&vault, "", "dst").unwrap_err(), "invalid path");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn move_entry_moves_and_refuses_into_itself() {
        let vault = temp_entry_vault("move");
        fs::create_dir_all(vault.join("src/inner")).unwrap();
        fs::write(vault.join("src/inner/a.md"), "a").unwrap();
        fs::create_dir_all(vault.join("dst")).unwrap();

        assert_eq!(
            move_entry(&vault, "src/inner/a.md", "dst").unwrap(),
            "dst/a.md"
        );
        assert!(vault.join("dst/a.md").is_file());
        assert!(!vault.join("src/inner/a.md").exists());

        assert_eq!(
            move_entry(&vault, "src", "src/inner").unwrap_err(),
            "cannot move into itself"
        );
        assert_eq!(move_entry(&vault, "src", "dst").unwrap(), "dst/src");
        // 移动到同一父目录是幂等 no-op，不报错
        assert_eq!(move_entry(&vault, "dst/src", "dst").unwrap(), "dst/src");
        // 目标重名被拒
        fs::write(vault.join("dst/b.md"), "b").unwrap();
        fs::write(vault.join("b.md"), "b2").unwrap();
        assert_eq!(move_entry(&vault, "b.md", "dst").unwrap_err(), "exists");
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn filename_search_finds_binary_nested_and_literal_names_without_an_index() {
        let vault = temp_entry_vault("filename-search");
        fs::create_dir_all(vault.join("财务账目发票/四月")).unwrap();
        fs::create_dir_all(vault.join(".git")).unwrap();
        fs::write(vault.join("财务账目发票/四月/发货单3.xlsx"), [0xff, 0x00]).unwrap();
        fs::write(vault.join("20260411131741(1).PDF"), [0xff, 0x00]).unwrap();
        fs::write(vault.join(".git/发货单.xlsx"), "internal").unwrap();
        let hits = search_file_names(&vault, " 发货单 ", 30).unwrap();
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].relative_path, "财务账目发票/四月/发货单3.xlsx");
        assert_eq!(hits[0].name, "发货单3.xlsx");
        assert_eq!(
            search_file_names(&vault, "四月\\发货", 30).unwrap().len(),
            1
        );
        assert_eq!(search_file_names(&vault, "(1).pdf", 30).unwrap().len(), 1);
        assert!(search_file_names(&vault, "internal", 30)
            .unwrap()
            .is_empty());
        assert!(search_file_names(&vault, "", 30).unwrap().is_empty());
        assert!(search_file_names(&vault, "发货", 0).unwrap().is_empty());
        assert_eq!(search_file_names(&vault, ".", 1).unwrap().len(), 1);
        fs::remove_dir_all(&vault).ok();
    }

    #[cfg(unix)]
    #[test]
    fn filename_search_does_not_follow_external_links_or_directory_cycles() {
        let vault = temp_entry_vault("filename-links");
        let outside = temp_entry_vault("filename-outside");
        fs::write(outside.join("private.pdf"), "private").unwrap();
        std::os::unix::fs::symlink(&outside, vault.join("outside")).unwrap();
        std::os::unix::fs::symlink(outside.join("private.pdf"), vault.join("private.pdf")).unwrap();
        std::os::unix::fs::symlink(&vault, vault.join("loop")).unwrap();
        assert!(search_file_names(&vault, "private", 30).unwrap().is_empty());
        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&outside).ok();
    }
}


/// REQ-131：新建文件 / 文件夹 与外部粘贴的 capability 级测试。
#[cfg(test)]
mod create_and_paste_tests {
    use super::*;

    fn temp_vault(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "trilobite-wsfs-create-{name}-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn creates_nested_directory_and_rejects_existing() {
        let vault = temp_vault("mkdir");
        assert_eq!(create_directory(&vault, "docs/new").unwrap(), "docs/new");
        assert!(vault.join("docs/new").is_dir());
        assert_eq!(
            create_directory(&vault, "docs/new").unwrap_err(),
            "exists"
        );
        assert_eq!(
            create_directory(&vault, "../escape").unwrap_err(),
            "invalid path"
        );
        fs::remove_dir_all(&vault).ok();
    }

    #[test]
    fn imports_external_file_into_target_dir() {
        let vault = temp_vault("import-file");
        let outside = temp_vault("import-source");
        fs::create_dir_all(vault.join("docs")).unwrap();
        fs::write(outside.join("note.md"), "hello").unwrap();

        let created =
            import_external_entry(&vault, &outside.join("note.md"), "docs").unwrap();

        assert_eq!(created, "docs/note.md");
        assert_eq!(
            fs::read_to_string(vault.join("docs/note.md")).unwrap(),
            "hello"
        );
        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&outside).ok();
    }

    #[test]
    fn import_renames_on_conflict_instead_of_overwriting() {
        let vault = temp_vault("import-conflict");
        let outside = temp_vault("import-conflict-source");
        fs::write(vault.join("note.md"), "mine").unwrap();
        fs::write(outside.join("note.md"), "theirs").unwrap();

        let created = import_external_entry(&vault, &outside.join("note.md"), "").unwrap();

        assert_eq!(created, "note 2.md");
        assert_eq!(fs::read_to_string(vault.join("note.md")).unwrap(), "mine");
        assert_eq!(
            fs::read_to_string(vault.join("note 2.md")).unwrap(),
            "theirs"
        );
        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&outside).ok();
    }

    #[test]
    fn imports_external_directory_recursively() {
        let vault = temp_vault("import-dir");
        let outside = temp_vault("import-dir-source");
        fs::create_dir_all(outside.join("assets/img")).unwrap();
        fs::write(outside.join("assets/img/a.txt"), "a").unwrap();

        let created = import_external_entry(&vault, &outside.join("assets"), "").unwrap();

        assert_eq!(created, "assets");
        assert_eq!(
            fs::read_to_string(vault.join("assets/img/a.txt")).unwrap(),
            "a"
        );
        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&outside).ok();
    }

    #[test]
    fn import_rejects_directory_into_itself() {
        let vault = temp_vault("import-self");
        fs::create_dir_all(vault.join("outer/inner")).unwrap();
        let err = import_external_entry(&vault, &vault.join("outer"), "outer/inner").unwrap_err();
        assert_eq!(err, "cannot move into itself");
        fs::remove_dir_all(&vault).ok();
    }

    #[cfg(unix)]
    #[test]
    fn import_rejects_symlink_source() {
        let vault = temp_vault("import-link");
        let outside = temp_vault("import-link-source");
        fs::write(outside.join("real.md"), "x").unwrap();
        std::os::unix::fs::symlink(outside.join("real.md"), vault.join("link.md")).unwrap();

        let err = import_external_entry(&vault, &vault.join("link.md"), "").unwrap_err();

        assert_eq!(err, "unsupported source");
        fs::remove_dir_all(&vault).ok();
        fs::remove_dir_all(&outside).ok();
    }
}
