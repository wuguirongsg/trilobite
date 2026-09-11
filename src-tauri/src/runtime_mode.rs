use std::path::{Path, PathBuf};

use tauri::{Url, WebviewUrl};

pub const ENV_SOURCE_ROOT: &str = "TRILOBITE_SOURCE_ROOT";
pub const ENV_UI_URL: &str = "TRILOBITE_UI_URL";
pub const ENV_INSTANCE_ID: &str = "TRILOBITE_INSTANCE_ID";
/// 置位时 Host 把随包源码引导进 `<数据根>/self` 并以此为演进源码根。
pub const ENV_MANAGED_SOURCE: &str = "TRILOBITE_MANAGED_SOURCE";

#[derive(Clone, Debug)]
pub struct SourceRuntimeConfig {
    pub instance_id: String,
    /// 受信源码根；用于按代际解释 Python sidecar。UI 可改用自定义协议 dist。
    pub source_root: Option<PathBuf>,
    /// 可选的外部 Vite/HTTP UI origin（实验性开发模式）。
    pub ui_url: Option<Url>,
}

impl SourceRuntimeConfig {
    pub fn from_env() -> Result<Option<Self>, String> {
        let source_root_raw = non_empty_env(ENV_SOURCE_ROOT);
        let ui_url_raw = non_empty_env(ENV_UI_URL);
        if source_root_raw.is_none() && ui_url_raw.is_none() {
            return Ok(None);
        }
        if !source_runtime_supported() {
            return Err(
                "source runtime environment was supplied to a bundled-only host build".to_string(),
            );
        }

        let source_root = source_root_raw
            .map(|value| validate_source_root(Path::new(&value)))
            .transpose()?;
        let ui_url = ui_url_raw
            .map(|value| validate_ui_url(&value))
            .transpose()?;
        let instance_id = non_empty_env(ENV_INSTANCE_ID).unwrap_or_else(|| "source".to_string());
        validate_instance_id(&instance_id)?;

        Ok(Some(Self {
            instance_id,
            source_root,
            ui_url,
        }))
    }

    /// 可选的外部 UI WebView URL；未配置 `TRILOBITE_UI_URL` 时返回 None。
    pub fn webview_url(&self, relative_path: &str) -> Result<Option<WebviewUrl>, String> {
        let Some(base) = self.ui_url.as_ref() else {
            return Ok(None);
        };
        let url = if relative_path.is_empty() {
            base.clone()
        } else {
            base.join(relative_path)
                .map_err(|error| format!("invalid source UI path {relative_path}: {error}"))?
        };
        Ok(Some(WebviewUrl::External(url)))
    }

    pub fn sidecar_root(&self) -> Option<PathBuf> {
        self.source_root.as_ref().map(|root| root.join("sidecar"))
    }
}

pub fn source_sidecar_root(app_data_dir: &Path) -> Result<Option<PathBuf>, String> {
    Ok(effective_source_root(app_data_dir)?.map(|root| root.join("sidecar")))
}

/// 受管自身源码是否启用（由启动器显式置位；开发态不启用，继续用仓库源码）。
pub fn managed_source_enabled() -> bool {
    std::env::var(ENV_MANAGED_SOURCE)
        .map(|value| matches!(value.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes"))
        .unwrap_or(false)
}

/// 随包/安装提供的可引导源码根（只读）。开发态为仓库根。
pub fn payload_source_root() -> Result<Option<PathBuf>, String> {
    if let Some(config) = SourceRuntimeConfig::from_env()? {
        if let Some(root) = config.source_root.clone() {
            return Ok(Some(root));
        }
    }
    if cfg!(debug_assertions) {
        let root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .map(PathBuf::from)
            .ok_or("cannot resolve project root")?;
        return Ok(Some(root));
    }
    Ok(None)
}

/// 已引导的受管自身源码根：`<数据根>/self`。
pub fn managed_source_root(app_data_dir: &Path) -> Option<PathBuf> {
    let root = app_data_dir.join("self");
    root.join("sidecar").join("main.py").is_file().then_some(root)
}

/// 实际使用的演进源码根：受管模式优先 `<数据根>/self`，否则回退随包源码。
pub fn effective_source_root(app_data_dir: &Path) -> Result<Option<PathBuf>, String> {
    if managed_source_enabled() {
        if let Some(root) = managed_source_root(app_data_dir) {
            return Ok(Some(root));
        }
    }
    payload_source_root()
}

/// 首次运行把可进化源码（`ui/`、`sidecar/` 源码）从随包根引导进 `<数据根>/self`。
///
/// 已引导则跳过。引导后 `git init`，使代际演进有版本与回退基础。仅受管模式执行。
pub fn bootstrap_managed_source(app_data_dir: &Path, payload_root: &Path) -> Result<bool, String> {
    if !managed_source_enabled() {
        return Ok(false);
    }
    let self_root = app_data_dir.join("self");
    let needs_source = !self_root.join("sidecar").join("main.py").is_file();
    if needs_source {
        std::fs::create_dir_all(&self_root).map_err(|e| format!("创建受管源码目录失败: {e}"))?;
        for name in ["ui", "sidecar"] {
            let source = payload_root.join(name);
            if source.is_dir() {
                copy_source_tree(&source, &self_root.join(name))?;
            }
        }
    }
    // 复用本机已有虚拟环境，避免首次启动联网安装整套依赖。即使源码已存在也要补齐
    // venv，避免上次中断留下“有源码无环境”的受管根。
    let payload_venv = payload_root.join("sidecar").join(".venv");
    let self_venv = self_root.join("sidecar").join(".venv");
    if payload_venv.is_dir() && !self_venv.exists() {
        if let Err(error) = copy_venv(&payload_venv, &self_venv) {
            tracing::warn!("copy sidecar venv failed: {error}");
        }
    }
    if needs_source {
        trilobite_capability::GitStorage::open_or_init(&self_root)
            .map_err(|e| format!("初始化受管源码 Git 失败: {e}"))?;
    }
    Ok(needs_source)
}

/// 复制虚拟环境并保留符号链接（`bin/python` 等指向外部解释器）。
#[cfg(unix)]
fn copy_venv(source: &Path, destination: &Path) -> Result<(), String> {
    if let Some(parent) = destination.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("创建 venv 目录失败: {e}"))?;
    }
    let status = std::process::Command::new("cp")
        .arg("-RP")
        .arg(source)
        .arg(destination)
        .status()
        .map_err(|e| format!("复制虚拟环境失败: {e}"))?;
    if !status.success() {
        return Err(format!("复制虚拟环境退出码 {:?}", status.code()));
    }
    Ok(())
}

#[cfg(not(unix))]
fn copy_venv(_source: &Path, _destination: &Path) -> Result<(), String> {
    Err("当前平台暂不支持复制虚拟环境".to_string())
}

fn copy_source_tree(source: &Path, destination: &Path) -> Result<(), String> {
    std::fs::create_dir_all(destination)
        .map_err(|error| format!("创建受管源码子目录失败: {error}"))?;
    let entries =
        std::fs::read_dir(source).map_err(|error| format!("读取源码目录失败: {error}"))?;
    for entry in entries {
        let entry = entry.map_err(|error| format!("读取源码条目失败: {error}"))?;
        let name = entry.file_name();
        let skip = matches!(
            name.to_str(),
            Some(
                "node_modules"
                    | "dist"
                    | ".venv"
                    | "__pycache__"
                    | ".git"
                    | ".pytest_cache"
                    | ".mypy_cache"
                    | ".ruff_cache"
                    | ".inknote"
                    | ".DS_Store"
            )
        );
        if skip {
            continue;
        }
        let file_type = entry
            .file_type()
            .map_err(|error| format!("读取源码条目类型失败: {error}"))?;
        let target = destination.join(&name);
        if file_type.is_dir() {
            copy_source_tree(&entry.path(), &target)?;
        } else if file_type.is_file() {
            std::fs::copy(entry.path(), &target)
                .map_err(|error| format!("复制源码文件失败: {error}"))?;
        }
    }
    Ok(())
}

pub fn source_runtime_supported() -> bool {
    cfg!(debug_assertions) || cfg!(feature = "source-runtime")
}

fn non_empty_env(name: &str) -> Option<String> {
    std::env::var(name)
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
}

fn validate_source_root(path: &Path) -> Result<PathBuf, String> {
    if !path.is_absolute() {
        return Err(format!("{ENV_SOURCE_ROOT} must be an absolute path"));
    }
    let root = path
        .canonicalize()
        .map_err(|error| format!("cannot resolve {ENV_SOURCE_ROOT}: {error}"))?;
    for required in [root.join("ui/package.json"), root.join("sidecar/main.py")] {
        if !required.is_file() {
            return Err(format!(
                "source runtime file is missing: {}",
                required.display()
            ));
        }
    }
    Ok(root)
}

fn validate_ui_url(raw: &str) -> Result<Url, String> {
    let url = Url::parse(raw).map_err(|error| format!("invalid {ENV_UI_URL}: {error}"))?;
    if url.scheme() != "http" {
        return Err(format!("{ENV_UI_URL} must use http on a loopback address"));
    }
    if !matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "::1")) {
        return Err(format!("{ENV_UI_URL} must use a loopback host"));
    }
    if url.port().is_none() {
        return Err(format!("{ENV_UI_URL} must include an allocated port"));
    }
    Ok(url)
}

fn validate_instance_id(value: &str) -> Result<(), String> {
    if value.len() > 80
        || value.is_empty()
        || !value
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || matches!(character, '-' | '_'))
    {
        return Err(format!(
            "{ENV_INSTANCE_ID} must contain only ASCII letters, digits, '-' or '_'"
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn source_ui_requires_loopback_http_with_explicit_port() {
        assert!(validate_ui_url("http://127.0.0.1:43127/").is_ok());
        assert!(validate_ui_url("http://localhost:43127/").is_ok());
        assert!(validate_ui_url("https://127.0.0.1:43127/").is_err());
        assert!(validate_ui_url("http://example.com:43127/").is_err());
        assert!(validate_ui_url("http://127.0.0.1/").is_err());
    }

    #[test]
    fn instance_id_is_safe_for_paths_and_logs() {
        assert!(validate_instance_id("candidate-g000042_2").is_ok());
        assert!(validate_instance_id("../candidate").is_err());
        assert!(validate_instance_id("candidate space").is_err());
    }
}
