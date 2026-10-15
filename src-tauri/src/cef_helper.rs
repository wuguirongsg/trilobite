//! C2: managed launch of the CEF browser helper.
//!
//! The helper (`experiments/cef-browser`, packaged as `trilobite-cef-c0.app`)
//! owns its own native window and CEF message loop. The main application only
//! starts it, reuses a running instance and tracks its lifecycle; it never
//! embeds the CEF views into a Tauri webview. The existing WebKit workspace is
//! kept as an explicit fallback and is used when no helper bundle is available.

use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::Manager;

/// Tracks the single helper process the main app may own.
#[derive(Default)]
pub struct CefHelperState {
    child: Mutex<Option<Child>>,
}

impl CefHelperState {
    /// Pid of a still-running helper, clearing the slot if it already exited.
    pub fn live_pid(&self) -> Option<u32> {
        let mut guard = self.child.lock().ok()?;
        let exited = match guard.as_mut() {
            Some(child) => !matches!(child.try_wait(), Ok(None)),
            None => false,
        };
        if exited {
            *guard = None;
        }
        guard.as_ref().map(Child::id)
    }

    /// Terminate and reap the helper. Called on application exit so no CEF
    /// host or its helpers survive the main app.
    pub fn shutdown(&self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

/// Locate the helper `.app` bundle: explicit override, packaged sidecar, then
/// the development build under `experiments/cef-browser`.
fn resolve_helper_bundle() -> Option<PathBuf> {
    if let Some(raw) = std::env::var_os("TLB_CEF_HELPER") {
        let candidate = PathBuf::from(raw);
        if candidate.is_dir() {
            return Some(candidate);
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            for name in ["cef/trilobite-cef-c0.app", "trilobite-cef-c0.app"] {
                let candidate = dir.join(name);
                if candidate.is_dir() {
                    return Some(candidate);
                }
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        let mut dir = Some(cwd.as_path());
        while let Some(current) = dir {
            let candidate =
                current.join("experiments/cef-browser/target/c0-bundle/trilobite-cef-c0.app");
            if candidate.is_dir() {
                return Some(candidate);
            }
            dir = current.parent();
        }
    }
    None
}

/// The framework needs the inner `Contents/MacOS/<name>` executable, not the
/// bundle directory, when launched directly.
fn helper_executable(bundle: &Path) -> Option<PathBuf> {
    let name = bundle.file_stem()?.to_str()?;
    let exe = bundle.join("Contents/MacOS").join(name);
    exe.is_file().then_some(exe)
}

/// Dedicated, absolute profile root for the helper under the app data dir.
fn helper_data_root(app_data_root: &Path) -> PathBuf {
    app_data_root.join("browser-cef")
}

/// Pick a loopback port for the helper's DevTools endpoint.
///
/// The action injector reaches the page over this socket, and CEF requires the
/// port at launch — it cannot be opened later, and CEF never reports which port
/// it picked, so one has to be chosen here. Setting `TLB_CEF_DEBUG_PORT=0` keeps
/// it closed, which also turns agent input off; see the productization note in
/// the probe's `main.rs` about splitting the content page into its own browser
/// process before this ships.
fn devtools_port(configured: Option<String>) -> String {
    match configured {
        Some(value) => value,
        None => std::net::TcpListener::bind("127.0.0.1:0")
            .and_then(|listener| listener.local_addr())
            .map(|address| address.port().to_string())
            .unwrap_or_else(|_| "0".to_string()),
    }
}

/// Open the browser workspace on the CEF helper, falling back to WebKit.
#[tauri::command]
pub async fn open_cef_browser_workspace(
    app: tauri::AppHandle,
    webview: tauri::Webview,
    state: tauri::State<'_, CefHelperState>,
) -> Result<(), String> {
    if !matches!(webview.label(), "main") {
        return Err("不允许从此页面打开浏览器工作区".into());
    }
    // Reuse: bring an already-running helper forward instead of starting another.
    if state.live_pid().is_some() {
        if let Some(bundle) = resolve_helper_bundle() {
            let _ = Command::new("open").arg(&bundle).spawn();
        }
        return Ok(());
    }
    let Some(bundle) = resolve_helper_bundle() else {
        tracing::warn!("CEF helper bundle not found; falling back to the WebKit workspace");
        return crate::browser_workspace::open_browser_workspace(app, webview).await;
    };
    let executable = helper_executable(&bundle)
        .ok_or_else(|| "CEF 浏览器宿主可执行文件缺失".to_string())?;
    let data_root = helper_data_root(
        &app.state::<crate::browser_workspace::BrowserWorkspaceState>()
            .data_root,
    );
    std::fs::create_dir_all(&data_root).map_err(|e| format!("无法创建浏览器数据目录: {e}"))?;
    let mut child = Command::new(&executable)
        .env("TLB_CEF_DATA_ROOT", &data_root)
        .env("TLB_CEF_CHAT_PIPE", "1")
        .env(
            "TLB_CEF_DEBUG_PORT",
            devtools_port(std::env::var("TLB_CEF_DEBUG_PORT").ok()),
        )
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("启动 CEF 浏览器失败: {e}"))?;
    if let (Some(input), Some(output)) = (child.stdin.take(), child.stdout.take()) {
        crate::browser_chat::attach(app.clone(), input, output);
    }
    *state
        .child
        .lock()
        .map_err(|_| "浏览器进程状态不可用".to_string())? = Some(child);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn devtools_port_prefers_the_configured_value_and_otherwise_picks_one() {
        assert_eq!(devtools_port(Some("12345".into())), "12345");
        // "0" is the documented way to keep the port closed
        assert_eq!(devtools_port(Some("0".into())), "0");
        let picked: u16 = devtools_port(None).parse().expect("a numeric port");
        assert!(picked >= 1024, "an ephemeral port, not a privileged one");
    }

    #[test]
    fn data_root_is_a_dedicated_child_of_the_app_data_dir() {
        assert_eq!(
            helper_data_root(Path::new("/tmp/tlb-data")),
            PathBuf::from("/tmp/tlb-data/browser-cef")
        );
    }

    #[test]
    fn helper_executable_requires_the_inner_macos_binary() {
        let tmp = std::env::temp_dir().join(format!("tlb-cef-helper-{}", std::process::id()));
        let bundle = tmp.join("trilobite-cef-c0.app");
        std::fs::create_dir_all(bundle.join("Contents/MacOS")).expect("create fake bundle");
        // A bundle directory alone is not launchable.
        assert_eq!(helper_executable(&bundle), None);
        let exe = bundle.join("Contents/MacOS/trilobite-cef-c0");
        std::fs::write(&exe, b"#!/bin/sh\nexit 0\n").expect("write fake executable");
        assert_eq!(helper_executable(&bundle), Some(exe));
        let _ = std::fs::remove_dir_all(&tmp);
    }
}
