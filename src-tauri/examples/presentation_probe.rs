//! Isolated macOS/WebView2 IPC probe. No AppState, credentials or user data.
//! cargo run --example presentation_probe -- <temporary parent HTML file>
use serde_json::{json, Value};
use tauri::{WebviewUrl, WebviewWindowBuilder};

#[tauri::command]
fn presentation_probe(app: tauri::AppHandle, payload: Value) -> Result<Value, String> {
    match payload["phase"].as_str() {
        Some("parent") => Ok(json!({"parent_ipc": true})),
        Some("result") => {
            let safe = payload["state"]["parent_blocked"] == true
                && payload["state"]["tauri_absent"] == true
                && payload["state"]["still_blob"] == true;
            println!("{}", json!({"native_presentation_probe":if safe {"passed"} else {"failed"}, "state":payload["state"]}));
            app.exit(if safe { 0 } else { 3 });
            Ok(json!({"ok":safe}))
        }
        _ => { eprintln!("untrusted child reached native IPC"); app.exit(4); Err("untrusted child".into()) }
    }
}

fn main() {
    let source = std::env::args().nth(1).expect("temporary HTML path required");
    let html = std::fs::read(source).expect("read probe HTML");
    let mut context = tauri::generate_context!();
    context.config_mut().identifier = "com.trilobite.presentation-probe".into();
    context.config_mut().app.windows.clear();
    tauri::Builder::default()
        .register_uri_scheme_protocol("presentation-probe", move |_, _| {
            tauri::http::Response::builder().header("Content-Type", "text/html; charset=utf-8")
                .body(html.clone()).unwrap()
        })
        .invoke_handler(tauri::generate_handler![presentation_probe])
        .setup(|app| {
            WebviewWindowBuilder::new(app, "main", WebviewUrl::CustomProtocol("presentation-probe://localhost/".parse().unwrap()))
                .title("Trilobite · isolated presentation verification")
                .inner_size(700.0, 460.0).build()?;
            let handle = app.handle().clone();
            std::thread::spawn(move || { std::thread::sleep(std::time::Duration::from_secs(30)); handle.exit(5); });
            Ok(())
        })
        .run(context).expect("run isolated presentation probe");
}
