//! 实例级 UI 自定义协议。
//!
//! Host 通过 `TRILOBITE_UI_DIST` 指向一个外部 generation 的 `ui/dist`，并注册带
//! per-instance nonce 的自定义协议 `trilobite-ui://localhost/<nonce>/...` 来服务它。
//! 自定义协议是 app 本地可信 origin，因此不需要向任意 loopback 页面开放 Tauri IPC。
//!
//! 路径解析严格限制在 dist 根内：拒绝 nonce 不匹配、路径逃逸、绝对路径和空段。

use std::path::{Path, PathBuf};
use std::sync::{Arc, RwLock};

use tauri::http::{header, Request, Response, StatusCode};
use tauri::Url;

pub const ENV_UI_DIST: &str = "TRILOBITE_UI_DIST";
pub const ENV_BASELINE_UI_DIST: &str = "TRILOBITE_BASELINE_UI_DIST";
pub const UI_SCHEME: &str = "trilobite-ui";

#[derive(Clone, Debug)]
pub struct UiServingConfig {
    nonce: String,
    dist_root: Arc<RwLock<PathBuf>>,
}

impl UiServingConfig {
    /// 从 `TRILOBITE_UI_DIST` 构造；未设置时返回 `None`。
    ///
    /// 仅设置 `TRILOBITE_BASELINE_UI_DIST` 时返回延迟配置：nonce 立即可用，实际
    /// dist 根在 `configure_generation_serving` 中按 generation 指针解析。
    pub fn from_env() -> Result<Option<Self>, String> {
        let dist = non_empty_env(ENV_UI_DIST);
        let baseline = non_empty_env(ENV_BASELINE_UI_DIST);
        if dist.is_none() && baseline.is_none() {
            return Ok(None);
        }
        match dist {
            Some(raw) => Ok(Some(Self::from_dist_root(Path::new(&raw))?)),
            None => Ok(Some(Self::deferred())),
        }
    }

    /// 延迟配置：nonce 已生成，dist 根为空，待 generation 指针解析后写入。
    pub fn deferred() -> Self {
        Self {
            nonce: generate_nonce(),
            dist_root: Arc::new(RwLock::new(PathBuf::new())),
        }
    }

    pub fn is_configured(&self) -> bool {
        !self.dist_root().as_os_str().is_empty()
    }

    /// 校验并构造 serving 配置；`dist_root` 必须含 index.html。
    pub fn from_dist_root(dist_root: &Path) -> Result<Self, String> {
        let root = validate_dist_root(dist_root)?;
        Ok(Self {
            nonce: generate_nonce(),
            dist_root: Arc::new(RwLock::new(root)),
        })
    }

    /// 原子切换当前服务的 dist 根目录；新根必须通过校验。
    pub fn set_dist_root(&self, dist_root: &Path) -> Result<(), String> {
        let root = validate_dist_root(dist_root)?;
        let mut guard = self
            .dist_root
            .write()
            .map_err(|_| "UI serving root lock poisoned".to_string())?;
        *guard = root;
        Ok(())
    }

    pub fn nonce(&self) -> &str {
        &self.nonce
    }

    pub fn dist_root(&self) -> PathBuf {
        self.dist_root
            .read()
            .map(|guard| guard.clone())
            .unwrap_or_default()
    }

    pub fn scheme(&self) -> &'static str {
        UI_SCHEME
    }

    /// 窗口应加载的 URL：`trilobite-ui://localhost/<nonce>/`。
    pub fn window_url(&self) -> Result<Url, String> {
        Url::parse(&format!("{UI_SCHEME}://localhost/{}/", self.nonce))
            .map_err(|error| format!("invalid UI custom protocol URL: {error}"))
    }

    /// 处理一个自定义协议请求。永远返回响应，不向上抛错。
    pub fn handle_request(&self, request: Request<Vec<u8>>) -> Response<Vec<u8>> {
        let root = self.dist_root();
        let range_header = request
            .headers()
            .get(header::RANGE)
            .and_then(|value| value.to_str().ok())
            .map(str::to_string);
        match self.resolve(&root, request.uri().path()) {
            Resolution::File(path) => match std::fs::read(&path) {
                // 屏内影片（REQ-158）：播放器会先发 Range 探测再按段取，只回整份文件时
                // AVFoundation/WKWebView 可能直接判成不可播，所以能解析就回 206。
                Ok(body) => match range_header
                    .as_deref()
                    .and_then(|raw| byte_range(raw, body.len()))
                {
                    Some((start, end)) => partial_response(mime_for(&path), &body, start, end),
                    None => file_response(mime_for(&path), body),
                },
                Err(_) => response(StatusCode::NOT_FOUND, "text/plain", b"not found".to_vec()),
            },
            Resolution::Forbidden => response(
                StatusCode::FORBIDDEN,
                "text/plain",
                b"forbidden".to_vec(),
            ),
            Resolution::NotFound => {
                response(StatusCode::NOT_FOUND, "text/plain", b"not found".to_vec())
            }
        }
    }

    fn resolve(&self, dist_root: &Path, uri_path: &str) -> Resolution {
        let Some(rest) = uri_path.strip_prefix('/') else {
            return Resolution::Forbidden;
        };
        let Some((nonce, remainder)) = rest.split_once('/') else {
            return Resolution::Forbidden;
        };
        if nonce != self.nonce {
            return Resolution::Forbidden;
        }

        let mut relative = PathBuf::new();
        let mut has_extension = false;
        for segment in remainder.split('/') {
            if segment.is_empty() {
                continue;
            }
            let Some(decoded) = percent_decode(segment) else {
                return Resolution::Forbidden;
            };
            if decoded.is_empty()
                || decoded == "."
                || decoded.contains('/')
                || decoded.contains('\\')
                || decoded.contains('\0')
                || decoded == ".."
            {
                return Resolution::Forbidden;
            }
            relative.push(&decoded);
            has_extension = Path::new(&decoded).extension().is_some();
        }

        if relative.as_os_str().is_empty() {
            return Resolution::File(dist_root.join("index.html"));
        }

        let candidate = dist_root.join(&relative);
        if candidate.is_file() {
            return Resolution::File(candidate);
        }
        // SPA：无扩展名的未知路径回退到 index.html；缺失的静态资源返回 404。
        if !has_extension {
            let index = dist_root.join("index.html");
            if index.is_file() {
                return Resolution::File(index);
            }
        }
        Resolution::NotFound
    }
}

enum Resolution {
    File(PathBuf),
    Forbidden,
    NotFound,
}

fn validate_dist_root(dist_root: &Path) -> Result<PathBuf, String> {
    let root = dist_root
        .canonicalize()
        .map_err(|error| format!("cannot resolve UI dist root: {error}"))?;
    if !root.is_dir() {
        return Err(format!("UI dist root is not a directory: {}", root.display()));
    }
    if !root.join("index.html").is_file() {
        return Err(format!(
            "UI dist root must contain index.html: {}",
            root.display()
        ));
    }
    Ok(root)
}

/// 在 generation 服务模式下解析实际服务的 UI 根。
///
/// 1. 若提供 `TRILOBITE_BASELINE_UI_DIST`，复制进实例数据根并登记为 baseline；
/// 2. 若 `TRILOBITE_UI_DIST` 位于实例数据根内，登记为 active；
/// 3. 服务根取 `resolved_active`（active → previous-good → baseline），
///    没有可用 generation 时保持 `from_env` 的显式 dist。
pub fn configure_generation_serving(
    config: &UiServingConfig,
    data_root: &Path,
) -> Result<(), String> {
    if let Some(raw) = non_empty_env(ENV_BASELINE_UI_DIST) {
        crate::generation::register_baseline(data_root, Path::new(&raw))?;
    }
    if let Some(raw) = non_empty_env(ENV_UI_DIST) {
        if let Ok(canonical) = Path::new(&raw).canonicalize() {
            if let Ok(root) = data_root.canonicalize() {
                if canonical.starts_with(&root) {
                    crate::generation::register_active(data_root, &canonical)?;
                }
            }
        }
    }
    let pointer = crate::generation::load_pointer(data_root)?;
    if let Some(record) = crate::generation::resolved_active(&pointer) {
        config.set_dist_root(&record.ui_dist)?;
        return Ok(());
    }
    if config.is_configured() {
        return Ok(());
    }
    Err("没有可用的 UI generation，且未配置 TRILOBITE_UI_DIST".to_string())
}

fn non_empty_env(name: &str) -> Option<String> {
    std::env::var(name)
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
}

fn generate_nonce() -> String {
    uuid::Uuid::new_v4().simple().to_string()
}

fn response(status: StatusCode, content_type: &str, body: Vec<u8>) -> Response<Vec<u8>> {
    Response::builder()
        .status(status)
        .header(header::CONTENT_TYPE, content_type)
        .header(header::CACHE_CONTROL, "no-cache")
        .body(body)
        .unwrap_or_else(|_| Response::new(Vec::new()))
}

/// 完整文件的响应：带上 `Accept-Ranges: bytes`，播放器才知道可以按段取。
fn file_response(content_type: &str, body: Vec<u8>) -> Response<Vec<u8>> {
    Response::builder()
        .status(StatusCode::OK)
        .header(header::CONTENT_TYPE, content_type)
        .header(header::CACHE_CONTROL, "no-cache")
        .header(header::ACCEPT_RANGES, "bytes")
        .body(body)
        .unwrap_or_else(|_| Response::new(Vec::new()))
}

fn partial_response(
    content_type: &str,
    body: &[u8],
    start: usize,
    end: usize,
) -> Response<Vec<u8>> {
    let slice = body.get(start..=end).unwrap_or(&[]);
    Response::builder()
        .status(StatusCode::PARTIAL_CONTENT)
        .header(header::CONTENT_TYPE, content_type)
        .header(header::CACHE_CONTROL, "no-cache")
        .header(header::ACCEPT_RANGES, "bytes")
        .header(
            header::CONTENT_RANGE,
            format!("bytes {start}-{end}/{}", body.len()),
        )
        .header(header::CONTENT_LENGTH, slice.len())
        .body(slice.to_vec())
        .unwrap_or_else(|_| Response::new(Vec::new()))
}

/// 解析单段 Range：`bytes=a-b`、`bytes=a-`、`bytes=-n`。
///
/// 多段 Range 需要 multipart/byteranges，本地静态资源上没有收益，这里直接返回 None，
/// 由调用方按 RFC 7233 忽略该头回整份文件——比回 206 却拼错边界安全。
fn byte_range(raw: &str, len: usize) -> Option<(usize, usize)> {
    if len == 0 {
        return None;
    }
    let spec = raw.trim().strip_prefix("bytes=")?;
    if spec.contains(',') {
        return None;
    }
    let (start_raw, end_raw) = spec.split_once('-')?;
    let start_raw = start_raw.trim();
    let end_raw = end_raw.trim();
    if start_raw.is_empty() {
        let suffix: usize = end_raw.parse().ok()?;
        if suffix == 0 {
            return None;
        }
        return Some((len.saturating_sub(suffix), len - 1));
    }
    let start: usize = start_raw.parse().ok()?;
    if start >= len {
        return None;
    }
    let end = match end_raw.is_empty() {
        true => len - 1,
        false => end_raw.parse::<usize>().ok()?.min(len - 1),
    };
    (end >= start).then_some((start, end))
}

/// 最小 percent-decode；非法序列返回 None（拒绝而不是猜测）。
fn percent_decode(input: &str) -> Option<String> {
    let bytes = input.as_bytes();
    let mut decoded = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' {
            let high = hex_value(*bytes.get(index + 1)?)?;
            let low = hex_value(*bytes.get(index + 2)?)?;
            decoded.push((high << 4) | low);
            index += 3;
        } else {
            decoded.push(bytes[index]);
            index += 1;
        }
    }
    String::from_utf8(decoded).ok()
}

fn hex_value(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

fn mime_for(path: &Path) -> &'static str {
    match path
        .extension()
        .and_then(|extension| extension.to_str())
        .map(str::to_ascii_lowercase)
        .as_deref()
    {
        Some("html" | "htm") => "text/html; charset=utf-8",
        Some("js" | "mjs") => "text/javascript; charset=utf-8",
        Some("css") => "text/css; charset=utf-8",
        Some("json" | "map") => "application/json; charset=utf-8",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        Some("jpg" | "jpeg") => "image/jpeg",
        Some("gif") => "image/gif",
        Some("webp") => "image/webp",
        Some("ico") => "image/x-icon",
        Some("woff") => "font/woff",
        Some("woff2") => "font/woff2",
        Some("ttf") => "font/ttf",
        Some("otf") => "font/otf",
        Some("wasm") => "application/wasm",
        // REQ-158：伙伴工作台要放项目内置短片，<video> 只认 video/* 才会解码。
        Some("mp4" | "m4v") => "video/mp4",
        Some("webm") => "video/webm",
        Some("txt") => "text/plain; charset=utf-8",
        _ => "application/octet-stream",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn config_with_index(nonce: &str) -> (UiServingConfig, PathBuf) {
        let root = std::env::temp_dir().join(format!("trilobite-ui-serving-{nonce}"));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(root.join("assets")).expect("create dist");
        std::fs::write(root.join("index.html"), b"<html>index</html>").expect("index");
        std::fs::write(root.join("assets/app.js"), b"console.log(1)").expect("asset");
        let config = UiServingConfig::from_dist_root(&root).expect("serving config");
        (config, root)
    }

    fn get(config: &UiServingConfig, subpath: &str) -> Response<Vec<u8>> {
        raw_request(config, &format!("/{}/{}", config.nonce(), subpath))
    }

    fn raw_request(config: &UiServingConfig, path: &str) -> Response<Vec<u8>> {
        let request = Request::builder()
            .uri(path)
            .body(Vec::new())
            .expect("request");
        config.handle_request(request)
    }

    fn ranged_request(config: &UiServingConfig, subpath: &str, range: &str) -> Response<Vec<u8>> {
        let request = Request::builder()
            .uri(format!("/{}/{}", config.nonce(), subpath))
            .header(header::RANGE, range)
            .body(Vec::new())
            .expect("request");
        config.handle_request(request)
    }

    #[test]
    fn serves_existing_asset_with_mime() {
        let (config, root) = config_with_index("serve-asset");
        let response = get(&config, "assets/app.js");
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(
            response.headers().get(header::CONTENT_TYPE).unwrap(),
            "text/javascript; charset=utf-8"
        );
        assert_eq!(response.body(), b"console.log(1)");
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn serves_mp4_with_video_mime() {
        // REQ-158：伙伴工作台的 <video> 走同一条资源协议，MIME 不对就整段播不出来。
        let (config, root) = config_with_index("serve-clip");
        std::fs::write(root.join("assets/companion-clip.mp4"), b"ftypisom").expect("clip");
        let response = get(&config, "assets/companion-clip.mp4");
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(
            response.headers().get(header::CONTENT_TYPE).unwrap(),
            "video/mp4"
        );
        assert_eq!(response.body(), b"ftypisom");
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn serves_partial_content_for_clip_ranges() {
        // 播放器按 Range 预取与拖动；只回整份文件时 AVFoundation 可能判成不可播。
        let (config, root) = config_with_index("serve-clip-range");
        std::fs::write(root.join("assets/companion-clip.mp4"), b"0123456789").expect("clip");

        let response = ranged_request(&config, "assets/companion-clip.mp4", "bytes=2-5");
        assert_eq!(response.status(), StatusCode::PARTIAL_CONTENT);
        assert_eq!(
            response.headers().get(header::CONTENT_RANGE).unwrap(),
            "bytes 2-5/10"
        );
        assert_eq!(
            response.headers().get(header::CONTENT_TYPE).unwrap(),
            "video/mp4"
        );
        assert_eq!(
            response.headers().get(header::ACCEPT_RANGES).unwrap(),
            "bytes"
        );
        assert_eq!(response.body(), b"2345");

        assert_eq!(
            ranged_request(&config, "assets/companion-clip.mp4", "bytes=6-").body(),
            b"6789"
        );
        assert_eq!(
            ranged_request(&config, "assets/companion-clip.mp4", "bytes=-3").body(),
            b"789"
        );
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn ignores_multipart_and_unsatisfiable_ranges() {
        // 多段 Range 需要 multipart 边界，越界 Range 无从满足：都回整份文件，
        // 而不是回一个边界写错的 206——那会让播放器拿到坏数据。
        let (config, root) = config_with_index("serve-clip-range-ignore");
        std::fs::write(root.join("assets/companion-clip.mp4"), b"0123456789").expect("clip");
        for raw in ["bytes=0-1,4-5", "bytes=99-", "bytes=5-2"] {
            let response = ranged_request(&config, "assets/companion-clip.mp4", raw);
            assert_eq!(response.status(), StatusCode::OK, "raw={raw}");
            assert_eq!(response.body(), b"0123456789", "raw={raw}");
        }
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn falls_back_to_index_for_extensionless_route() {        let (config, root) = config_with_index("spa-fallback");
        let response = get(&config, "settings/profile");
        assert_eq!(response.status(), StatusCode::OK);
        assert!(String::from_utf8_lossy(response.body()).contains("index"));
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn rejects_wrong_nonce() {
        let (config, root) = config_with_index("good-nonce");
        let response = raw_request(&config, "/bad-nonce/assets/app.js");
        assert_eq!(response.status(), StatusCode::FORBIDDEN);
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn rejects_path_traversal_and_absolute_paths() {
        let (config, root) = config_with_index("traversal");
        let nonce = config.nonce();
        assert_eq!(
            raw_request(&config, &format!("/{nonce}/../secret")).status(),
            StatusCode::FORBIDDEN
        );
        assert_eq!(
            raw_request(&config, &format!("/{nonce}/%2e%2e/secret")).status(),
            StatusCode::FORBIDDEN
        );
        assert_eq!(
            raw_request(&config, &format!("/{nonce}/%2fetc%2fpasswd")).status(),
            StatusCode::FORBIDDEN
        );
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn switches_served_root_without_new_nonce() {
        let (config, root_a) = config_with_index("switch-a");
        let root_b = std::env::temp_dir().join("trilobite-ui-serving-switch-b");
        let _ = std::fs::remove_dir_all(&root_b);
        std::fs::create_dir_all(&root_b).expect("root b");
        std::fs::write(root_b.join("index.html"), b"<html>B</html>").expect("index b");

        config.set_dist_root(&root_b).expect("switch root");
        let response = get(&config, "");
        assert_eq!(response.status(), StatusCode::OK);
        assert!(String::from_utf8_lossy(response.body()).contains('B'));

        let _ = std::fs::remove_dir_all(root_a);
        let _ = std::fs::remove_dir_all(root_b);
    }

    #[test]
    fn missing_static_asset_is_not_found_not_index() {
        let (config, root) = config_with_index("missing-asset");
        assert_eq!(
            get(&config, "assets/missing.js").status(),
            StatusCode::NOT_FOUND
        );
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn deferred_config_becomes_configured_after_root_set() {
        let config = UiServingConfig::deferred();
        assert!(!config.is_configured());
        let root = std::env::temp_dir().join("trilobite-ui-serving-deferred");
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).expect("root");
        std::fs::write(root.join("index.html"), b"<html>deferred</html>").expect("index");
        config.set_dist_root(&root).expect("configure root");
        assert!(config.is_configured());
        assert_eq!(
            get(&config, "").status(),
            StatusCode::OK,
            "deferred config should serve once root is set"
        );
        let _ = std::fs::remove_dir_all(root);
    }
}
