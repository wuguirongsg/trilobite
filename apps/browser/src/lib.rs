//! Pure configuration, protocol validation and toolbar policy; testable without CEF.
pub mod i18n;
pub mod toolbar_visibility;
pub mod session;
pub mod internal_pages;
pub mod bookmarks;
pub mod downloads;
use base64::{Engine, engine::general_purpose::STANDARD};
use std::path::{Path, PathBuf};
use url::{Host, Url};

/// Private-pipe/process-message protocol names shared by the host binary, the
/// render helper and the parent application. Names only; payload schemas live
/// with their validators below.
pub const SNAPSHOT_REQUEST: &str = "tlb.page.snapshot.v1";
pub const SNAPSHOT_RESULT: &str = "tlb.page.snapshot.result.v1";
pub const INVENTORY_REQUEST: &str = "tlb.page.inventory.v1";
pub const INVENTORY_RESULT: &str = "tlb.page.inventory.result.v1";
pub const ACT_REQUEST: &str = "tlb.page.act.v1";
pub const ACT_RESULT: &str = "tlb.page.act.result.v1";
pub const READ_REQUEST: &str = "tlb.page.read.v1";
pub const READ_RESULT: &str = "tlb.page.read.result.v1";
pub const EVAL_REQUEST: &str = "tlb.page.eval.v1";
pub const EVAL_RESULT: &str = "tlb.page.eval.result.v1";

pub fn fixture_url() -> String {
    let html = include_str!("../../../src-tauri/fixtures/browser-manual.html");
    format!("data:text/html;base64,{}", STANDARD.encode(html))
}

pub fn home_url() -> String {
    let html = i18n::localise_document(include_str!("../assets/home.html"));
    format!("data:text/html;base64,{}", STANDARD.encode(html))
}

pub fn settings_url() -> String {
    let html = i18n::localise_document(include_str!("../assets/settings.html"));
    format!("data:text/html;base64,{}", STANDARD.encode(html))
}

pub fn trusted_pane_url() -> String {
    const HTML: &str = include_str!("../assets/workspace.html");
    format!(
        "data:text/html;charset=utf-8;base64,{}",
        STANDARD.encode(i18n::localise_document(HTML))
    )
}

pub fn trusted_navigation_allowed(raw: &str, trusted: &str) -> bool {
    raw == trusted
}

pub fn toolbar_url() -> String {
    format!("data:text/html;charset=utf-8;base64,{}", STANDARD.encode(toolbar_html()))
}

/// The toolbar document as served to the host window.
///
/// The page runs with `script-src 'none'`, so it cannot branch on the platform
/// itself; the adjustment has to happen here, before it is encoded into a data
/// URL.
///
/// macOS runs a frameless window whose native traffic lights sit at the left of
/// the tab strip, so the top row reserves 100px for them. Other platforms also
/// run frameless, but have no native buttons there: they draw their own cluster
/// on the right, so the left reservation would be dead whitespace and the tab
/// strip reclaims it.
fn toolbar_html() -> String {
    let html = i18n::localise_document(include_str!("../assets/toolbar.html"));
    #[cfg(target_os = "macos")]
    {
        html
    }
    #[cfg(not(target_os = "macos"))]
    {
        // This platform keeps the frameless window but has no native caption
        // buttons, so the strip draws its own cluster: reclaim the
        // traffic-light gutter on the left, and make room on the right for
        // three 46px buttons plus a little breathing space.
        html.replace("padding:6px 36px 0 100px", "padding:6px 146px 0 12px")
            .replace(".winctl{display:none", ".winctl{display:flex")
            .replace("position:absolute;right:36px;top:6px", "position:absolute;right:146px;top:6px")
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum ToolbarCommand {
    Back,
    Forward,
    Reload,
    Open(String),
    TabNew,
    TabActivate(i32),
    TabClose(i32),
    Controls,
    /// Star button: add or remove the active page.
    BookmarkToggle,
    /// Library button: open or close the drop-down panel.
    BookmarkPanel,
    /// Open a saved page in a new tab.
    BookmarkOpen(u32),
    /// Reach the settings page (where bookmarks are managed) from the toolbar.
    Settings,
    /// Self-drawn caption buttons: a frameless window has no native ones on
    /// this platform, so the toolbar paints them and the host runs the
    /// matching window operation.
    WindowMinimize,
    WindowMaximize,
    WindowClose,
}

#[derive(Clone, Debug, PartialEq)]
pub enum ChatCommand {
    Send { text: String, attach: bool },
    /// Agent operates the page: the host runs the observe→act→read loop.
    Operate { text: String },
    Stop,
    Privacy,
    /// Hand control to the user: stop agent page operations until Resume.
    Handover,
    Resume,
    ClosePanel,
}

#[derive(Clone,Debug,PartialEq)]
pub struct SnapshotKey { pub id:String, pub epoch:u64, pub url:String, pub frame:String }
pub fn snapshot_current(pending:&SnapshotKey,current:&SnapshotKey,privacy:bool)->bool {
    !privacy && pending==current
}

pub fn chat_command(raw:&str,source:&str,main:bool,gesture:bool,redirect:bool,method:&str)->Option<ChatCommand> {
    if source!=trusted_pane_url() || !main || redirect || method!="GET" || raw.len()>96000 {return None}
    let url=Url::parse(raw).ok()?;
    if url.scheme()!="https" || url.host_str()!=Some("trilobite-chat.invalid") || url.port().is_some()
        || !url.username().is_empty() || url.password().is_some() || url.fragment().is_some(){return None}
    let pairs:Vec<_>=url.query_pairs().collect();
    // Dismissing this local UI changes no browser authority or page state.
    // Escape is not a Chromium activation gesture; every real control still is.
    if !(gesture || url.path() == "/close" && pairs.is_empty()) { return None; }
    match (url.path(),pairs.as_slice()) {
        ("/close",[])=>Some(ChatCommand::ClosePanel),
        ("/stop",[])=>Some(ChatCommand::Stop),
        ("/privacy",[])=>Some(ChatCommand::Privacy),
        ("/handover",[])=>Some(ChatCommand::Handover),
        ("/resume",[])=>Some(ChatCommand::Resume),
        ("/send",[(key,text)]) if key=="message" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Send{text:text.trim().into(),attach:false}),
        ("/send",[(key,text),(attach,on)]) if key=="message" && attach=="attach" && on=="on" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Send{text:text.trim().into(),attach:true}),
        ("/operate",[(key,text),(mode_name,mode_value)]) if key=="message" && mode_name=="mode" && mode_value=="operate" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Operate{text:text.trim().into()}),
        ("/operate",[(key,text),(attach,on),(mode_name,mode_value)]) if key=="message" && attach=="attach" && on=="on" && mode_name=="mode" && mode_value=="operate" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Operate{text:text.trim().into()}),
        _=>None,
    }
}

/// Renderer output is untrusted data, never a new tool/host command.
pub fn validate_snapshot(raw:&str)->Option<serde_json::Value> {
    if raw.len()>64000{return None}
    let mut page:serde_json::Value=serde_json::from_str(raw).ok()?;
    if page.get("blocked")?.as_bool()? {return None}
    let text=page.get("text")?.as_str()?;
    if text.is_empty() || text.len()>48000 || page.get("title")?.as_str()?.len()>800{return None}
    let raw_url=page.get("url")?.as_str()?;
    if raw_url.len()>8192{return None}
    let url=if raw_url=="本地测试页"{raw_url.to_string()} else {
        let mut url=Url::parse(raw_url).ok()?;
        if !matches!(url.scheme(),"http"|"https"){return None}
        url.set_query(None);url.set_fragment(None);url.set_username("").ok()?;url.set_password(None).ok()?;
        url.to_string()
    };
    page["url"]=url.into();
    Some(page)
}

/// One bounded page action. The renderer executes nothing else.
#[derive(Clone, Debug, PartialEq)]
pub enum PageAction {
    Click { reference: u32 },
    Type { reference: u32, text: String },
    Scroll { dy: i32 },
    Navigate { url: String },
    Read { selector: Option<String>, max_chars: usize },
    Eval { script: String, max_chars: usize },
    /// Answer a file chooser with files the agent named, instead of a panel.
    /// `reference` is the file input that was clicked to open it.
    Upload { reference: u32, files: Vec<String> },
}

pub const MAX_ELEMENTS: usize = 80;
pub const MAX_ACTION_TEXT: usize = 2000;
pub const MAX_ACTION_JSON: usize = 20000;
/// Longest page-text excerpt one action may pull back. Deliberately far below the
/// transport cap: this is what stops a read from dumping a whole page into the
/// model's context.
pub const MAX_READ_TEXT: usize = 20000;
pub const DEFAULT_READ_CHARS: usize = 4000;
pub const MAX_SELECTOR: usize = 200;
pub const MAX_ACTION_URL: usize = 2048;
/// Longest script one eval action may run. A debug affordance, not a channel for
/// shipping programs: small enough to be read back in a single log line.
pub const MAX_EVAL_SCRIPT: usize = 4000;
/// Most files one upload may attach. Batch forms are the reason the action
/// exists; past ten the chooser is the user's job, not the agent's.
pub const MAX_UPLOAD_FILES: usize = 10;
/// Largest single file one upload may attach. The host re-reads this against the
/// real metadata on disk before it answers the chooser.
pub const MAX_UPLOAD_FILE_BYTES: u64 = 25 * 1024 * 1024;
/// Longest path one upload may carry. Paths come from the agent, so they are
/// bounded like any other action field.
pub const MAX_UPLOAD_PATH_CHARS: usize = 1024;

/// A viewport-relative box in CSS pixels, exactly as the inventory program
/// reports it. Named to stay unambiguous next to `cef::Rect` in the host binary.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ElementBox { pub x: f64, pub y: f64, pub w: f64, pub h: f64 }

/// A point in CEF view coordinates, where native input is injected.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Point { pub x: i32, pub y: i32 }

fn valid_element_box(value: &serde_json::Value) -> Option<ElementBox> {
    let object = value.as_object()?;
    if object.keys().any(|k| !["x", "y", "w", "h"].contains(&k.as_str())) { return None; }
    let number = |key: &str| object.get(key).and_then(serde_json::Value::as_f64);
    let (x, y, w, h) = (number("x")?, number("y")?, number("w")?, number("h")?);
    if ![x, y, w, h].iter().all(|v| v.is_finite() && v.abs() <= 100_000.0) { return None; }
    if w < 0.0 || h < 0.0 { return None; }
    Some(ElementBox { x, y, w, h })
}

/// Centre of `rect`, clamped into the viewport. Native input outside the visible
/// view is dropped by CEF, so this never returns an off-view point.
pub fn click_point(rect: ElementBox, view_w: i32, view_h: i32) -> Point {
    Point {
        x: (rect.x + rect.w / 2.0).round().clamp(0.0, (view_w.max(1) - 1) as f64) as i32,
        y: (rect.y + rect.h / 2.0).round().clamp(0.0, (view_h.max(1) - 1) as f64) as i32,
    }
}

/// The wheel target for a scroll action: the viewport centre, so the wheel is
/// always delivered to a point CEF accepts.
pub fn wheel_point(view_w: i32, view_h: i32) -> Point {
    Point { x: view_w.max(1) / 2, y: view_h.max(1) / 2 }
}

/// One native key step: a character to insert, or an explicit Enter.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum KeyStep { Char(char), Enter }

/// Split action text into native key steps. A single trailing newline means
/// "submit" and is the only way to press Enter; nothing else is special.
pub fn key_steps(text: &str) -> Vec<KeyStep> {
    let trimmed = text.strip_suffix('\n').unwrap_or(text);
    let submit = trimmed.len() != text.len();
    let mut steps: Vec<KeyStep> = trimmed
        .chars()
        .map(|ch| if ch == '\n' { KeyStep::Enter } else { KeyStep::Char(ch) })
        .collect();
    if submit { steps.push(KeyStep::Enter); }
    if steps.len() > MAX_ACTION_TEXT { steps.truncate(MAX_ACTION_TEXT); }
    steps
}

/// Deterministic, deliberately non-uniform pacing. Perfectly regular timing is
/// itself a fingerprint, but a PRNG would make this untestable — so the jitter
/// is derived from the step index instead.
pub fn jitter_ms(step: usize, base: u32) -> u32 {
    base + (step.wrapping_mul(37) % 41) as u32
}

/// `windows_key_code` for a character. Non-ASCII input (e.g. Chinese) carries 0
/// on purpose and relies on the `character` field instead.
pub fn windows_key_code(ch: char) -> i32 {
    match ch {
        'a'..='z' => ch as i32 - 32,
        'A'..='Z' | '0'..='9' => ch as i32,
        ' ' => 32,
        '\n' | '\r' => 13,
        _ => 0,
    }
}

/// Which injector the host uses. `synthetic` keeps the legacy JS-synthesised
/// path alive *only* so the driver study can compare both arms on one build;
/// anything else (including unset) selects native input injection.
pub fn input_mode_synthetic(raw: Option<&str>) -> bool {
    input_mode(raw) == InputMode::Synthetic
}

/// How the host injects an action.
///
/// `Devtools` is the default and the only mode that reaches every channel
/// (click, keys, wheel) with `isTrusted: true`, because the commands enter the
/// browser's own input pipeline. `Synthetic` and `Native` exist *only* so the
/// driver comparison can run against a single build; neither is a shipping mode.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum InputMode {
    Devtools,
    Native,
    Synthetic,
}

pub fn input_mode(raw: Option<&str>) -> InputMode {
    match raw {
        Some("synthetic") => InputMode::Synthetic,
        Some("native") => InputMode::Native,
        _ => InputMode::Devtools,
    }
}

use std::sync::atomic::{AtomicBool, AtomicU16, Ordering};

/// Loopback DevTools port the browser actually opened, or 0 when disabled.
/// Native injection needs it, so it is published here once at startup.
static DEBUG_PORT: AtomicU16 = AtomicU16::new(0);
static PAGE_HANDOVER: AtomicBool = AtomicBool::new(false);

pub fn set_debug_port(port: u16) {
    DEBUG_PORT.store(port, Ordering::Relaxed);
}

pub fn debug_port() -> u16 {
    DEBUG_PORT.load(Ordering::Relaxed)
}

/// Cross-thread mirror of "the user holds the page". Injection runs off the UI
/// thread, so it cannot read the UI-thread state directly; this atomic is what
/// lets a paced action stop mid-way the moment the user takes over.
pub fn set_page_handover(on: bool) {
    PAGE_HANDOVER.store(on, Ordering::Relaxed);
}

pub fn page_handover() -> bool {
    PAGE_HANDOVER.load(Ordering::Relaxed)
}

/// Pacing. Not an attempt to imitate a person, just enough that nothing about
/// the timing is machine-perfect.
const MOVE_SETTLE_MS: u32 = 45;
const CLICK_HOLD_MS: u32 = 38;
const KEY_GAP_MS: u32 = 26;
const KEY_HOLD_MS: u32 = 18;

/// Largest DevTools frame we will buffer. The endpoint only ever sends small
/// JSON replies; anything bigger is a protocol error, not something to allocate.
pub const MAX_WS_FRAME: usize = 1 << 20;

/// One DevTools command plus the pause that precedes it, so pacing travels with
/// the command list instead of being smeared through the transport.
#[derive(Clone, Debug, PartialEq)]
pub struct CdpStep {
    pub method: &'static str,
    pub params: serde_json::Value,
    pub delay_ms: u64,
}

fn mouse_step(kind: &str, point: Point, delay_ms: u64) -> CdpStep {
    let moving = kind == "mouseMoved";
    CdpStep {
        method: "Input.dispatchMouseEvent",
        params: serde_json::json!({
            "type": kind,
            "x": point.x,
            "y": point.y,
            "button": if moving { "none" } else { "left" },
            "clickCount": if moving { 0 } else { 1 },
        }),
        delay_ms,
    }
}

/// Move, press, release — in that order, with a settle pause after the move and
/// a short hold before the release.
pub fn cdp_click(point: Point) -> Vec<CdpStep> {
    vec![
        mouse_step("mouseMoved", point, jitter_ms(0, 0) as u64),
        mouse_step("mousePressed", point, jitter_ms(1, MOVE_SETTLE_MS) as u64),
        mouse_step("mouseReleased", point, jitter_ms(2, CLICK_HOLD_MS) as u64),
    ]
}

/// CDP `key` plus `windowsVirtualKeyCode` for one character. Non-ASCII input
/// (Chinese, say) genuinely has no virtual key and is inserted as text instead.
pub fn cdp_key(ch: char) -> (String, i32) {
    match ch {
        '\n' | '\r' => ("Enter".to_string(), 13),
        ' ' => (" ".to_string(), 32),
        c if c.is_ascii_alphanumeric() => (c.to_string(), c.to_ascii_uppercase() as i32),
        c => (c.to_string(), 0),
    }
}

/// CDP `code`, the physical-key name, for one character.
pub fn cdp_code(ch: char) -> String {
    match ch {
        '\n' | '\r' => "Enter".to_string(),
        ' ' => "Space".to_string(),
        c if c.is_ascii_alphabetic() => format!("Key{}", c.to_ascii_uppercase()),
        c if c.is_ascii_digit() => format!("Digit{c}"),
        _ => String::new(),
    }
}

fn push_key_pair(steps: &mut Vec<CdpStep>, ch: char, index: &mut usize) {
    let (key, code) = cdp_key(ch);
    let text = if ch == '\n' || ch == '\r' { "\r".to_string() } else { ch.to_string() };
    let mut down = serde_json::json!({
        "type": "keyDown",
        "key": key,
        "code": cdp_code(ch),
        "windowsVirtualKeyCode": code,
        "nativeVirtualKeyCode": code,
    });
    if let Some(object) = down.as_object_mut() {
        object.insert("text".to_string(), serde_json::Value::String(text.clone()));
        object.insert("unmodifiedText".to_string(), serde_json::Value::String(text));
    }
    let up = serde_json::json!({
        "type": "keyUp",
        "key": key,
        "code": cdp_code(ch),
        "windowsVirtualKeyCode": code,
        "nativeVirtualKeyCode": code,
    });
    steps.push(CdpStep {
        method: "Input.dispatchKeyEvent",
        params: down,
        delay_ms: jitter_ms(*index, KEY_GAP_MS) as u64,
    });
    steps.push(CdpStep {
        method: "Input.dispatchKeyEvent",
        params: up,
        delay_ms: jitter_ms(*index + 1, KEY_HOLD_MS) as u64,
    });
    *index += 2;
}

fn flush_plain_text(steps: &mut Vec<CdpStep>, plain: &mut String, index: &mut usize) {
    if plain.is_empty() {
        return;
    }
    steps.push(CdpStep {
        method: "Input.insertText",
        params: serde_json::json!({ "text": plain.clone() }),
        delay_ms: jitter_ms(*index, KEY_GAP_MS) as u64,
    });
    *index += 1;
    plain.clear();
}

/// Type `text` into whatever sits at `point`: focus it with a real click, then
/// send the characters. ASCII travels as key down/up pairs; runs of non-ASCII
/// travel as text insertion, which is both what an IME produces and what
/// Chromium expects for characters that have no key code.
pub fn cdp_type(point: Point, text: &str) -> Vec<CdpStep> {
    let mut steps = vec![
        mouse_step("mouseMoved", point, 0),
        mouse_step("mousePressed", point, jitter_ms(1, MOVE_SETTLE_MS) as u64),
        mouse_step("mouseReleased", point, jitter_ms(2, CLICK_HOLD_MS) as u64),
    ];
    let mut plain = String::new();
    let mut index = 0usize;
    for step in key_steps(text) {
        match step {
            KeyStep::Enter => {
                flush_plain_text(&mut steps, &mut plain, &mut index);
                push_key_pair(&mut steps, '\n', &mut index);
            }
            KeyStep::Char(ch) if ch.is_ascii() && !ch.is_ascii_control() => {
                flush_plain_text(&mut steps, &mut plain, &mut index);
                push_key_pair(&mut steps, ch, &mut index);
            }
            KeyStep::Char(ch) => plain.push(ch),
        }
    }
    flush_plain_text(&mut steps, &mut plain, &mut index);
    steps
}

/// One wheel notch at `point`. Positive `dy` scrolls the page down, matching the
/// host's own action contract.
pub fn cdp_wheel(point: Point, dy: i32) -> Vec<CdpStep> {
    vec![CdpStep {
        method: "Input.dispatchMouseEvent",
        params: serde_json::json!({
            "type": "mouseWheel",
            "x": point.x,
            "y": point.y,
            "deltaX": 0,
            "deltaY": dy,
            "button": "none",
        }),
        delay_ms: 0,
    }]
}

/// HTTP/1.1 request for one of the loopback DevTools endpoints.
pub fn devtools_http_get(host: &str, path: &str) -> String {
    format!("GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n")
}

/// WebSocket upgrade request (RFC 6455). The accept token is deliberately not
/// verified: the socket is loopback-only and a 101 is all we need.
pub fn devtools_ws_upgrade(host: &str, path: &str, key: &str) -> String {
    format!(
        "GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\
         Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    )
}

/// Everything after the blank line of an HTTP response.
pub fn http_body(response: &[u8]) -> Option<&[u8]> {
    let split = response.windows(4).position(|window| window == b"\r\n\r\n")?;
    Some(&response[split + 4..])
}

/// `Content-Length` from a response header block, when it declares one. Needed
/// because the DevTools server may hold the socket open, so end-of-body cannot
/// be inferred from end-of-stream.
pub fn http_content_length(headers: &[u8]) -> Option<usize> {
    let text = std::str::from_utf8(headers).ok()?;
    for line in text.lines() {
        let Some((name, value)) = line.split_once(':') else {
            continue;
        };
        if name.eq_ignore_ascii_case("content-length") {
            return value.trim().parse::<usize>().ok();
        }
    }
    None
}

/// Pick the content page out of a `/json/list` payload: exact URL match first,
/// then the first page that is not one of our own trusted panes. Never invents a
/// target — an empty result means injection must refuse rather than guess.
pub fn devtools_target(targets: &[serde_json::Value], content_url: &str) -> Option<String> {
    let page = |value: &&serde_json::Value| {
        value.get("type").and_then(serde_json::Value::as_str) == Some("page")
    };
    let url = |value: &serde_json::Value| {
        value.get("url").and_then(serde_json::Value::as_str).unwrap_or_default().to_string()
    };
    let exact = targets.iter().filter(page).find(|target| url(target) == content_url);
    let fallback = targets
        .iter()
        .filter(page)
        .find(|target| !url(target).starts_with("data:text/html;charset=utf-8"));
    exact
        .or(fallback)
        .and_then(|target| target.get("webSocketDebuggerUrl").and_then(serde_json::Value::as_str))
        .map(str::to_string)
}

/// A frame read off a DevTools socket.
#[derive(Clone, Debug, PartialEq)]
pub struct WsFrame {
    pub opcode: u8,
    pub payload: Vec<u8>,
    pub consumed: usize,
}

/// Encode one masked client text frame. Clients must mask; `nonce` supplies the
/// four mask bytes, whose only job here is to be plausibly random.
pub fn ws_text_frame(payload: &[u8], nonce: u32) -> Vec<u8> {
    let key = nonce.to_be_bytes();
    let mut frame = Vec::with_capacity(payload.len() + 14);
    frame.push(0x81);
    match payload.len() {
        n if n < 126 => frame.push(0x80 | n as u8),
        n if n <= u16::MAX as usize => {
            frame.push(0x80 | 126);
            frame.extend_from_slice(&(n as u16).to_be_bytes());
        }
        n => {
            frame.push(0x80 | 127);
            frame.extend_from_slice(&(n as u64).to_be_bytes());
        }
    }
    frame.extend_from_slice(&key);
    frame.extend(payload.iter().enumerate().map(|(i, byte)| byte ^ key[i % 4]));
    frame
}

/// Parse one frame, answering `None` while the buffer is still incomplete.
pub fn ws_parse_frame(buffer: &[u8]) -> Option<WsFrame> {
    if buffer.len() < 2 {
        return None;
    }
    let opcode = buffer[0] & 0x0f;
    let masked = buffer[1] & 0x80 != 0;
    let mut length = (buffer[1] & 0x7f) as usize;
    let mut offset = 2usize;
    match length {
        126 => {
            if buffer.len() < offset + 2 {
                return None;
            }
            length = u16::from_be_bytes([buffer[offset], buffer[offset + 1]]) as usize;
            offset += 2;
        }
        127 => {
            if buffer.len() < offset + 8 {
                return None;
            }
            let mut raw = [0u8; 8];
            raw.copy_from_slice(&buffer[offset..offset + 8]);
            length = u64::from_be_bytes(raw) as usize;
            offset += 8;
        }
        _ => {}
    }
    if length > MAX_WS_FRAME {
        return None;
    }
    let key = if masked {
        if buffer.len() < offset + 4 {
            return None;
        }
        let mut key = [0u8; 4];
        key.copy_from_slice(&buffer[offset..offset + 4]);
        offset += 4;
        Some(key)
    } else {
        None
    };
    if buffer.len() < offset + length {
        return None;
    }
    let mut payload = buffer[offset..offset + length].to_vec();
    if let Some(key) = key {
        for (i, byte) in payload.iter_mut().enumerate() {
            *byte ^= key[i % 4];
        }
    }
    Some(WsFrame { opcode, payload, consumed: offset + length })
}

/// Parse one model-proposed action. Unknown keys or out-of-range values are a
/// hard rejection: a page or model can never smuggle a new command through here.
pub fn parse_page_action(raw: &str) -> Option<PageAction> {
    if raw.len() > MAX_ACTION_JSON { return None; }
    let value: serde_json::Value = serde_json::from_str(raw).ok()?;
    let object = value.as_object()?;
    let kind = object.get("type")?.as_str()?;
    // Each action carries exactly the keys its own type needs: a click that also
    // carries a selector is a malformed action, not a click with extra data.
    let allowed: &[&str] = match kind {
        "click" => &["type", "ref"],
        "type" => &["type", "ref", "text"],
        "scroll" => &["type", "dy"],
        "navigate" => &["type", "url"],
        "read" => &["type", "selector", "max_chars"],
        "eval" => &["type", "script", "max_chars"],
        "upload" => &["type", "ref", "files"],
        _ => return None,
    };
    if object.keys().any(|k| !allowed.contains(&k.as_str())) { return None; }
    let reference = || {
        object.get("ref").and_then(serde_json::Value::as_u64)
            .filter(|r| (1..=MAX_ELEMENTS as u64).contains(r))
            .map(|r| r as u32)
    };
    match kind {
        "click" => Some(PageAction::Click { reference: reference()? }),
        "type" => {
            let text = object.get("text")?.as_str()?;
            if text.is_empty() || text.len() > MAX_ACTION_TEXT { return None; }
            Some(PageAction::Type { reference: reference()?, text: text.to_string() })
        }
        "scroll" => {
            let dy = object.get("dy")?.as_i64()?;
            if dy == 0 || !(-5000..=5000).contains(&dy) { return None; }
            Some(PageAction::Scroll { dy: dy as i32 })
        }
        // Only the scheme is checked here; the host applies the full navigation
        // policy, because only it knows the fixture and its port.
        "navigate" => {
            let url = object.get("url")?.as_str()?;
            if url.is_empty() || url.len() > MAX_ACTION_URL { return None; }
            match url.split(':').next()? {
                "http" | "https" => Some(PageAction::Navigate { url: url.to_string() }),
                _ => None,
            }
        }
        // A bounded text excerpt. No script travels this path: the renderer runs
        // one fixed program, and only the selector and the length cap go with it.
        "read" => {
            let selector = match object.get("selector") {
                None | Some(serde_json::Value::Null) => None,
                Some(serde_json::Value::String(text)) => {
                    if text.is_empty() || text.len() > MAX_SELECTOR || text.chars().any(char::is_control) {
                        return None;
                    }
                    Some(text.clone())
                }
                Some(_) => return None,
            };
            let max_chars = match object.get("max_chars") {
                None | Some(serde_json::Value::Null) => DEFAULT_READ_CHARS,
                Some(value) => usize::try_from(value.as_u64()?).ok()?,
            };
            if !(1..=MAX_READ_TEXT).contains(&max_chars) { return None; }
            Some(PageAction::Read { selector, max_chars })
        }
        // The one action that carries code. It is bounded, and it travels as data
        // (base64 JSON) into one fixed program, so the transport stays data-shaped
        // even though the payload's purpose is to be executed at the far end.
        "eval" => {
            let script = object.get("script")?.as_str()?;
            if script.is_empty() || script.len() > MAX_EVAL_SCRIPT { return None; }
            let max_chars = match object.get("max_chars") {
                None | Some(serde_json::Value::Null) => DEFAULT_READ_CHARS,
                Some(value) => usize::try_from(value.as_u64()?).ok()?,
            };
            if !(1..=MAX_READ_TEXT).contains(&max_chars) { return None; }
            Some(PageAction::Eval { script: script.to_string(), max_chars })
        }
        // File-chooser injection. A chooser is answered with paths, so this is
        // the one action that carries them: absolute only, bounded count and
        // length, no control characters. Whether a path exists and how big it is
        // belongs to the host, which is the side that can read the disk.
        "upload" => {
            let entries = object.get("files")?.as_array()?;
            if entries.is_empty() || entries.len() > MAX_UPLOAD_FILES { return None; }
            let mut files = Vec::with_capacity(entries.len());
            for entry in entries {
                let path = entry.as_str()?;
                if path.is_empty() || path.chars().count() > MAX_UPLOAD_PATH_CHARS { return None; }
                if path.chars().any(char::is_control) { return None; }
                if !std::path::Path::new(path).is_absolute() { return None; }
                files.push(path.to_string());
            }
            Some(PageAction::Upload { reference: reference()?, files })
        }
        _ => None,
    }
}

/// Renderer reply for a read action: bounded text and nothing else. `None` means
/// unusable, so the host reports a failure instead of forwarding something
/// unbounded to the model.
pub fn validate_read_result(raw: &str) -> Option<serde_json::Value> {
    if raw.len() > 64000 { return None; }
    let value: serde_json::Value = serde_json::from_str(raw).ok()?;
    let object = value.as_object()?;
    if object.keys().any(|k| !["ok", "text", "chars", "truncated", "message"].contains(&k.as_str())) { return None; }
    if object.get("ok")?.as_bool()? {
        let text = object.get("text")?.as_str()?;
        if text.len() > MAX_READ_TEXT { return None; }
        let chars = object.get("chars").and_then(serde_json::Value::as_u64).unwrap_or(text.len() as u64);
        let truncated = object.get("truncated").and_then(serde_json::Value::as_bool).unwrap_or(false);
        Some(serde_json::json!({ "ok": true, "text": text, "chars": chars, "truncated": truncated }))
    } else {
        let message = object.get("message").and_then(serde_json::Value::as_str).unwrap_or("读取失败。");
        if message.len() > 200 { return None; }
        Some(serde_json::json!({ "ok": false, "message": message }))
    }
}

/// Renderer reply for an eval action. The renderer answers read and eval with the
/// same shape — bounded text, or a reason — so they share one validator; named
/// separately here so no caller has to know that.
pub fn validate_eval_result(raw: &str) -> Option<serde_json::Value> {
    validate_read_result(raw)
}

/// Element inventory from the fixed renderer program: bounded, re-sanitized and
/// stripped of any credential-bearing URL parts. Returns None to mean "cannot
/// operate this page" (blocked/sensitive or malformed).
pub fn validate_inventory(raw: &str) -> Option<serde_json::Value> {
    if raw.len() > 64000 { return None; }
    let mut page: serde_json::Value = serde_json::from_str(raw).ok()?;
    if page.get("blocked")?.as_bool()? { return None; }
    if page.get("title")?.as_str()?.len() > 200 { return None; }
    if let Some(viewport) = page.get("viewport") {
        let object = viewport.as_object()?;
        if object.keys().any(|k| !["w", "h"].contains(&k.as_str())) { return None; }
        let (w, h) = (object.get("w")?.as_f64()?, object.get("h")?.as_f64()?);
        if !(1.0..=20000.0).contains(&w) || !(1.0..=20000.0).contains(&h) { return None; }
    }
    let elements = page.get("elements")?.as_array()?;
    if elements.len() > MAX_ELEMENTS { return None; }
    let mut total = 0usize;
    for element in elements {
        let object = element.as_object()?;
        if object.keys().any(|k| !["ref", "role", "name", "type", "rect"].contains(&k.as_str())) { return None; }
        if let Some(rect) = object.get("rect") {
            // Optional: an element without a box simply cannot be clicked
            // natively later, which the host reports instead of guessing.
            valid_element_box(rect)?;
        }
        if object.get("ref")?.as_u64()? == 0 { return None; }
        if object.get("role")?.as_str()?.len() > 32 { return None; }
        if object.get("type")?.as_str()?.len() > 32 { return None; }
        total += object.get("name")?.as_str()?.len();
        if object.get("name")?.as_str()?.len() > 120 { return None; }
    }
    if total > 12000 { return None; }
    let raw_url = page.get("url")?.as_str()?;
    if raw_url.len() > 8192 { return None; }
    let url = if raw_url == "本地测试页" { raw_url.to_string() } else {
        let mut url = Url::parse(raw_url).ok()?;
        if !matches!(url.scheme(), "http" | "https") { return None; }
        url.set_query(None); url.set_fragment(None); url.set_username("").ok()?; url.set_password(None).ok()?;
        url.to_string()
    };
    page["url"] = url.into();
    Some(page)
}

/// Action result from the renderer: bounded, and only `ok` plus a short note.
pub fn validate_action_result(raw: &str) -> Option<(bool, String)> {
    if raw.len() > 8192 { return None; }
    let value: serde_json::Value = serde_json::from_str(raw).ok()?;
    let object = value.as_object()?;
    if object.keys().any(|k| !["ok", "note", "message"].contains(&k.as_str())) { return None; }
    let ok = object.get("ok")?.as_bool()?;
    let note = object.get("note").or_else(|| object.get("message"))
        .and_then(serde_json::Value::as_str).unwrap_or("").to_string();
    if note.len() > 400 { return None; }
    Some((ok, note))
}

/// Marker carried by the toolbar document itself.
///
/// The sender cannot be identified by comparing against `toolbar_url()`: that
/// string embeds the active locale, so a language switch made every command look
/// foreign and get cancelled — which reads as the whole window freezing. The
/// marker is fixed text, so it survives any language.
const TOOLBAR_DATA_PREFIX: &str = "data:text/html;charset=utf-8;base64,";
const TOOLBAR_DOCUMENT_MARKER: &str = "tbrowser-surface:toolbar";

fn is_toolbar_document(source: &str) -> bool {
    source
        .strip_prefix(TOOLBAR_DATA_PREFIX)
        .and_then(|encoded| STANDARD.decode(encoded).ok())
        .is_some_and(|bytes| String::from_utf8_lossy(&bytes).contains(TOOLBAR_DOCUMENT_MARKER))
}

/// Only a gesture in the toolbar's main document can issue these bounded
/// manual-navigation intents. These URLs are canceled before networking.
pub fn toolbar_command(raw: &str, source: &str, main: bool, gesture: bool, redirect: bool, method: &str) -> Option<ToolbarCommand> {
    if !is_toolbar_document(source) || !main || !gesture || redirect || method != "GET" || raw.len() > 32768 { return None; }
    let url = Url::parse(raw).ok()?;
    if url.scheme() != "https" || url.host_str() != Some("trilobite-chrome.invalid")
        || url.port().is_some() || !url.username().is_empty() || url.password().is_some() || url.fragment().is_some() { return None; }
    let pairs: Vec<_> = url.query_pairs().collect();
    let segments: Vec<&str> = url.path_segments().map(|s| s.collect()).unwrap_or_default();
    match (segments.as_slice(), pairs.as_slice()) {
        (["back"], []) => Some(ToolbarCommand::Back),
        (["forward"], []) => Some(ToolbarCommand::Forward),
        (["controls"], []) => Some(ToolbarCommand::Controls),
        (["reload"], []) => Some(ToolbarCommand::Reload),
        (["open"], [(key, value)]) if key == "url" && value.len() <= 8192 => address_to_url(value).map(ToolbarCommand::Open),
        // Tab intents are path-only: a plain decimal id and no query string at
        // all. A trailing slash yields an empty segment, so `/back/`-style
        // loosenings stay rejected exactly as they were.
        (["tab", "new"], []) => Some(ToolbarCommand::TabNew),
        (["tab", "activate", id], []) => tab_id(id).map(ToolbarCommand::TabActivate),
        (["tab", "close", id], []) => tab_id(id).map(ToolbarCommand::TabClose),
        // Bookmarks are addressed by the opaque host-assigned id, never by the
        // page URL, so a crafted form cannot make the host fetch anything new.
        (["bookmark", "toggle"], []) => Some(ToolbarCommand::BookmarkToggle),
        (["bookmark", "panel"], []) => Some(ToolbarCommand::BookmarkPanel),
        (["bookmark", "open", id], []) => bookmark_id(id).map(ToolbarCommand::BookmarkOpen),
        (["settings"], []) => Some(ToolbarCommand::Settings),
        // Window buttons are chrome, not navigation: path-only, no query, and
        // only reachable from the fixed toolbar document itself.
        (["window", "minimize"], []) => Some(ToolbarCommand::WindowMinimize),
        (["window", "maximize"], []) => Some(ToolbarCommand::WindowMaximize),
        (["window", "close"], []) => Some(ToolbarCommand::WindowClose),
        _ => None,
    }
}

/// A bookmark id is host-assigned: plain ASCII digits, positive, bounded.
pub fn bookmark_id(raw: &str) -> Option<u32> {
    if raw.is_empty() || raw.len() > 10 || !raw.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    raw.parse::<u32>().ok().filter(|id| *id > 0)
}

/// A tab id is a CEF browser id: plain ASCII digits, positive, short enough to
/// fit an i32. Signs, whitespace and anything longer are refused outright.
fn tab_id(raw: &str) -> Option<i32> {
    if raw.is_empty() || raw.len() > 10 || !raw.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    raw.parse::<i32>().ok().filter(|id| *id > 0)
}

/// Largest number of tabs the strip will draw and the model will be told about.
/// Past this the list simply stops growing; it never becomes unbounded.
pub const MAX_TABS: usize = 12;
/// Longest tab title echoed to the model and drawn in the strip. Titles come
/// from whatever page is loaded, so they are bounded like any other page text.
pub const MAX_TAB_TITLE: usize = 96;

/// Longest icon URL kept for the strip. Icons are page-declared, so they are
/// bounded and scheme-checked by `icon_url` before they reach any document.
pub const MAX_ICON_URL: usize = 2048;

/// Accept an icon URL only if it is an image the strip can show without a
/// script: plain http(s), or an inline `data:image/` payload. Everything else
/// (javascript:, file:, blob:, empty) is dropped, and the caller falls back to
/// the origin's `/favicon.ico` or a lettered placeholder.
pub fn icon_url(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.len() > MAX_ICON_URL {
        return None;
    }
    let (scheme, rest) = trimmed.split_once(':')?;
    let scheme = scheme.to_ascii_lowercase();
    let allowed = match scheme.as_str() {
        "http" | "https" => rest.starts_with("//"),
        "data" => rest.to_ascii_lowercase().starts_with("image/"),
        _ => false,
    };
    allowed.then(|| trimmed.to_string())
}

/// One tab as the strip and the model see it. `title`, `url` and `icon` are
/// page-controlled data: callers render them as text or image sources, never as
/// markup, and they never take part in an authorization decision.
#[derive(Clone, Debug, PartialEq)]
pub struct TabView {
    pub id: i32,
    pub title: String,
    pub url: String,
    pub active: bool,
    pub icon: String,
}

/// Base64 is a safe JS string alphabet, including for hostile URL quotes/markup.
/// Host updates only its own fixed toolbar, never the external renderer.
///
/// The strip is rebuilt from parsed data with `textContent`, so a page title can
/// never become markup in the chrome document.
pub fn toolbar_sync_script(
    address: &str,
    back: bool,
    forward: bool,
    tabs: &[TabView],
    tabs_full: bool,
    bookmarks: &str,
    panel_open: bool,
    saved: bool,
) -> String {
    let encoded = STANDARD.encode(address.as_bytes());
    let payload = STANDARD.encode(tabs_payload(tabs).as_bytes());
    let marks = STANDARD.encode(bookmarks.as_bytes());
    format!("({})('{}', {}, {}, '{}', {}, '{}', {}, {});", include_str!("../assets/toolbar-sync.js"), encoded, back, forward, payload, tabs_full, marks, panel_open, saved)
}

/// A short host-authored notice on the tab strip, used when a new tab is refused.
///
/// The text is ours, never page content, and still travels base64-encoded so the
/// strip only ever receives data. It self-dismisses after a few seconds.
pub fn toolbar_notice_script(text: &str) -> String {
    let encoded = STANDARD.encode(text.as_bytes());
    format!("({})('{}');", include_str!("../assets/toolbar-notice.js"), encoded)
}

pub fn toolbar_state_script(state: &serde_json::Value) -> String {
    let payload = STANDARD.encode(state.to_string());
    // The state words are UI text, so they come from the dictionary instead of
    // living inside the injected script.
    let labels = serde_json::json!({
        "privacy": i18n::lookup("toolbar.state_privacy"),
        "handover": i18n::lookup("toolbar.state_handover"),
        "operating": i18n::lookup("toolbar.state_operating"),
        "manual": i18n::lookup("toolbar.state_manual"),
        "offline": i18n::lookup("toolbar.disconnected"),
    });
    format!(
        "({})(JSON.parse(new TextDecoder().decode(Uint8Array.from(atob('{}'), c => c.charCodeAt(0)))), {});",
        include_str!("../assets/toolbar-state.js"),
        payload,
        labels
    )
}

/// JSON for the strip: titles truncated and the list capped, so neither the
/// toolbar script nor a model reply can be driven to unbounded size by a page.
pub fn tabs_payload(tabs: &[TabView]) -> String {
    let items: Vec<serde_json::Value> = tabs
        .iter()
        .take(MAX_TABS)
        .map(|tab| {
            serde_json::json!({
                "id": tab.id,
                "title": truncate_chars(&tab.title, MAX_TAB_TITLE),
                "url": truncate_chars(&tab.url, MAX_ACTION_URL),
                "active": tab.active,
                // Re-validated here: the stored value came from a page, and the
                // strip only ever receives an http(s)/data:image URL.
                "icon": icon_url(&tab.icon).unwrap_or_default(),
            })
        })
        .collect();
    serde_json::Value::Array(items).to_string()
}

/// Character (not byte) truncation, so a multi-byte title never splits a code point.
pub fn truncate_chars(raw: &str, limit: usize) -> String {
    if raw.chars().count() <= limit {
        return raw.to_string();
    }
    raw.chars().take(limit).collect()
}
/// Normalize a user-typed address into a loadable URL for the C1 toolbar.
/// This only rewrites the scheme; the top-level navigation gate still applies
/// afterwards, so a blocked scheme cannot be smuggled through here.
pub fn address_to_url(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    if matches!(trimmed, session::HOME | session::SETTINGS) { return Some(session::resolve(trimmed)); }
    if trimmed.contains("://") || trimmed.starts_with("about:") || trimmed.starts_with("data:") {
        return Some(trimmed.to_string());
    }
    Some(format!("https://{trimmed}"))
}

pub fn profile_path(root: &Path) -> Result<PathBuf, &'static str> {
    if !root.is_absolute() || root.parent().is_none() {
        return Err("TLB_CEF_DATA_ROOT must be an absolute, dedicated experiment directory");
    }
    if root
        .components()
        .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err("data root must not contain parent traversal");
    }
    Ok(root.join("cef-c0-profile"))
}

/// Page requests that read page content. Privacy mode refuses exactly these.
///
/// eval is on the list for the same reason observe is: a script reaches anything
/// the page can, so letting one run would defeat the switch entirely. Tab
/// management is on it too: listing tabs reports page titles and URLs, and
/// opening or closing one rearranges what the user is looking at.
pub fn page_request_reads_page(kind: &str) -> bool {
    matches!(kind, "observe" | "read" | "eval" | "tabs")
}

/// Top-level navigation gate, NOT a subresource/DNS network sandbox.
pub fn navigation_allowed(raw: &str, fixture: &str, fixture_port: Option<u16>) -> bool {
    if raw == fixture || raw == home_url() || raw == settings_url() {
        return true;
    }
    let Ok(url) = Url::parse(raw) else {
        return false;
    };
    if !matches!(url.scheme(), "http" | "https")
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return false;
    }
    match url.host() {
        Some(Host::Domain(name)) => {
            !matches!(
                name.trim_end_matches('.'),
                "localhost" | "localhost.localdomain" | "trilobite-chrome.invalid" | "trilobite-chat.invalid"
            ) && !name.trim_end_matches('.').ends_with(".localhost")
                && !name.trim_end_matches('.').ends_with(".local")
        }
        Some(Host::Ipv4(ip)) => {
            if ip.is_loopback() {
                return fixture_port.is_some_and(|p| {
                    p != 0
                        && url.scheme() == "http"
                        && ip.to_string() == "127.0.0.1"
                        && url.port() == Some(p)
                });
            }
            !ip.is_private()
                && !ip.is_link_local()
                && !ip.is_unspecified()
                && !ip.is_broadcast()
                && !ip.is_multicast()
                && ip.octets()[0] != 0
                && ip.octets()[0] < 240
                && !(ip.octets()[0] == 100 && (64..=127).contains(&ip.octets()[1]))
        }
        Some(Host::Ipv6(ip)) => {
            !ip.is_loopback()
                && !ip.is_unspecified()
                && !ip.is_multicast()
                && ip.to_ipv4_mapped().is_none()
                && (ip.segments()[0] & 0xfe00) != 0xfc00
                && (ip.segments()[0] & 0xffc0) != 0xfe80
        }
        None => false,
    }
}

/// A user-opened HTTP(S) link in the external view can replace that view, but
/// must never create a popup or let the trusted pane drive external navigation.
pub fn popup_link_allowed(
    raw: &str,
    user_gesture: bool,
    external_view: bool,
    fixture_port: Option<u16>,
) -> bool {
    external_view
        && user_gesture
        && Url::parse(raw).is_ok_and(|url| matches!(url.scheme(), "http" | "https"))
        && navigation_allowed(raw, "", fixture_port)
}

pub fn fixture_port(raw: Option<&str>) -> Result<Option<u16>, &'static str> {
    raw.map(|s| {
        s.parse::<u16>()
            .ok()
            .filter(|p| *p != 0)
            .ok_or("invalid TLB_CEF_FIXTURE_PORT")
    })
    .transpose()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn toolbar_intents_require_main_frame_gesture_and_get() {
        let local = toolbar_url();
        let raw = "https://trilobite-chrome.invalid/reload?";
        assert_eq!(toolbar_command(raw, &local, true, true, false, "GET"), Some(ToolbarCommand::Reload));
        // A toolbar document built for another locale must still be believed: the
        // URL embeds the translated text, so comparing it here cancelled every
        // command the moment the language changed. The document marker does not
        // change with the language.
        let other_locale = format!(
            "{TOOLBAR_DATA_PREFIX}{}",
            STANDARD.encode(format!("<html><!--{TOOLBAR_DOCUMENT_MARKER}--><body>другой язык</body></html>"))
        );
        assert_eq!(toolbar_command(raw, &other_locale, true, true, false, "GET"), Some(ToolbarCommand::Reload));
        // Nothing without the marker is the toolbar, whatever it claims.
        for source in ["https://example.com/", &trusted_pane_url(), "data:text/html,fake"] {
            assert!(toolbar_command(raw, source, true, true, false, "GET").is_none());
        }
        assert!(toolbar_command(raw, &local, false, true, false, "GET").is_none());
        assert!(toolbar_command(raw, &local, true, false, false, "GET").is_none());
        assert!(toolbar_command(raw, &local, true, true, true, "GET").is_none());
        assert!(toolbar_command(raw, &local, true, true, false, "POST").is_none());
    }

    #[test]
    fn toolbar_intents_have_exact_small_allowlist() {
        let local = toolbar_url();
        let command = |raw| toolbar_command(raw, &local, true, true, false, "GET");
        assert_eq!(command("https://trilobite-chrome.invalid/back?"), Some(ToolbarCommand::Back));
        assert_eq!(command("https://trilobite-chrome.invalid/forward"), Some(ToolbarCommand::Forward));
        assert_eq!(command("https://trilobite-chrome.invalid/open?url=example.com"), Some(ToolbarCommand::Open("https://example.com".into())));
        for raw in ["https://evil.invalid/back", "https://trilobite-chrome.invalid:9443/back", "http://trilobite-chrome.invalid/back", "https://trilobite-chrome.invalid/back?url=x", "https://trilobite-chrome.invalid/exec", "https://trilobite-chrome.invalid/back#x", "https://trilobite-chrome.invalid/open?url=x&url=y", "https://trilobite-chrome.invalid/open?unknown=x"] {
            assert!(command(raw).is_none(), "{raw}");
        }
        // The reserved command origin is not a valid external-view destination.
        assert!(!navigation_allowed("https://trilobite-chrome.invalid/back", "", None));
        assert!(!popup_link_allowed("https://trilobite-chrome.invalid/back", true, true, None));
    }

    #[test]
    fn window_button_intents_stay_bound_to_the_fixed_toolbar() {
        let local = toolbar_url();
        let command = |raw: &str| toolbar_command(raw, &local, true, true, false, "GET");
        assert_eq!(command("https://trilobite-chrome.invalid/window/minimize"), Some(ToolbarCommand::WindowMinimize));
        assert_eq!(command("https://trilobite-chrome.invalid/window/maximize"), Some(ToolbarCommand::WindowMaximize));
        assert_eq!(command("https://trilobite-chrome.invalid/window/close"), Some(ToolbarCommand::WindowClose));
        // Path-only: no query, no extra segments, no bare host.
        for raw in [
            "https://trilobite-chrome.invalid/window/close?x=1",
            "https://trilobite-chrome.invalid/window/other",
            "https://trilobite-chrome.invalid/window/close/",
            "https://trilobite-chrome.invalid/window",
        ] {
            assert!(command(raw).is_none(), "{raw}");
        }
        // Chrome only: never from a page, never without a gesture or via redirect.
        assert!(toolbar_command("https://trilobite-chrome.invalid/window/close", "https://example.com/", true, true, false, "GET").is_none());
        assert!(toolbar_command("https://trilobite-chrome.invalid/window/close", &local, true, false, false, "GET").is_none());
        assert!(toolbar_command("https://trilobite-chrome.invalid/window/close", &local, true, true, true, "GET").is_none());
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_toolbar_keeps_the_traffic_light_gutter() {
        // The frameless window relies on this space for its native buttons.
        assert!(toolbar_html().contains("padding:6px 36px 0 100px"));
    }

    #[cfg(not(target_os = "macos"))]
    #[test]
    fn non_macos_toolbar_draws_its_own_window_buttons() {
        // Frameless without native buttons: the tab strip takes the left
        // gutter back and the self-drawn cluster on the right is revealed.
        let html = toolbar_html();
        assert!(!html.contains("padding:6px 36px 0 100px"));
        assert!(html.contains("padding:6px 146px 0 12px"));
        assert!(html.contains(".winctl{display:flex"));
        assert!(!html.contains(".winctl{display:none"));
        for path in ["minimize", "maximize", "close"] {
            assert!(html.contains(&format!("https://trilobite-chrome.invalid/window/{path}")));
        }
    }

    #[test]
    fn toolbar_has_no_page_scripts_or_remote_assets_and_sync_escapes_urls() {
        let html = include_str!("../assets/toolbar.html");
        for forbidden in ["<script", "<iframe", "onclick=", "Zero-Leakage", "TLS 1.3"] { assert!(!html.contains(forbidden)); }
        assert!(html.contains("script-src 'none'"));
        assert!(html.contains("connect-src 'none'"));
        // Site marks are the only remote thing the chrome document may load:
        // scripts and page requests stay refused.
        assert!(html.contains("img-src https: http: data:"));
        assert!(html.contains("form-action https://trilobite-chrome.invalid"));
        assert!(html.contains(":hover:not(:disabled)"));
        assert!(html.contains("border-radius:8px"));
        let malicious = "https://example.com/';alert(1)//<script>中文";
        let script = toolbar_sync_script(malicious, false, true, &[], false, "", false, false);
        assert!(!script.contains(malicious));
        assert!(script.contains(&STANDARD.encode(malicious)));
        assert!(script.contains("disabled = !back"));
        assert!(script.contains("disabled = !forward"));
        assert!(script.contains("classList.toggle('full'"));
        assert!(script.ends_with(&format!("('{}', false, true, '{}', false, '', false, false);", STANDARD.encode(malicious), STANDARD.encode("[]"))));
    }

    #[test]
    fn generated_toolbar_script_is_valid_javascript() {
        use std::io::Write;
        use std::process::{Command, Stdio};
        let script = toolbar_sync_script("https://example.com/中文", true, false, &[TabView {
            id: 1, title: "原页面".into(), url: "https://example.com/".into(), active: true, icon: String::new(),
        }], true, "[]", false, true);
        let mut node = Command::new("node").arg("--check")
            .stdin(Stdio::piped()).stderr(Stdio::piped()).spawn().expect("Node.js for toolbar syntax regression");
        node.stdin.take().unwrap().write_all(script.as_bytes()).unwrap();
        let output = node.wait_with_output().unwrap();
        assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    }

    #[test]
    fn tab_limit_notice_is_visible_data_not_code() {
        use std::io::Write;
        use std::process::{Command, Stdio};
        let text = "标签已达上限（12 个），请先关闭一个。');alert(1)//";
        let script = toolbar_notice_script(text);
        // The text only ever travels as an encoded argument.
        assert!(!script.contains("alert(1)"));
        assert!(script.contains(&STANDARD.encode(text)));
        assert!(script.contains("role"));
        assert!(script.ends_with("');"));
        let mut node = Command::new("node").arg("--check")
            .stdin(Stdio::piped()).stderr(Stdio::piped()).spawn().expect("Node.js for toolbar syntax regression");
        node.stdin.take().unwrap().write_all(script.as_bytes()).unwrap();
        let output = node.wait_with_output().unwrap();
        assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    }

    #[test]
    fn control_panel_commands_stay_bound_to_their_fixed_documents() {
        assert_eq!(toolbar_command("https://trilobite-chrome.invalid/controls", &toolbar_url(), true, true, false, "GET"), Some(ToolbarCommand::Controls));
        assert!(toolbar_command("https://trilobite-chrome.invalid/controls", "https://example.com/", true, true, false, "GET").is_none());
        assert_eq!(chat_command("https://trilobite-chat.invalid/close", &trusted_pane_url(), true, true, false, "GET"), Some(ChatCommand::ClosePanel));
        assert_eq!(chat_command("https://trilobite-chat.invalid/close", &trusted_pane_url(), true, false, false, "GET"), Some(ChatCommand::ClosePanel));
        assert!(chat_command("https://trilobite-chat.invalid/privacy", &trusted_pane_url(), true, false, false, "GET").is_none());
        assert!(chat_command("https://trilobite-chat.invalid/close", &toolbar_url(), true, true, false, "GET").is_none());
    }

    #[test]
    fn toolbar_strip_payload_is_capped_truncated_and_never_inlined() {
        let hostile = format!("{}{}", "标".repeat(300), "');alert(1)//<img src=x>");
        let tabs: Vec<TabView> = (0..MAX_TABS + 4)
            .map(|n| TabView {
                id: (n + 1) as i32,
                title: if n == 0 { hostile.clone() } else { format!("标签 {n}") },
                url: format!("https://example.com/{n}"),
                active: n == 1,
                icon: if n == 2 { "javascript:alert(1)".into() } else { format!("https://example.com/{n}.ico") },
            })
            .collect();
        let payload = tabs_payload(&tabs);
        let parsed: serde_json::Value = serde_json::from_str(&payload).unwrap();
        let items = parsed.as_array().unwrap();
        assert_eq!(items.len(), MAX_TABS);
        assert_eq!(items[0]["title"].as_str().unwrap().chars().count(), MAX_TAB_TITLE);
        assert_eq!(items[2]["icon"].as_str(), Some(""), "a refused icon scheme is dropped, not shown");

        // The script carries the payload base64-encoded and rebuilds it with
        // textContent, so a page can neither inject markup nor grow the script.
        let script = toolbar_sync_script("https://example.com/", true, true, &tabs, true, "[]", true, false);
        assert!(!script.contains("alert(1)"));
        assert!(!script.contains('<'));
        assert!(script.contains("textContent"));
        assert!(!script.contains("innerHTML"));
        assert!(script.contains(&STANDARD.encode(tabs_payload(&tabs))));
    }

    #[test]
    fn icon_urls_are_scheme_checked_and_bounded() {
        assert_eq!(icon_url("https://example.com/fav.ico").as_deref(), Some("https://example.com/fav.ico"));
        assert_eq!(icon_url(" http://example.com/fav.png ").as_deref(), Some("http://example.com/fav.png"));
        assert_eq!(icon_url("data:image/png;base64,AAA").as_deref(), Some("data:image/png;base64,AAA"));
        for refused in [
            "",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "blob:https://example.com/x",
            "data:text/html,<b>",
            "https:example.com",
        ] {
            assert_eq!(icon_url(refused), None, "{refused} must not reach the strip");
        }
        assert_eq!(icon_url(&format!("https://example.com/{}", "a".repeat(MAX_ICON_URL))), None);
    }

    #[test]
    fn bookmark_intents_stay_bound_to_ids_and_the_fixed_documents() {
        let local = toolbar_url();
        let command = |raw: &str| toolbar_command(raw, &local, true, true, false, "GET");
        assert_eq!(command("https://trilobite-chrome.invalid/bookmark/toggle"), Some(ToolbarCommand::BookmarkToggle));
        assert_eq!(command("https://trilobite-chrome.invalid/bookmark/panel"), Some(ToolbarCommand::BookmarkPanel));
        assert_eq!(command("https://trilobite-chrome.invalid/bookmark/open/7"), Some(ToolbarCommand::BookmarkOpen(7)));
        assert_eq!(command("https://trilobite-chrome.invalid/settings"), Some(ToolbarCommand::Settings));
        for raw in [
            "https://trilobite-chrome.invalid/bookmark/open/0",
            "https://trilobite-chrome.invalid/bookmark/open/-1",
            "https://trilobite-chrome.invalid/bookmark/open/7?x=1",
            "https://trilobite-chrome.invalid/bookmark/open/https://example.com/",
            "https://trilobite-chrome.invalid/bookmark/other",
        ] {
            assert!(command(raw).is_none(), "{raw}");
        }
        // Fixed toolbar document only, with a real gesture and no redirect.
        assert!(toolbar_command("https://trilobite-chrome.invalid/bookmark/toggle", "https://example.com/", true, true, false, "GET").is_none());
        assert!(toolbar_command("https://trilobite-chrome.invalid/bookmark/panel", &local, true, false, false, "GET").is_none());
        assert!(toolbar_command("https://trilobite-chrome.invalid/bookmark/panel", &local, true, true, true, "GET").is_none());
    }

    #[test]
    fn tab_intents_are_path_only_and_need_a_plain_decimal_id() {
        let local = toolbar_url();
        let command = |raw| toolbar_command(raw, &local, true, true, false, "GET");
        assert_eq!(command("https://trilobite-chrome.invalid/tab/new"), Some(ToolbarCommand::TabNew));
        assert_eq!(command("https://trilobite-chrome.invalid/tab/activate/12"), Some(ToolbarCommand::TabActivate(12)));
        assert_eq!(command("https://trilobite-chrome.invalid/tab/close/12"), Some(ToolbarCommand::TabClose(12)));
        // A form GET appends a bare `?`; that stays a valid, empty query.
        assert_eq!(command("https://trilobite-chrome.invalid/tab/activate/12?"), Some(ToolbarCommand::TabActivate(12)));
        for raw in [
            "https://trilobite-chrome.invalid/tab/activate/",
            "https://trilobite-chrome.invalid/tab/activate/abc",
            "https://trilobite-chrome.invalid/tab/activate/-1",
            "https://trilobite-chrome.invalid/tab/activate/+1",
            "https://trilobite-chrome.invalid/tab/activate/0",
            "https://trilobite-chrome.invalid/tab/activate/99999999999",
            "https://trilobite-chrome.invalid/tab/activate/3/4",
            "https://trilobite-chrome.invalid/tab/close/3?x=1",
            "https://trilobite-chrome.invalid/tab/new?x=1",
            "https://trilobite-chrome.invalid/tab/new/",
            "https://trilobite-chrome.invalid/tab/activate/3#x",
            "https://trilobite-chrome.invalid:9443/tab/activate/3",
            "https://evil.invalid/tab/activate/3",
            // Path rewriting must not turn a traversal into an allowed intent.
            "https://trilobite-chrome.invalid/tab/activate/../3",
        ] {
            assert!(command(raw).is_none(), "{raw}");
        }
        // Same source/gesture gate as every other intent: no new bypass.
        assert!(toolbar_command("https://trilobite-chrome.invalid/tab/new", &local, true, false, false, "GET").is_none());
        assert!(toolbar_command("https://trilobite-chrome.invalid/tab/new", "https://example.com/", true, true, false, "GET").is_none());
        assert!(!navigation_allowed("https://trilobite-chrome.invalid/tab/activate/3", "", None));
    }

    #[test]
    fn privacy_mode_covers_tab_management_too() {
        for kind in ["observe", "read", "eval", "tabs"] {
            assert!(page_request_reads_page(kind), "{kind}");
        }
        for kind in ["act", "navigate"] {
            assert!(!page_request_reads_page(kind), "{kind}");
        }
    }
    #[test]
    fn popup_links_require_external_view_and_user_gesture() {
        for url in ["https://news.baidu.com/", "http://example.com/"] {
            assert!(popup_link_allowed(url, true, true, None));
            assert!(!popup_link_allowed(url, false, true, None));
            assert!(!popup_link_allowed(url, true, false, None));
            assert!(!popup_link_allowed(url, false, false, None));
        }
    }

    #[test]
    fn popup_links_keep_the_navigation_gate_and_reject_blank_targets() {
        for url in [
            "", "about:blank", "javascript:alert(1)", "data:text/html,test",
            "file:///etc/passwd", "chrome://settings", "https://user:pass@example.com/",
            "http://localhost/", "http://10.0.0.1/", "http://127.0.0.1:49152/",
            "http://[::1]/", "http://169.254.169.254/",
        ] {
            assert!(!popup_link_allowed(url, true, true, None), "{url}");
        }
        assert!(!popup_link_allowed(&fixture_url(), true, true, None));
        assert!(!popup_link_allowed(&trusted_pane_url(), true, true, None));
        assert!(popup_link_allowed("http://127.0.0.1:49152/manual.html", true, true, Some(49152)));
        assert!(!popup_link_allowed("http://127.0.0.1:49153/manual.html", true, true, Some(49152)));
    }
    #[test]
    fn profile_is_absolute_and_separate() {
        assert!(profile_path(Path::new("relative")).is_err());
        assert!(profile_path(Path::new("/")).is_err());
        // Platform-neutral fixture: `/tmp` is not absolute on Windows, so the
        // base has to come from the host instead of a Unix literal.
        let base = std::env::temp_dir();
        assert!(profile_path(&base.join("x").join("..").join("y")).is_err());
        assert_eq!(
            profile_path(&base.join("c0")).unwrap(),
            base.join("c0").join("cef-c0-profile")
        );
    }
    #[test]
    fn only_exact_fixture_or_public_web_navigation() {
        let fixture = fixture_url();
        assert!(navigation_allowed(&fixture, &fixture, None));
        for raw in [
            "https://example.com/",
            "https://www.baidu.com/",
            "http://example.com/",
        ] {
            assert!(navigation_allowed(raw, &fixture, None), "{raw}");
        }
        for raw in [
            "file:///etc/passwd",
            "data:text/html,test",
            "javascript:alert(1)",
            "chrome://settings",
            "https://user:pass@example.com",
            "http://localhost",
            "http://localhost./",
            "http://a.local",
            "http://127.1/",
            "http://10.0.0.1/",
            "http://169.254.169.254/",
            "http://100.64.0.1/",
            "http://[::1]/",
            "http://[::ffff:127.0.0.1]/",
            "http://[fc00::1]/",
        ] {
            assert!(!navigation_allowed(raw, &fixture, None), "{raw}");
        }
    }
    #[test]
    fn loopback_exception_is_explicit_and_exact() {
        let fixture = fixture_url();
        assert!(!navigation_allowed(
            "http://127.0.0.1:49152/manual.html",
            &fixture,
            None
        ));
        assert!(navigation_allowed(
            "http://127.0.0.1:49152/manual.html",
            &fixture,
            Some(49152)
        ));
        for raw in [
            "http://127.0.0.1:49153/",
            "https://127.0.0.1:49152/",
            "http://127.0.0.2:49152/",
        ] {
            assert!(!navigation_allowed(raw, &fixture, Some(49152)));
        }
        assert!(fixture_port(Some("0")).is_err());
        assert!(fixture_port(Some("invalid")).is_err());
        assert_eq!(fixture_port(None).unwrap(), None);
    }
    #[test]
    fn trusted_pane_is_fixed_and_has_no_network_or_script_surface() {
        let trusted = trusted_pane_url();
        assert!(trusted_navigation_allowed(&trusted, &trusted));
        assert!(!trusted_navigation_allowed(
            "https://example.com/",
            &trusted
        ));
        let html = String::from_utf8(STANDARD.decode(trusted.split(',').nth(1).unwrap()).unwrap())
            .unwrap();
        assert!(html.contains("default-src 'none'"));
        assert!(!html.contains("<script"));
        assert!(!html.contains("<iframe"));
        assert!(html.contains("connect-src 'none'"));
        assert!(html.contains("script-src 'none'"));
        assert!(html.contains("form-action https://trilobite-chat.invalid"));
        assert!(!navigation_allowed("https://trilobite-chat.invalid/send", "", None));
    }
    #[test]
    fn control_panel_has_no_conversation_and_keeps_user_controls() {
        let html = include_str!("../assets/workspace.html");
        // The panel still carries the connection and hand-over guidance; the
        // wording lives in `i18n` now, so assert on the markers instead of on
        // any one language.
        assert!(html.contains("{{workspace.connecting}}"));
        assert!(html.contains("{{workspace.hint}}"));
        for id in ["handover", "resume", "stop", "privacy"] { assert!(html.contains(&format!("id=\"{id}\""))); }
        for old in ["<textarea", "id=\"messages\"", "id=\"send\"", "id=\"attach\""] { assert!(!html.contains(old)); }
        let sync=include_str!("../assets/chat-sync.js");
        assert!(sync.contains(".textContent="));
        assert!(!sync.contains("innerHTML"));
    }
    #[test]
    fn chat_intents_require_exact_trusted_user_main_frame() {
        let source=trusted_pane_url();
        let raw="https://trilobite-chat.invalid/send?message=%E4%BD%A0%E5%A5%BD&attach=on";
        assert_eq!(chat_command(raw,&source,true,true,false,"GET"),Some(ChatCommand::Send{text:"你好".into(),attach:true}));
        for other in [toolbar_url(),fixture_url(),"https://example.com".into()] {
            assert!(chat_command(raw,&other,true,true,false,"GET").is_none());
        }
        for (main,gesture,redirect,method) in [(false,true,false,"GET"),(true,false,false,"GET"),(true,true,true,"GET"),(true,true,false,"POST")] {
            assert!(chat_command(raw,&source,main,gesture,redirect,method).is_none());
        }
        for raw in ["https://trilobite-chat.invalid/send?message=a&message=b","https://trilobite-chat.invalid/send?message=a&tools=x","https://trilobite-chat.invalid/privacy?x=y","https://trilobite-chat.invalid/send?message=","https://trilobite-chat.invalid/exec","http://trilobite-chat.invalid/stop","https://trilobite-chat.invalid:1234/stop"] {
            assert!(chat_command(raw,&source,true,true,false,"GET").is_none(),"{raw}");
        }
    }
    #[test]
    fn snapshot_is_bounded_and_url_secrets_are_removed() {
        let raw=serde_json::json!({"blocked":false,"url":"https://user:secret@example.com/path?token=secret#private","title":"测试","text":"内容","truncated":false});
        let page=validate_snapshot(&raw.to_string()).unwrap();
        assert_eq!(page["url"],"https://example.com/path");
        assert!(validate_snapshot("{\"blocked\":true}").is_none());
        assert!(validate_snapshot(&serde_json::json!({"blocked":false,"url":"file:///secret","title":"t","text":"x"}).to_string()).is_none());
        assert!(validate_snapshot(&serde_json::json!({"blocked":false,"url":"https://example.com","title":"t","text":"x".repeat(48001)}).to_string()).is_none());
    }
    #[test]
    fn snapshot_gate_rejects_privacy_navigation_wrong_frame_and_expired_id() {
        let key=SnapshotKey{id:"1".into(),epoch:2,url:"https://example.com/".into(),frame:"main".into()};
        assert!(snapshot_current(&key,&key,false));
        assert!(!snapshot_current(&key,&key,true));
        let mut stale=key.clone();stale.id="old".into();assert!(!snapshot_current(&stale,&key,false));
        stale=key.clone();stale.epoch=1;assert!(!snapshot_current(&stale,&key,false));
        stale=key.clone();stale.url="https://example.org/".into();assert!(!snapshot_current(&stale,&key,false));
        stale=key.clone();stale.frame="iframe".into();assert!(!snapshot_current(&stale,&key,false));
    }
    #[test]
    fn address_is_normalized_but_is_not_the_gate() {
        assert_eq!(address_to_url("   "), None);
        assert_eq!(address_to_url(""), None);
        assert_eq!(address_to_url("baidu.com").unwrap(), "https://baidu.com");
        assert_eq!(
            address_to_url("https://example.com/").unwrap(),
            "https://example.com/"
        );
        assert_eq!(
            address_to_url("http://example.com/").unwrap(),
            "http://example.com/"
        );
        // A blocked scheme passes through unchanged and is still rejected downstream.
        assert_eq!(
            address_to_url("file:///etc/passwd").unwrap(),
            "file:///etc/passwd"
        );
    }
    #[test]
    fn page_actions_accept_only_the_whitelist() {
        assert_eq!(parse_page_action(r#"{"type":"click","ref":3}"#), Some(PageAction::Click{reference:3}));
        assert_eq!(parse_page_action(r#"{"type":"type","ref":5,"text":"关键词"}"#), Some(PageAction::Type{reference:5,text:"关键词".into()}));
        assert_eq!(parse_page_action(r#"{"type":"scroll","dy":-600}"#), Some(PageAction::Scroll{dy:-600}));
        for raw in [
            r#"{"type":"eval","code":"alert(1)"}"#, r#"{"type":"click"}"#, r#"{"type":"click","ref":0}"#,
            r#"{"type":"click","ref":81}"#, r##"{"type":"click","ref":3,"selector":"#x"}"##,
            r#"{"type":"type","ref":1,"text":""}"#, r#"{"type":"type","ref":1}"#,
            r#"{"type":"scroll","dy":0}"#, r#"{"type":"scroll","dy":9000}"#, r#"{"type":"scroll","dy":1.5}"#,
            r#"{"type":"click","ref":3,"extra":1}"#, "not json",
        ] { assert!(parse_page_action(raw).is_none(), "{raw}"); }
        assert!(parse_page_action(&format!(r#"{{"type":"type","ref":1,"text":"{}"}}"#, "x".repeat(2001))).is_none());
    }
    #[test]
    fn upload_actions_carry_bounded_absolute_paths_only() {
        // Built from the real temp dir so the absolute-path rule holds on every
        // platform the probe builds for.
        let file = std::env::temp_dir().join("tlb-upload.pdf");
        let path = file.to_str().expect("temp path is utf-8");
        let raw = serde_json::json!({"type":"upload","ref":7,"files":[path]}).to_string();
        assert_eq!(
            parse_page_action(&raw),
            Some(PageAction::Upload { reference: 7, files: vec![path.to_string()] })
        );
        let files: Vec<String> = (0..MAX_UPLOAD_FILES).map(|i| path.replace("tlb-upload", &format!("tlb-upload-{i}"))).collect();
        let at_limit = serde_json::json!({"type":"upload","ref":2,"files":files}).to_string();
        assert!(parse_page_action(&at_limit).is_some());
        let over_limit = serde_json::json!({"type":"upload","ref":2,"files":[path, path, path, path, path, path, path, path, path, path, path]}).to_string();
        assert!(parse_page_action(&over_limit).is_none());
        let long_path = format!("/{}", "a".repeat(MAX_UPLOAD_PATH_CHARS));
        for raw in [
            serde_json::json!({"type":"upload","ref":7,"files":[]}).to_string(),
            serde_json::json!({"type":"upload","ref":7,"files":path}).to_string(),
            serde_json::json!({"type":"upload","ref":7}).to_string(),
            serde_json::json!({"type":"upload","ref":0,"files":[path]}).to_string(),
            serde_json::json!({"type":"upload","ref":MAX_ELEMENTS + 1,"files":[path]}).to_string(),
            serde_json::json!({"type":"upload","ref":7,"files":["relative/a.pdf"]}).to_string(),
            serde_json::json!({"type":"upload","ref":7,"files":[1]}).to_string(),
            serde_json::json!({"type":"upload","ref":7,"files":["/tmp/a\u{0}b"]}).to_string(),
            serde_json::json!({"type":"upload","ref":7,"files":[long_path]}).to_string(),
            serde_json::json!({"type":"upload","ref":7,"files":[path],"extra":1}).to_string(),
        ] { assert!(parse_page_action(&raw).is_none(), "{raw}"); }
    }
    #[test]
    fn inventory_is_bounded_and_sanitized() {
        let ok=serde_json::json!({"blocked":false,"url":"https://u:s@example.com/p?token=1#x","title":"页","elements":[{"ref":1,"role":"button","name":"搜索","type":""}]});
        let page=validate_inventory(&ok.to_string()).unwrap();
        assert_eq!(page["url"],"https://example.com/p");
        assert!(validate_inventory(r#"{"blocked":true}"#).is_none());
        assert!(validate_inventory(r#"{"blocked":false,"title":"t","url":"file:///etc/passwd","elements":[]}"#).is_none());
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[]}).to_string()).is_some());
    }
    #[test]
    fn inventory_rejects_oversize_and_leaky_shapes() {
        let element=|name:&str| serde_json::json!({"ref":1,"role":"button","name":name,"type":""});
        let too_many:Vec<_>=(0..81).map(|_| element("a")).collect();
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":too_many}).to_string()).is_none());
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[element(&"x".repeat(121))]}).to_string()).is_none());
        let leaky=serde_json::json!({"ref":1,"role":"button","name":"a","type":"","value":"secret"});
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[leaky]}).to_string()).is_none());
    }
    #[test]
    fn action_result_keeps_only_a_short_note() {
        assert_eq!(validate_action_result(r#"{"ok":true,"note":"已点击"}"#), Some((true,"已点击".into())));
        assert_eq!(validate_action_result(r#"{"ok":false,"message":"元素已失效，请重新感知。"}"#).unwrap().0, false);
        assert!(validate_action_result(r#"{"ok":true,"extra":1}"#).is_none());
        assert!(validate_action_result(&format!(r#"{{"ok":true,"note":"{}"}}"#, "x".repeat(401))).is_none());
    }
    #[test]
    fn click_point_is_the_clamped_centre() {
        assert_eq!(click_point(ElementBox{x:10.0,y:20.0,w:100.0,h:40.0},900,600), Point{x:60,y:40});
        // Off-view boxes clamp into the viewport instead of being dropped by CEF.
        assert_eq!(click_point(ElementBox{x:-500.0,y:-500.0,w:20.0,h:20.0},900,600), Point{x:0,y:0});
        assert_eq!(click_point(ElementBox{x:5000.0,y:5000.0,w:20.0,h:20.0},900,600), Point{x:899,y:599});
        assert_eq!(wheel_point(900,600), Point{x:450,y:300});
        assert_eq!(wheel_point(0,0), Point{x:0,y:0});
    }
    #[test]
    fn key_steps_treat_only_a_trailing_newline_as_submit() {
        assert_eq!(key_steps("ab"), vec![KeyStep::Char('a'), KeyStep::Char('b')]);
        assert_eq!(key_steps("咖啡杯"), vec![KeyStep::Char('咖'), KeyStep::Char('啡'), KeyStep::Char('杯')]);
        assert_eq!(key_steps("ab\n"), vec![KeyStep::Char('a'), KeyStep::Char('b'), KeyStep::Enter]);
        assert_eq!(key_steps("a\nb"), vec![KeyStep::Char('a'), KeyStep::Enter, KeyStep::Char('b')]);
        assert_eq!(key_steps("\n"), vec![KeyStep::Enter]);
        assert!(key_steps("").is_empty());
    }
    #[test]
    fn pacing_jitter_is_deterministic_and_not_flat() {
        assert_eq!(jitter_ms(0,50), 50);
        assert_eq!(jitter_ms(1,50), 87);
        assert_eq!(jitter_ms(3,50), 50 + (111 % 41) as u32);
        let spread: Vec<u32> = (0..10).map(|s| jitter_ms(s,50)).collect();
        assert!(spread.iter().any(|v| *v != spread[0]), "pacing must not be perfectly regular");
    }
    #[test]
    fn inventory_accepts_rect_and_viewport_but_still_rejects_leaks() {
        let element=serde_json::json!({"ref":1,"role":"button","name":"搜索","type":"","rect":{"x":1.5,"y":2.0,"w":30.0,"h":9.0}});
        let page=serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","viewport":{"w":900,"h":600},"elements":[element]});
        assert!(validate_inventory(&page.to_string()).is_some());
        let bad_rect=serde_json::json!({"ref":1,"role":"button","name":"a","type":"","rect":{"x":1,"y":2,"w":-3,"h":4}});
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[bad_rect]}).to_string()).is_none());
        let extra=serde_json::json!({"ref":1,"role":"button","name":"a","type":"","rect":{"x":1,"y":2,"w":3,"h":4,"z":9}});
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[extra]}).to_string()).is_none());
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","viewport":{"w":0,"h":600},"elements":[]}).to_string()).is_none());
    }
    #[test]
    fn operate_and_handover_intents_require_the_fixed_source() {
        let source=trusted_pane_url();
        let decode=|raw:&str| chat_command(raw,&source,true,true,false,"GET");
        let raw="https://trilobite-chat.invalid/operate?message=%E6%90%9C%E7%B4%A2&mode=operate";
        assert_eq!(decode(raw),Some(ChatCommand::Operate{text:"搜索".into()}));
        assert_eq!(decode("https://trilobite-chat.invalid/operate?message=x&attach=on&mode=operate"),Some(ChatCommand::Operate{text:"x".into()}));
        assert_eq!(decode("https://trilobite-chat.invalid/handover"),Some(ChatCommand::Handover));
        assert_eq!(decode("https://trilobite-chat.invalid/resume"),Some(ChatCommand::Resume));
        for missing in ["https://trilobite-chat.invalid/operate?message=x","https://trilobite-chat.invalid/operate?mode=operate","https://trilobite-chat.invalid/operate?message=x&mode=other"] {
            assert!(decode(missing).is_none(),"{missing}");
        }
        assert!(chat_command("https://trilobite-chat.invalid/handover",&toolbar_url(),true,true,false,"GET").is_none());
        assert!(chat_command("https://trilobite-chat.invalid/handover",&source,false,true,false,"GET").is_none());
    }
}



#[cfg(test)]
mod cdp_tests {
    use super::*;

    fn params(step: &CdpStep) -> &serde_json::Value {
        &step.params
    }

    #[test]
    fn input_mode_defaults_to_devtools() {
        assert_eq!(input_mode(None), InputMode::Devtools);
        assert_eq!(input_mode(Some("")), InputMode::Devtools);
        assert_eq!(input_mode(Some("native")), InputMode::Native);
        assert_eq!(input_mode(Some("synthetic")), InputMode::Synthetic);
        assert!(input_mode_synthetic(Some("synthetic")));
        assert!(!input_mode_synthetic(None));
    }

    #[test]
    fn cdp_click_moves_then_presses_then_releases() {
        let steps = cdp_click(Point { x: 10, y: 20 });
        let kinds: Vec<&str> = steps
            .iter()
            .map(|step| params(step).get("type").and_then(serde_json::Value::as_str).unwrap_or_default())
            .collect();
        assert_eq!(kinds, vec!["mouseMoved", "mousePressed", "mouseReleased"]);
        assert!(steps.iter().all(|step| step.method == "Input.dispatchMouseEvent"));
        assert_eq!(params(&steps[0]).get("x").and_then(serde_json::Value::as_i64), Some(10));
        assert_eq!(params(&steps[0]).get("y").and_then(serde_json::Value::as_i64), Some(20));
        // the press and release carry the left button, the move does not
        assert_eq!(params(&steps[1]).get("button").and_then(serde_json::Value::as_str), Some("left"));
        assert_eq!(params(&steps[2]).get("button").and_then(serde_json::Value::as_str), Some("left"));
        assert_eq!(params(&steps[0]).get("button").and_then(serde_json::Value::as_str), Some("none"));
        // pacing: the move is immediate, the press waits for it to settle
        assert_eq!(steps[0].delay_ms, 0);
        assert!(steps[1].delay_ms >= 40);
        assert!(steps[2].delay_ms >= 30);
    }

    #[test]
    fn cdp_type_uses_key_pairs_for_ascii_and_text_insertion_for_cjk() {
        let steps = cdp_type(Point { x: 1, y: 2 }, "ab便携咖啡杯\n");
        // three pointer steps to focus the field, then the characters
        assert_eq!(params(&steps[0]).get("type").and_then(serde_json::Value::as_str), Some("mouseMoved"));
        assert_eq!(params(&steps[1]).get("type").and_then(serde_json::Value::as_str), Some("mousePressed"));
        assert_eq!(params(&steps[2]).get("type").and_then(serde_json::Value::as_str), Some("mouseReleased"));

        let inserted: Vec<String> = steps
            .iter()
            .filter(|step| step.method == "Input.insertText")
            .filter_map(|step| step.params.get("text").and_then(serde_json::Value::as_str).map(str::to_string))
            .collect();
        assert_eq!(inserted, vec!["便携咖啡杯".to_string()]);

        let ascii_downs: Vec<String> = steps
            .iter()
            .filter(|step| step.method == "Input.dispatchKeyEvent")
            .filter(|step| step.params.get("type").and_then(serde_json::Value::as_str) == Some("keyDown"))
            .filter_map(|step| step.params.get("key").and_then(serde_json::Value::as_str).map(str::to_string))
            .collect();
        assert_eq!(ascii_downs, vec!["a".to_string(), "b".to_string(), "Enter".to_string()]);

        // every key down is answered by a key up
        let downs = steps.iter().filter(|s| s.params.get("type").and_then(serde_json::Value::as_str) == Some("keyDown")).count();
        let ups = steps.iter().filter(|s| s.params.get("type").and_then(serde_json::Value::as_str) == Some("keyUp")).count();
        assert_eq!(downs, ups);
    }

    #[test]
    fn cdp_type_has_no_enter_without_a_trailing_newline() {
        let steps = cdp_type(Point { x: 1, y: 2 }, "ab");
        assert!(!steps.iter().any(|step| {
            step.params.get("key").and_then(serde_json::Value::as_str) == Some("Enter")
        }));
    }

    #[test]
    fn cdp_key_maps_ascii_and_leaves_cjk_keyless() {
        assert_eq!(cdp_key('a'), ("a".to_string(), 65));
        assert_eq!(cdp_key('A'), ("A".to_string(), 65));
        assert_eq!(cdp_key('7'), ("7".to_string(), 55));
        assert_eq!(cdp_key(' '), (" ".to_string(), 32));
        assert_eq!(cdp_key('\n'), ("Enter".to_string(), 13));
        assert_eq!(cdp_key('便'), ("便".to_string(), 0));
        assert_eq!(cdp_code('a'), "KeyA");
        assert_eq!(cdp_code('7'), "Digit7");
        assert_eq!(cdp_code(' '), "Space");
        assert_eq!(cdp_code('便'), "");
    }

    #[test]
    fn cdp_wheel_reports_the_delta_it_was_given() {
        let steps = cdp_wheel(Point { x: 5, y: 6 }, 600);
        assert_eq!(steps.len(), 1);
        assert_eq!(steps[0].method, "Input.dispatchMouseEvent");
        assert_eq!(steps[0].params.get("type").and_then(serde_json::Value::as_str), Some("mouseWheel"));
        assert_eq!(steps[0].params.get("deltaY").and_then(serde_json::Value::as_i64), Some(600));
    }

    #[test]
    fn ws_text_frame_round_trips_through_parse() {
        for payload in [b"".as_slice(), b"{}".as_slice(), &[b'x'; 200][..]] {
            let frame = ws_text_frame(payload, 0x0102_0304);
            assert_eq!(frame[0], 0x81, "opcode should be a final text frame");
            assert!(frame[1] & 0x80 != 0, "client frames must be masked");
            let parsed = ws_parse_frame(&frame).expect("our own frame should parse");
            assert_eq!(parsed.payload, payload);
            assert_eq!(parsed.opcode, 0x1);
            assert_eq!(parsed.consumed, frame.len());
        }
    }

    #[test]
    fn ws_parse_frame_waits_for_a_complete_frame() {
        let frame = ws_text_frame(b"hello devtools", 7);
        for cut in 1..frame.len() {
            assert_eq!(ws_parse_frame(&frame[..cut]), None, "cut at {cut} should be incomplete");
        }
        assert!(ws_parse_frame(&frame).is_some());
        // trailing bytes beyond one frame are left for the next parse
        let mut two = frame.clone();
        two.extend_from_slice(&frame);
        let first = ws_parse_frame(&two).expect("first frame parses");
        assert_eq!(first.consumed, frame.len());
    }

    #[test]
    fn ws_parse_frame_reads_an_extended_length_header() {
        // 126 is the marker for a 16-bit length, so exercise it explicitly
        let mut partial = vec![0x81u8, 126];
        partial.extend_from_slice(&(4u16).to_be_bytes());
        partial.extend_from_slice(b"oo");
        assert_eq!(ws_parse_frame(&partial), None, "16-bit length still needs a body");
        let mut frame = vec![0x81u8, 126];
        frame.extend_from_slice(&(4u16).to_be_bytes());
        frame.extend_from_slice(b"abcd");
        let parsed = ws_parse_frame(&frame).expect("unmasked server frame parses");
        assert_eq!(parsed.payload, b"abcd");
        assert_eq!(parsed.consumed, frame.len());
    }

    #[test]
    fn ws_parse_frame_refuses_an_absurd_length() {
        let mut frame = vec![0x81u8, 127];
        frame.extend_from_slice(&((MAX_WS_FRAME + 1) as u64).to_be_bytes());
        assert_eq!(ws_parse_frame(&frame), None);
    }

    #[test]
    fn devtools_target_prefers_exact_url_and_never_picks_a_trusted_pane() {
        let targets = serde_json::json!([
            {"type":"page","title":"浏览器导航","url":"data:text/html;charset=utf-8;base64,AAA",
             "webSocketDebuggerUrl":"ws://127.0.0.1:1/devtools/page/TOOLBAR"},
            {"type":"page","title":"浏览器助手","url":"data:text/html;charset=utf-8;base64,BBB",
             "webSocketDebuggerUrl":"ws://127.0.0.1:1/devtools/page/PANE"},
            {"type":"page","title":"手动浏览测试页","url":"data:text/html;base64,CCC",
             "webSocketDebuggerUrl":"ws://127.0.0.1:1/devtools/page/CONTENT"},
        ]);
        let list = targets.as_array().expect("array");

        assert_eq!(
            devtools_target(list, "data:text/html;base64,CCC").as_deref(),
            Some("ws://127.0.0.1:1/devtools/page/CONTENT")
        );
        // an unknown URL falls back to the first page that is not a trusted pane
        assert_eq!(
            devtools_target(list, "https://example.com/").as_deref(),
            Some("ws://127.0.0.1:1/devtools/page/CONTENT")
        );
        // if only trusted panes are present, refuse rather than guess
        let panes = vec![targets[0].clone(), targets[1].clone()];
        assert_eq!(devtools_target(&panes, "https://example.com/"), None);
        assert_eq!(devtools_target(&[], "https://example.com/"), None);
    }

    #[test]
    fn http_body_starts_after_the_blank_line() {
        let response = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]";
        assert_eq!(http_body(response), Some(b"[]".as_slice()));
        assert_eq!(http_body(b"HTTP/1.1 200 OK\r\n"), None);
    }

    #[test]
    fn http_content_length_reads_the_declared_body_size() {
        let headers = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 42\r\n";
        assert_eq!(http_content_length(headers), Some(42));
        assert_eq!(http_content_length(b"HTTP/1.1 200 OK\r\ncontent-length: 7\r\n"), Some(7));
        assert_eq!(http_content_length(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"), None);
        assert_eq!(http_content_length(b""), None);
    }

    #[test]
    fn devtools_requests_carry_the_required_headers() {
        let upgrade = devtools_ws_upgrade("127.0.0.1:9222", "/devtools/page/AB", "dGhlIHNhbXBsZSBub25jZQ==");
        for needle in [
            "GET /devtools/page/AB HTTP/1.1",
            "Host: 127.0.0.1:9222",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version: 13",
        ] {
            assert!(upgrade.contains(needle), "missing {needle:?} in upgrade request");
        }
        let get = devtools_http_get("127.0.0.1:9222", "/json/list");
        assert!(get.starts_with("GET /json/list HTTP/1.1\r\nHost: 127.0.0.1:9222\r\n"));
    }

    #[test]
    fn navigate_actions_are_scheme_bounded() {
        assert_eq!(
            parse_page_action(r#"{"type":"navigate","url":"https://example.com/orders"}"#),
            Some(PageAction::Navigate { url: "https://example.com/orders".to_string() })
        );
        assert_eq!(
            parse_page_action(r#"{"type":"navigate","url":"http://127.0.0.1:8080/x"}"#),
            Some(PageAction::Navigate { url: "http://127.0.0.1:8080/x".to_string() })
        );
        // the host decides whether the destination is reachable, but nothing
        // that is not plain http(s) should get that far
        for url in ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "//example.com", ""] {
            let raw = serde_json::json!({ "type": "navigate", "url": url }).to_string();
            assert_eq!(parse_page_action(&raw), None, "{url} should be rejected");
        }
        let long = "https://example.com/".to_string() + &"x".repeat(MAX_ACTION_URL);
        let raw = serde_json::json!({ "type": "navigate", "url": long }).to_string();
        assert_eq!(parse_page_action(&raw), None);
    }

    #[test]
    fn read_actions_are_bounded_and_carry_no_script() {
        assert_eq!(
            parse_page_action(r#"{"type":"read"}"#),
            Some(PageAction::Read { selector: None, max_chars: DEFAULT_READ_CHARS })
        );
        assert_eq!(
            parse_page_action(r##"{"type":"read","selector":"#orders","max_chars":500}"##),
            Some(PageAction::Read { selector: Some("#orders".to_string()), max_chars: 500 })
        );
        for raw in [
            r#"{"type":"read","script":"alert(1)"}"#,
            r#"{"type":"read","max_chars":0}"#,
            r#"{"type":"read","selector":""}"#,
            r#"{"type":"read","selector":7}"#,
        ] {
            assert_eq!(parse_page_action(raw), None, "{raw} should be rejected");
        }
        let oversized = format!(r#"{{"type":"read","max_chars":{}}}"#, MAX_READ_TEXT + 1);
        assert_eq!(parse_page_action(&oversized), None);
        let long_selector = format!(r#"{{"type":"read","selector":"{}"}}"#, "a".repeat(MAX_SELECTOR + 1));
        assert_eq!(parse_page_action(&long_selector), None);
    }

    #[test]
    fn eval_actions_are_bounded_and_reject_extra_keys() {
        let script = r#"({"a":1}).a + "')"#;
        let raw = serde_json::json!({"type": "eval", "script": script}).to_string();
        assert!(matches!(
            parse_page_action(&raw),
            Some(PageAction::Eval { script: parsed, max_chars })
                if parsed == script && max_chars == DEFAULT_READ_CHARS
        ));
        // Quotes and braces inside the script are data: the action contract
        // decides the shape, not the script's own syntax.
        assert!(parse_page_action(r##"{"type":"eval","script":"1","selector":"#a"}"##).is_none());
        assert!(parse_page_action(r#"{"type":"eval","script":""}"#).is_none());
        assert!(parse_page_action(r#"{"type":"eval"}"#).is_none());
        let oversized =
            serde_json::json!({"type": "eval", "script": "x".repeat(MAX_EVAL_SCRIPT + 1)}).to_string();
        assert!(parse_page_action(&oversized).is_none());
        let just_fits =
            serde_json::json!({"type": "eval", "script": "x".repeat(MAX_EVAL_SCRIPT)}).to_string();
        assert!(parse_page_action(&just_fits).is_some());
        // The length cap is shared with read, so an eval cannot out-read a read.
        assert!(parse_page_action(r#"{"type":"eval","script":"1","max_chars":20001}"#).is_none());
    }

    #[test]
    fn privacy_refuses_exactly_the_page_reading_requests() {
        assert!(page_request_reads_page("observe"));
        assert!(page_request_reads_page("read"));
        assert!(page_request_reads_page("eval"));
        // Acting on the page is not reading it; that is gated by handover instead.
        assert!(!page_request_reads_page("act"));
        assert!(!page_request_reads_page("navigate"));
    }

    #[test]
    fn eval_replies_go_through_the_bounded_reader() {
        let value = validate_eval_result(r#"{"ok":false,"message":"脚本执行出错：boom"}"#).unwrap();
        assert_eq!(value.get("ok").and_then(serde_json::Value::as_bool), Some(false));
        assert_eq!(
            value.get("message").and_then(serde_json::Value::as_str),
            Some("脚本执行出错：boom")
        );
        // A page cannot inflate the reason past the cap, and unknown keys are
        // stripped rather than forwarded to whoever reads the reply.
        let huge = serde_json::json!({"ok": false, "message": "x".repeat(400)}).to_string();
        assert!(validate_eval_result(&huge).is_none());
        assert!(validate_eval_result(r#"{"ok":false,"message":"boom","extra":1}"#).is_none());
    }

    #[test]
    fn read_result_is_bounded_and_strips_unknown_keys() {
        let value = validate_read_result(r#"{"ok":true,"text":"订单 A","chars":900,"truncated":true}"#)
            .expect("a well formed read reply");
        assert_eq!(value.get("text").and_then(serde_json::Value::as_str), Some("订单 A"));
        assert_eq!(value.get("chars").and_then(serde_json::Value::as_u64), Some(900));
        assert_eq!(value.get("truncated").and_then(serde_json::Value::as_bool), Some(true));
        assert!(value.get("selector").is_none());

        assert!(validate_read_result(r#"{"ok":false,"message":"没有匹配该选择器的元素。"}"#).is_some());
        assert!(validate_read_result(r#"{"ok":true,"text":"x","extra":1}"#).is_none());
        assert!(validate_read_result(r#"{"ok":true}"#).is_none());
        assert!(validate_read_result("not json").is_none());
        let oversized = format!(r#"{{"ok":true,"text":"{}"}}"#, "x".repeat(MAX_READ_TEXT + 1));
        assert!(validate_read_result(&oversized).is_none());
    }
}
