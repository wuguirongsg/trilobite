//! 保守的本机硬件探测与受信模型推荐。
//!
//! 读取失败必须返回 `None`，而不是猜测 GPU/VRAM 或内存数值。模型元数据来自
//! 已签名 manifest，推荐结果仅供选择模型，最终安装仍由受信 downloader 执行。

use std::path::Path;

use serde::Serialize;

use crate::runtime_manifest::RuntimeArtifact;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum AccelerationBackend {
    Cpu,
    Metal,
    Cuda,
    Vulkan,
}

#[derive(Debug, Clone, Serialize)]
pub struct AccelerationStatus {
    pub backend: AccelerationBackend,
    /// true 表示可直接确认；false 表示当前未发现；None 表示无法可靠探测。
    pub available: Option<bool>,
    pub vram_bytes: Option<u64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct HardwareProfile {
    pub os: String,
    pub architecture: String,
    pub total_memory_bytes: Option<u64>,
    pub available_memory_bytes: Option<u64>,
    pub available_disk_bytes: Option<u64>,
    pub accelerators: Vec<AccelerationStatus>,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RecommendationLevel {
    Recommended,
    MinimumOnly,
    NotRecommended,
    Unknown,
}

#[derive(Debug, Clone, Serialize)]
pub struct ModelRecommendation {
    pub artifact_id: String,
    pub display_name: String,
    pub capability: crate::runtime_manifest::LocalModelCapability,
    pub level: RecommendationLevel,
    pub reasons: Vec<String>,
    pub required_disk_bytes: u64,
    pub min_free_memory_bytes: u64,
    pub recommended_free_memory_bytes: u64,
}

pub fn probe_hardware(install_root: &Path) -> HardwareProfile {
    let (total_memory_bytes, available_memory_bytes) = host_memory();
    HardwareProfile {
        os: std::env::consts::OS.to_string(),
        architecture: std::env::consts::ARCH.to_string(),
        total_memory_bytes,
        available_memory_bytes,
        available_disk_bytes: host_available_disk(install_root),
        accelerators: accelerator_status(),
    }
}

pub fn recommend_model(
    artifact: &RuntimeArtifact,
    profile: &HardwareProfile,
) -> Option<ModelRecommendation> {
    let model = artifact.model.as_ref()?;
    let required_disk_bytes = artifact.size_bytes.saturating_mul(12) / 10;
    let mut reasons = Vec::new();
    let mut level = RecommendationLevel::Recommended;

    match profile.available_memory_bytes {
        Some(available) if available < model.min_free_memory_bytes => {
            level = RecommendationLevel::NotRecommended;
            reasons.push("可用内存低于模型最低要求".to_string());
        }
        Some(available) if available < model.recommended_free_memory_bytes => {
            level = RecommendationLevel::MinimumOnly;
            reasons.push("可用内存仅满足最低要求，可能运行缓慢或需要缩短上下文".to_string());
        }
        Some(_) => {}
        None => {
            // macOS 不提供稳定的“可用 RAM”单一字段；仍用物理内存给出保守的
            // 配置推荐，同时明确提醒用户在启动前留出内存。
            match profile.total_memory_bytes {
                Some(total) if total < model.min_free_memory_bytes => {
                    level = RecommendationLevel::NotRecommended;
                    reasons.push("物理内存低于模型最低要求".to_string());
                }
                Some(total) if total < model.recommended_free_memory_bytes => {
                    level = RecommendationLevel::MinimumOnly;
                    reasons.push("物理内存仅满足最低要求，运行前请关闭大型应用".to_string());
                }
                Some(_) => reasons.push("设备内存配置满足推荐预算；运行前请预留内存".to_string()),
                None => {
                    level = RecommendationLevel::Unknown;
                    reasons.push("无法可靠读取可用内存".to_string());
                }
            }
        }
    }

    match profile.available_disk_bytes {
        Some(available) if available < required_disk_bytes => {
            level = RecommendationLevel::NotRecommended;
            reasons.push("可用磁盘空间不足以容纳下载临时文件和最终模型".to_string());
        }
        Some(_) => {}
        None if level == RecommendationLevel::Recommended => {
            level = RecommendationLevel::Unknown;
            reasons.push("无法可靠读取安装目录可用磁盘空间".to_string());
        }
        None => reasons.push("无法可靠读取安装目录可用磁盘空间".to_string()),
    }

    if reasons.is_empty() {
        reasons.push("可用内存和磁盘空间满足推荐预算".to_string());
    }
    Some(ModelRecommendation {
        artifact_id: artifact.id.clone(),
        display_name: model.display_name.clone(),
        capability: model.capability.clone(),
        level,
        reasons,
        required_disk_bytes,
        min_free_memory_bytes: model.min_free_memory_bytes,
        recommended_free_memory_bytes: model.recommended_free_memory_bytes,
    })
}

/// 目标上下文：Trilobite 的系统提示 + 工具结果经常到几万 token
/// （实测绑定项目的一轮对话 87,978 token），8K 窗口会让对话直接 400。
const TARGET_CONTEXT_TOKENS: u32 = 32_768;
/// 可用内存只满足最低要求时仍给 16K——工具轮次在 8K 里跑不动。
const FALLBACK_CONTEXT_TOKENS: u32 = 16_384;
/// 连最低内存要求都不满足时才退回 8K，避免直接把机器拖死。
const CONSERVATIVE_CONTEXT_TOKENS: u32 = 8_192;

/// 在已签名的模型预算内选择启动上下文。
///
/// 默认按 [`TARGET_CONTEXT_TOKENS`] 启动（受模型自身窗口上限约束）；内存仅达
/// 最低要求时退到 16K，低于最低要求才退到 8K。窗口太小会让带工具结果的
/// 对话在 prompt 阶段就被 llama-server 拒绝，这比多占一点 KV cache 更糟。
pub fn recommended_context_tokens(
    artifact: &RuntimeArtifact,
    profile: &HardwareProfile,
) -> Option<u32> {
    let model = artifact.model.as_ref()?;
    let memory = profile.available_memory_bytes.or(profile.total_memory_bytes)?;
    let mut context = model
        .default_context_tokens
        .max(TARGET_CONTEXT_TOKENS)
        .min(model.max_context_tokens);
    if memory < model.recommended_free_memory_bytes {
        context = context.min(FALLBACK_CONTEXT_TOKENS);
    }
    if memory < model.min_free_memory_bytes {
        context = context.min(CONSERVATIVE_CONTEXT_TOKENS);
    }
    Some(context.max(1_024))
}

fn accelerator_status() -> Vec<AccelerationStatus> {
    let mut accelerators = vec![AccelerationStatus {
        backend: AccelerationBackend::Cpu,
        available: Some(true),
        vram_bytes: None,
    }];
    #[cfg(target_os = "macos")]
    accelerators.push(AccelerationStatus {
        backend: AccelerationBackend::Metal,
        available: None,
        vram_bytes: None,
    });
    #[cfg(not(target_os = "macos"))]
    accelerators.push(AccelerationStatus {
        backend: AccelerationBackend::Vulkan,
        available: None,
        vram_bytes: None,
    });
    accelerators
}

#[cfg(target_os = "linux")]
fn host_memory() -> (Option<u64>, Option<u64>) {
    let page_size = unsafe { libc::sysconf(libc::_SC_PAGESIZE) };
    let total_pages = unsafe { libc::sysconf(libc::_SC_PHYS_PAGES) };
    let available_pages = unsafe { libc::sysconf(libc::_SC_AVPHYS_PAGES) };
    if page_size <= 0 || total_pages <= 0 || available_pages < 0 {
        return (None, None);
    }
    (
        u64::try_from(page_size).ok().and_then(|size| {
            u64::try_from(total_pages)
                .ok()
                .and_then(|pages| size.checked_mul(pages))
        }),
        u64::try_from(page_size).ok().and_then(|size| {
            u64::try_from(available_pages)
                .ok()
                .and_then(|pages| size.checked_mul(pages))
        }),
    )
}

#[cfg(all(unix, not(target_os = "linux")))]
fn host_memory() -> (Option<u64>, Option<u64>) {
    let page_size = unsafe { libc::sysconf(libc::_SC_PAGESIZE) };
    let total_pages = unsafe { libc::sysconf(libc::_SC_PHYS_PAGES) };
    let total = u64::try_from(page_size).ok().and_then(|size| {
        u64::try_from(total_pages)
            .ok()
            .and_then(|pages| size.checked_mul(pages))
    });
    // macOS/BSD 的可用内存语义包含 compressed/cache，不能用一个不可靠字段伪装成可用 RAM。
    (total, None)
}

#[cfg(target_os = "windows")]
fn host_memory() -> (Option<u64>, Option<u64>) {
    use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};

    let mut status: MEMORYSTATUSEX = unsafe { std::mem::zeroed() };
    status.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
    // SAFETY: dwLength 按结构体实际大小填好，接口只写这一块调用方提供的缓冲区。
    if unsafe { GlobalMemoryStatusEx(&mut status) } == 0 {
        return (None, None);
    }
    (Some(status.ullTotalPhys), Some(status.ullAvailPhys))
}

#[cfg(not(any(unix, target_os = "windows")))]
fn host_memory() -> (Option<u64>, Option<u64>) {
    (None, None)
}

#[cfg(unix)]
fn host_available_disk(path: &Path) -> Option<u64> {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;

    let path = CString::new(path.as_os_str().as_bytes()).ok()?;
    let mut stat: libc::statvfs = unsafe { std::mem::zeroed() };
    if unsafe { libc::statvfs(path.as_ptr(), &mut stat) } != 0 {
        return None;
    }
    u64::try_from(stat.f_bavail).ok().and_then(|blocks| {
        u64::try_from(stat.f_frsize)
            .ok()
            .and_then(|size| blocks.checked_mul(size))
    })
}

#[cfg(target_os = "windows")]
fn host_available_disk(path: &Path) -> Option<u64> {
    use std::os::windows::ffi::OsStrExt;

    use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;

    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(std::iter::once(0)).collect();
    let mut available: u64 = 0;
    // SAFETY: 路径以 NUL 结尾；只传一个可写输出指针，其余为 null。
    let ok = unsafe {
        GetDiskFreeSpaceExW(
            wide.as_ptr(),
            &mut available,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
        )
    };
    if ok == 0 {
        None
    } else {
        Some(available)
    }
}

#[cfg(not(any(unix, target_os = "windows")))]
fn host_available_disk(_: &Path) -> Option<u64> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime_manifest::{
        ArtifactKind, ArtifactSource, ArtifactSourceProvider, LocalModelCapability,
        LocalModelMetadata,
    };

    const GIB: u64 = 1024 * 1024 * 1024;

    fn model() -> RuntimeArtifact {
        RuntimeArtifact {
            id: "demo-4b-q4".to_string(),
            kind: ArtifactKind::Model,
            target: "any".to_string(),
            version: "r1".to_string(),
            size_bytes: 4 * GIB,
            sha256: "a".repeat(64),
            license_url: "https://example.test/license".to_string(),
            license_acceptance_required: false,
            sources: vec![ArtifactSource {
                provider: ArtifactSourceProvider::HuggingFace,
                url: "https://example.test/demo.gguf".to_string(),
            }],
            model: Some(LocalModelMetadata {
                display_name: "Demo 4B Q4".to_string(),
                parameter_count_billions: 4,
                min_free_memory_bytes: 6 * GIB,
                recommended_free_memory_bytes: 8 * GIB,
                max_context_tokens: 8192,
                default_context_tokens: 8192,
                capability: LocalModelCapability::Light,
            }),
            archive: None,
        }
    }

    #[test]
    fn rejects_model_when_memory_or_disk_is_insufficient() {
        let profile = HardwareProfile {
            os: "macos".to_string(),
            architecture: "aarch64".to_string(),
            total_memory_bytes: Some(8 * GIB),
            available_memory_bytes: Some(5 * GIB),
            available_disk_bytes: Some(4 * GIB),
            accelerators: vec![],
        };
        let recommendation = recommend_model(&model(), &profile).expect("model recommendation");
        assert_eq!(recommendation.level, RecommendationLevel::NotRecommended);
        assert_eq!(recommendation.required_disk_bytes, 4 * GIB * 12 / 10);
    }
}


/// Windows 硬件探测必须给出真实数值；失败只允许返回 None，不能凭猜测填数。
#[cfg(all(test, target_os = "windows"))]
mod windows_hardware_tests {
    use super::*;

    #[test]
    fn reports_real_memory_and_disk() {
        let (total, available) = host_memory();
        let total = total.expect("GlobalMemoryStatusEx 应返回总物理内存");
        let available = available.expect("GlobalMemoryStatusEx 应返回可用物理内存");
        assert!(total >= 1024 * 1024 * 1024, "总内存异常：{total}");
        assert!(available <= total, "可用内存 {available} 大于总内存 {total}");

        let disk = host_available_disk(Path::new(".")).expect("GetDiskFreeSpaceExW 应返回可用空间");
        assert!(disk > 0, "可用磁盘为 0，查询实际失败");
    }
}
