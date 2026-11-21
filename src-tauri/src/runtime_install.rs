//! 平台相关的受信运行时激活。
//!
//! 下载器只负责将已校验字节原子写入最终路径；本模块随后为可执行 runtime
//! 设置平台所需权限。绝不处理 UI 传来的路径，也不改变用户自管的程序。

use std::collections::{HashMap, HashSet};
use std::io;
use std::path::{Path, PathBuf};

use crate::runtime_download::sha256_matches;
use crate::runtime_manifest::{
    load_cached_release_manifest, ArtifactKind, RuntimeArchiveFormat, RuntimeArtifact,
};

pub fn current_target() -> &'static str {
    match (std::env::consts::OS, std::env::consts::ARCH) {
        ("macos", "aarch64") => "darwin-arm64",
        ("macos", "x86_64") => "darwin-x64",
        ("windows", "x86_64") => "windows-x64",
        ("windows", "aarch64") => "windows-arm64",
        ("linux", "x86_64") => "linux-x64",
        ("linux", "aarch64") => "linux-arm64",
        _ => "unsupported",
    }
}

pub fn managed_artifact_path(
    app_data_dir: &Path,
    artifact: &RuntimeArtifact,
    source_url: &str,
) -> Result<std::path::PathBuf, String> {
    let url =
        reqwest::Url::parse(source_url).map_err(|_| "artifact source URL 非法".to_string())?;
    let file_name = url
        .path_segments()
        .and_then(|segments| segments.last())
        .filter(|name| !name.is_empty())
        .ok_or_else(|| format!("artifact {} 下载源缺少文件名", artifact.id))?;
    if !file_name
        .bytes()
        .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
    {
        return Err(format!("artifact {} 下载源文件名不安全", artifact.id));
    }
    Ok(app_data_dir
        .join("runtime")
        .join("artifacts")
        .join(&artifact.id)
        .join(&artifact.version)
        .join(file_name))
}

/// 在启动受管 sidecar 前再次校验已安装文件，避免 release 回退到 PATH 或执行
/// 未完成/被替换的文件。
pub async fn resolve_installed_executable(
    app_data_dir: &Path,
    kind: ArtifactKind,
) -> Result<std::path::PathBuf, String> {
    let manifest = load_cached_release_manifest(app_data_dir)?;
    let artifact = manifest
        .artifacts
        .iter()
        .find(|artifact| {
            artifact.kind == kind
                && (artifact.target == "any" || artifact.target == current_target())
        })
        .ok_or_else(|| {
            format!(
                "当前平台 {} 没有已发布的 {:?} artifact",
                current_target(),
                kind
            )
        })?;
    let (_, path) = resolve_installed_artifact(app_data_dir, &artifact.id).await?;
    runtime_executable_path(artifact, &path)
}

/// 返回 Playwright 浏览器目录，而不是可执行文件本身。该目录必须包含
/// Playwright 下载时的 `chromium-<revision>` 布局，才能由
/// PLAYWRIGHT_BROWSERS_PATH 正确发现浏览器。
pub async fn resolve_installed_browser_dir(app_data_dir: &Path) -> Result<PathBuf, String> {
    let (artifact, path) = resolve_installed_artifact_by_kind(app_data_dir, ArtifactKind::Chromium).await?;
    runtime_executable_path(&artifact, &path)?;
    Ok(archive_install_dir(&path))
}

/// 解析已安装的受管 Node；未安装、未验签或此构建无公钥时返回 `None`，
/// 由调用方回退到系统 `node`。受管 Node 只在 UI 进化构建时需要。
pub async fn resolve_managed_node(app_data_dir: &Path) -> Option<PathBuf> {
    resolve_installed_executable(app_data_dir, ArtifactKind::Node)
        .await
        .ok()
}

/// 返回受管 UI 工具链解压后的根目录（其下含 `node_modules`）。未安装时返回错误。
pub async fn resolve_installed_ui_toolchain(app_data_dir: &Path) -> Result<PathBuf, String> {
    let (artifact, path) =
        resolve_installed_artifact_by_kind(app_data_dir, ArtifactKind::UiToolchain).await?;
    let archive = artifact
        .archive
        .as_ref()
        .ok_or_else(|| format!("UI 工具链 artifact {} 缺少 archive 声明", artifact.id))?;
    let entrypoint = runtime_executable_path(&artifact, &path)?;
    if !entrypoint.is_file() {
        return Err(format!(
            "受管 UI 工具链缺少 entrypoint {}: {}",
            archive.entrypoint,
            entrypoint.display()
        ));
    }
    Ok(archive_install_dir(&path))
}

async fn resolve_installed_artifact_by_kind(
    app_data_dir: &Path,
    kind: ArtifactKind,
) -> Result<(RuntimeArtifact, PathBuf), String> {
    let manifest = load_cached_release_manifest(app_data_dir)?;
    let artifact = manifest
        .artifacts
        .iter()
        .find(|artifact| {
            artifact.kind == kind
                && (artifact.target == "any" || artifact.target == current_target())
        })
        .ok_or_else(|| {
            format!(
                "当前平台 {} 没有已发布的 {:?} artifact",
                current_target(),
                kind
            )
        })?;
    resolve_installed_artifact(app_data_dir, &artifact.id).await
}

/// 只返回已通过当前签名 manifest 复核的 artifact。模型不再要求 SHA-256（不是
/// 可执行文件），可执行运行时仍是“清单 + 哈希 + 可执行位”三重复核。调用方永远
/// 不能用 UI 传入的磁盘路径启动模型或 runtime。
pub async fn resolve_installed_artifact(
    app_data_dir: &Path,
    artifact_id: &str,
) -> Result<(RuntimeArtifact, PathBuf), String> {
    let manifest = load_cached_release_manifest(app_data_dir)?;
    let artifact = manifest
        .artifacts
        .iter()
        .find(|artifact| artifact.id == artifact_id)
        .cloned()
        .ok_or_else(|| format!("受信运行时清单中不存在 artifact {artifact_id}"))?;
    if artifact.target != "any" && artifact.target != current_target() {
        return Err(format!(
            "artifact {} 的目标 {} 不支持当前平台 {}",
            artifact.id,
            artifact.target,
            current_target()
        ));
    }
    let source = artifact
        .sources
        .first()
        .ok_or_else(|| format!("artifact {} 没有受信下载源", artifact.id))?;
    let path = managed_artifact_path(app_data_dir, &artifact, &source.url)?;
    let digest_ok = if artifact.requires_digest() {
        sha256_matches(&path, &artifact.sha256).await?
    } else {
        true
    };
    if !digest_ok || !is_runtime_artifact_ready(&artifact, &path) {
        return Err(format!("受管 artifact {} 未安装或校验失败", artifact.id));
    }
    Ok((artifact, path))
}

/// 解析可启动的本地模型：先查签名运行时清单，再回退到用户自添加的模型注册表。
pub async fn resolve_installed_model(
    app_data_dir: &Path,
    model_id: &str,
) -> Result<(RuntimeArtifact, PathBuf), String> {
    if let Ok((artifact, path)) = resolve_installed_artifact(app_data_dir, model_id).await {
        if artifact.kind == ArtifactKind::Model {
            return Ok((artifact, path));
        }
    }
    let model = crate::user_models::find(app_data_dir, model_id)?
        .ok_or_else(|| format!("受信运行时清单和用户模型里都不存在 {model_id}"))?;
    let path = crate::user_models::model_path(app_data_dir, &model);
    if !path.is_file() {
        return Err(format!("模型 {model_id} 尚未下载完成"));
    }
    Ok((crate::user_models::to_artifact(&model), path))
}

/// 让已安装的 artifact 变为可使用状态。
pub fn prepare_runtime_artifact(artifact: &RuntimeArtifact, path: &Path) -> Result<(), String> {
    let executable = if let Some(archive) = &artifact.archive {
        unpack_runtime_archive(artifact, archive.format.clone(), &archive.entrypoint, path)?
    } else {
        path.to_path_buf()
    };
    if requires_executable(artifact) {
        prepare_executable(artifact, &executable)?;
    }
    Ok(())
}

fn prepare_executable(artifact: &RuntimeArtifact, path: &Path) -> Result<(), String> {
    ensure_expected_executable_name(artifact, path)?;

    #[cfg(unix)]
    set_executable_permission(path)?;
    #[cfg(target_os = "macos")]
    remove_macos_quarantine(path)?;

    Ok(())
}

/// 安装状态不能把“文件存在”误报为可运行。
pub fn is_runtime_artifact_ready(artifact: &RuntimeArtifact, path: &Path) -> bool {
    if !path.is_file() {
        return path.is_file();
    }
    if !requires_executable(artifact) {
        return true;
    }
    let Ok(executable) = runtime_executable_path(artifact, path) else {
        return false;
    };
    if ensure_expected_executable_name(artifact, &executable).is_err() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        return std::fs::metadata(executable)
            .map(|metadata| metadata.permissions().mode() & 0o111 != 0)
            .unwrap_or(false);
    }
    #[cfg(not(unix))]
    true
}

/// 根据受信 manifest 声明，把 runtime artifact 定位到实际可执行入口。
/// 对归档制品，`path` 是下载的 archive，不能直接交给 Command::new。
pub(crate) fn runtime_executable_path(
    artifact: &RuntimeArtifact,
    path: &Path,
) -> Result<PathBuf, String> {
    match &artifact.archive {
        Some(archive) => Ok(archive_install_dir(path).join(&archive.entrypoint)),
        None => Ok(path.to_path_buf()),
    }
}

fn archive_install_dir(archive_path: &Path) -> PathBuf {
    archive_path.with_file_name("unpacked")
}

fn unpack_runtime_archive(
    artifact: &RuntimeArtifact,
    format: RuntimeArchiveFormat,
    entrypoint: &str,
    archive_path: &Path,
) -> Result<PathBuf, String> {
    let destination = archive_install_dir(archive_path);
    let parent = destination
        .parent()
        .ok_or("runtime archive 缺少父目录".to_string())?;
    let staging = parent.join(format!(".unpacked-{}", uuid::Uuid::new_v4()));
    std::fs::create_dir(&staging)
        .map_err(|error| format!("创建 runtime 解压临时目录失败: {error}"))?;
    let result = extract_archive_safely(archive_path, format, &staging).and_then(|()| {
        let executable = staging.join(entrypoint);
        if !executable.is_file() {
            return Err(format!(
                "artifact {} archive 未包含声明的 entrypoint",
                artifact.id
            ));
        }
        if destination.exists() {
            std::fs::remove_dir_all(&destination)
                .map_err(|error| format!("替换旧 runtime 解压目录失败: {error}"))?;
        }
        std::fs::rename(&staging, &destination)
            .map_err(|error| format!("原子激活 runtime 解压目录失败: {error}"))?;
        Ok(destination.join(entrypoint))
    });
    if result.is_err() {
        let _ = std::fs::remove_dir_all(&staging);
    }
    result
}

fn extract_archive_safely(
    archive_path: &Path,
    format: RuntimeArchiveFormat,
    destination: &Path,
) -> Result<(), String> {
    match format {
        RuntimeArchiveFormat::Zip => extract_zip_safely(archive_path, destination),
        RuntimeArchiveFormat::TarGz => extract_tar_gz_safely(archive_path, destination),
    }
}

fn extract_zip_safely(archive_path: &Path, destination: &Path) -> Result<(), String> {
    let file = std::fs::File::open(archive_path)
        .map_err(|error| format!("打开 runtime archive 失败: {error}"))?;
    let mut archive = zip::ZipArchive::new(file)
        .map_err(|error| format!("读取 runtime zip archive 失败: {error}"))?;
    for index in 0..archive.len() {
        let mut entry = archive
            .by_index(index)
            .map_err(|error| format!("读取 runtime zip 条目失败: {error}"))?;
        let relative = entry
            .enclosed_name()
            .ok_or("runtime zip 包含路径穿越条目".to_string())?
            .to_path_buf();
        if entry
            .unix_mode()
            .map(|mode| mode & 0o170000 == 0o120000)
            .unwrap_or(false)
        {
            return Err("runtime zip 不允许符号链接条目".to_string());
        }
        let output = destination.join(&relative);
        if entry.is_dir() {
            std::fs::create_dir_all(&output)
                .map_err(|error| format!("创建 runtime 解压目录失败: {error}"))?;
            continue;
        }
        let parent = output
            .parent()
            .ok_or("runtime zip 条目缺少父目录".to_string())?;
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("创建 runtime 解压目录失败: {error}"))?;
        let mut target = std::fs::File::create(&output)
            .map_err(|error| format!("写入 runtime 解压文件失败: {error}"))?;
        io::copy(&mut entry, &mut target)
            .map_err(|error| format!("解压 runtime 条目失败: {error}"))?;
    }
    Ok(())
}

fn extract_tar_gz_safely(archive_path: &Path, destination: &Path) -> Result<(), String> {
    let file = std::fs::File::open(archive_path)
        .map_err(|error| format!("打开 runtime archive 失败: {error}"))?;
    let decoder = flate2::read::GzDecoder::new(file);
    let mut archive = tar::Archive::new(decoder);
    let entries = archive
        .entries()
        .map_err(|error| format!("读取 runtime tar.gz archive 失败: {error}"))?;
    let mut declared_paths = HashSet::new();
    let mut pending_symlinks = Vec::new();
    for entry in entries {
        let mut entry = entry.map_err(|error| format!("读取 runtime tar 条目失败: {error}"))?;
        let relative = entry
            .path()
            .map_err(|error| format!("读取 runtime tar 路径失败: {error}"))?
            .into_owned();
        if !safe_archive_path(&relative) {
            return Err("runtime tar 包含路径穿越条目".to_string());
        }
        declared_paths.insert(relative.clone());
        let output = destination.join(&relative);
        let entry_type = entry.header().entry_type();
        if entry_type.is_dir() {
            std::fs::create_dir_all(&output)
                .map_err(|error| format!("创建 runtime 解压目录失败: {error}"))?;
        } else if entry_type.is_file() {
            let parent = output
                .parent()
                .ok_or("runtime tar 条目缺少父目录".to_string())?;
            std::fs::create_dir_all(parent)
                .map_err(|error| format!("创建 runtime 解压目录失败: {error}"))?;
            let mut target = std::fs::File::create(&output)
                .map_err(|error| format!("写入 runtime 解压文件失败: {error}"))?;
            io::copy(&mut entry, &mut target)
                .map_err(|error| format!("解压 runtime 条目失败: {error}"))?;
        } else if entry_type.is_symlink() {
            let target = entry
                .link_name()
                .map_err(|error| format!("读取 runtime tar 符号链接目标失败: {error}"))?
                .ok_or("runtime tar 符号链接缺少目标".to_string())?
                .into_owned();
            if !safe_archive_path(&target) {
                return Err("runtime tar 符号链接目标不安全".to_string());
            }
            pending_symlinks.push((relative, target));
        } else {
            return Err("runtime tar 不允许链接或特殊文件条目".to_string());
        }
    }
    let symlink_targets: HashMap<_, _> = pending_symlinks.iter().cloned().collect();
    for (relative, target) in pending_symlinks {
        let resolved_target = resolve_internal_symlink_target(&relative, &target, &symlink_targets)?;
        if !safe_archive_path(&resolved_target) || !declared_paths.contains(&resolved_target) {
            return Err("runtime tar 符号链接目标不在归档内".to_string());
        }
        let output = destination.join(&relative);
        let output_parent = output
            .parent()
            .ok_or("runtime tar 符号链接缺少父目录".to_string())?;
        std::fs::create_dir_all(output_parent)
            .map_err(|error| format!("创建 runtime 解压目录失败: {error}"))?;
        create_safe_symlink(&target, &output)?;
    }
    Ok(())
}

/// 安全地解析归档内的相对链接链。macOS `.app` 经常采用
/// `Versions/Current -> 149.x` 再由其他链接指向 `Versions/Current/...` 的布局。
/// 只允许解析到归档中声明过的路径，并在外层限制循环次数，避免链接环。
fn resolve_internal_symlink_target(
    link_path: &Path,
    target: &Path,
    symlinks: &HashMap<PathBuf, PathBuf>,
) -> Result<PathBuf, String> {
    let parent = link_path.parent().unwrap_or_else(|| Path::new(""));
    let mut candidate = parent.join(target);
    for _ in 0..32 {
        if !safe_archive_path(&candidate) {
            return Err("runtime tar 符号链接目标不安全".to_string());
        }
        let components: Vec<_> = candidate
            .components()
            .filter_map(|component| match component {
                std::path::Component::Normal(value) => Some(value.to_owned()),
                _ => None,
            })
            .collect();
        let mut prefix = PathBuf::new();
        let mut replacement = None;
        for (index, component) in components.iter().enumerate() {
            prefix.push(component);
            if let Some(link_target) = symlinks.get(&prefix) {
                let mut next = prefix
                    .parent()
                    .unwrap_or_else(|| Path::new(""))
                    .join(link_target);
                for suffix in &components[index + 1..] {
                    next.push(suffix);
                }
                replacement = Some(next);
                break;
            }
        }
        match replacement {
            Some(next) => candidate = next,
            None => return Ok(candidate),
        }
    }
    Err("runtime tar 符号链接存在循环".to_string())
}

fn create_safe_symlink(target: &Path, output: &Path) -> Result<(), String> {
    #[cfg(unix)]
    std::os::unix::fs::symlink(target, output)
        .map_err(|error| format!("创建 runtime tar 符号链接失败: {error}"))?;
    #[cfg(windows)]
    std::os::windows::fs::symlink_file(target, output)
        .map_err(|error| format!("创建 runtime tar 符号链接失败: {error}"))?;
    Ok(())
}

fn safe_archive_path(path: &Path) -> bool {
    !path.as_os_str().is_empty()
        && path
            .components()
            .all(|component| matches!(component, std::path::Component::Normal(_)))
}

fn requires_executable(artifact: &RuntimeArtifact) -> bool {
    matches!(
        artifact.kind,
        ArtifactKind::Sidecar
            | ArtifactKind::LlamaCpp
            | ArtifactKind::Chromium
            | ArtifactKind::Node
    )
}

fn ensure_expected_executable_name(artifact: &RuntimeArtifact, path: &Path) -> Result<(), String> {
    let extension = path.extension().and_then(|extension| extension.to_str());
    #[cfg(windows)]
    if extension != Some("exe") {
        return Err(format!(
            "Windows artifact {} 必须是 .exe 可执行文件",
            artifact.id
        ));
    }
    #[cfg(not(windows))]
    if extension == Some("exe") {
        return Err(format!(
            "artifact {} 的 target 不是 Windows，不能安装 .exe 文件",
            artifact.id
        ));
    }
    #[cfg(not(windows))]
    if matches!(extension, Some("zip" | "tar" | "gz" | "xz" | "bz2")) {
        return Err(format!(
            "artifact {} 是归档文件；当前 manifest 尚未声明受信 entrypoint，拒绝将归档直接设为可执行文件",
            artifact.id
        ));
    }
    Ok(())
}

#[cfg(unix)]
fn set_executable_permission(path: &Path) -> Result<(), String> {
    use std::os::unix::fs::PermissionsExt;

    let metadata = std::fs::metadata(path)
        .map_err(|error| format!("读取运行时可执行文件权限失败: {error}"))?;
    let mode = metadata.permissions().mode();
    if mode & 0o111 == 0 {
        let mut permissions = metadata.permissions();
        permissions.set_mode(mode | 0o700);
        std::fs::set_permissions(path, permissions)
            .map_err(|error| format!("设置运行时可执行权限失败: {error}"))?;
    }
    Ok(())
}

/// Finder/浏览器可能对下载文件附加 quarantine。我们只处理 app data 下、哈希已
/// 验证的运行时文件；没有该属性时 `xattr` 返回非零，应视为成功。
#[cfg(target_os = "macos")]
fn remove_macos_quarantine(path: &Path) -> Result<(), String> {
    let output = std::process::Command::new("xattr")
        .args(["-d", "com.apple.quarantine"])
        .arg(path)
        .output()
        .map_err(|error| format!("调用 xattr 处理运行时 quarantine 失败: {error}"))?;
    if output.status.success() {
        return Ok(());
    }
    let stderr = String::from_utf8_lossy(&output.stderr);
    if stderr.contains("No such xattr") {
        return Ok(());
    }
    Err(format!("移除运行时 quarantine 失败: {}", stderr.trim()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime_manifest::{ArtifactSource, ArtifactSourceProvider};
    use std::io::Write;

    fn executable_artifact() -> RuntimeArtifact {
        RuntimeArtifact {
            id: "sidecar-darwin-arm64".to_string(),
            kind: ArtifactKind::Sidecar,
            target: "darwin-arm64".to_string(),
            version: "1.0.0".to_string(),
            size_bytes: 1,
            sha256: "0".repeat(64),
            license_url: "https://example.test/license".to_string(),
            license_acceptance_required: false,
            sources: vec![ArtifactSource {
                provider: ArtifactSourceProvider::Tlb,
                url: "https://example.test/tlb-agent-sidecar".to_string(),
            }],
            model: None,
            archive: None,
        }
    }

    #[cfg(unix)]
    #[test]
    fn prepares_only_managed_executable_files() {
        use std::os::unix::fs::PermissionsExt;

        let path =
            std::env::temp_dir().join(format!("tlb-runtime-install-{}", uuid::Uuid::new_v4()));
        std::fs::write(&path, b"runtime").expect("fixture");
        let mut permissions = std::fs::metadata(&path).expect("metadata").permissions();
        permissions.set_mode(0o600);
        std::fs::set_permissions(&path, permissions).expect("remove execute bit");
        prepare_runtime_artifact(&executable_artifact(), &path).expect("prepare");
        assert!(is_runtime_artifact_ready(&executable_artifact(), &path));
        std::fs::remove_file(path).expect("cleanup");
    }

    #[test]
    fn unpacks_signed_entrypoint_to_managed_directory() {
        let root =
            std::env::temp_dir().join(format!("tlb-runtime-zip-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir(&root).expect("fixture directory");
        let archive_path = root.join("llama-server.zip");
        {
            let file = std::fs::File::create(&archive_path).expect("archive");
            let mut writer = zip::ZipWriter::new(file);
            writer
                .start_file("bin/llama-server", zip::write::SimpleFileOptions::default())
                .expect("entry");
            writer.write_all(b"runtime").expect("write entry");
            writer.finish().expect("finish archive");
        }
        let mut artifact = executable_artifact();
        artifact.kind = ArtifactKind::LlamaCpp;
        artifact.archive = Some(crate::runtime_manifest::RuntimeArchive {
            format: crate::runtime_manifest::RuntimeArchiveFormat::Zip,
            entrypoint: "bin/llama-server".to_string(),
        });
        prepare_runtime_artifact(&artifact, &archive_path).expect("safe unpack");
        assert!(is_runtime_artifact_ready(&artifact, &archive_path));
        std::fs::remove_dir_all(root).expect("cleanup");
    }

    #[test]
    fn unpacks_tar_gz_signed_entrypoint_to_managed_directory() {
        let root =
            std::env::temp_dir().join(format!("tlb-runtime-tar-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir(&root).expect("fixture directory");
        let archive_path = root.join("llama-server.tar.gz");
        {
            let file = std::fs::File::create(&archive_path).expect("archive");
            let encoder = flate2::write::GzEncoder::new(file, flate2::Compression::default());
            let mut writer = tar::Builder::new(encoder);
            let mut header = tar::Header::new_gnu();
            header.set_size(b"runtime".len() as u64);
            header.set_mode(0o755);
            header.set_cksum();
            writer
                .append_data(&mut header, "llama-b999/bin/llama-server", &b"runtime"[..])
                .expect("entry");
            let mut library_header = tar::Header::new_gnu();
            library_header.set_size(b"library".len() as u64);
            library_header.set_mode(0o644);
            library_header.set_cksum();
            writer
                .append_data(
                    &mut library_header,
                    "llama-b999/lib/libllama.0.dylib",
                    &b"library"[..],
                )
                .expect("library entry");
            let mut symlink_header = tar::Header::new_gnu();
            symlink_header.set_entry_type(tar::EntryType::Symlink);
            symlink_header.set_size(0);
            symlink_header
                .set_link_name("libllama.0.dylib")
                .expect("symlink target");
            symlink_header.set_cksum();
            writer
                .append_data(
                    &mut symlink_header,
                    "llama-b999/lib/libllama.dylib",
                    &[][..],
                )
                .expect("symlink entry");
            writer
                .into_inner()
                .expect("tar finish")
                .finish()
                .expect("gzip finish");
        }
        let mut artifact = executable_artifact();
        artifact.kind = ArtifactKind::LlamaCpp;
        artifact.archive = Some(crate::runtime_manifest::RuntimeArchive {
            format: crate::runtime_manifest::RuntimeArchiveFormat::TarGz,
            entrypoint: "llama-b999/bin/llama-server".to_string(),
        });
        prepare_runtime_artifact(&artifact, &archive_path).expect("safe unpack");
        assert!(is_runtime_artifact_ready(&artifact, &archive_path));
        #[cfg(unix)]
        assert!(
            std::fs::symlink_metadata(root.join("unpacked/llama-b999/lib/libllama.dylib"))
                .expect("symlink metadata")
                .file_type()
                .is_symlink()
        );
        std::fs::remove_dir_all(root).expect("cleanup");
    }

    #[test]
    fn prepares_managed_node_archive_entrypoint() {
        let root =
            std::env::temp_dir().join(format!("tlb-runtime-node-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir(&root).expect("fixture directory");
        let archive_path = root.join("node-darwin-arm64.tar.gz");
        {
            let file = std::fs::File::create(&archive_path).expect("archive");
            let encoder = flate2::write::GzEncoder::new(file, flate2::Compression::default());
            let mut writer = tar::Builder::new(encoder);
            let mut header = tar::Header::new_gnu();
            header.set_size(b"node".len() as u64);
            header.set_mode(0o755);
            header.set_cksum();
            writer
                .append_data(&mut header, "node-v20/bin/node", &b"node"[..])
                .expect("node entry");
            writer
                .into_inner()
                .expect("tar finish")
                .finish()
                .expect("gzip finish");
        }
        let mut artifact = executable_artifact();
        artifact.kind = ArtifactKind::Node;
        artifact.archive = Some(crate::runtime_manifest::RuntimeArchive {
            format: crate::runtime_manifest::RuntimeArchiveFormat::TarGz,
            entrypoint: "node-v20/bin/node".to_string(),
        });
        prepare_runtime_artifact(&artifact, &archive_path).expect("safe unpack");
        assert!(is_runtime_artifact_ready(&artifact, &archive_path));
        std::fs::remove_dir_all(root).expect("cleanup");
    }

    #[test]
    fn resolves_macos_style_nested_archive_symlink() {
        let mut symlinks = HashMap::new();
        symlinks.insert(
            PathBuf::from("Chromium.app/Contents/Frameworks/Chromium.framework/Versions/Current"),
            PathBuf::from("149.0.7827.55"),
        );
        let link = Path::new("Chromium.app/Contents/Frameworks/Chromium.framework/Chromium");
        let target = Path::new("Versions/Current/Chromium");
        assert_eq!(
            resolve_internal_symlink_target(link, target, &symlinks).expect("safe target"),
            PathBuf::from(
                "Chromium.app/Contents/Frameworks/Chromium.framework/Versions/149.0.7827.55/Chromium"
            )
        );
    }
}
