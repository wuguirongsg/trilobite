//! Isolated native terminal harness: no AppState, Keychain, sidecar or user DB.
//! Start the UI dev server, then:
//! TLB_TERMINAL_SMOKE_URL=http://127.0.0.1:31421/terminal.html cargo run -p tlb-tauri --example terminal_smoke
use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};
use tlb_tauri::terminal_workspace::{self, TerminalWorkspace};

#[tauri::command]
async fn smoke_agent_send(
    state: tauri::State<'_, TerminalWorkspace>,
    session_id: String,
    epoch: u64,
    action_id: String,
    data: String,
) -> Result<usize, String> {
    let session = state.session(&session_id)?;
    tauri::async_runtime::spawn_blocking(move || {
        session.write(
            trilobite_terminal::Control::Agent,
            epoch,
            &action_id,
            data.as_bytes(),
        )
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
fn smoke_report(app: tauri::AppHandle, report: serde_json::Value) {
    println!("TERMINAL_SMOKE_RESULT={report}");
    if std::env::var("TLB_TERMINAL_SMOKE_EXIT").as_deref() == Ok("1") { app.exit(0); }
}

fn main() {
    let url: tauri::Url = std::env::var("TLB_TERMINAL_SMOKE_URL")
        .unwrap_or_else(|_| "http://127.0.0.1:31421/terminal.html".into())
        .parse()
        .expect("terminal smoke URL");
    assert_eq!(
        url.host_str(),
        Some("127.0.0.1"),
        "smoke only loads a local test UI"
    );
    assert_eq!(url.path(), "/terminal.html");
    let mut context = tauri::generate_context!();
    context.config_mut().app.windows.clear();
    let autotest = std::env::var("TLB_TERMINAL_SMOKE_AUTOTEST").as_deref() == Ok("1");
    let source = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../apps/terminal/ui/src/sessions.ts")
        .canonicalize()
        .expect("terminal UI source");
    let script = include_str!("terminal-smoke.js").replace(
        "__SOURCE_URL__",
        &serde_json::to_string(&format!("/@fs{}", source.display())).unwrap(),
    );
    tauri::Builder::default()
        .manage(TerminalWorkspace::default())
        .setup(move |app| {
            let allowed = url.clone();
            WebviewWindowBuilder::new(
                app,
                terminal_workspace::LABEL,
                WebviewUrl::External(url.clone()),
            )
            .title("Trilobite 终端 · 独立验证")
            .inner_size(1180.0, 760.0)
            .min_inner_size(680.0, 420.0)
            .on_navigation(move |url| url == &allowed)
            .on_page_load(move |window, payload| {
                if autotest && matches!(payload.event(), tauri::webview::PageLoadEvent::Finished) {
                    let _ = window.eval(&script);
                }
            })
            .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
            .build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            terminal_workspace::terminal_create,
            terminal_workspace::terminal_list,
            terminal_workspace::terminal_input,
            terminal_workspace::terminal_control,
            terminal_workspace::terminal_ack,
            terminal_workspace::terminal_resize,
            terminal_workspace::terminal_close,
            smoke_agent_send,
            smoke_report,
        ])
        .build(context)
        .expect("terminal harness")
        .run(|app, event| {
            if let tauri::RunEvent::ExitRequested { .. } = event {
                app.state::<TerminalWorkspace>().shutdown();
            }
        });
}
