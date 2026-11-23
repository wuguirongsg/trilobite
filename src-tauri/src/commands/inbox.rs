//! 应用内待办的 Host 侧转发。
//!
//! 与日程一致：UI 不直连 sidecar，由 Host 带 host token 转发，
//! 避免任意前端页面直接改写待办状态。

use serde_json::{json, Value};
use tauri::State;

use crate::AppState;

fn endpoint(state: &State<'_, AppState>) -> Result<(String, String), String> {
    let port = state.runtime.sidecar_port().ok_or("sidecar is not running")?;
    let token = state
        .host_token
        .lock()
        .map_err(|e| e.to_string())?
        .clone()
        .ok_or("host token is not ready")?;
    Ok((format!("http://127.0.0.1:{port}/internal/inbox"), token))
}

async fn send(
    state: &State<'_, AppState>,
    path: &str,
    method: reqwest::Method,
    body: Option<Value>,
) -> Result<Value, String> {
    let (base, token) = endpoint(state)?;
    let mut request = reqwest::Client::new()
        .request(method, format!("{base}{path}"))
        .header("x-tlb-host-token", token)
        .timeout(std::time::Duration::from_secs(20));
    if let Some(payload) = body {
        request = request.json(&payload);
    }
    let response = request.send().await.map_err(|e| format!("待办请求失败：{e}"))?;
    if !response.status().is_success() {
        let status = response.status();
        let text = response.text().await.unwrap_or_default();
        return Err(format!("待办请求失败（{status}）：{text}"));
    }
    response
        .json()
        .await
        .map_err(|_| "待办响应不是合法 JSON".to_string())
}

/// 列表与未处理计数一次取回（角标也用这个 counts）。
#[tauri::command]
pub async fn inbox_overview(
    status: Option<String>,
    kind: Option<String>,
    limit: Option<u32>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    let status = status.unwrap_or_else(|| "open".to_string());
    let mut path = format!("/?status={status}&limit={}", limit.unwrap_or(50));
    if let Some(kind) = kind.filter(|k| !k.is_empty()) {
        path.push_str(&format!("&kind={kind}"));
    }
    send(&state, &path, reqwest::Method::GET, None).await
}

/// 关闭一条待办：resolve（已处理）或 dismiss（忽略）。
#[tauri::command]
pub async fn inbox_command(payload: Value, state: State<'_, AppState>) -> Result<Value, String> {
    let action = payload.get("action").and_then(|v| v.as_str()).unwrap_or("");
    let id = payload
        .get("item_id")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    let resolution = payload
        .get("resolution")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    if id.is_empty() {
        return Err("缺少待办 id".to_string());
    }
    match action {
        "resolve" => {
            send(
                &state,
                &format!("/{id}/resolve"),
                reqwest::Method::POST,
                Some(json!({ "resolution": resolution })),
            )
            .await
        }
        "dismiss" => {
            send(
                &state,
                &format!("/{id}/dismiss"),
                reqwest::Method::POST,
                Some(json!({ "resolution": resolution })),
            )
            .await
        }
        _ => Err(format!("未知的待办操作：{action}")),
    }
}
