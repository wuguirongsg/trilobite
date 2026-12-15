//! Only the companion can request a single, explicitly chosen, video-only source.
use tauri::WebviewWindow;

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
fn request(session: &str, action: &str) -> Result<String, String> {
    use std::ffi::{c_char, CStr, CString};
    extern "C" {
        fn tlb_observation(session: *const c_char, action: *const c_char) -> *mut c_char;
    }
    let id = CString::new(session).map_err(|_| "invalid")?;
    let action = CString::new(action).map_err(|_| "invalid")?;
    // The synchronous bridge copies the two input strings and returns strdup'd UTF-8.
    unsafe {
        let result = tlb_observation(id.as_ptr(), action.as_ptr());
        if result.is_null() {
            return Err("capture".into());
        }
        let data = CStr::from_ptr(result).to_string_lossy().into_owned();
        libc::free(result.cast());
        Ok(data)
    }
}

#[cfg(not(target_os = "macos"))]
fn request(_: &str, _: &str) -> Result<String, String> {
    Ok("unsupported".into())
}

pub(crate) fn stop_all() {
    let _ = request("", "stop");
}

#[tauri::command]
pub(crate) async fn observation_source(
    window: WebviewWindow,
    state: tauri::State<'_, crate::state::AppState>,
    session: String,
    action: Command,
) -> Result<String, String> {
    crate::commands::voice::require_voice_window(&window, &state)?;
    if window.label() != "companion-control"
        || state.runtime.is_candidate()
        || uuid::Uuid::parse_str(&session).is_err()
    {
        return Err("invalid".into());
    }
    let op = match action {
        Command::Stop => return request(&session, "stop"),
        Command::Window => "window",
        Command::Display => "display",
        Command::Camera => "camera",
        Command::Poll => "poll",
    };
    if !window.is_visible().unwrap_or(false) || window.is_minimized().unwrap_or(true) {
        request(&session, "stop")?;
        return Ok("ended".into());
    }
    request(&session, op)
}
