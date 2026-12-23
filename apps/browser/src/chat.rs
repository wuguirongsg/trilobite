//! All renderer/Views state lives on CEF's UI thread. Only owned JSON crosses
//! the private stdio pipe; no remote-debug port or page-callable bridge exists.
use base64::{Engine, engine::general_purpose::STANDARD};
use cef::*;
use serde_json::{Value, json};
use std::cell::RefCell;
use std::io::Write;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

static PIPE: AtomicBool = AtomicBool::new(false);
static STOPPING: AtomicBool = AtomicBool::new(false);
static READER: Mutex<Option<std::thread::JoinHandle<()>>> = Mutex::new(None);
const MAX_LOG: usize = 40;
#[derive(Default)]
struct State {
    connected: bool,
    busy: bool,
    privacy: bool,
    /// True while the user has taken over: the agent must not touch the page.
    handover: bool,
    /// True while the host is running an operate loop for this window.
    operating: bool,
    epoch: u64,
    counter: u64,
    pending: Option<Pending>,
    op: Option<PendingOp>,
    /// A navigation the agent asked for and is still waiting on. The reply is
    /// held back until the page actually commits, a load error arrives, or the
    /// deadline passes: reporting success when the command was merely submitted
    /// is how an agent ends up acting on a page that never loaded.
    nav: Option<PendingNav>,
    /// Geometry from the last inventory. Native injection needs viewport
    /// coordinates, and a reference missing here is simply stale — never guessed.
    boxes: Vec<(u32, trilobite_cef_c0::ElementBox)>,
    viewport: (i32, i32),
    messages: Vec<Value>,
    log: Vec<String>,
    status: String,
    clear: bool,
    draft: String,
}
struct Pending {
    key: trilobite_cef_c0::SnapshotKey,
    text: String,
}
/// One in-flight host page request (observe/act) awaiting a renderer result.
struct PendingOp {
    id: String,
}
struct PendingNav {
    id: String,
    url: String,
}
thread_local! { static STATE:RefCell<State>=RefCell::new(State::default()); }

fn send(value: Value) -> bool {
    if !PIPE.load(Ordering::SeqCst) {
        return false;
    }
    let mut out = std::io::stdout().lock();
    serde_json::to_writer(&mut out, &value).is_ok()
        && out.write_all(b"\n").is_ok()
        && out.flush().is_ok()
}

/// Wait until the inherited stdin pipe has data, or the timeout elapses.
///
/// The bounded wait is what lets `shutdown` join this CEF-calling thread before
/// the framework unloads; a plain blocking read would hang that join.
#[cfg(unix)]
fn stdin_readable(timeout_ms: i32) -> bool {
    let mut fd = libc::pollfd {
        fd: 0,
        events: libc::POLLIN,
        revents: 0,
    };
    (unsafe { libc::poll(&mut fd, 1, timeout_ms) }) > 0
}

/// Windows has no `poll(2)` for pipes, so wait on the inherited stdin handle.
#[cfg(windows)]
fn stdin_readable(timeout_ms: u32) -> bool {
    unsafe {
        let handle = GetStdHandle(STD_INPUT_HANDLE);
        if handle.is_null() {
            return false;
        }
        WaitForSingleObject(handle, timeout_ms) == WAIT_OBJECT_0
    }
}

#[cfg(windows)]
#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetStdHandle(n_std_handle: u32) -> *mut core::ffi::c_void;
    fn WaitForSingleObject(h_handle: *mut core::ffi::c_void, dw_milliseconds: u32) -> u32;
}

#[cfg(windows)]
const STD_INPUT_HANDLE: u32 = -10i32 as u32;
#[cfg(windows)]
const WAIT_OBJECT_0: u32 = 0;

/// Read one chunk from the inherited stdin pipe.
#[cfg(unix)]
fn read_stdin(chunk: &mut [u8]) -> isize {
    unsafe { libc::read(0, chunk.as_mut_ptr().cast(), chunk.len()) }
}

/// `libc::read` on Windows takes a 32-bit length and returns an `int`.
#[cfg(windows)]
fn read_stdin(chunk: &mut [u8]) -> isize {
    let len = chunk.len().min(u32::MAX as usize) as u32;
    unsafe { libc::read(0, chunk.as_mut_ptr().cast(), len) as isize }
}

pub fn start() {
    if std::env::var("TLB_CEF_CHAT_PIPE").as_deref() != Ok("1") {
        return;
    }
    PIPE.store(true, Ordering::SeqCst);
    send(json!({"type":"ready","version":1}));
    let thread = std::thread::spawn(|| {
        let mut bytes = Vec::new();
        let mut chunk = [0u8; 8192];
        'reading: while !STOPPING.load(Ordering::SeqCst) {
            // A bounded wait keeps shutdown able to join this CEF-calling
            // thread before the framework unloads.
            if !stdin_readable(100) {
                continue;
            }
            let n = read_stdin(&mut chunk);
            if n <= 0 {
                break;
            }
            bytes.extend_from_slice(&chunk[..n as usize]);
            if bytes.len() > 256 * 1024 {
                break;
            }
            while let Some(end) = bytes.iter().position(|b| *b == b'\n') {
                let line: Vec<_> = bytes.drain(..end + 1).collect();
                let Ok(event) = serde_json::from_slice::<Value>(&line) else {
                    break 'reading;
                };
                if STOPPING.load(Ordering::SeqCst) {
                    break 'reading;
                }
                let mut task = PipeEvent::new(event);
                post_task(ThreadId::UI, Some(&mut task));
            }
        }
        PIPE.store(false, Ordering::SeqCst);
        if !STOPPING.load(Ordering::SeqCst) {
            let mut task = PipeEvent::new(json!({"type":"disconnected"}));
            post_task(ThreadId::UI, Some(&mut task));
        }
    });
    *READER.lock().expect("reader thread slot") = Some(thread);
}

pub fn shutdown() {
    // There is no longer a pane browser whose close callback sent this signal.
    send(json!({"type":"stop"}));
    STOPPING.store(true, Ordering::SeqCst);
    if let Some(reader) = READER.lock().expect("reader thread slot").take() {
        let _ = reader.join();
    }
    STATE.with(|s| *s.borrow_mut() = State::default());
}

pub fn navigating() {
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        s.epoch = s.epoch.wrapping_add(1);
        if s.pending.take().is_some() {
            s.busy = false;
            s.status = "页面已切换，未发送页面内容。请重新附带当前页。".into();
        }
    });
    sync();
}
pub fn toolbar_state() -> Value {
    STATE.with(|state| {
        let s = state.borrow();
        json!({"connected":s.connected,"privacy":s.privacy,"handover":s.handover,
            "operating":s.operating || s.op.is_some() || s.nav.is_some(),
            "open":crate::host::controls_open()})
    })
}

fn sync() {
    crate::host::sync_toolbar();
}
fn fail(message: &str) {
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        s.busy = false;
        s.operating = false;
        s.pending = None;
        s.status = message.into();
    });
    sync();
}
fn push_log(text: &str) {
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        if s.log.len() >= MAX_LOG {
            s.log.remove(0);
        }
        s.log.push(text.to_string());
    });
}
fn dispatch(text: String, page: Option<Value>) {
    if !send(json!({"type":"send","text":text,"page":page})) {
        fail("对话连接已断开，请关闭浏览器窗口后从主应用重新打开。");
        return;
    }
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        s.pending = None;
        s.clear = true;
        if s.messages.len() >= 8 {
            s.messages.drain(..2);
        }
        let source = page.as_ref().map(|p| {
            format!(
                "{} · {}",
                p["title"].as_str().unwrap_or(""),
                p["url"].as_str().unwrap_or("")
            )
        });
        s.messages
            .push(json!({"role":"user","text":text,"page":page.is_some(),"source":source}));
        s.messages.push(json!({"role":"assistant","text":""}));
        s.status = if page.is_some() {
            "已附带当前页可见文本，等待回复…"
        } else {
            "等待回复…"
        }
        .into();
    });
    sync();
}

/// Start the host-driven operate loop for one user goal.
fn dispatch_operate(text: String) {
    let allowed = STATE.with(|s| {
        let mut s = s.borrow_mut();
        if !s.connected || s.busy {
            return false;
        }
        if s.privacy {
            s.status = "隐私模式下不能自动操作页面。".into();
            return false;
        }
        if s.handover {
            s.status = "你正在操作页面；先「交还给 Agent」再让它操作。".into();
            return false;
        }
        s.busy = true;
        s.operating = true;
        true
    });
    if !allowed {
        sync();
        return;
    }
    if !send(json!({"type":"operate","text":text})) {
        fail("对话连接已断开，请关闭浏览器窗口后从主应用重新打开。");
        return;
    }
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        s.clear = true;
        s.log.clear();
        if s.messages.len() >= 8 {
            s.messages.drain(..2);
        }
        s.messages.push(json!({"role":"user","text":text,"page":false,"source":null}));
        s.messages.push(json!({"role":"assistant","text":"","page":false,"source":null}));
        s.status = "Agent 正在操作页面…".into();
    });
    sync();
}

/// A host page request. Every kind the renderer serves passes through here, and
/// all of them are refused while the user has taken over. The action itself is
/// validated before it is forwarded.
fn page_op(event: &Value) {
    let Some(id) = event.get("id").and_then(Value::as_str).map(str::to_string) else {
        return;
    };
    let op = event.get("op").cloned().unwrap_or(Value::Null);
    let (handover, privacy) = STATE.with(|s| {
        let s = s.borrow();
        (s.handover, s.privacy)
    });
    if handover {
        reply_op(&id, false, json!({"message":"已交给你操作，Agent 不再操作页面。"}));
        return;
    }
    let kind = op.get("kind").and_then(Value::as_str).unwrap_or_default();
    // Reading the page is exactly what privacy mode forbids, so the operating
    // loop obeys the same switch a manual page attachment does.
    if privacy && trilobite_cef_c0::page_request_reads_page(kind) {
        reply_op(&id, false, json!({"message":"隐私模式：不读取当前页。"}));
        return;
    }
    // Tab management is answered from the window's own registry, so it needs no
    // frame and no renderer round trip — and page content has no way into it.
    if kind == "tabs" {
        tabs_op(&id, &op);
        return;
    }
    let Some(frame) = crate::host::active_browser().and_then(|b| b.main_frame()) else {
        reply_op(&id, false, json!({"message":"当前页面未就绪。"}));
        return;
    };
    let (name, payload) = match kind {
        "observe" => (trilobite_cef_c0::INVENTORY_REQUEST, None),
        "read" => {
            let Some((selector, max_chars)) = parse_read_request(&op) else {
                reply_op(&id, false, json!({"message":"读取参数不被允许，已拒绝。"}));
                return;
            };
            request_read(&id, selector, max_chars);
            return;
        }
        "eval" => {
            let Some((script, max_chars)) = parse_eval_request(&op) else {
                reply_op(&id, false, json!({"message":"脚本参数不被允许，已拒绝。"}));
                return;
            };
            request_eval(&id, script, max_chars);
            return;
        }
        "act" => {
            let raw = op.get("action").cloned().unwrap_or(Value::Null).to_string();
            let Some(action) = trilobite_cef_c0::parse_page_action(&raw) else {
                reply_op(&id, false, json!({"message":"动作不被允许，已拒绝。"}));
                return;
            };
            if trilobite_cef_c0::input_mode_synthetic(std::env::var("TLB_CEF_INPUT").ok().as_deref()) {
                // Uploads are answered by the host's dialog handler, which the
                // synthetic arm never reaches: refuse rather than hand the page
                // an action its script cannot carry out.
                if matches!(action, trilobite_cef_c0::PageAction::Upload { .. }) {
                    reply_op(&id, false, json!({"message":"当前注入模式不支持文件上传，请改用默认注入模式。"}));
                    return;
                }
                // Legacy arm, kept only so the driver study can compare both
                // injectors against one build. JS-synthesised events carry
                // isTrusted=false, which is exactly why this is not the default.
                (trilobite_cef_c0::ACT_REQUEST, Some(STANDARD.encode(raw.as_bytes())))
            } else {
                dispatch_action(&id, action);
                return;
            }
        }
        _ => {
            reply_op(&id, false, json!({"message":"未知的页面请求。"}));
            return;
        }
    };
    STATE.with(|s| s.borrow_mut().op = Some(PendingOp { id: id.clone() }));
    if let Some(mut message) = process_message_create(Some(&CefString::from(name))) {
        if let Some(list) = message.argument_list() {
            list.set_string(0, Some(&CefString::from(id.as_str())));
            if let Some(payload) = payload {
                list.set_string(1, Some(&CefString::from(payload.as_str())));
            }
        }
        frame.send_process_message(ProcessId::RENDERER, Some(&mut message));
    }
    let mut task = OpTimeout::new(id);
    post_delayed_task(ThreadId::UI, Some(&mut task), 8000);
}

fn reply_op(id: &str, ok: bool, data: Value) {
    send(json!({"type":"op_result","id":id,"ok":ok,"data":data}));
    sync();
}

/// Tab management for the agent: list / open / activate / close.
///
/// Everything here is answered from the window's registry. The list carries page
/// titles, which is why privacy mode refuses this op along with observe/read/eval
/// — while the user's own tab strip keeps working, because it does not come
/// through this path at all.
fn tabs_op(id: &str, op: &Value) {
    let action = op.get("action").cloned().unwrap_or(Value::Null);
    match action.get("type").and_then(Value::as_str).unwrap_or_default() {
        "list" => {
            let report = tabs_report(&crate::host::tabs_snapshot());
            reply_op(id, true, report);
        }
        "open" => {
            let Some(url) = action.get("url").and_then(Value::as_str) else {
                reply_op(id, false, json!({"message":"打开标签需要 url。"}));
                return;
            };
            // Same gate the agent's navigate already answers to.
            let fixture = trilobite_cef_c0::fixture_url();
            let port =
                trilobite_cef_c0::fixture_port(std::env::var("TLB_CEF_FIXTURE_PORT").ok().as_deref())
                    .ok()
                    .flatten();
            if !trilobite_cef_c0::navigation_allowed(url, &fixture, port) {
                reply_op(id, false, json!({"message":"这个地址不允许打开。"}));
                return;
            }
            match crate::host::open_tab(url) {
                Ok(tab) => reply_op(id, true, json!({
                    "note": format!("已在新标签打开 {url}（标签 {tab}）。页面可能仍在加载，observe 若报无元素可稍后重试。"),
                    "tab": tab,
                    "tabs": tabs_report(&crate::host::tabs_snapshot())["tabs"].clone(),
                })),
                Err(message) => reply_op(id, false, json!({"message": message})),
            }
        }
        "activate" => match tab_argument(&action) {
            Some(target) if crate::host::activate_tab(target) => reply_op(id, true, json!({
                "note": format!("已切到标签 {target}（后续动作都作用于它）"),
                "tabs": tabs_report(&crate::host::tabs_snapshot())["tabs"].clone(),
            })),
            Some(target) => reply_op(id, false, json!({"message": format!("没有标签 {target}。")})),
            None => reply_op(id, false, json!({"message":"切换标签需要数字 id。"})),
        },
        "close" => match tab_argument(&action) {
            Some(target) if crate::host::close_tab(target) => reply_op(id, true, json!({
                "note": format!("已关闭标签 {target}"),
                "tabs": tabs_report(&crate::host::tabs_snapshot())["tabs"].clone(),
            })),
            Some(target) => reply_op(id, false, json!({"message": format!("没有标签 {target}。")})),
            None => reply_op(id, false, json!({"message":"关闭标签需要数字 id。"})),
        },
        _ => reply_op(
            id,
            false,
            json!({"message":"未知的标签操作（可选 list / open / activate / close）。"}),
        ),
    }
}

/// A tab id must be a positive integer. Anything else is refused rather than
/// coerced, so a caller cannot reach a tab by a name it does not own.
fn tab_argument(action: &Value) -> Option<i32> {
    action.get("id")?.as_i64().and_then(|id| i32::try_from(id).ok()).filter(|id| *id > 0)
}

/// The tab list as it goes to the model: bounded, and never a place to put page
/// markup. Titles are page-controlled, so they are truncated like any other page
/// text and are never allowed to influence a decision here.
fn tabs_report(tabs: &[trilobite_cef_c0::TabView]) -> Value {
    let listed: Vec<Value> = tabs
        .iter()
        .take(trilobite_cef_c0::MAX_TABS)
        .map(|tab| {
            json!({
                "id": tab.id,
                "title": trilobite_cef_c0::truncate_chars(&tab.title, trilobite_cef_c0::MAX_TAB_TITLE),
                "url": trilobite_cef_c0::truncate_chars(&tab.url, trilobite_cef_c0::MAX_ACTION_URL),
                "active": tab.active,
            })
        })
        .collect();
    let active = tabs.iter().find(|tab| tab.active).map(|tab| tab.id);
    json!({
        "note": match active {
            Some(id) => format!("共 {} 个标签，当前是标签 {id}。", listed.len()),
            None => "当前没有标签。".to_string(),
        },
        "tabs": listed,
        "active": active,
        "count": listed.len(),
    })
}

/// Validate a read request through the same action contract as every other
/// action, so a read cannot smuggle anything the contract would refuse.
fn parse_read_request(source: &Value) -> Option<(Option<String>, usize)> {
    let candidate = json!({
        "type": "read",
        "selector": source.get("selector").cloned().unwrap_or(Value::Null),
        "max_chars": source.get("max_chars").cloned().unwrap_or(Value::Null),
    });
    match trilobite_cef_c0::parse_page_action(&candidate.to_string())? {
        trilobite_cef_c0::PageAction::Read { selector, max_chars } => Some((selector, max_chars)),
        _ => None,
    }
}

/// Ask the renderer for a bounded text excerpt. The reply arrives as READ_RESULT,
/// and its `note` carries the text so the operating loop can put it in front of
/// the model without any other plumbing.
fn request_read(id: &str, selector: Option<String>, max_chars: usize) {
    let Some(frame) = crate::host::active_browser().and_then(|b| b.main_frame()) else {
        reply_op(id, false, json!({"message":"当前页面未就绪。"}));
        return;
    };
    STATE.with(|s| s.borrow_mut().op = Some(PendingOp { id: id.to_string() }));
    let request = json!({ "selector": selector, "max_chars": max_chars }).to_string();
    if let Some(mut message) =
        process_message_create(Some(&CefString::from(trilobite_cef_c0::READ_REQUEST)))
    {
        if let Some(list) = message.argument_list() {
            list.set_string(0, Some(&CefString::from(id)));
            list.set_string(1, Some(&CefString::from(STANDARD.encode(request.as_bytes()).as_str())));
        }
        frame.send_process_message(ProcessId::RENDERER, Some(&mut message));
    }
    let mut task = OpTimeout::new(id.to_string());
    post_delayed_task(ThreadId::UI, Some(&mut task), 8000);
}

/// Validate an eval request through the same action contract as every other
/// action, so a script cannot arrive by a path the contract itself would refuse.
fn parse_eval_request(source: &Value) -> Option<(String, usize)> {
    let candidate = json!({
        "type": "eval",
        "script": source.get("script").cloned().unwrap_or(Value::Null),
        "max_chars": source.get("max_chars").cloned().unwrap_or(Value::Null),
    });
    match trilobite_cef_c0::parse_page_action(&candidate.to_string())? {
        trilobite_cef_c0::PageAction::Eval { script, max_chars } => Some((script, max_chars)),
        _ => None,
    }
}

/// Run a caller-supplied script in the page and hand back its completion value.
///
/// The reply arrives as EVAL_RESULT on the same path a read takes, so the bounds,
/// the single-reply guarantee and the pacing timeout all behave identically.
fn request_eval(id: &str, script: String, max_chars: usize) {
    let Some(frame) = crate::host::active_browser().and_then(|b| b.main_frame()) else {
        reply_op(id, false, json!({"message":"当前页面未就绪。"}));
        return;
    };
    STATE.with(|s| s.borrow_mut().op = Some(PendingOp { id: id.to_string() }));
    let request = json!({ "script": script, "max_chars": max_chars }).to_string();
    if let Some(mut message) =
        process_message_create(Some(&CefString::from(trilobite_cef_c0::EVAL_REQUEST)))
    {
        if let Some(list) = message.argument_list() {
            list.set_string(0, Some(&CefString::from(id)));
            list.set_string(1, Some(&CefString::from(STANDARD.encode(request.as_bytes()).as_str())));
        }
        frame.send_process_message(ProcessId::RENDERER, Some(&mut message));
    }
    let mut task = OpTimeout::new(id.to_string());
    post_delayed_task(ThreadId::UI, Some(&mut task), 8000);
}

/// Complete a native (browser-injected) action. Exactly one reply per request,
/// even if the pacing timeout already fired for this id.
pub fn finish_native(id: &str, ok: bool, data: Value) {
    if take_op(id) {
        reply_op(id, ok, data);
    }
    sync();
}

/// Report a pending navigation from the content page's load handler. The agent
/// is told the page finished loading — or that it failed — and never just that
/// the command went out.
pub fn page_loaded(ok: bool, detail: &str) {
    let pending = STATE.with(|s| s.borrow_mut().nav.take());
    let Some(pending) = pending else {
        return;
    };
    let url = &pending.url;
    if ok {
        reply_op(&pending.id, true, json!({"note":format!("已打开 {url}（加载完成）")}));
    } else {
        reply_op(&pending.id, false, json!({"message":format!("打开 {url} 失败（{detail}）。")}));
    }
    sync();
}

/// True while the user holds the page. Paced injection re-checks this between
/// every step, so taking over aborts mid-sequence instead of finishing it.
pub fn handed_over() -> bool {
    STATE.with(|s| s.borrow().handover)
}

/// Remember the geometry the page just reported so the next action can be
/// injected natively. Bounded by the inventory itself; never sent to the model.
fn cache_geometry(data: &Value) {
    let boxes: Vec<(u32, trilobite_cef_c0::ElementBox)> = data
        .get("elements")
        .and_then(Value::as_array)
        .map(|elements| {
            elements
                .iter()
                .filter_map(|element| {
                    let reference = u32::try_from(element.get("ref")?.as_u64()?).ok()?;
                    let rect = element.get("rect")?.as_object()?;
                    let number = |key: &str| rect.get(key)?.as_f64();
                    Some((
                        reference,
                        trilobite_cef_c0::ElementBox {
                            x: number("x")?,
                            y: number("y")?,
                            w: number("w")?,
                            h: number("h")?,
                        },
                    ))
                })
                .collect()
        })
        .unwrap_or_default();
    let viewport = data
        .get("viewport")
        .and_then(Value::as_object)
        .map(|object| {
            (
                object.get("w").and_then(Value::as_f64).unwrap_or(0.0) as i32,
                object.get("h").and_then(Value::as_f64).unwrap_or(0.0) as i32,
            )
        })
        .unwrap_or((0, 0));
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        s.boxes = boxes;
        s.viewport = viewport;
    });
}

fn lookup_box(boxes: &[(u32, trilobite_cef_c0::ElementBox)], reference: u32) -> Option<trilobite_cef_c0::ElementBox> {
    boxes.iter().find(|(r, _)| *r == reference).map(|(_, rect)| *rect)
}

/// Route one already-validated action: navigation goes to the browser itself,
/// everything else to the input injector.
fn dispatch_action(id: &str, action: trilobite_cef_c0::PageAction) {
    if let trilobite_cef_c0::PageAction::Navigate { url } = &action {
        let fixture = trilobite_cef_c0::fixture_url();
        let port =
            trilobite_cef_c0::fixture_port(std::env::var("TLB_CEF_FIXTURE_PORT").ok().as_deref())
                .ok()
                .flatten();
        if !trilobite_cef_c0::navigation_allowed(url, &fixture, port) {
            reply_op(id, false, json!({"message":"这个地址不允许打开。"}));
            return;
        }
        let Some(frame) = crate::host::active_browser().and_then(|b| b.main_frame()) else {
            reply_op(id, false, json!({"message":"当前页面未就绪。"}));
            return;
        };
        STATE.with(|s| {
            s.borrow_mut().nav = Some(PendingNav { id: id.to_string(), url: url.clone() });
        });
        frame.load_url(Some(&CefString::from(url.as_str())));
        let mut task = OpTimeout::new(id.to_string());
        post_delayed_task(ThreadId::UI, Some(&mut task), 30000);
        return;
    }
    // An upload is answered by the file chooser, not by the click that opens it.
    // Replying on click completion would report an upload that never happened,
    // so this path reports from the chooser (or from its deadline) instead.
    if let trilobite_cef_c0::PageAction::Upload { reference, files } = &action {
        dispatch_upload(id, *reference, files);
        return;
    }
    if let trilobite_cef_c0::PageAction::Read { selector, max_chars } = action {
        request_read(id, selector, max_chars);
        return;
    }
    STATE.with(|s| s.borrow_mut().op = Some(PendingOp { id: id.to_string() }));
    // Typing is paced one key at a time, so the reply budget has to grow with it.
    let budget = 8000
        + match &action {
            trilobite_cef_c0::PageAction::Type { text, .. } => {
                trilobite_cef_c0::key_steps(text).len() as i64 * 90
            }
            _ => 0,
        };
    let mut timeout = OpTimeout::new(id.to_string());
    post_delayed_task(ThreadId::UI, Some(&mut timeout), budget);
    let (boxes, viewport) = STATE.with(|s| {
        let s = s.borrow();
        (s.boxes.clone(), s.viewport)
    });
    match action {
        trilobite_cef_c0::PageAction::Click { reference } => {
            let Some(rect) = lookup_box(&boxes, reference) else {
                reply_op(id, false, json!({"message":"元素已失效，请重新感知。"}));
                return;
            };
            crate::input::click(trilobite_cef_c0::click_point(rect, viewport.0, viewport.1), id);
        }
        trilobite_cef_c0::PageAction::Type { reference, text } => {
            let Some(rect) = lookup_box(&boxes, reference) else {
                reply_op(id, false, json!({"message":"元素已失效，请重新感知。"}));
                return;
            };
            crate::input::type_text(trilobite_cef_c0::click_point(rect, viewport.0, viewport.1), &text, id);
        }
        trilobite_cef_c0::PageAction::Scroll { dy } => {
            crate::input::scroll(trilobite_cef_c0::wheel_point(viewport.0, viewport.1), dy, id);
        }
        // Navigation, reads and evals are handled before this point: none of the
        // three is something the input pipeline can express. Uploads are handled
        // before it too — their reply belongs to the chooser, not to the click.
        trilobite_cef_c0::PageAction::Navigate { .. }
        | trilobite_cef_c0::PageAction::Read { .. }
        | trilobite_cef_c0::PageAction::Eval { .. }
        | trilobite_cef_c0::PageAction::Upload { .. } => {}
    }
}

/// How long an injected upload waits for the chooser to answer. The chooser opens
/// inside the click's own task; the margin covers a slow machine without making
/// the agent wait long to learn that the click opened nothing.
const UPLOAD_CHOOSER_WAIT_MS: i64 = 5000;

/// Park the files for the chooser, then click the input that opens it. The reply
/// belongs to the chooser: `on_file_dialog` answers accepted uploads, and
/// `UploadDeadline` answers the clicks that opened nothing.
fn dispatch_upload(id: &str, reference: u32, files: &[String]) {
    let (boxes, viewport) = STATE.with(|s| {
        let s = s.borrow();
        (s.boxes.clone(), s.viewport)
    });
    let Some(rect) = lookup_box(&boxes, reference) else {
        reply_op(id, false, json!({"message":"元素已失效，请重新感知。"}));
        return;
    };
    // The host is the side that reads the disk, so it re-checks every path
    // rather than trusting the action it was handed.
    let mut paths = Vec::with_capacity(files.len());
    for raw in files {
        let path = std::path::Path::new(raw);
        if !path.is_absolute() {
            reply_op(id, false, json!({"message":"上传路径必须是绝对路径。"}));
            return;
        }
        let Ok(meta) = std::fs::metadata(path) else {
            reply_op(id, false, json!({"message":format!("找不到要上传的文件：{raw}")}));
            return;
        };
        if !meta.is_file() {
            reply_op(id, false, json!({"message":format!("只能上传文件，不能上传文件夹：{raw}")}));
            return;
        }
        if meta.len() > trilobite_cef_c0::MAX_UPLOAD_FILE_BYTES {
            reply_op(id, false, json!({"message":format!("单个文件不能超过 25 MB：{raw}")}));
            return;
        }
        paths.push(raw.to_string());
    }
    crate::host::set_pending_upload(paths, id);
    crate::input::click(trilobite_cef_c0::click_point(rect, viewport.0, viewport.1), id);
    let mut deadline = UploadDeadline::new(id.to_string());
    post_delayed_task(ThreadId::UI, Some(&mut deadline), UPLOAD_CHOOSER_WAIT_MS);
}

/// Report an upload the chooser actually accepted, against the request whose
/// click opened it.
pub fn answer_injected_upload(id: &str, files: &[String]) {
    let names: Vec<&str> = files.iter()
        .filter_map(|path| std::path::Path::new(path).file_name().and_then(|name| name.to_str()))
        .collect();
    let label = if names.is_empty() {
        format!("{} 个文件", files.len())
    } else {
        names.join("、")
    };
    let note = format!("已上传 {label}");
    send(json!({"type":"op_result","id":id,"ok":true,"data":{"note":note,"files":files}}));
    sync();
}

wrap_task! {
    struct UploadDeadline { id: String }
    impl Task {
        fn execute(&self) {
            // Still parked means the click opened no chooser: `ref` was not a
            // file input, or the sequence was interrupted. Saying so is the
            // point — an agent that believes a missing upload landed goes on to
            // submit an empty form.
            if crate::host::clear_pending_upload_for(&self.id) {
                reply_op(&self.id, false, json!({
                    "message":"点击后没有唤起文件选择器，上传未发生。请确认 ref 指向 input[type=file]。"
                }));
            }
        }
    }
}

/// Consume the pending host request if its id matches; never act on a stale one.
fn take_op(id: &str) -> bool {
    STATE.with(|s| {
        let mut s = s.borrow_mut();
        if s.op.as_ref().is_some_and(|o| o.id == id) {
            s.op = None;
            true
        } else {
            false
        }
    })
}

pub fn command(command: trilobite_cef_c0::ChatCommand) {
    use trilobite_cef_c0::ChatCommand;
    match command {
        ChatCommand::ClosePanel => crate::host::set_controls_open(false),
        ChatCommand::Privacy => {
            STATE.with(|s| {
                let mut s = s.borrow_mut();
                s.privacy = !s.privacy;
                if s.privacy {
                    if s.pending.take().is_some() {
                        s.busy = false;
                    } else if s.busy {
                        send(json!({"type":"stop"}));
                    }
                }
                s.status = if s.privacy {
                    "隐私模式：禁止读取当前页；已发送的内容无法撤回。"
                } else {
                    "隐私模式已关闭；仍需逐条勾选才读取当前页。"
                }
                .into();
            });
            sync();
        }
        ChatCommand::Handover => {
            STATE.with(|s| {
                let mut s = s.borrow_mut();
                s.handover = true;
                s.operating = false;
                s.status = "已交给你操作：Agent 已停止页面操作，直到你「交还给 Agent」。".into();
            });
            // Injection runs off the UI thread, so the handover must be visible
            // there too — this is what aborts a paced action mid-sequence.
            trilobite_cef_c0::set_page_handover(true);
            push_log("已交给你操作");
            send(json!({"type":"handover"}));
            sync();
        }
        ChatCommand::Resume => {
            STATE.with(|s| {
                let mut s = s.borrow_mut();
                s.handover = false;
                s.status = "已交还给 Agent；下次发送操作任务时它可再次操作页面。".into();
            });
            trilobite_cef_c0::set_page_handover(false);
            send(json!({"type":"resume"}));
            sync();
        }
        ChatCommand::Stop => {
            // Main-agent page requests use the same handover gate as paced input.
            // Stop bars subsequent browser actions until the user hands back.
            self::command(ChatCommand::Handover);
            send(json!({"type":"stop"}));
        }
        ChatCommand::Send { text, attach } => {
            let allowed = STATE.with(|s| {
                let mut s = s.borrow_mut();
                if !s.connected || s.busy {
                    return false;
                }
                if attach && s.privacy {
                    s.status = "隐私模式下不能附带当前页。".into();
                    return false;
                }
                s.busy = true;
                true
            });
            if !allowed {
                sync();
                return;
            }
            if !attach {
                dispatch(text, None);
                return;
            }
            let Some(frame) = crate::host::active_browser().and_then(|b| b.main_frame()) else {
                fail("当前页面未就绪，请稍后重试。");
                return;
            };
            let id = STATE.with(|s| {
                let mut s = s.borrow_mut();
                s.counter += 1;
                let id = s.counter.to_string();
                s.pending = Some(Pending {
                    key: trilobite_cef_c0::SnapshotKey {
                        id: id.clone(),
                        epoch: s.epoch,
                        url: CefString::from(&frame.url()).to_string(),
                        frame: CefString::from(&frame.identifier()).to_string(),
                    },
                    text,
                });
                s.status = "正在读取当前页可见文本…".into();
                id
            });
            sync();
            if let Some(mut message) =
                process_message_create(Some(&CefString::from("tlb.page.snapshot.v1")))
            {
                if let Some(list) = message.argument_list() {
                    list.set_string(0, Some(&CefString::from(id.as_str())));
                }
                frame.send_process_message(ProcessId::RENDERER, Some(&mut message));
            }
            let mut task = SnapshotTimeout::new(id);
            post_delayed_task(ThreadId::UI, Some(&mut task), 5000);
        }
        ChatCommand::Operate { text } => dispatch_operate(text),
    }
}

/// Route a renderer process message to the matching pending request.
pub fn process_message(
    browser: Option<&mut Browser>,
    frame: Option<&mut Frame>,
    source: ProcessId,
    message: Option<&mut ProcessMessage>,
) -> i32 {
    let (Some(browser), Some(frame), Some(message)) = (browser, frame, message) else {
        return 1;
    };
    let name = CefString::from(&message.name()).to_string();
    match name.as_str() {
        trilobite_cef_c0::SNAPSHOT_RESULT => snapshot(Some(browser), Some(frame), source, Some(message)),
        trilobite_cef_c0::INVENTORY_RESULT
        | trilobite_cef_c0::ACT_RESULT
        | trilobite_cef_c0::READ_RESULT
        | trilobite_cef_c0::EVAL_RESULT => page_result(browser, frame, source, message),
        _ => 1,
    }
}

fn page_result(
    browser: &mut Browser,
    frame: &mut Frame,
    source: ProcessId,
    message: &mut ProcessMessage,
) -> i32 {
    if source != ProcessId::RENDERER
        || frame.is_main() != 1
        || !crate::host::is_tab_browser(browser.identifier())
    {
        return 1;
    }
    let Some(args) = message.argument_list() else {
        return 1;
    };
    let id = CefString::from(&args.string(0)).to_string();
    let name = CefString::from(&message.name()).to_string();
    if !take_op(&id) {
        return 1;
    }
    let raw = CefString::from(&args.string(1)).to_string();
    match name.as_str() {
        trilobite_cef_c0::INVENTORY_RESULT => match trilobite_cef_c0::validate_inventory(&raw) {
            Some(mut data) => {
                cache_geometry(&data);
                // Every observation carries the tab list: the model always knows
                // what else is open, and never has to spend a round trip asking.
                let report = tabs_report(&crate::host::tabs_snapshot());
                if let Some(object) = data.as_object_mut() {
                    object.insert("tabs".into(), report["tabs"].clone());
                    object.insert("active_tab".into(), report["active"].clone());
                }
                reply_op(&id, true, data)
            }
            None => reply_op(
                &id,
                false,
                json!({"message":"页面不可操作：可能是登录、验证码或没有可交互元素。请改用「我来操作」。"}),
            ),
        },
        trilobite_cef_c0::READ_RESULT => match trilobite_cef_c0::validate_read_result(&raw) {
            Some(data) if data.get("ok").and_then(Value::as_bool) == Some(true) => {
                let text = data.get("text").and_then(Value::as_str).unwrap_or_default();
                let chars = data.get("chars").and_then(Value::as_u64).unwrap_or(0);
                let truncated = data.get("truncated").and_then(Value::as_bool).unwrap_or(false);
                // `note` is what the operating loop shows the model, so the text
                // travels there; the structured fields stay for other callers.
                reply_op(
                    &id,
                    true,
                    json!({
                        "note": format!("读取 {chars} 字{}：{text}", if truncated { "（已截断）" } else { "" }),
                        "text": text,
                        "chars": chars,
                        "truncated": truncated,
                    }),
                )
            }
            Some(data) => reply_op(
                &id,
                false,
                json!({"message": data.get("message").and_then(Value::as_str).unwrap_or("读取失败。")}),
            ),
            None => reply_op(&id, false, json!({"message":"页面读取结果无法识别。"})),
        },
        trilobite_cef_c0::EVAL_RESULT => match trilobite_cef_c0::validate_eval_result(&raw) {
            Some(data) if data.get("ok").and_then(Value::as_bool) == Some(true) => {
                let text = data.get("text").and_then(Value::as_str).unwrap_or_default();
                let chars = data.get("chars").and_then(Value::as_u64).unwrap_or(0);
                let truncated = data.get("truncated").and_then(Value::as_bool).unwrap_or(false);
                // Same shape as a read reply: `note` is what the operating loop
                // shows the model, and the text travels there.
                reply_op(
                    &id,
                    true,
                    json!({
                        "note": format!("eval 返回 {chars} 字{}：{text}", if truncated { "（已截断）" } else { "" }),
                        "text": text,
                        "chars": chars,
                        "truncated": truncated,
                    }),
                )
            }
            Some(data) => reply_op(
                &id,
                false,
                json!({"message": data.get("message").and_then(Value::as_str).unwrap_or("脚本执行失败。")}),
            ),
            None => reply_op(&id, false, json!({"message":"脚本执行结果无法识别。"})),
        },
        _ => match trilobite_cef_c0::validate_action_result(&raw) {
            Some((ok, note)) => reply_op(&id, ok, json!({"note":note})),
            None => reply_op(&id, false, json!({"message":"动作结果无法识别。"})),
        },
    }
    1
}

pub fn snapshot(
    browser: Option<&mut Browser>,
    frame: Option<&mut Frame>,
    source: ProcessId,
    message: Option<&mut ProcessMessage>,
) -> i32 {
    let (Some(browser), Some(frame), Some(message)) = (browser, frame, message) else {
        return 1;
    };
    if source != ProcessId::RENDERER
        || frame.is_main() != 1
        || CefString::from(&message.name()).to_string() != "tlb.page.snapshot.result.v1"
        || !crate::host::is_tab_browser(browser.identifier())
    {
        return 1;
    }
    let Some(args) = message.argument_list() else {
        return 1;
    };
    let id = CefString::from(&args.string(0)).to_string();
    let text = STATE.with(|s| {
        let mut s = s.borrow_mut();
        let pending = s.pending.as_ref()?;
        let current = trilobite_cef_c0::SnapshotKey {
            id,
            epoch: s.epoch,
            url: CefString::from(&frame.url()).to_string(),
            frame: CefString::from(&frame.identifier()).to_string(),
        };
        if !trilobite_cef_c0::snapshot_current(&pending.key, &current, s.privacy) {
            return None;
        }
        s.pending.take().map(|p| p.text)
    });
    if let Some(text) = text {
        if let Some(page) =
            trilobite_cef_c0::validate_snapshot(&CefString::from(&args.string(1)).to_string())
        {
            dispatch(text, Some(page));
        } else {
            fail(
                "未读取页面：可能是登录、验证码、正在输入的表单或无可见正文。请手动完成后重试，或取消附页仅发送问题。",
            );
        }
    }
    1
}

wrap_task! {
    pub struct ChatIntent { value:trilobite_cef_c0::ChatCommand }
    impl Task { fn execute(&self){command(self.value.clone());} }
}
wrap_task! {
    struct SnapshotTimeout { id:String }
    impl Task {
        fn execute(&self) {
            if STATE.with(|s|s.borrow().pending.as_ref().is_some_and(|p|p.key.id==self.id)) {fail("页面读取超时，未发送。请稍后重试或取消附带当前页。");}
        }
    }
}
wrap_task! {
    struct OpTimeout { id:String }
    impl Task {
        fn execute(&self) {
            if take_op(&self.id) {
                reply_op(&self.id, false, json!({"message":"页面响应超时。"}));
            }
            // A navigation that never committed must still be answered once, and
            // must not replay itself if the page lands after the deadline.
            let stale = STATE.with(|s| {
                let mut s = s.borrow_mut();
                if s.nav.as_ref().is_some_and(|n| n.id == self.id) {
                    s.nav.take()
                } else {
                    None
                }
            });
            if let Some(stale) = stale {
                reply_op(&stale.id, false, json!({"message":format!("打开 {} 超时，尚未加载完成。", stale.url)}));
                sync();
            }
        }
    }
}
wrap_task! {
    struct PipeEvent { value:Value }
    impl Task {
        fn execute(&self) {
            let event=&self.value;
            if let Some("op") = event.get("type").and_then(Value::as_str) { page_op(event); sync(); return; }
            STATE.with(|s|{
                let mut s=s.borrow_mut();
                match event.get("type").and_then(Value::as_str) {
                    Some("connected") if event.get("version")==Some(&json!(1))=>{s.connected=true;s.status="已连接主 Agent；可在控制面板随时接管。".into();}
                    Some("token") if s.busy=>{
                        if let Some(last)=s.messages.last_mut() {
                            let text=last["text"].as_str().unwrap_or("").to_string();
                            let delta=event.get("text").and_then(Value::as_str).unwrap_or("");
                            if text.len()+delta.len()<=64000 {last["text"]=format!("{text}{delta}").into();}
                        }
                        s.status="正在回复…".into();
                    }
                    Some("step")=>{
                        let text=event.get("text").and_then(Value::as_str).unwrap_or("").to_string();
                        if s.log.len()>=MAX_LOG {s.log.remove(0);}
                        s.log.push(text.clone());
                        s.status=text;
                    }
                    Some("control")=>{
                        let user=event.get("state").and_then(Value::as_str)==Some("user");
                        s.handover=user;
                        trilobite_cef_c0::set_page_handover(user);
                    }
                    Some("done")=>{let was_operating=s.operating;s.busy=false;s.operating=false;s.status=if was_operating {"操作结束。"} else {"回复完成 · 未操作网页"}.into();}
                    Some("error"|"cancelled")=>{
                        s.busy=false;s.pending=None;s.operating=false;s.status=event.get("message").and_then(Value::as_str).unwrap_or("回复中断，请重试。").into();
                        if event["type"]=="error" {
                            s.draft=s.messages.iter().rev().find(|v|v["role"]=="user").and_then(|v|v["text"].as_str()).unwrap_or("").into();
                        }
                    }
                    Some("disconnected")=>{s.connected=false;s.busy=false;s.pending=None;s.op=None;s.operating=false;s.status="对话连接已断开，请关闭窗口后从主应用重新打开。".into();}
                    _=>{}
                }
            });sync();
        }
    }
}
