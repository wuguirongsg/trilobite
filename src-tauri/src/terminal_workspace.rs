//! Trusted host adapter for apps/terminal. Terminal byte streams never traverse
//! the Agent/event database; the main Agent talks to explicit session identities.
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use tauri::{
    ipc::{Channel, InvokeResponseBody},
    webview::NewWindowResponse,
    Manager, Webview, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use trilobite_terminal::{Control, Event, Screen, Session, SessionInfo, MAX_SESSIONS};

pub const LABEL: &str = "terminal-workspace";
#[derive(Clone, Default)]
pub struct TerminalWorkspace {
    sessions: Arc<Mutex<HashMap<String, Arc<Session>>>>,
}
impl TerminalWorkspace {
    pub fn session(&self, id: &str) -> Result<Arc<Session>, String> {
        self.sessions
            .lock()
            .map_err(|e| e.to_string())?
            .get(id)
            .cloned()
            .ok_or("终端会话不存在或已关闭".into())
    }
    pub fn list(&self) -> Result<Vec<SessionInfo>, String> {
        let sessions = self.sessions.lock().map_err(|e| e.to_string())?;
        sessions.values().map(|s| s.info()).collect()
    }
    pub fn close(&self, id: &str) -> Result<(), String> {
        let session = self
            .sessions
            .lock()
            .map_err(|e| e.to_string())?
            .remove(id)
            .ok_or("终端会话已关闭")?;
        session.close();
        Ok(())
    }
    pub fn shutdown(&self) {
        let sessions = self
            .sessions
            .lock()
            .map(|mut s| std::mem::take(&mut *s))
            .unwrap_or_default();
        for session in sessions.into_values() {
            session.close();
        }
    }
}

fn require_terminal(label: &str) -> Result<(), String> {
    if label == LABEL {
        Ok(())
    } else {
        Err("此操作只允许终端窗口调用".into())
    }
}

pub fn open(app: &tauri::AppHandle) -> Result<(), String> {
    if let Some(window) = app.get_webview_window(LABEL) {
        window.show().map_err(|e| e.to_string())?;
        return window.set_focus().map_err(|e| e.to_string());
    }
    let main = app.get_webview("main").ok_or("主宿主尚未就绪")?;
    let permitted = main
        .url()
        .map_err(|e| e.to_string())?
        .join("terminal.html")
        .map_err(|e| e.to_string())?;
    let url = match permitted.scheme() {
        "tauri" => WebviewUrl::App("terminal.html".into()),
        "http" | "https" => WebviewUrl::External(permitted.clone()),
        _ => WebviewUrl::CustomProtocol(permitted.clone()),
    };
    let window = WebviewWindowBuilder::new(app, LABEL, url)
        .title("终端 · Trilobite")
        .inner_size(1180.0, 760.0)
        .min_inner_size(680.0, 420.0)
        .on_navigation(move |url| url == &permitted)
        .on_new_window(|_, _| NewWindowResponse::Deny)
        .build()
        .map_err(|e| e.to_string())?;
    let handle = app.clone();
    window.on_window_event(move |event| {
        match event {
            // Keep the renderer/VT state and PTYs alive when hiding the window.
            WindowEvent::CloseRequested { api, .. } => {
                api.prevent_close();
                if let Some(window) = handle.get_webview_window(LABEL) {
                    let _ = window.hide();
                }
            }
            WindowEvent::Destroyed => handle.state::<TerminalWorkspace>().shutdown(),
            _ => {}
        }
    });
    Ok(())
}

#[tauri::command]
pub fn open_terminal_workspace(app: tauri::AppHandle, webview: Webview) -> Result<(), String> {
    if !matches!(webview.label(), "main" | LABEL) {
        return Err("不允许从此页面打开终端".into());
    }
    open(&app)
}

#[tauri::command]
pub async fn terminal_create(
    app: tauri::AppHandle,
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
    on_event: Channel<InvokeResponseBody>,
    cwd: Option<String>,
) -> Result<SessionInfo, String> {
    require_terminal(webview.label())?;
    let cwd = match cwd {
        Some(path) if !path.trim().is_empty() => std::path::PathBuf::from(path),
        _ => app.path().home_dir().map_err(|e| e.to_string())?,
    };
    let workspace = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut sessions = workspace.sessions.lock().map_err(|e| e.to_string())?;
        if sessions.len() >= MAX_SESSIONS {
            return Err(format!("最多同时打开{MAX_SESSIONS}个终端"));
        }
        // One channel per session. Binary output: tag=0, u64 LE sequence, bytes;
        // exit: tag=1, i32 LE code (-1 unknown); error: tag=2, UTF-8 message.
        let sink = Arc::new(move |event| {
            let bytes = match event {
                Event::Output { seq, data, .. } => {
                    let mut frame = Vec::with_capacity(9 + data.len());
                    frame.push(0);
                    frame.extend_from_slice(&seq.to_le_bytes());
                    frame.extend(data);
                    frame
                }
                Event::Exit { code, .. } => {
                    let mut frame = vec![1];
                    frame.extend_from_slice(&code.map(|c| c as i32).unwrap_or(-1).to_le_bytes());
                    frame
                }
                Event::Error { message, .. } => {
                    let mut frame = vec![2];
                    frame.extend(message.as_bytes());
                    frame
                }
            };
            on_event
                .send(InvokeResponseBody::Raw(bytes))
                .map_err(|e| e.to_string())
        });
        let session = Session::spawn(&cwd, sink)?;
        let info = session.info()?;
        sessions.insert(info.session_id.clone(), session);
        Ok(info)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn terminal_list(
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
) -> Result<Vec<SessionInfo>, String> {
    require_terminal(webview.label())?;
    state.list()
}

#[tauri::command]
pub async fn terminal_input(
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
    session_id: String,
    data: Vec<u8>,
) -> Result<SessionInfo, String> {
    require_terminal(webview.label())?;
    let session = state.session(&session_id)?;
    // Revoke before waiting for the writer. Manual keystrokes never queue
    // behind an Agent lease that the user has already taken away.
    if session.info()?.control != Control::Human {
        session.control(Control::Human)?;
    }
    tauri::async_runtime::spawn_blocking(move || {
        session.write(Control::Human, 0, "", &data)?;
        session.info()
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn terminal_control(
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
    session_id: String,
    control: Control,
) -> Result<SessionInfo, String> {
    require_terminal(webview.label())?;
    state.session(&session_id)?.control(control)
}

#[tauri::command]
pub fn terminal_ack(
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
    session_id: String,
    screen: Screen,
) -> Result<(), String> {
    require_terminal(webview.label())?;
    state.session(&session_id)?.acknowledge(screen)
}

#[tauri::command]
pub fn terminal_resize(
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
    session_id: String,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    require_terminal(webview.label())?;
    state.session(&session_id)?.resize(cols, rows)
}

#[tauri::command]
pub async fn terminal_close(
    webview: Webview,
    state: tauri::State<'_, TerminalWorkspace>,
    session_id: String,
) -> Result<(), String> {
    require_terminal(webview.label())?;
    let workspace = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || workspace.close(&session_id))
        .await
        .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_the_terminal_document_can_write_or_ack() {
        for label in [
            "main",
            "browser-page",
            "browser-workspace",
            "companion-control",
        ] {
            assert!(require_terminal(label).is_err());
        }
        assert!(require_terminal(LABEL).is_ok());
    }
}
