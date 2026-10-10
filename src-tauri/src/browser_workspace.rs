//! Experimental, manual-only native browser. No Agent endpoint or arbitrary JS API.
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::net::IpAddr;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tauri::{
    webview::{NewWindowResponse, PageLoadEvent, WebviewBuilder},
    Emitter, LogicalPosition, LogicalSize, Manager, Rect, Webview, WebviewUrl,
    WebviewWindowBuilder, WindowEvent,
};

pub const SHELL_LABEL: &str = "browser-workspace";
pub const PAGE_LABEL: &str = "browser-page";
const EVENT: &str = "browser-page-state";
pub const DEMO_SCHEME: &str = "trilobite-browser-demo";
const DEMO_URL: &str = "trilobite-browser-demo://localhost/manual.html";
pub fn demo_response(request: tauri::http::Request<Vec<u8>>) -> tauri::http::Response<Vec<u8>> {
    let valid = request.uri().host() == Some("localhost") && request.uri().path() == "/manual.html";
    tauri::http::Response::builder()
        .status(if valid { 200 } else { 404 })
        .header("Content-Type", "text/html; charset=utf-8")
        .body(if valid {
            include_bytes!("../fixtures/browser-manual.html").to_vec()
        } else {
            b"not found".to_vec()
        })
        .unwrap()
}
pub struct BrowserWorkspaceState {
    pub data_root: PathBuf,
}
static LIFECYCLE: Mutex<()> = Mutex::new(());
// WKWebView.URL is nil until its first load. Wry 0.54 unwraps it, so never
// query the child view's URL synchronously after creation or during loading.
static PAGE_URL: Mutex<String> = Mutex::new(String::new());

fn page_url() -> String {
    PAGE_URL
        .lock()
        .map(|url| {
            if url.is_empty() {
                "about:blank".into()
            } else {
                url.clone()
            }
        })
        .unwrap_or_else(|_| "about:blank".into())
}

#[derive(Clone, Serialize)]
struct PageEvent {
    kind: &'static str,
    value: String,
}

fn emit(app: &tauri::AppHandle, kind: &'static str, value: impl Into<String>) {
    let _ = app.emit_to(
        SHELL_LABEL,
        EVENT,
        PageEvent {
            kind,
            value: value.into(),
        },
    );
}

fn require_shell(label: &str) -> Result<(), String> {
    if label == SHELL_LABEL {
        Ok(())
    } else {
        Err("仅浏览器工作区可执行此操作".into())
    }
}

pub fn is_untrusted_page(label: &str) -> bool {
    label == PAGE_LABEL
}

fn same_shell_document(url: &tauri::Url, permitted: &tauri::Url) -> bool {
    // Custom-scheme Url::origin() is opaque and compares unequal even for the
    // same URL. Compare the full authority/path without losing the nonce.
    url.scheme() == permitted.scheme()
        && url.host_str() == permitted.host_str()
        && url.port() == permitted.port()
        && url.username().is_empty()
        && url.password().is_none()
        && url.path() == permitted.path()
}

/// This is a top-level navigation policy, not a network sandbox. Subresources
/// and DNS rebinding require additional isolation before Agent tools are added.
fn allowed_url(url: &tauri::Url, shell_url: &tauri::Url) -> bool {
    if matches!(url.as_str(), "about:blank" | DEMO_URL) {
        return true;
    }
    if !matches!(url.scheme(), "http" | "https")
        || !url.username().is_empty()
        || url.password().is_some()
        || url.origin() == shell_url.origin()
    {
        return false;
    }
    let Some(host) = url.host_str() else {
        return false;
    };
    let host = host
        .trim_matches(['[', ']'])
        .trim_end_matches('.')
        .to_ascii_lowercase();
    if host == "localhost"
        || host.ends_with(".localhost")
        || host.ends_with(".local")
        || !host.contains('.') && !host.contains(':')
    {
        return false;
    }
    if let Ok(ip) = host.parse::<IpAddr>() {
        return match ip {
            IpAddr::V4(ip) => {
                !ip.is_private()
                    && !ip.is_loopback()
                    && !ip.is_link_local()
                    && !ip.is_unspecified()
                    && !ip.is_multicast()
                    && ip.octets()[0] != 0
                    && ip.octets()[0] < 224
                    && !(ip.octets()[0] == 100 && (64..=127).contains(&ip.octets()[1]))
            }
            // Fail closed for IPv6 literal/mapped addresses in this prototype.
            IpAddr::V6(_) => false,
        };
    }
    true
}

fn profile_id(data_root: &Path) -> Result<[u8; 16], String> {
    if !data_root.is_absolute() {
        return Err("浏览器数据根必须为绝对路径".into());
    }
    let mut digest = Sha256::new();
    digest.update(b"trilobite/manual-browser/v1\0");
    digest.update(data_root.as_os_str().as_encoded_bytes());
    let mut id = [0; 16];
    id.copy_from_slice(&digest.finalize()[..16]);
    Ok(id)
}

fn ensure_platform() -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        // WK's named persistent data stores require macOS 14. Never silently
        // fall back to the default store shared with the trusted application UI.
        let output = std::process::Command::new("/usr/bin/sw_vers")
            .arg("-productVersion")
            .output()
            .map_err(|_| "无法检测 macOS 版本")?;
        let major = String::from_utf8_lossy(&output.stdout)
            .split('.')
            .next()
            .and_then(|v| v.trim().parse::<u32>().ok());
        if !output.status.success() || major.is_none_or(|v| v < 14) {
            return Err(
                "此实验浏览器需要 macOS 14+ 的独立网页数据存储；应用其他功能不受影响".into(),
            );
        }
        Ok(())
    }
    #[cfg(not(target_os = "macos"))]
    {
        Err("此浏览器原型暂仅支持 macOS；Windows 适配尚未实现".into())
    }
}

#[tauri::command]
pub async fn open_browser_workspace(app: tauri::AppHandle, webview: Webview) -> Result<(), String> {
    if !matches!(webview.label(), "main" | SHELL_LABEL) {
        return Err("不允许从此页面打开浏览器工作区".into());
    }
    ensure_platform()?;
    let _guard = LIFECYCLE.lock().map_err(|_| "浏览器窗口状态不可用")?;
    if let Some(window) = app.get_window(SHELL_LABEL) {
        window.show().map_err(|e| e.to_string())?;
        return window.set_focus().map_err(|e| e.to_string());
    }
    let main = app.get_webview("main").ok_or("主界面不可用")?;
    // Joining the current trusted UI URL preserves generation nonce/dev origin.
    let ui_url = main
        .url()
        .map_err(|e| e.to_string())?
        .join("browser.html")
        .map_err(|e| e.to_string())?;
    let url = match ui_url.scheme() {
        "tauri" => WebviewUrl::App("browser.html".into()),
        "http" | "https" => WebviewUrl::External(ui_url.clone()),
        _ => WebviewUrl::CustomProtocol(ui_url.clone()),
    };
    let permitted = ui_url.clone();
    let window = WebviewWindowBuilder::new(&app, SHELL_LABEL, url)
        .title("浏览器 · Trilobite（实验）")
        .inner_size(1240.0, 800.0)
        .min_inner_size(820.0, 560.0)
        .on_navigation(move |url| {
            let allowed = same_shell_document(url, &permitted);
            if !allowed {
                tracing::warn!(
                    scheme = url.scheme(),
                    path = url.path(),
                    "browser shell navigation rejected"
                );
            }
            allowed
        })
        .on_new_window(|_, _| NewWindowResponse::Deny)
        .build()
        .map_err(|e| e.to_string())?;
    let handle = app.clone();
    window.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close();
            if let Some(window) = handle.get_window(SHELL_LABEL) {
                let _ = window.hide();
            }
        }
    });
    Ok(())
}

#[derive(Clone, Copy, Deserialize)]
pub struct BrowserBounds {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

impl BrowserBounds {
    fn validate(&self, window_width: f64, window_height: f64) -> Result<(), String> {
        if [self.x, self.y, self.width, self.height]
            .iter()
            .any(|v| !v.is_finite())
            || self.x < 0.0
            || self.y < 0.0
            || self.width < 1.0
            || self.height < 1.0
            || self.x + self.width > window_width + 1.0
            || self.y + self.height > window_height + 1.0
        {
            return Err("网页视图范围无效，请调整窗口后重试".into());
        }
        Ok(())
    }
    fn rect(self) -> Rect {
        Rect {
            position: LogicalPosition::new(self.x, self.y).into(),
            size: LogicalSize::new(self.width, self.height).into(),
        }
    }
}

#[tauri::command]
pub async fn browser_attach(
    app: tauri::AppHandle,
    webview: Webview,
    bounds: BrowserBounds,
    viewport_height: f64,
) -> Result<String, String> {
    require_shell(webview.label())?;
    ensure_platform()?;
    let _guard = LIFECYCLE.lock().map_err(|_| "浏览器窗口状态不可用")?;
    let window = app.get_window(SHELL_LABEL).ok_or("浏览器窗口已关闭")?;
    let size = window
        .inner_size()
        .map_err(|e| e.to_string())?
        .to_logical::<f64>(window.scale_factor().map_err(|e| e.to_string())?);
    let shell_size = webview
        .size()
        .map_err(|e| e.to_string())?
        .to_logical::<f64>(window.scale_factor().map_err(|e| e.to_string())?);
    if !viewport_height.is_finite()
        || viewport_height < 1.0
        || viewport_height > size.height + 1.0
        || size.height - viewport_height > 200.0
    {
        return Err("浏览器视口高度无效".into());
    }
    bounds.validate(shell_size.width, viewport_height)?;
    // Decorated macOS windows include native titlebar space in the parent's
    // frame, but not in the trusted WebView's CSS viewport. Use measured
    // dimensions, not a fixed titlebar/DPI assumption.
    let native_bounds = BrowserBounds {
        y: bounds.y + (size.height - viewport_height).max(0.0),
        ..bounds
    };
    if let Some(page) = app.get_webview(PAGE_LABEL) {
        page.set_bounds(native_bounds.rect())
            .map_err(|e| e.to_string())?;
        page.show().map_err(|e| e.to_string())?;
        return Ok(page_url());
    }
    let shell_url = webview.url().map_err(|e| e.to_string())?;
    let navigation_shell = shell_url.clone();
    let navigation_app = app.clone();
    let popup_app = app.clone();
    let download_app = app.clone();
    let load_app = app.clone();
    let title_app = app.clone();
    let builder = WebviewBuilder::new(
        PAGE_LABEL,
        WebviewUrl::CustomProtocol(DEMO_URL.parse().unwrap()),
    )
    .focused(false)
    .on_navigation(move |url| {
        let allowed = allowed_url(url, &navigation_shell);
        if !allowed {
            emit(
                &navigation_app,
                "notice",
                "此原型仅允许公共 HTTP/HTTPS 网页，不允许本地地址或应用内部页面",
            );
        }
        allowed
    })
    .on_new_window(move |_, _| {
        emit(
            &popup_app,
            "notice",
            "首轮暂不支持新窗口或登录弹窗；请在当前页打开网站",
        );
        NewWindowResponse::Deny
    })
    .on_download(move |_, _| {
        emit(&download_app, "notice", "首轮暂不支持下载");
        false
    })
    .on_page_load(move |_, payload| {
        if let Ok(mut url) = PAGE_URL.lock() {
            *url = payload.url().to_string();
        }
        emit(
            &load_app,
            match payload.event() {
                PageLoadEvent::Started => "loading",
                _ => "loaded",
            },
            payload.url().as_str(),
        );
    })
    .on_document_title_changed(move |_, title| {
        emit(
            &title_app,
            "title",
            title.chars().take(160).collect::<String>(),
        )
    });
    #[cfg(target_os = "macos")]
    let builder =
        builder.data_store_identifier(profile_id(&app.state::<BrowserWorkspaceState>().data_root)?);
    let page = window
        .add_child(
            builder,
            native_bounds.rect().position,
            native_bounds.rect().size,
        )
        .map_err(|e| e.to_string())?;
    // The React slot owns geometry. Native proportional auto-resize conflicts
    // with its fixed toolbar and right-hand column.
    page.set_auto_resize(false).map_err(|e| e.to_string())?;
    Ok(page_url())
}

#[tauri::command]
pub async fn browser_navigate(
    app: tauri::AppHandle,
    webview: Webview,
    url: String,
) -> Result<(), String> {
    require_shell(webview.label())?;
    if url.len() > 4096 {
        return Err("网址过长".into());
    }
    let url = tauri::Url::parse(&url).map_err(|_| "请输入完整的 HTTP/HTTPS 网址")?;
    if url.scheme() == "about" || !allowed_url(&url, &webview.url().map_err(|e| e.to_string())?) {
        return Err("仅支持不含账号密码的公共 HTTP/HTTPS 网址".into());
    }
    app.get_webview(PAGE_LABEL)
        .ok_or("网页视图尚未就绪")?
        .navigate(url)
        .map_err(|e| e.to_string())
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ManualAction {
    Back,
    Forward,
    Reload,
    Demo,
}

#[tauri::command]
pub async fn browser_manual_action(
    app: tauri::AppHandle,
    webview: Webview,
    action: ManualAction,
) -> Result<(), String> {
    require_shell(webview.label())?;
    let page = app.get_webview(PAGE_LABEL).ok_or("网页视图尚未就绪")?;
    match action {
        ManualAction::Back => page.eval("history.back()"),
        ManualAction::Forward => page.eval("history.forward()"),
        ManualAction::Reload => page.reload(),
        ManualAction::Demo => {
            // Dedicated fixture origin, never a replacement remote document.
            page.navigate(DEMO_URL.parse().unwrap())
        }
    }
    .map_err(|e: tauri::Error| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fixture_has_only_one_resource_and_a_separate_origin() {
        for (url, expected) in [
            (DEMO_URL, 200),
            ("trilobite-browser-demo://localhost/secret", 404),
            ("trilobite-browser-demo://evil/manual.html", 404),
        ] {
            let response = demo_response(
                tauri::http::Request::builder()
                    .uri(url)
                    .body(vec![])
                    .unwrap(),
            );
            assert_eq!(response.status().as_u16(), expected);
        }
        assert!(allowed_url(&DEMO_URL.parse().unwrap(), &shell()));
        assert_ne!(
            DEMO_URL.parse::<tauri::Url>().unwrap().scheme(),
            shell().scheme()
        );
    }
    fn shell() -> tauri::Url {
        "http://localhost:31420/browser.html".parse().unwrap()
    }
    #[test]
    fn shell_navigation_preserves_custom_protocol_and_nonce() {
        let expected: tauri::Url = "trilobite-ui://localhost/nonce/browser.html"
            .parse()
            .unwrap();
        assert!(same_shell_document(&expected.clone(), &expected));
        for other in [
            "trilobite-ui://localhost/other/browser.html",
            "trilobite-ui://evil/nonce/browser.html",
            "https://localhost/nonce/browser.html",
            "trilobite-ui://localhost/nonce/index.html",
        ] {
            assert!(!same_shell_document(&other.parse().unwrap(), &expected));
        }
    }
    #[test]
    fn navigation_is_public_web_only() {
        for url in [
            "https://www.1688.com/",
            "https://example.com/path?q=中文",
            "about:blank",
        ] {
            assert!(allowed_url(&url.parse().unwrap(), &shell()), "{url}");
        }
        for url in [
            "file:///etc/passwd",
            "tauri://localhost/index.html",
            "javascript:alert(1)",
            "data:text/html,x",
            "http://localhost:31420/",
            "http://localHOST./",
            "http://x.localhost/",
            "http://127.1/",
            "http://2130706433/",
            "http://10.0.0.1/",
            "http://192.168.1.1/",
            "http://169.254.169.254/",
            "http://100.64.0.1/",
            "http://[::ffff:127.0.0.1]/",
            "http://[::1]/",
            "http://machine.local/",
            "http://intranet/",
            "https://user:secret@example.com/",
        ] {
            assert!(!allowed_url(&url.parse().unwrap(), &shell()), "{url}");
        }
        let host: tauri::Url = "https://ui.example.com/browser.html".parse().unwrap();
        assert!(!allowed_url(
            &"https://ui.example.com/index.html".parse().unwrap(),
            &host
        ));
    }
    #[test]
    fn caller_and_profile_are_scoped() {
        assert!(require_shell(SHELL_LABEL).is_ok());
        for label in [PAGE_LABEL, "main", "companion-control", ""] {
            assert!(require_shell(label).is_err());
        }
        assert!(is_untrusted_page(PAGE_LABEL));
        assert!(!is_untrusted_page(SHELL_LABEL));
        assert_eq!(
            profile_id(Path::new("/tmp/browser-a")).unwrap(),
            profile_id(Path::new("/tmp/browser-a")).unwrap()
        );
        assert_ne!(
            profile_id(Path::new("/tmp/browser-a")).unwrap(),
            profile_id(Path::new("/tmp/browser-b")).unwrap()
        );
        assert!(profile_id(Path::new("relative")).is_err());
    }
    #[test]
    fn plugin_capability_excludes_external_page() {
        let capability: serde_json::Value =
            serde_json::from_str(include_str!("../capabilities/default.json")).unwrap();
        assert!(capability.get("windows").is_none());
        let views = capability["webviews"].as_array().unwrap();
        assert!(!views.iter().any(|v| v == PAGE_LABEL || v == "*"));
        for label in ["main", "quick-capture", "companion-control", SHELL_LABEL] {
            assert!(views.iter().any(|v| v == label));
        }
    }
    #[test]
    fn bounds_must_stay_inside_window() {
        let valid = BrowserBounds {
            x: 0.0,
            y: 80.0,
            width: 600.0,
            height: 400.0,
        };
        assert!(valid.validate(900.0, 600.0).is_ok());
        for invalid in [
            BrowserBounds { x: -1.0, ..valid },
            BrowserBounds {
                width: 902.0,
                ..valid
            },
            BrowserBounds {
                y: f64::NAN,
                ..valid
            },
            BrowserBounds {
                height: 0.0,
                ..valid
            },
        ] {
            assert!(invalid.validate(900.0, 600.0).is_err());
        }
    }
}
