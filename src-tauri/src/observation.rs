//! Only the companion can request a single, explicitly chosen, video-only source.
use tauri::{Manager, WebviewWindow};

#[derive(serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Command {
    Window,
    Display,
    Camera,
    Poll,
    Stop,
}

#[cfg(target_os = "macos")]
fn request(session: &str, action: &str, owner: usize) -> Result<String, String> {
    use std::ffi::{c_char, CStr, CString};
    extern "C" {
        fn tlb_observation(
            session: *const c_char,
            action: *const c_char,
            owner: usize,
        ) -> *mut c_char;
    }
    let id = CString::new(session).map_err(|_| "invalid")?;
    let action = CString::new(action).map_err(|_| "invalid")?;
    // The synchronous bridge copies the two input strings and returns strdup'd UTF-8.
    unsafe {
        let result = tlb_observation(id.as_ptr(), action.as_ptr(), owner);
        if result.is_null() {
            return Err("capture".into());
        }
        let data = CStr::from_ptr(result).to_string_lossy().into_owned();
        libc::free(result.cast());
        Ok(data)
    }
}

#[cfg(not(target_os = "macos"))]
fn request(_: &str, _: &str, _: usize) -> Result<String, String> {
    Ok("unsupported".into())
}

pub(crate) fn stop_all() {
    let _ = request("", "stop", 0);
}

#[tauri::command]
pub(crate) async fn observation_source(
    window: WebviewWindow,
    state: tauri::State<'_, crate::state::AppState>,
    session: String,
    action: Command,
) -> Result<String, String> {
    crate::commands::voice::require_voice_window(&window, &state)?;
    if !matches!(window.label(), "companion-control" | "observation-preview")
        || state.runtime.is_candidate()
        || uuid::Uuid::parse_str(&session).is_err()
    {
        return Err("invalid".into());
    }
    let op = match action {
        Command::Stop => return request(&session, "stop", 0),
        Command::Window => "window",
        Command::Display => "display",
        Command::Camera => "camera",
        Command::Poll => "poll",
    };
    if !window.is_visible().unwrap_or(false) || window.is_minimized().unwrap_or(true) {
        request(&session, "stop", 0)?;
        return Ok("ended".into());
    }
    // Compare identity against the live windows on the AppKit thread. Never
    // dereference this address or take a handle from the renderer.
    #[cfg(target_os = "macos")]
    let owner = if op == "display" || op == "window" {
        window.ns_window().map_err(|_| "window")? as usize
    } else {
        0
    };
    #[cfg(not(target_os = "macos"))]
    let owner = 0;
    request(&session, op, owner)
}

#[tauri::command]
pub(crate) async fn open_observation_preview(
    window: WebviewWindow,
    state: tauri::State<'_, crate::state::AppState>,
) -> Result<(), String> {
    crate::commands::voice::require_voice_window(&window, &state)?;
    if state.runtime.is_candidate() || window.label() != "companion-control" {
        return Err("observation unavailable".into());
    }
    let app = window.app_handle();
    let mut url = app
        .get_webview_window("main")
        .ok_or("main unavailable")?
        .url()
        .map_err(|e| e.to_string())?
        .join("companion.html")
        .map_err(|e| e.to_string())?;
    url.set_query(Some("surface=observation-preview"));
    if let Some(existing) = app.get_webview_window("observation-preview") {
        if existing.url().map_err(|e| e.to_string())? != url {
            return Err("untrusted observation preview".into());
        }
        return existing.show().map_err(|e| e.to_string());
    }
    let target = match url.scheme() {
        "tauri" => tauri::WebviewUrl::App("companion.html?surface=observation-preview".into()),
        "http" | "https" => tauri::WebviewUrl::External(url.clone()),
        _ => tauri::WebviewUrl::CustomProtocol(url.clone()),
    };
    let permitted = url;
    let preview = tauri::WebviewWindowBuilder::new(app, "observation-preview", target)
        .title("观察 · Trilobite")
        .inner_size(360.0, 300.0)
        .min_inner_size(280.0, 240.0)
        .always_on_top(true)
        .focused(false)
        .skip_taskbar(true)
        .on_navigation(move |candidate| *candidate == permitted)
        .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
        .build()
        .map_err(|e| e.to_string())?;
    if let (Ok(origin), Ok(size), Ok(Some(monitor))) = (
        window.outer_position(),
        window.outer_size(),
        window.current_monitor(),
    ) {
        let scale = monitor.scale_factor();
        let width = (360.0 * scale) as i32;
        let height = (340.0 * scale) as i32;
        let left = monitor.position().x;
        let top = monitor.position().y;
        let right = left + monitor.size().width as i32;
        let bottom = top + monitor.size().height as i32;
        let x = if origin.x + size.width as i32 + width + 12 < right {
            origin.x + size.width as i32 + 12
        } else {
            origin.x - width - 12
        };
        let _ = preview.set_position(tauri::PhysicalPosition::new(
            x.clamp(left, (right - width).max(left)),
            origin.y.clamp(top, (bottom - height).max(top)),
        ));
    }
    let handle = app.clone();
    preview.on_window_event(move |event| {
        if matches!(
            event,
            tauri::WindowEvent::CloseRequested { .. } | tauri::WindowEvent::Destroyed
        ) {
            stop_all();
            let host = handle.clone();
            tauri::async_runtime::spawn(async move {
                let state = host.state::<crate::state::AppState>();
                let port = state.runtime.sidecar_port();
                let token = state.voice_token.read().ok().map(|t| t.clone());
                if let (Some(port), Some(token)) = (port, token) {
                    let _ = reqwest::Client::new()
                        .post(format!("http://127.0.0.1:{port}/voice/observation/control"))
                        .bearer_auth(token)
                        .timeout(std::time::Duration::from_secs(2))
                        .json(&serde_json::json!({"state": "stopped", "surface": "preview"}))
                        .send()
                        .await;
                }
            });
        }
    });
    Ok(())
}
