//! Native verification host for the manual browser only. No AppState,
//! keychain, sidecar, model, file tools, or production-data migration.
//! Run with explicit absolute TRILOBITE_UI_DIST and TRILOBITE_DATA_DIR.
use std::path::PathBuf;
use tauri::{WebviewUrl, WebviewWindowBuilder};
use tlb_tauri::{browser_workspace, ui_serving};

fn main() {
    let data_root =
        PathBuf::from(std::env::var("TRILOBITE_DATA_DIR").expect("explicit test data root"));
    assert!(data_root.is_absolute() && data_root.is_dir());
    let dist = PathBuf::from(std::env::var("TRILOBITE_UI_DIST").expect("explicit built UI root"));
    let serving = ui_serving::UiServingConfig::from_dist_root(&dist).expect("valid UI dist");
    let main_url = serving.window_url().unwrap();
    let mut context = tauri::generate_context!();
    context.config_mut().app.windows.clear();
    context.config_mut().identifier = "com.trilobite.browser-smoke".into();
    tauri::Builder::default()
        .manage(browser_workspace::BrowserWorkspaceState { data_root })
        .register_uri_scheme_protocol(browser_workspace::DEMO_SCHEME, |_, request| browser_workspace::demo_response(request))
        .register_uri_scheme_protocol(ui_serving::UI_SCHEME, move |_, request| {
            if request.uri().path() == format!("/{}/", serving.nonce()) {
                tauri::http::Response::builder()
                    .header("Content-Type", "text/html; charset=utf-8")
                    .body(br#"<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Browser smoke host</title><body style="font:18px system-ui;padding:32px"><h1>Browser smoke host</h1><p>No sidecar, model or credential access.</p><button onclick="window.__TAURI_INTERNALS__.invoke('open_browser_workspace').catch(e=>document.querySelector('p').textContent=String(e))">Open manual browser</button></body></html>"#.to_vec()).unwrap()
            } else { serving.handle_request(request) }
        })
        .invoke_handler(tauri::generate_handler![
            browser_workspace::open_browser_workspace,
            browser_workspace::browser_attach,
            browser_workspace::browser_navigate,
            browser_workspace::browser_manual_action,
        ])
        .setup(move |app| {
            WebviewWindowBuilder::new(app, "main", WebviewUrl::CustomProtocol(main_url))
                .title("Browser smoke host — no credentials")
                .inner_size(640.0, 360.0)
                .build()?;
            Ok(())
        })
        .run(context)
        .expect("manual browser smoke host");
}
