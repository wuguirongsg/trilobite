//! Trusted Markdown result UI. It receives result data, never voice credentials.
use std::sync::Mutex;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tauri::{webview::NewWindowResponse, Emitter, Manager, State, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
#[cfg(target_os = "macos")]
use tauri::TitleBarStyle;
use crate::state::AppState;
use tauri_plugin_dialog::DialogExt;
use base64::Engine;

const LABEL: &str = "voice-results";
static SELECTION: Mutex<Option<Selection>> = Mutex::new(None);
static LIFECYCLE: Mutex<()> = Mutex::new(());
static LAST_AUTOMATIC_TURN: Mutex<String> = Mutex::new(String::new());
static CONTENT_LEASE: Mutex<Option<(u16, String)>> = Mutex::new(None);

#[derive(Clone, Deserialize, Serialize)]
pub struct Selection {
    result_id: String,
    revision: u32,
    #[serde(default)]
    automatic: bool,
    #[serde(default)]
    request_id: String,
    #[serde(default)]
    session_id: String,
    #[serde(default)]
    turn_revision: u32,
    #[serde(default)]
    window_id: String,
}

fn valid_reference(id: &str, revision: u32) -> bool {
    revision > 0 && id.len() == 32 && id.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

fn result_url(app: &tauri::AppHandle) -> Result<tauri::Url, String> {
    let main = app.get_webview_window("main").ok_or("主界面不可用")?;
    let mut url = main.url().map_err(|e| e.to_string())?.join("companion.html").map_err(|e| e.to_string())?;
    url.set_query(Some("surface=voice-results"));
    Ok(url)
}

fn same_document(url: &tauri::Url, expected: &tauri::Url) -> bool {
    url.scheme() == expected.scheme() && url.host_str() == expected.host_str()
        && url.port() == expected.port() && url.path() == expected.path()
        && url.query() == expected.query()
}

fn require_reader(window: &WebviewWindow, state: &AppState) -> Result<(), String> {
    if window.label() != LABEL {
        return crate::commands::voice::require_voice_window(window, state);
    }
    if same_document(&window.url().map_err(|e| e.to_string())?, &result_url(window.app_handle())?) {
        Ok(())
    } else {
        Err("不受信任的结果界面".into())
    }
}

async fn request(state: &AppState, path: &str, body: Value) -> Result<Value, String> {
    let port = state.runtime.sidecar_port().ok_or("语音服务未启动，请稍后重试")?;
    let token = state.voice_token.read().map_err(|e| e.to_string())?.clone();
    let response = reqwest::Client::new()
        .post(format!("http://127.0.0.1:{port}/voice{path}"))
        .bearer_auth(token).json(&body).timeout(std::time::Duration::from_secs(8))
        .send().await.map_err(|_| "无法连接语音结果服务".to_string())?;
    let ok = response.status().is_success();
    let value: Value = response.json().await.map_err(|_| "语音结果响应无法读取".to_string())?;
    if ok { Ok(value) } else {
        Err(value.pointer("/detail/message").and_then(Value::as_str).unwrap_or("结果读取失败，请从语音历史重新打开").into())
    }
}

#[tauri::command]
pub async fn voice_result_request(window: WebviewWindow, state: State<'_, AppState>, operation: String, payload: Value) -> Result<Value, String> {
    require_reader(&window, &state)?;
    if operation == "open_link" {
        let id = payload.get("result_id").and_then(Value::as_str).ok_or("缺少结果ID")?;
        let revision = payload.get("revision").and_then(Value::as_u64).filter(|r| *r <= u32::MAX as u64).ok_or("缺少版本")? as u32;
        if !valid_reference(id, revision) { return Err("结果引用无效".into()); }
        let saved = request(&state, "/results/read", json!({"result_id":id,"revision":revision})).await?;
        if saved["status"] != "saved" || saved["kind"] != "url" { return Err("网页结果不可用".into()); }
        let url = saved.pointer("/payload/url").and_then(Value::as_str).ok_or("缺少网址")?.to_owned();
        let app = window.app_handle().clone();
        let main = app.get_webview("main").ok_or("主界面不可用")?;
        crate::browser_workspace::open_browser_workspace(app.clone(), main).await?;
        for _ in 0..30 {
            if app.get_webview(crate::browser_workspace::PAGE_LABEL).is_some() { break; }
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        }
        let shell = app.get_webview(crate::browser_workspace::SHELL_LABEL).ok_or("浏览器未就绪")?;
        crate::browser_workspace::browser_navigate(app, shell, url).await?;
        return Ok(json!({"opened":true}));
    }
    let path = match operation.as_str() {
        "read" => "/results/read", "delete" => "/results/delete", "thread" => "/thread/detail",
        "presentation_lease" => "/presentations/lease",
        "presentation_poll" => "/presentations/poll",
        "presentation_report" => "/presentations/report",
        "presentation_close" => "/presentations/close",
        "presentation_export" => "/presentations/export",
        _ => return Err("不支持的结果操作".into()),
    };
    let body = if matches!(operation.as_str(), "presentation_poll" | "presentation_report" | "presentation_close") {
        let lease = payload.get("lease_id").and_then(Value::as_str).ok_or("缺少展示实例")?;
        if lease.len() != 64 || !lease.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()) {
            return Err("展示实例无效".into());
        }
        if operation == "presentation_report" {
            let message = payload.get("message").ok_or("缺少展示回执")?;
            if message.to_string().len() > 150000 { return Err("展示回执过大".into()); }
            json!({"lease_id": lease, "message": message})
        } else { json!({"lease_id": lease}) }
    } else if operation == "thread" {
        let id = payload.get("thread_id").and_then(Value::as_str).ok_or("缺少来源对话")?;
        json!({"thread_id": id, "request_id": uuid::Uuid::new_v4().to_string(), "window_id": "companion-control"})
    } else {
        let id = payload.get("result_id").and_then(Value::as_str).ok_or("缺少结果ID")?;
        let revision = payload.get("revision").and_then(Value::as_u64).filter(|r| *r <= u32::MAX as u64).ok_or("缺少文档版本")? as u32;
        if !valid_reference(id, revision) { return Err("结果引用无效".into()); }
        if operation == "presentation_lease" {
            let selection = SELECTION.lock().map_err(|e| e.to_string())?.clone();
            let display = selection.filter(|value| value.result_id == id && value.revision == revision)
                .ok_or("结果选择已变化")?;
            json!({"result_id": id, "revision": revision, "display_request_id": display.request_id})
        } else { json!({"result_id": id, "revision": revision}) }
    };
    let value = request(&state, path, body).await?;
    if operation == "presentation_lease" {
        let url = tauri::Url::parse(value["url"].as_str().ok_or("缺少资源地址")?).map_err(|_| "资源地址无效")?;
        let lease = value["lease_id"].as_str().ok_or("缺少展示实例")?;
        if url.scheme() != "http" || url.host_str() != Some("127.0.0.1")
            || url.port().is_none() || lease.len() != 64 || !url.path().starts_with(&format!("/{lease}/")) {
            return Err("不受信任的展示资源".into());
        }
        *CONTENT_LEASE.lock().map_err(|e| e.to_string())? = Some((url.port().unwrap(), lease.into()));
    }
    Ok(value)
}

fn permitted_content(url: &tauri::Url) -> bool {
    if url.scheme() == "blob" {
        return CONTENT_LEASE.lock().map(|value| value.is_some()).unwrap_or(false);
    }
    if url.scheme() != "http" || url.host_str() != Some("127.0.0.1") { return false; }
    CONTENT_LEASE.lock().ok().and_then(|v| v.clone()).is_some_and(|(port, lease)|
        url.port() == Some(port) && url.path().starts_with(&format!("/{lease}/")))
}

pub async fn show_from_host(
    axum::extract::State(host): axum::extract::State<crate::host_api::HostState>,
    axum::Json(payload): axum::Json<Value>,
) -> Result<axum::Json<Value>, (axum::http::StatusCode, String)> {
    let result = async {
        let display_id = format!("main-{}", uuid::Uuid::new_v4());
        let selection: Selection = serde_json::from_value(json!({"result_id":payload["result_id"], "revision":payload["revision"], "request_id":display_id}))
            .map_err(|_| "无效结果引用".to_string())?;
        let main = host.app.get_webview_window("main").ok_or("主界面不可用")?;
        let opened = open_voice_result_window(host.app.clone(), main, host.app.state::<AppState>(), selection).await?;
        Ok::<Value, String>(json!({"opened":opened,"display_request_id":display_id}))
    }.await.map_err(|error| (axum::http::StatusCode::BAD_REQUEST, error))?;
    Ok(axum::Json(result))
}

pub async fn link_from_host(
    axum::extract::State(host): axum::extract::State<crate::host_api::HostState>,
    axum::Json(payload): axum::Json<Value>,
) -> Result<axum::Json<Value>, (axum::http::StatusCode, String)> {
    let main = host.app.get_webview_window("main").ok_or((axum::http::StatusCode::BAD_REQUEST, "主界面不可用".to_owned()))?;
    let value = voice_result_request(main, host.app.state::<AppState>(), "open_link".into(), payload).await
        .map_err(|error| (axum::http::StatusCode::BAD_REQUEST, error))?;
    Ok(axum::Json(value))
}

#[tauri::command]
pub fn voice_result_selection(window: WebviewWindow, state: State<'_, AppState>) -> Result<Option<Selection>, String> {
    require_reader(&window, &state)?;
    Ok(SELECTION.lock().map_err(|e| e.to_string())?.clone())
}

#[tauri::command]
pub async fn export_voice_result(app: tauri::AppHandle, window: WebviewWindow, state: State<'_, AppState>, result_id: String, revision: u32) -> Result<bool, String> {
    require_reader(&window, &state)?;
    if !valid_reference(&result_id, revision) { return Err("结果引用无效".into()); }
    let value = request(&state, "/results/read", json!({"result_id": result_id, "revision": revision})).await?;
    if value["status"] == "deleted" { return Err("文档已删除，无法导出".into()); }
    let title: String = value["title"].as_str().unwrap_or("对话结果").chars().take(120)
        .map(|c| if c.is_control() || "/\\:*?\"<>|".contains(c) { '_' } else { c }).collect();
    let interactive = value["kind"] == "presentation";
    let (content, extension, filter) = if interactive {
        let package = request(&state, "/presentations/export", json!({"result_id": result_id, "revision": revision})).await?;
        let bytes = base64::engine::general_purpose::STANDARD.decode(package["bytes_base64"].as_str().ok_or("展示包无法读取")?)
            .map_err(|_| "展示包编码无效")?;
        (bytes, "zip", "Presentation package")
    } else {
        (value["markdown"].as_str().ok_or("文档正文无法读取")?.as_bytes().to_vec(), "md", "Markdown")
    };
    let (sender, receiver) = tokio::sync::oneshot::channel();
    app.dialog().file().set_file_name(format!("{title}.{extension}")).add_filter(filter, &[extension])
        .save_file(move |file| { let _ = sender.send(file); });
    let Some(file) = receiver.await.map_err(|_| "导出已取消")? else { return Ok(false); };
    let path = file.into_path().map_err(|_| "请选择本地文件路径")?;
    tauri::async_runtime::spawn_blocking(move || std::fs::write(path, content))
        .await.map_err(|_| "导出写入失败")?.map_err(|_| "无法保存文档，请检查目录权限")?;
    Ok(true)
}

#[tauri::command]
pub async fn open_voice_result_window(app: tauri::AppHandle, window: WebviewWindow, state: State<'_, AppState>, selection: Selection) -> Result<bool, String> {
    if selection.automatic {
        crate::commands::voice::require_voice_window(&window, &state)?;
    } else {
        require_reader(&window, &state)?;
    }
    if !valid_reference(&selection.result_id, selection.revision) { return Err("结果引用无效".into()); }
    if selection.automatic {
        if selection.window_id != window.label() { return Err("展示来源不匹配".into()); }
        request(&state, "/results/validate", json!({
            "result_id":selection.result_id, "revision":selection.revision,
            "request_id":selection.request_id, "session_id":selection.session_id,
            "turn_revision":selection.turn_revision, "window_id":selection.window_id,
        })).await?;
    }
    let _guard = LIFECYCLE.lock().map_err(|e| e.to_string())?;
    if let Some(result) = app.get_webview_window(LABEL) {
        // Closing is a view decision: later updates of that same reply cannot
        // reopen it. A new reply or explicit history click may show it again.
        if selection.automatic && !result.is_visible().unwrap_or(false)
            && *LAST_AUTOMATIC_TURN.lock().map_err(|e| e.to_string())? == selection.request_id {
            return Ok(false);
        }
        if selection.automatic {
            *LAST_AUTOMATIC_TURN.lock().map_err(|e| e.to_string())? = selection.request_id.clone();
        }
        *SELECTION.lock().map_err(|e| e.to_string())? = Some(selection.clone());
        let automatic = selection.automatic;
        result.emit("voice-result-selected", selection).map_err(|e| e.to_string())?;
        result.show().map_err(|e| e.to_string())?;
        if !automatic {
            result.unminimize().map_err(|e| e.to_string())?;
            result.set_focus().map_err(|e| e.to_string())?;
        }
        return Ok(true);
    }
    let url = result_url(&app)?;
    let permitted = url.clone();
    let target = match url.scheme() {
        "tauri" => WebviewUrl::App("companion.html?surface=voice-results".into()),
        "http" | "https" => WebviewUrl::External(url),
        _ => WebviewUrl::CustomProtocol(url),
    };
    let focus = !selection.automatic;
    if selection.automatic {
        *LAST_AUTOMATIC_TURN.lock().map_err(|e| e.to_string())? = selection.request_id.clone();
    }
    *SELECTION.lock().map_err(|e| e.to_string())? = Some(selection);
    let result = WebviewWindowBuilder::new(&app, LABEL, target)
        .title("对话结果 · Trilobite").inner_size(1000.0, 760.0).min_inner_size(640.0, 460.0)
        .focused(focus)
        .on_navigation(move |url| same_document(url, &permitted) || permitted_content(url))
        .on_new_window(|_, _| NewWindowResponse::Deny)
        .build().map_err(|e| e.to_string())?;
    // 与工作台一致：标题栏叠加到内容之上、系统标题留空。文档标题、版本描述和右上角
    // 操作菜单全部由前端绘制——原生标题栏放不下两行文字，也放不了菜单按钮。
    #[cfg(target_os = "macos")]
    {
        let _ = result.set_title_bar_style(TitleBarStyle::Overlay);
        let _ = result.set_title("");
        let window = result.clone();
        tauri::async_runtime::spawn(async move {
            // macOS 会在首次显示/聚焦后再次布局原生标题栏，延迟到布局完成再摆交通灯。
            tokio::time::sleep(std::time::Duration::from_millis(300)).await;
            let _ = crate::position_macos_traffic_lights(&window);
        });
    }
    let handle = app.clone();
    result.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close();
            if let Some(result) = handle.get_webview_window(LABEL) {
                let _ = result.emit("voice-result-hidden", ());
                let _ = result.hide();
            }
        }
    });
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn references_and_navigation_are_restricted() {
        assert!(valid_reference("0123456789abcdef0123456789abcdef", 1));
        assert!(!valid_reference("../../other", 1));
        assert!(!valid_reference("0123456789abcdef0123456789abcdef", 0));
        let expected = tauri::Url::parse("trilobite-ui://localhost/nonce/companion.html?surface=voice-results").unwrap();
        assert!(same_document(&expected, &expected));
        for url in ["https://evil.test/companion.html?surface=voice-results", "trilobite-ui://localhost/other/companion.html?surface=voice-results", "trilobite-ui://localhost/nonce/companion.html"] {
            assert!(!same_document(&tauri::Url::parse(url).unwrap(), &expected));
        }
    }
}
