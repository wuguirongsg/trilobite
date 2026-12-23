//! C2: managed launch of the CEF browser helper.
//!
//! The helper (`apps/browser`, packaged as `trilobite-cef-c0.app`)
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
    #[cfg(target_os = "macos")]
    pub fn shutdown(&self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }

    /// Windows: CEF runs renderer, GPU and utility processes beneath the host.
    /// Killing only the host would orphan them, so take the whole tree.
    #[cfg(not(target_os = "macos"))]
    pub fn shutdown(&self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let pid = child.id().to_string();
                let _ = Command::new("taskkill")
                    .args(["/PID", pid.as_str(), "/T", "/F"])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
                let _ = child.wait();
            }
        }
    }
}

/// Where a resolved bundle came from, so a launch can be traced back to a path.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum HelperOrigin {
    ExplicitEnv,
    ExeDir,
    DevBuild,
    DataRoot,
}

impl HelperOrigin {
    fn as_str(self) -> &'static str {
        match self {
            HelperOrigin::ExplicitEnv => "TLB_CEF_HELPER",
            HelperOrigin::ExeDir => "exe-dir",
            HelperOrigin::DevBuild => "dev-build",
            HelperOrigin::DataRoot => "data-root",
        }
    }
}

/// A resolved bundle plus the candidate that produced it.
#[derive(Debug, Clone)]
struct HelperResolution {
    bundle: PathBuf,
    origin: HelperOrigin,
}

/// macOS ships a bundle directory; Windows ships a plain directory holding the
/// executable next to the `libcef.dll` it loads. Only the leaf name differs — the
/// search order stays identical on both platforms.
#[cfg(target_os = "macos")]
const HELPER_DIR_NAME: &str = "trilobite-cef-c0.app";
#[cfg(not(target_os = "macos"))]
const HELPER_DIR_NAME: &str = "trilobite-cef-c0";

/// Candidate bundles in priority order.
///
/// The data root copy is deliberately last: it survives `cargo clean` and disk
/// cleanup, but it can lag behind a fresh development build, so a dev build
/// always wins while it exists. That keeps the fallback a safety net instead of
/// a way to silently run an older browser.
fn helper_candidates(
    exe_dir: Option<&Path>,
    cwd: Option<&Path>,
    app_data_root: Option<&Path>,
) -> Vec<(PathBuf, HelperOrigin)> {
    let mut candidates = Vec::new();
    if let Some(dir) = exe_dir {
        candidates.push((dir.join("cef").join(HELPER_DIR_NAME), HelperOrigin::ExeDir));
        candidates.push((dir.join(HELPER_DIR_NAME), HelperOrigin::ExeDir));
    }
    if let Some(dir) = cwd {
        let mut current = Some(dir);
        while let Some(level) = current {
            for path in ["apps/browser/target/c0-bundle", "experiments/cef-browser/target/c0-bundle"] {
                candidates.push((level.join(path).join(HELPER_DIR_NAME), HelperOrigin::DevBuild));
            }
            current = level.parent();
        }
    }
    if let Some(root) = app_data_root {
        candidates.push((
            helper_data_root(root).join(HELPER_DIR_NAME),
            HelperOrigin::DataRoot,
        ));
    }
    candidates
}

/// Resolve the helper bundle, reporting every candidate checked on failure.
fn resolve_helper_bundle(app_data_root: Option<&Path>) -> Result<HelperResolution, Vec<String>> {
    let mut searched = Vec::new();
    if let Some(raw) = std::env::var_os("TLB_CEF_HELPER") {
        let candidate = PathBuf::from(raw);
        if candidate.is_dir() {
            return Ok(HelperResolution {
                bundle: candidate,
                origin: HelperOrigin::ExplicitEnv,
            });
        }
        searched.push(candidate.display().to_string());
    }
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(Path::to_path_buf));
    let cwd = std::env::current_dir().ok();
    for (candidate, origin) in helper_candidates(exe_dir.as_deref(), cwd.as_deref(), app_data_root)
    {
        if candidate.is_dir() {
            return Ok(HelperResolution {
                bundle: candidate,
                origin,
            });
        }
        // Walking up from the cwd yields many misses; keep the report readable.
        if searched.len() < 8 {
            searched.push(candidate.display().to_string());
        }
    }
    Err(searched)
}

/// The framework needs the inner `Contents/MacOS/<name>` executable, not the
/// bundle directory, when launched directly.
#[cfg(target_os = "macos")]
fn helper_executable(bundle: &Path) -> Option<PathBuf> {
    let name = bundle.file_stem()?.to_str()?;
    let exe = bundle.join("Contents/MacOS").join(name);
    exe.is_file().then_some(exe)
}

/// On Windows the executable sits at the top of the helper directory, beside the
/// `libcef.dll` the loader resolves relative to it.
#[cfg(not(target_os = "macos"))]
fn helper_executable(bundle: &Path) -> Option<PathBuf> {
    let exe = bundle.join("trilobite-cef-c0.exe");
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

/// Result of a browser entry request, returned to the UI so that a WebKit
/// fallback is visible instead of silent.
#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserOpenOutcome {
    /// "cef" when the helper launched or was reused, "webkit-fallback" otherwise.
    pub backend: &'static str,
    /// Whether a helper process is live right now.
    pub running: bool,
    /// Bundle that was (or would be) launched.
    pub helper: Option<String>,
    /// Which candidate matched: TLB_CEF_HELPER / exe-dir / dev-build / data-root.
    pub origin: Option<String>,
    /// Why the WebKit workspace was used instead.
    pub reason: Option<String>,
    /// Candidates checked before giving up, so the UI can show a repair hint.
    pub searched: Vec<String>,
}

fn cef_outcome(found: &HelperResolution, running: bool) -> BrowserOpenOutcome {
    BrowserOpenOutcome {
        backend: "cef",
        running,
        helper: Some(found.bundle.display().to_string()),
        origin: Some(found.origin.as_str().to_string()),
        reason: None,
        searched: Vec::new(),
    }
}

/// Why the entry could not use the CEF host, worded for the platform that can
/// act on it. macOS has a WebKit workspace to fall back to; Windows has no
/// embedded fallback, so the hint names the directory to populate instead.
#[cfg(target_os = "macos")]
const FALLBACK_REASON: &str =
    "未找到 Tbrowser 打包产物 trilobite-cef-c0.app，已回退到 WebKit 浏览器工作区；运行 scripts/tbrowser-build.sh 可重建。";
#[cfg(not(target_os = "macos"))]
const FALLBACK_REASON: &str =
    "未找到 Tbrowser 宿主目录 trilobite-cef-c0（Windows 没有 WebKit 回退路径）。请在 apps/browser 构建后，把可执行文件与 CEF 运行库一起放到数据根下的 browser-cef/trilobite-cef-c0。";

fn fallback_outcome(searched: Vec<String>) -> BrowserOpenOutcome {
    BrowserOpenOutcome {
        backend: "webkit-fallback",
        running: false,
        helper: None,
        origin: None,
        reason: Some(FALLBACK_REASON.to_string()),
        searched,
    }
}

/// Open the browser workspace on the CEF helper, falling back to WebKit.
#[tauri::command]
pub async fn open_cef_browser_workspace(
    app: tauri::AppHandle,
    webview: tauri::Webview,
    state: tauri::State<'_, CefHelperState>,
    locale: Option<String>,
) -> Result<BrowserOpenOutcome, String> {
    if !matches!(webview.label(), "main") {
        return Err("不允许从此页面打开浏览器工作区".into());
    }
    let app_data_root = app
        .state::<crate::browser_workspace::BrowserWorkspaceState>()
        .data_root
        .clone();
    // Reuse: bring an already-running helper forward instead of starting another.
    if state.live_pid().is_some() {
        return match resolve_helper_bundle(Some(&app_data_root)) {
            Ok(found) => {
                // macOS re-activates the bundle through LaunchServices. Windows
                // has no `open`; the helper already owns a visible window, so
                // reporting it as running is the whole job here.
                #[cfg(target_os = "macos")]
                {
                    let _ = Command::new("open").arg(&found.bundle).spawn();
                }
                Ok(cef_outcome(&found, true))
            }
            Err(searched) => {
                tracing::warn!(
                    candidates = ?searched,
                    "running CEF helper's bundle disappeared; cannot focus it"
                );
                Err("浏览器已在运行，但其打包产物已被移除：请关闭旧窗口后重试".into())
            }
        };
    }
    let resolution = match resolve_helper_bundle(Some(&app_data_root)) {
        Ok(found) => found,
        Err(searched) => {
            tracing::warn!(
                candidates = ?searched,
                "CEF helper bundle not found; falling back to the WebKit workspace"
            );
            // Windows has no embedded fallback yet: the WebKit workspace is
            // macOS-only, so opening it would replace the actionable message
            // returned below with an unrelated platform error.
            #[cfg(target_os = "macos")]
            crate::browser_workspace::open_browser_workspace(app, webview).await?;
            return Ok(fallback_outcome(searched));
        }
    };
    let executable = helper_executable(&resolution.bundle)
        .ok_or_else(|| "CEF 浏览器宿主可执行文件缺失".to_string())?;
    let data_root = helper_data_root(&app_data_root);
    std::fs::create_dir_all(&data_root).map_err(|e| format!("无法创建浏览器数据目录: {e}"))?;
    let mut child = Command::new(&executable)
        .env("TLB_CEF_DATA_ROOT", &data_root)
        .env("TLB_CEF_CHAT_PIPE", "1")
        .env("TLB_CEF_LOCALE", locale.as_deref().unwrap_or("en-US"))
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
    tracing::info!(
        helper = %resolution.bundle.display(),
        origin = resolution.origin.as_str(),
        "CEF browser helper launched"
    );
    Ok(cef_outcome(&resolution, true))
}

/// Report which backend the browser entry would use right now.
///
/// The WebKit fallback window calls this so it can say plainly that it is the
/// fallback, instead of looking like the current browser implementation.
#[tauri::command]
pub fn browser_backend_status(
    app: tauri::AppHandle,
    state: tauri::State<'_, CefHelperState>,
) -> BrowserOpenOutcome {
    let running = state.live_pid().is_some();
    let app_data_root = app
        .state::<crate::browser_workspace::BrowserWorkspaceState>()
        .data_root
        .clone();
    match resolve_helper_bundle(Some(&app_data_root)) {
        Ok(found) => cef_outcome(&found, running),
        Err(searched) => fallback_outcome(searched),
    }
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
    fn candidates_prefer_a_dev_build_over_the_stable_data_root_copy() {
        let candidates = helper_candidates(
            Some(Path::new("/app/bin")),
            Some(Path::new("/repo/src-tauri")),
            Some(Path::new("/data")),
        );
        let dev = candidates
            .iter()
            .position(|(_, origin)| *origin == HelperOrigin::DevBuild)
            .expect("a dev-build candidate");
        let stable = candidates
            .iter()
            .position(|(_, origin)| *origin == HelperOrigin::DataRoot)
            .expect("a data-root candidate");
        assert!(dev < stable, "a fresh dev build must win over the copy");
        assert_eq!(
            candidates[stable].0,
            PathBuf::from("/data/browser-cef").join(HELPER_DIR_NAME)
        );
        assert_eq!(
            candidates[0].0,
            PathBuf::from("/app/bin/cef").join(HELPER_DIR_NAME)
        );
    }

    #[test]
    fn migrated_app_build_precedes_legacy_experiment_at_each_root() {
        let candidates = helper_candidates(None, Some(Path::new("/repo")), None);
        assert_eq!(candidates[0].0, Path::new("/repo/apps/browser/target/c0-bundle").join(HELPER_DIR_NAME));
        assert_eq!(candidates[1].0, Path::new("/repo/experiments/cef-browser/target/c0-bundle").join(HELPER_DIR_NAME));
    }

    #[test]
    fn fallback_outcome_is_visible_and_actionable() {
        let outcome = fallback_outcome(vec!["/build/trilobite-cef-c0.app".into()]);
        assert_eq!(outcome.backend, "webkit-fallback");
        assert!(!outcome.running);
        assert_eq!(outcome.searched.len(), 1);
        let reason = outcome.reason.expect("a reason for the fallback");
        #[cfg(target_os = "macos")]
        assert!(reason.contains("tbrowser-build.sh"), "{reason}");
        #[cfg(not(target_os = "macos"))]
        assert!(reason.contains("browser-cef"), "{reason}");
    }

    #[test]
    fn cef_outcome_names_the_matched_candidate() {
        let found = HelperResolution {
            bundle: PathBuf::from("/data/browser-cef/trilobite-cef-c0.app"),
            origin: HelperOrigin::DataRoot,
        };
        let outcome = cef_outcome(&found, false);
        assert_eq!(outcome.backend, "cef");
        assert_eq!(outcome.origin.as_deref(), Some("data-root"));
        assert!(outcome.reason.is_none());
    }

    #[cfg(target_os = "macos")]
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

    #[cfg(not(target_os = "macos"))]
    #[test]
    fn helper_executable_requires_the_windows_binary_beside_the_dll() {
        let tmp = std::env::temp_dir().join(format!("tlb-cef-helper-win-{}", std::process::id()));
        let dir = tmp.join(HELPER_DIR_NAME);
        std::fs::create_dir_all(&dir).expect("create fake helper dir");
        // The directory alone is not launchable; the exe must sit beside libcef.dll.
        assert_eq!(helper_executable(&dir), None);
        let exe = dir.join("trilobite-cef-c0.exe");
        std::fs::write(&exe, b"stub").expect("write fake executable");
        assert_eq!(helper_executable(&dir), Some(exe));
        let _ = std::fs::remove_dir_all(&tmp);
    }
}
