//! Agent 日程面板的 Host 侧转发。
//!
//! 与伙伴消息一致：UI 不直连 sidecar，由 Host 带 host token 转发。
//! 这样日程与授权档位不会被任意前端页面直接改写。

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
    Ok((format!("http://127.0.0.1:{port}/internal/schedule"), token))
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
    let response = request.send().await.map_err(|e| format!("日程请求失败：{e}"))?;
    if !response.status().is_success() {
        let status = response.status();
        let text = response.text().await.unwrap_or_default();
        return Err(format!("日程请求失败（{status}）：{text}"));
    }
    response
        .json()
        .await
        .map_err(|_| "日程响应不是合法 JSON".to_string())
}

/// 面板首屏：开关、心跳、条目与待处理统计一次取回。
#[tauri::command]
pub async fn schedule_overview(state: State<'_, AppState>) -> Result<Value, String> {
    send(&state, "/overview", reqwest::Method::GET, None).await
}

/// 所有写操作走一个入口，按 action 分派到对应端点。
#[tauri::command]
pub async fn schedule_command(payload: Value, state: State<'_, AppState>) -> Result<Value, String> {
    let action = payload.get("action").and_then(|v| v.as_str()).unwrap_or("");
    let id = payload.get("schedule_id").and_then(|v| v.as_str()).unwrap_or("");
    let body = payload.get("body").cloned().filter(|v| !v.is_null());
    match action {
        "create" => {
            send(&state, "/create", reqwest::Method::POST, Some(body.unwrap_or_else(|| json!({})))).await
        }
        "update" if !id.is_empty() => {
            send(&state, &format!("/{id}"), reqwest::Method::PATCH, Some(body.unwrap_or_else(|| json!({})))).await
        }
        "delete" if !id.is_empty() => {
            send(&state, &format!("/{id}"), reqwest::Method::DELETE, None).await
        }
        "pause" | "resume" | "run" if !id.is_empty() => {
            send(&state, &format!("/{id}/{action}"), reqwest::Method::POST, Some(json!({}))).await
        }
        // 日程自己的对话线程：面板对话框读它，用户发消息写在同一条线程上。
        "messages" if !id.is_empty() => {
            send(&state, &format!("/{id}/messages"), reqwest::Method::GET, None).await
        }
        "send" if !id.is_empty() => {
            send(
                &state,
                &format!("/{id}/messages"),
                reqwest::Method::POST,
                Some(body.unwrap_or_else(|| json!({}))),
            )
            .await
        }
        "enabled" => {
            send(&state, "/enabled", reqwest::Method::POST, Some(body.unwrap_or_else(|| json!({})))).await
        }
        "calendar" => {
            let start = payload.get("start").and_then(|v| v.as_f64()).unwrap_or(0.0);
            let end = payload.get("end").and_then(|v| v.as_f64()).unwrap_or(0.0);
            send(
                &state,
                &format!("/calendar?start={start}&end={end}"),
                reqwest::Method::GET,
                None,
            )
            .await
        }
        "runs" if !id.is_empty() => {
            send(&state, &format!("/{id}/runs"), reqwest::Method::GET, None).await
        }
        "trace" if !id.is_empty() => {
            let after = payload
                .get("after_seq")
                .and_then(|v| v.as_u64())
                .unwrap_or(0);
            send(
                &state,
                &format!("/runs/{}/trace?after_seq={}", id, after),
                reqwest::Method::GET,
                None,
            )
            .await
        }
        _ => Err(format!("未知的日程操作：{action}")),
    }
}


/// 取走尚未投递的提醒（sidecar 侧取走即标记，避免重复弹）。
async fn fetch_pending_notifications(app: &tauri::AppHandle) -> Result<Vec<Value>, String> {
    use tauri::Manager;

    let state = app.state::<AppState>();
    let port = state
        .runtime
        .sidecar_port()
        .ok_or("sidecar is not running")?;
    let token = state
        .host_token
        .lock()
        .map_err(|e| e.to_string())?
        .clone()
        .ok_or("host token is not ready")?;

    let response = reqwest::Client::new()
        .get(format!(
            "http://127.0.0.1:{port}/internal/schedule/pending_notifications"
        ))
        .header("x-tlb-host-token", token)
        .timeout(std::time::Duration::from_secs(10))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !response.status().is_success() {
        return Err(format!("pending_notifications {}", response.status()));
    }
    let payload: Value = response.json().await.map_err(|e| e.to_string())?;
    Ok(payload
        .get("items")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default())
}

/// 后台轮询提醒队列并弹系统通知。
///
/// 放在 Host 侧而不是 UI：窗口隐藏到托盘后 webview 的定时器会被节流，
/// 而 Rust 进程常驻不受影响。取走即标记，所以这里失败最多丢一条通知，不会重复骚扰。
pub fn spawn_reminder_loop(app: tauri::AppHandle) {
    use tauri_plugin_notification::NotificationExt;

    tauri::async_runtime::spawn(async move {
        // 给 sidecar 启动留时间，避免一开始刷日志
        tokio::time::sleep(std::time::Duration::from_secs(20)).await;
        loop {
            if let Ok(items) = fetch_pending_notifications(&app).await {
                for item in items {
                    let title = item
                        .get("title")
                        .and_then(|v| v.as_str())
                        .unwrap_or("日程提醒");
                    let summary = item
                        .get("summary")
                        .and_then(|v| v.as_str())
                        .unwrap_or("");
                    let body = if summary.is_empty() { "到点了" } else { summary };
                    if let Err(err) = app
                        .notification()
                        .builder()
                        .title(title)
                        .body(body)
                        .show()
                    {
                        eprintln!("schedule notification failed: {err}");
                    }
                }
            }
            tokio::time::sleep(std::time::Duration::from_secs(30)).await;
        }
    });
}
