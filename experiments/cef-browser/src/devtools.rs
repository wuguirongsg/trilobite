//! Minimal Chrome DevTools Protocol client.
//!
//! Injection goes through the browser's own input pipeline — the same path
//! Playwright uses — because that is what makes the page see `isTrusted: true`.
//! Two deliberate constraints shape this module:
//!
//! * **Only the `Input` domain is used, and no domain is ever enabled.**
//!   `Runtime.enable` is the well-known "a debugger is attached" tell that bot
//!   detection probes for; a bare socket that only dispatches input leaves
//!   nothing of the sort behind.
//! * **Connections are short-lived.** One is opened per action and closed when
//!   the action finishes, so nothing stays attached while the user drives.
//!
//! The transport is hand-written to avoid a new dependency: on loopback we need
//! a `GET /json/list`, a WebSocket upgrade, and masked text frames — nothing
//! more, and the frame codec is unit-tested in `lib.rs`.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

use base64::engine::general_purpose::STANDARD as BASE64;
use base64::Engine as _;
use serde_json::Value;
use trilobite_cef_c0::{
    debug_port, devtools_http_get, devtools_target, devtools_ws_upgrade, http_body,
    http_content_length, page_handover, ws_parse_frame, ws_text_frame, CdpStep,
};

const IO_TIMEOUT: Duration = Duration::from_secs(5);
/// DevTools sockets are loopback-only, so this only has to be non-repeating.
const NONCE: u32 = 0x9e37_79b9;
/// How long to let the page settle after the last command, before the host takes
/// its next look at the page.
const SETTLE: Duration = Duration::from_millis(55);
const MAX_HEAD: usize = 8192;

/// Read one HTTP response off a short-lived connection.
///
/// Chromium's DevTools server may keep the socket open after answering, so a
/// read timeout ends the read rather than failing it: the body length comes from
/// the headers, not from end-of-stream.
fn http_response(port: u16, path: &str) -> Result<Vec<u8>, String> {
    let host = format!("127.0.0.1:{port}");
    let mut stream = TcpStream::connect(&host).map_err(|error| format!("连接调试端口失败：{error}"))?;
    stream.set_read_timeout(Some(IO_TIMEOUT)).map_err(|error| error.to_string())?;
    stream
        .write_all(devtools_http_get(&host, path).as_bytes())
        .map_err(|error| error.to_string())?;
    let mut raw = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(read) => raw.extend_from_slice(&chunk[..read]),
            Err(error)
                if matches!(
                    error.kind(),
                    std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
                ) =>
            {
                break
            }
            Err(error) => return Err(format!("读取调试端口出错：{error}")),
        }
        if let Some(head) = raw.windows(4).position(|window| window == b"\r\n\r\n") {
            let declared = http_content_length(&raw[..head]).unwrap_or(0);
            if raw.len() >= head + 4 + declared {
                break;
            }
        }
        if raw.len() > 1 << 20 {
            break;
        }
    }
    Ok(raw)
}

fn http_json(port: u16, path: &str) -> Result<Value, String> {
    let raw = http_response(port, path)?;
    let seen = String::from_utf8_lossy(&raw[..raw.len().min(240)]).to_string();
    let body = http_body(&raw).ok_or_else(|| format!("调试端口响应没有正文：{seen}"))?;
    serde_json::from_slice(body)
        .map_err(|error| format!("调试端口响应不是 JSON：{error}：{seen}"))
}

/// Which websocket to talk to for the page the user is looking at.
fn content_page(port: u16, content_url: &str) -> Result<String, String> {
    let list = http_json(port, "/json/list")?;
    let targets = list.as_array().ok_or_else(|| "调试目标列表格式异常".to_string())?;
    devtools_target(targets, content_url).ok_or_else(|| "找不到内容页的调试目标".to_string())
}

struct Socket {
    stream: TcpStream,
    buffer: Vec<u8>,
    next_id: i64,
}

impl Socket {
    fn open(port: u16, ws_url: &str) -> Result<Socket, String> {
        let host = format!("127.0.0.1:{port}");
        let path = ws_url
            .split_once("://")
            .and_then(|(_, rest)| rest.find('/').map(|at| &rest[at..]))
            .ok_or_else(|| "调试目标地址格式异常".to_string())?;
        let mut stream =
            TcpStream::connect(&host).map_err(|error| format!("连接调试目标失败：{error}"))?;
        stream.set_read_timeout(Some(IO_TIMEOUT)).map_err(|error| error.to_string())?;
        stream.set_write_timeout(Some(IO_TIMEOUT)).map_err(|error| error.to_string())?;
        let key = BASE64.encode(NONCE.to_be_bytes());
        stream
            .write_all(devtools_ws_upgrade(&host, path, &key).as_bytes())
            .map_err(|error| error.to_string())?;

        // The 101 may arrive split across reads, so collect until the header ends.
        let mut head = Vec::new();
        let mut chunk = [0u8; 512];
        loop {
            let read = stream
                .read(&mut chunk)
                .map_err(|error| format!("WebSocket 握手失败：{error}"))?;
            if read == 0 {
                return Err("WebSocket 握手连接被关闭".to_string());
            }
            head.extend_from_slice(&chunk[..read]);
            if let Some(at) = head.windows(4).position(|window| window == b"\r\n\r\n") {
                let status = String::from_utf8_lossy(&head[..at]).to_string();
                if !status.starts_with("HTTP/1.1 101") {
                    return Err(format!("WebSocket 握手被拒绝：{}", status.lines().next().unwrap_or_default()));
                }
                return Ok(Socket { stream, buffer: head[at + 4..].to_vec(), next_id: 0 });
            }
            if head.len() > MAX_HEAD {
                return Err("WebSocket 握手响应异常".to_string());
            }
        }
    }

    fn next_payload(&mut self) -> Result<Vec<u8>, String> {
        loop {
            if let Some(frame) = ws_parse_frame(&self.buffer) {
                self.buffer.drain(..frame.consumed);
                match frame.opcode {
                    0x1 | 0x2 => return Ok(frame.payload),
                    // ping/pong/close carry nothing we need
                    _ => continue,
                }
            }
            let mut chunk = [0u8; 8192];
            let read = self
                .stream
                .read(&mut chunk)
                .map_err(|error| format!("读取调试响应失败：{error}"))?;
            if read == 0 {
                return Err("调试连接已关闭".to_string());
            }
            self.buffer.extend_from_slice(&chunk[..read]);
        }
    }

    fn call(&mut self, method: &str, params: &Value) -> Result<(), String> {
        self.next_id += 1;
        let payload =
            serde_json::json!({ "id": self.next_id, "method": method, "params": params }).to_string();
        self.stream
            .write_all(&ws_text_frame(payload.as_bytes(), NONCE))
            .map_err(|error| error.to_string())?;
        loop {
            let raw = self.next_payload()?;
            let value: Value =
                serde_json::from_slice(&raw).map_err(|error| format!("调试响应不是 JSON：{error}"))?;
            if value.get("id").and_then(Value::as_i64) != Some(self.next_id) {
                continue;
            }
            if let Some(error) = value.get("error") {
                return Err(format!("调试命令被拒绝：{error}"));
            }
            return Ok(());
        }
    }
}

/// Run the paced steps against the content page, returning how many commands went
/// out. Aborts as soon as the user takes the page over, which is what makes
/// 「接管即停」 real rather than a promise.
pub fn inject(steps: &[CdpStep], content_url: &str) -> Result<usize, String> {
    let port = debug_port();
    if port == 0 {
        return Err("未启用调试端口，无法注入。".to_string());
    }
    if page_handover() {
        return Err("已交给你操作，动作未执行。".to_string());
    }
    let target = content_page(port, content_url)?;
    let mut socket = Socket::open(port, &target)?;
    let mut sent = 0usize;
    for step in steps {
        if page_handover() {
            return Err("已交给你操作，动作已中止。".to_string());
        }
        if step.delay_ms > 0 {
            std::thread::sleep(Duration::from_millis(step.delay_ms));
        }
        socket.call(step.method, &step.params)?;
        sent += 1;
    }
    std::thread::sleep(SETTLE);
    Ok(sent)
}
