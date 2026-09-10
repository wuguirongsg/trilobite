use std::path::{Path, PathBuf};

use tauri::{Url, WebviewUrl};

pub const ENV_SOURCE_ROOT: &str = "TRILOBITE_SOURCE_ROOT";
pub const ENV_UI_URL: &str = "TRILOBITE_UI_URL";
pub const ENV_INSTANCE_ID: &str = "TRILOBITE_INSTANCE_ID";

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

pub fn source_sidecar_root() -> Result<Option<PathBuf>, String> {
    if let Some(config) = SourceRuntimeConfig::from_env()? {
        if let Some(root) = config.sidecar_root() {
            return Ok(Some(root));
        }
    }
    if cfg!(debug_assertions) {
        return Ok(Some(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .parent()
                .expect("project root")
                .join("sidecar"),
        ));
    }
    Ok(None)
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
