use cef::*;
use std::cell::{Cell, RefCell};
use std::time::Instant;
use trilobite_cef_c0::toolbar_visibility::ToolbarVisibility;
use trilobite_cef_c0::bookmarks::BookmarkStore;
use trilobite_cef_c0::downloads;
use trilobite_cef_c0::session::SessionStore;

// The two capabilities borrowed from the host OS. `mac.rs` is unchanged; this
// alias is the only place that decides which platform module supplies them.
#[cfg(target_os = "macos")]
use crate::mac as platform;
#[cfg(windows)]
use crate::win as platform;

thread_local! {
    static BROWSERS: RefCell<Vec<Browser>> = const { RefCell::new(Vec::new()) };
    // One entry per content tab. The window shows exactly one of them; the rest
    // stay alive — and logged in — with their views hidden.
    static TABS: RefCell<Vec<TabEntry>> = const { RefCell::new(Vec::new()) };
    static ACTIVE_TAB: Cell<i32> = const { Cell::new(0) };
    // Parent panel of every tab view. It is a fill layout, so all tabs occupy
    // the same box and switching tabs is a visibility flip, not a re-parent.
    static TAB_STACK: RefCell<Option<Panel>> = const { RefCell::new(None) };
    // A mounted content view awaiting Browser creation. Binding and focus run
    // in a queued UI task, after CEF's creation callbacks have returned.
    static PENDING_TAB: RefCell<Option<(BrowserView, String)>> = const { RefCell::new(None) };
    static TOOLBAR_BROWSER: RefCell<Option<Browser>> = const { RefCell::new(None) };
    // Content-browser factory inputs, kept so a tab can be opened after startup.
    static CONTENT_SOURCE: RefCell<Option<ContentSource>> = const { RefCell::new(None) };
    static CONTROLS_OPEN: Cell<bool> = const { Cell::new(false) };
    static TOOLBAR_DRAG: RefCell<Vec<DraggableRegion>> = const { RefCell::new(Vec::new()) };
    static WORKSPACE_WINDOW: RefCell<Option<Window>> = const { RefCell::new(None) };
    static TOOLBAR_PANEL: RefCell<Option<Panel>> = const { RefCell::new(None) };
    static ROOT_PANEL: RefCell<Option<Panel>> = const { RefCell::new(None) };
    static CHROME: RefCell<ChromeMotion> = RefCell::new(ChromeMotion::new());
    static TOOLBAR_FOCUSED: Cell<bool> = const { Cell::new(false) };
    static CHROME_HEIGHT: Cell<i32> = const { Cell::new(92) };
    static SESSION: RefCell<Option<SessionStore>> = const { RefCell::new(None) };
    static BOOKMARKS: RefCell<Option<BookmarkStore>> = const { RefCell::new(None) };
    static BOOKMARK_PANEL: Cell<bool> = const { Cell::new(false) };
    static RESTORING: RefCell<Option<RestorePlan>> = const { RefCell::new(None) };
    static SHUTTING_DOWN: Cell<bool> = const { Cell::new(false) };
}

struct RestorePlan { remaining: std::collections::VecDeque<String>, active: usize }

/// Paths the agent named for a chooser it is about to open, plus the deadline
/// that keeps a stale choice from answering a later, human click.
struct PendingUpload { files: Vec<String>, op_id: String, expires_at: Instant }

/// How long a parked choice stays answerable. Long enough for the click to reach
/// the chooser, short enough that a mis-aimed upload cannot answer the user's own
/// upload well after the fact.
const PENDING_UPLOAD_TTL: std::time::Duration = std::time::Duration::from_secs(20);

/// A `Mutex`, not thread-local: the paths are parked by the action dispatcher and
/// consumed by CEF's dialog callback, and only one of those is guaranteed to run
/// on the UI thread.
static PENDING_UPLOAD: std::sync::Mutex<Option<PendingUpload>> = std::sync::Mutex::new(None);

fn lock_pending() -> std::sync::MutexGuard<'static, Option<PendingUpload>> {
    PENDING_UPLOAD.lock().unwrap_or_else(|poison| poison.into_inner())
}

/// Park files for the chooser the clicked input is about to open. `op_id` is the
/// request the answer — or the absence of one — must be reported against.
pub fn set_pending_upload(files: Vec<String>, op_id: &str) {
    *lock_pending() = Some(PendingUpload {
        files,
        op_id: op_id.to_string(),
        expires_at: Instant::now() + PENDING_UPLOAD_TTL,
    });
}

/// Take the parked choice if it is still fresh. One-shot by construction: an
/// answered chooser, an expired one, and one the agent never caused all leave
/// nothing behind for the next click.
fn take_pending_upload() -> Option<PendingUpload> {
    let pending = lock_pending().take()?;
    (Instant::now() < pending.expires_at).then_some(pending)
}

/// Drop the parked choice if it belongs to `op_id`, reporting whether it was
/// still waiting. This is how a click that never opened a chooser is answered
/// instead of silently leaving the agent to assume the upload happened.
pub fn clear_pending_upload_for(op_id: &str) -> bool {
    let mut slot = lock_pending();
    if slot.as_ref().is_some_and(|pending| pending.op_id == op_id) {
        *slot = None;
        return true;
    }
    false
}

/// What a page's file input asked for, in host terms. Platform modules turn it
/// into a native panel so this file stays free of AppKit/Win32 types.
pub struct FileDialogRequest<'a> {
    pub title: Option<&'a str>,
    pub default_name: Option<&'a str>,
    pub default_path: Option<&'a str>,
    pub multi: bool,
    pub choose_directories: bool,
    pub save: bool,
}

/// Where browser downloads land: `~/Downloads` when it exists, else the temp
/// directory, so a download never fails just because the folder was renamed.
fn downloads_dir() -> std::path::PathBuf {
    std::env::var_os("HOME")
        .map(std::path::PathBuf::from)
        .map(|home| home.join("Downloads"))
        .filter(|dir| dir.is_dir())
        .unwrap_or_else(std::env::temp_dir)
}

/// A download target that never overwrites an existing file.
fn download_target(name: &str) -> std::path::PathBuf {
    downloads::unique_path(&downloads_dir(), name)
}

fn file_name_of(path: &str) -> String {
    std::path::Path::new(path)
        .file_name()
        .map(|name| name.to_string_lossy().to_string())
        .unwrap_or_else(|| path.to_string())
}

pub fn configure_session(profile: &std::path::Path, explicit: Option<&str>, fixture: &str, port: Option<u16>) -> String {
    let store = SessionStore::load(profile);
    // A language picked inside the browser wins; otherwise inherit whatever the
    // main application passed. Set before any page URL is built, because the
    // documents embed their own text.
    let locale = store
        .state
        .locale
        .clone()
        .unwrap_or_else(|| std::env::var("TLB_CEF_LOCALE").unwrap_or_default());
    trilobite_cef_c0::i18n::set_locale(&locale);
    BOOKMARKS.with(|cell| *cell.borrow_mut() = Some(BookmarkStore::load(profile)));
    let (mut tabs, active) = store.state.startup(explicit, fixture, port);
    let first = tabs.remove(0);
    SESSION.with(|cell| *cell.borrow_mut() = Some(store));
    RESTORING.with(|cell| *cell.borrow_mut() = Some(RestorePlan { remaining: tabs.into(), active }));
    first
}

fn persist_session(exclude: Option<i32>) {
    if SHUTTING_DOWN.with(Cell::get) || RESTORING.with(|cell| cell.borrow().is_some()) { return; }
    let tabs = tabs_snapshot();
    let tabs: Vec<_> = tabs.iter().filter(|tab| Some(tab.id) != exclude).collect();
    let active = tabs.iter().position(|tab| tab.active).unwrap_or(0);
    SESSION.with(|cell| {
        if let Some(store) = cell.borrow_mut().as_mut() {
            let urls = tabs.iter().map(|tab| {
                if tab.url.len() > 8192 { trilobite_cef_c0::session::HOME.into() }
                else { trilobite_cef_c0::session::stored_url(&tab.url) }
            }).collect::<Vec<_>>();
            if store.state.tabs == urls && store.state.active == active { return; }
            let previous = std::mem::replace(&mut store.state.tabs, urls);
            let previous_active = std::mem::replace(&mut store.state.active, active);
            if let Err(error) = store.save() {
                store.state.tabs = previous; store.state.active = previous_active;
                eprintln!("Tbrowser session save failed: {error}");
            }
        }
    });
}

fn begin_shutdown() {
    if !SHUTTING_DOWN.with(Cell::get) { persist_session(None); SHUTTING_DOWN.with(|cell| cell.set(true)); }
}

fn sync_internal(browser: &Browser, status: &str) {
    if let Some(frame) = browser.main_frame() {
        let url = CefString::from(&frame.url()).to_string();
        if url == trilobite_cef_c0::home_url() || url == trilobite_cef_c0::settings_url() {
            let (mode, locale) = SESSION.with(|cell| {
                let cell = cell.borrow();
                let store = cell.as_ref();
                (
                    store.map(|store| store.state.mode).unwrap_or_default(),
                    store.and_then(|store| store.state.locale.clone()),
                )
            });
            let marks = bookmarks_json();
            let script = trilobite_cef_c0::internal_pages::sync_script(
                mode,
                status,
                &marks,
                locale.as_deref(),
            );
            frame.execute_java_script(Some(&CefString::from(script.as_str())), None, 0);
        }
    }
}

/// Saved bookmarks as JSON for the toolbar panel and the settings page.
fn bookmarks_json() -> String {
    BOOKMARKS.with(|cell| {
        let store = cell.borrow();
        let items = store.as_ref().map(|store| store.state.items.clone()).unwrap_or_default();
        trilobite_cef_c0::bookmarks::payload(&items)
    })
}

fn open_settings() {
    let existing = TABS.with(|cell| cell.borrow().iter().find(|tab| tab.url == trilobite_cef_c0::session::SETTINGS).map(|tab| tab.id));
    if let Some(id) = existing { activate_tab(id); }
    else if let Err(error) = open_tab(&trilobite_cef_c0::settings_url()) { eprintln!("Tbrowser settings: {error}"); }
}

/// Height the chrome view grows by while the bookmark panel is open.
const PANEL_HEIGHT: i32 = 340;

struct ChromeMotion {
    visibility: ToolbarVisibility,
    from: f64,
    target: i32,
    started: Instant,
}

impl ChromeMotion {
    fn new() -> Self {
        let mut visibility = ToolbarVisibility::default();
        visibility.reset(true);
        Self { visibility, from: 92.0, target: 92, started: Instant::now() }
    }
}

fn reset_toolbar_visibility(url: &str) {
    CHROME.with(|state| state.borrow_mut().visibility.reset(url.is_empty() || url.starts_with("data:") || url.starts_with("tbrowser://")));
}

/// A real wheel event from this application's content view; no website bridge.
pub fn native_scroll_down(window_number: isize) {
    let window = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone());
    if let Some(window) = window
        && let Some((_, y, number)) = platform::pointer_in_window(window.window_handle())
        && number == window_number && y >= f64::from(CHROME_HEIGHT.with(Cell::get))
    {
        CHROME.with(|state| state.borrow_mut().visibility.scroll_down());
        // Scrolling the page is a deliberate "back to the page" action, so an
        // open bookmark panel gives way instead of hovering over the content.
        if BOOKMARK_PANEL.with(Cell::get) {
            BOOKMARK_PANEL.with(|cell| cell.set(false));
            sync_toolbar();
        }
    }
}

wrap_task! {
    struct ToolbarTick;
    impl Task {
        fn execute(&self) {
            let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) else { return; };
            let previous = CHROME_HEIGHT.with(Cell::get);
            let hovering = platform::pointer_in_window(window.window_handle())
                .is_some_and(|(_, y, _)| y <= f64::from(previous.max(40) + 6));
            let focused = TOOLBAR_FOCUSED.with(Cell::get);
            let panel = BOOKMARK_PANEL.with(Cell::get);
            let menu = controls_open() || panel;
            let now = Instant::now();
            let reduce_motion = platform::reduced_motion();
            let (height, moving) = CHROME.with(|state| {
                let mut state = state.borrow_mut();
                let visible = state.visibility.update(now, hovering, focused, menu);
                // An open bookmark panel pulls the whole chrome view down, so the
                // list is real content instead of a clipped overlay.
                let target = if panel { 92 + PANEL_HEIGHT } else if visible { 92 } else { 40 };
                if target != state.target {
                    state.from = f64::from(previous);
                    state.target = target;
                    state.started = now;
                    eprintln!("C0 address bar {}", if visible { "revealed" } else { "collapsed" });
                }
                let progress = if reduce_motion { 1.0 } else { (now.duration_since(state.started).as_secs_f64() / 0.18).min(1.0) };
                let eased = 1.0 - (1.0 - progress).powi(3);
                let height = (state.from + (f64::from(target) - state.from) * eased).round() as i32;
                (height, height != target)
            });
            if height != previous {
                CHROME_HEIGHT.with(|cell| cell.set(height));
                // Invalidate outside the state borrow: CEF layout can re-enter us.
                if let Some(toolbar) = TOOLBAR_PANEL.with(|cell| cell.borrow().clone()) { toolbar.invalidate_layout(); }
                if let Some(root) = ROOT_PANEL.with(|cell| cell.borrow().clone()) { root.layout(); }
            }
            let mut task = ToolbarTick::new();
            post_delayed_task(ThreadId::UI, Some(&mut task), if moving { 16 } else { 80 });
        }
    }
}

struct TabEntry {
    id: i32,
    browser: Browser,
    view: BrowserView,
    url: String,
    title: String,
    /// Page-declared icon URL, already scheme-checked by `icon_url`. Empty means
    /// "no icon announced": the strip then falls back to the origin's favicon.
    icon: String,
    back: bool,
    forward: bool,
}

#[derive(Clone)]
struct ContentSource {
    initial: String,
    fixture: String,
    fixture_port: Option<u16>,
}

pub fn close_all() {
    begin_shutdown();
    // Clone before callbacks: close_browser can re-enter the lifecycle handler.
    let browsers = BROWSERS.with(|b| b.borrow().clone());
    for browser in browsers {
        if let Some(host) = browser.host() {
            host.close_browser(0);
        }
    }
}

/// The browser every page action acts on: the active tab, and only that one.
/// A background tab is never driven behind the user's back — switch first.
pub fn active_browser() -> Option<Browser> {
    let active = ACTIVE_TAB.with(Cell::get);
    TABS.with(|cell| {
        cell.borrow()
            .iter()
            .find(|tab| tab.id == active)
            .map(|tab| tab.browser.clone())
    })
}

/// True when this browser is one of this window's content tabs. The trusted pane
/// and the toolbar answer false, which keeps their renderers out of the page
/// request path whichever browser a message arrives from.
pub fn is_tab_browser(id: i32) -> bool {
    TABS.with(|cell| cell.borrow().iter().any(|tab| tab.id == id))
}

pub fn tab_count() -> usize {
    TABS.with(|cell| cell.borrow().len())
}

/// The tab list as the model and the toolbar see it, in strip order.
pub fn tabs_snapshot() -> Vec<trilobite_cef_c0::TabView> {
    let active = ACTIVE_TAB.with(Cell::get);
    TABS.with(|cell| {
        cell.borrow()
            .iter()
            .map(|tab| trilobite_cef_c0::TabView {
                id: tab.id,
                title: tab.title.clone(),
                url: tab.url.clone(),
                active: tab.id == active,
                icon: tab.icon.clone(),
            })
            .collect()
    })
}

pub fn zoom(delta: Option<f64>) {
    let browsers =
        TABS.with(|cell| cell.borrow().iter().map(|tab| tab.browser.clone()).collect::<Vec<_>>());
    for browser in browsers {
        if let Some(host) = browser.host() {
            host.set_zoom_level(
                delta
                    .map(|d| (host.zoom_level() + d).clamp(-3.0, 3.0))
                    .unwrap_or(0.0),
            );
        }
    }
}

// Bind the tab that is waiting for its browser, then bring it up. This runs as a
// queued task instead of inside a lifecycle callback: pairing is only safe once
// the browser exists and the window is up, and a creation callback is neither.
wrap_task! {
    struct BindPendingTab { attempt: i32 }
    impl Task {
        fn execute(&self) {
            let Some((view, url)) = PENDING_TAB.with(|cell| cell.borrow_mut().take()) else {
                return;
            };
            match view.browser() {
                Some(browser) => {
                    let id = add_tab(view, browser, &url);
                    activate_tab(id);
                    eprintln!("C0 tab bound: {id}");
                    let next = RESTORING.with(|cell| cell.borrow_mut().as_mut().and_then(|plan| plan.remaining.pop_front()));
                    if let Some(next) = next {
                        if let Err(error) = open_tab(&next) {
                            eprintln!("Tbrowser restore stopped: {error}");
                            RESTORING.with(|cell| cell.borrow_mut().take());
                            persist_session(None);
                        }
                    } else {
                        let plan = RESTORING.with(|cell| cell.borrow_mut().take());
                        if let Some(plan) = plan {
                            let id = TABS.with(|cell| cell.borrow().get(plan.active).map(|tab| tab.id));
                            if let Some(id) = id { activate_tab(id); }
                            persist_session(None);
                        }
                    }
                }
                None if self.attempt < 40 => {
                    // The view is mounted before this task runs. Allow queued
                    // creation to finish, with a bounded retry.
                    PENDING_TAB.with(|cell| *cell.borrow_mut() = Some((view, url)));
                    let mut task = BindPendingTab::new(self.attempt + 1);
                    post_delayed_task(ThreadId::UI, Some(&mut task), 25);
                    if self.attempt % 8 == 0 {
                        eprintln!("C0 tab bind waiting: attempt {}", self.attempt);
                    }
                }
                None => eprintln!("C0 tab bind gave up: view never reported a browser"),
            }
        }
    }
}

/// Register a content view after it has been mounted and its browser exists.
/// Mounting must precede registration: CEF creates the browser only after its
/// BrowserView joins the window hierarchy.
fn add_tab(view: BrowserView, browser: Browser, url: &str) -> i32 {
    let id = browser.identifier();
    let first = TABS.with(|cell| cell.borrow().is_empty());
    TABS.with(|cell| {
        cell.borrow_mut().push(TabEntry {
            id,
            browser,
            view,
            url: trilobite_cef_c0::session::stored_url(url),
            title: String::new(),
            icon: String::new(),
            back: false,
            forward: false,
        })
    });
    if first {
        ACTIVE_TAB.with(|cell| cell.set(id));
    }
    id
}

/// Show this tab and hide the rest. A hidden tab keeps its browser, its DOM and
/// its login state: nothing is torn down on a switch.
pub fn activate_tab(id: i32) -> bool {
    if !is_tab_browser(id) {
        return false;
    }
    ACTIVE_TAB.with(|cell| cell.set(id));
    TOOLBAR_FOCUSED.with(|cell| cell.set(false));
    let url = TABS.with(|cell| cell.borrow().iter().find(|tab| tab.id == id).map(|tab| tab.url.clone()));
    if let Some(url) = url { reset_toolbar_visibility(&url); }
    let active = ACTIVE_TAB.with(Cell::get);
    TABS.with(|cell| {
        for tab in cell.borrow().iter() {
            let view = View::from(&tab.view);
            view.set_visible(if tab.id == active { 1 } else { 0 });
        }
    });
    // The visible tab owns the keyboard — but only once it is really in a window.
    // Asking a view that has no window yet is not a no-op: on the first real-machine
    // run of the tab stack it took the whole process down (SIGSEGV in the browser
    // main thread), so the focus hand-over is guarded instead of unconditional.
    TABS.with(|cell| {
        if let Some(tab) = cell.borrow().iter().find(|tab| tab.id == active) {
            let view = View::from(&tab.view);
            if view.window().is_some() {
                view.request_focus();
                eprintln!("C0 tab activated: {active}");
            } else {
                eprintln!("C0 tab activated without a window: {active}");
            }
        }
    });
    // A tab switch makes a different render window current. Attach the wheel
    // sink there too; comctl32 replaces an existing subclass, so re-attaching to
    // an already handled window is free.
    if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) {
        platform::install_scroll_source(window.window_handle());
    }
    sync_toolbar();
    persist_session(None);
    true
}

/// Open a new tab in the same window. The caller has already run the navigation
/// gate on `url`; the top-level gate runs once more when the tab commits.
pub fn open_tab(url: &str) -> Result<i32, String> {
    if PENDING_TAB.with(|cell| cell.borrow().is_some()) {
        return Err("上一个标签尚在创建，请稍后重试。".into());
    }
    if tab_count() >= trilobite_cef_c0::MAX_TABS {
        return Err(format!(
            "标签已达上限（{} 个），请先关闭一个。",
            trilobite_cef_c0::MAX_TABS
        ));
    }
    let Some(source) = CONTENT_SOURCE.with(|cell| cell.borrow().clone()) else {
        return Err("浏览器尚未就绪。".into());
    };
    if TAB_STACK.with(|cell| cell.borrow().is_none()) {
        return Err("窗口尚未就绪。".into());
    }
    let fixture_port = source.fixture_port;
    let fixture = source.fixture;
    let mut client = ProbeClient::new(
        ProbeLife::new(true, fixture_port),
        ProbeRequests::new(fixture, fixture_port),
        PageLoading::new(),
    );
    let mut view_delegate = ProbeView::new();
    let Some(view) = browser_view_create(
        Some(&mut client),
        Some(&CefString::from(url)),
        Some(&BrowserSettings::default()),
        None,
        None,
        Some(&mut view_delegate),
    ) else {
        return Err("新标签创建失败。".into());
    };
    // CEF does not create the Browser until its view joins the hierarchy.
    // Mount first, then bind and focus from a later UI task, outside creation.
    let stack = TAB_STACK.with(|cell| cell.borrow().clone()).ok_or("窗口尚未就绪。")?;
    let mut handle = View::from(&view);
    stack.add_child_view(Some(&mut handle));
    PENDING_TAB.with(|cell| *cell.borrow_mut() = Some((view, url.to_string())));
    let mut task = BindPendingTab::new(0);
    post_task(ThreadId::UI, Some(&mut task));
    eprintln!("C0 tab opening (browser not created yet)");
    Ok(0)
}

/// Close one tab. The entry is dropped in the lifecycle handler, once the browser
/// has actually gone, so the registry never names a dead browser.
pub fn close_tab(id: i32) -> bool {
    if tab_count() == 1 && is_tab_browser(id) {
        // Explicitly closing the last tab leaves no tab to restore. Window Quit
        // takes begin_shutdown's snapshot before CEF starts removing browsers.
        persist_session(Some(id));
        SHUTTING_DOWN.with(|cell| cell.set(true));
        close_all();
        if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) { window.close(); }
        return true;
    }
    let browser = TABS.with(|cell| {
        cell.borrow()
            .iter()
            .find(|tab| tab.id == id)
            .map(|tab| tab.browser.clone())
    });
    match browser {
        Some(browser) => {
            if let Some(host) = browser.host() {
                host.close_browser(0);
            }
            true
        }
        None => false,
    }
}

/// Drop a closed tab and hand the window to a neighbour, preferring the tab that
/// took its place. Closing the last tab leaves the window to the existing
/// all-browsers-closed path.
fn forget_tab(id: i32) {
    let removed = TABS.with(|cell| {
        let mut tabs = cell.borrow_mut();
        let index = tabs.iter().position(|tab| tab.id == id)?;
        let entry = tabs.remove(index);
        let active = ACTIVE_TAB.with(Cell::get);
        let next = if active == id {
            tabs.get(index).or_else(|| tabs.last()).map(|tab| tab.id)
        } else {
            tabs.iter().find(|tab| tab.id == active).map(|tab| tab.id)
        };
        Some((entry, next))
    });
    let Some((entry, next)) = removed else { return; };
    // Removing a view can re-enter CEF callbacks: release registry borrows first.
    let stack = TAB_STACK.with(|cell| cell.borrow().clone());
    if let Some(stack) = stack {
        let mut handle = View::from(&entry.view);
        stack.remove_child_view(Some(&mut handle));
    }
    drop(entry);
    if let Some(next) = next { activate_tab(next); }
    else { ACTIVE_TAB.with(|cell| cell.set(0)); sync_toolbar(); persist_session(None); }
}

/// Lowercased host of a real page. Only used to decide whether a stored icon
/// still belongs to the page being shown; internal addresses yield `None`.
fn site_of(raw: &str) -> Option<String> {
    url::Url::parse(raw).ok()?.host_str().map(|host| host.to_ascii_lowercase())
}

/// Record which page each tab is showing. Only the active tab reaches the
/// toolbar: a background tab loading must not move the address bar.
///
/// Moving to a different site drops the previous icon, so a tab never shows one
/// site's mark next to another site's page while the new icon is in flight.
fn mark_url(browser_id: i32, url: &str) {
    let site = site_of(url);
    TABS.with(|cell| {
        if let Some(tab) = cell.borrow_mut().iter_mut().find(|tab| tab.id == browser_id) {
            if site_of(&tab.url) != site {
                tab.icon.clear();
            }
            tab.url = trilobite_cef_c0::session::stored_url(url);
        }
    });
    if ACTIVE_TAB.with(Cell::get) == browser_id { reset_toolbar_visibility(url); }
    sync_toolbar();
    persist_session(None);
}

/// Icon announced by the page (`on_favicon_urlchange`). The URL comes from page
/// markup, so `icon_url` filters the scheme and length before it is stored; the
/// strip only ever uses it as an image source.
fn mark_icon(browser_id: i32, icon: &str) {
    let Some(icon) = trilobite_cef_c0::icon_url(icon) else { return };
    let changed = TABS.with(|cell| {
        let mut tabs = cell.borrow_mut();
        let Some(tab) = tabs.iter_mut().find(|tab| tab.id == browser_id) else { return false; };
        if tab.icon == icon { return false; }
        tab.icon = icon;
        true
    });
    if changed { sync_toolbar(); }
}

fn mark_title(browser_id: i32, title: &str) {
    TABS.with(|cell| {
        if let Some(tab) = cell.borrow_mut().iter_mut().find(|tab| tab.id == browser_id) {
            tab.title = trilobite_cef_c0::truncate_chars(title, trilobite_cef_c0::MAX_TAB_TITLE);
        }
    });
    sync_toolbar();
}

fn mark_loading(browser_id: i32, back: bool, forward: bool) {
    TABS.with(|cell| {
        if let Some(tab) = cell.borrow_mut().iter_mut().find(|tab| tab.id == browser_id) {
            tab.back = back;
            tab.forward = forward;
        }
    });
    sync_toolbar();
}

wrap_app! {
    pub struct ProbeApp { initial: String, fixture: String, fixture_port: Option<u16> }
    impl App {
        // macOS 上 Chromium 把 cookie/本地状态的对称密钥放在登录钥匙串的
        // "Chromium Safe Storage" 条目里（条目名来自未品牌化的 libcef，不随我们的
        // CFBundleDisplayName 变）。本 bundle 是 ad-hoc 签名，代码身份每次重建都会变，
        // 于是「始终允许」写进 ACL 的那条记录对下一个构建不再成立：每次启动都重新弹框，
        // 且弹框存在期间会挡住页面导航。
        //
        // 在钩子里追加开关是 CEF 唯一还认的路径：进程命令行对我们关了两道
        // （main.rs 的 command_line_args_disabled: 1，以及 main() 自身的 argv 守卫），
        // 但按 CefSettings 文档，在 OnBeforeCommandLineProcessing 里追加的参数仍会被应用。
        // 之后 cookie 改用 Chromium 内置密钥而非钥匙串，授权框不再出现。
        fn on_before_command_line_processing(
            &self,
            _process_type: Option<&CefString>,
            command_line: Option<&mut CommandLine>,
        ) {
            let Some(command_line) = command_line else {
                return;
            };
            command_line.append_switch(Some(&CefString::from("use-mock-keychain")));
        }

        fn browser_process_handler(&self) -> Option<BrowserProcessHandler> {
            Some(ProbeProcess::new(self.initial.clone(), self.fixture.clone(), self.fixture_port))
        }
    }
}

wrap_browser_process_handler! {
    struct ProbeProcess { initial: String, fixture: String, fixture_port: Option<u16> }
    impl BrowserProcessHandler {
        fn on_context_initialized(&self) {
            let mut client = ProbeClient::new(ProbeLife::new(true, self.fixture_port), ProbeRequests::new(self.fixture.clone(), self.fixture_port), PageLoading::new());
            let mut view_delegate = ProbeView::new();
            let view = browser_view_create(Some(&mut client), Some(&CefString::from(self.initial.as_str())),
                Some(&BrowserSettings::default()), None, None, Some(&mut view_delegate));
            CONTENT_SOURCE.with(|cell| {
                *cell.borrow_mut() = Some(ContentSource {
                    initial: trilobite_cef_c0::home_url(),
                    fixture: self.fixture.clone(),
                    fixture_port: self.fixture_port,
                });
            });
            // The window callback mounts this view; the queued task binds its
            // Browser afterwards, outside CEF's creation callbacks.
            match view.clone() {
                Some(view) => {
                    PENDING_TAB.with(|cell| {
                        *cell.borrow_mut() = Some((view, self.initial.clone()));
                    });
                    let mut task = BindPendingTab::new(0);
                    post_task(ThreadId::UI, Some(&mut task));
                    eprintln!("C0 first tab pending (browser not created yet)");
                }
                None => eprintln!("C0 first tab view was not created"),
            }
            let trusted_context_settings = RequestContextSettings {
                persist_session_cookies: 0,
                cookieable_schemes_exclude_defaults: 1,
                ..Default::default()
            };
            let toolbar_url = trilobite_cef_c0::toolbar_url();
            let mut toolbar_context = request_context_create_context(Some(&trusted_context_settings), None)
                .expect("CEF toolbar context");
            let mut toolbar_client = ToolbarClient::new(ProbeLife::new(false, None), ToolbarRequests::new(toolbar_url.clone()), ToolbarReady::new());
            let mut toolbar_delegate = ProbeView::new();
            let toolbar_view = browser_view_create(Some(&mut toolbar_client), Some(&CefString::from(toolbar_url.as_str())),
                Some(&BrowserSettings::default()), None, Some(&mut toolbar_context), Some(&mut toolbar_delegate));
            let mut delegate = ProbeWindow::new(RefCell::new(view), RefCell::new(toolbar_view));
            window_create_top_level(Some(&mut delegate));
        }
    }
}

wrap_browser_view_delegate! {
    struct ProbeView {}
    impl ViewDelegate {}
    impl BrowserViewDelegate {
        fn browser_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::ALLOY }
    }
}

pub fn sync_toolbar() {
    let active = ACTIVE_TAB.with(Cell::get);
    let (address, back, forward, tabs) = TABS.with(|cell| {
        let tabs = cell.borrow();
        let current = tabs.iter().find(|tab| tab.id == active);
        (
            current.map(|tab| if tab.url == trilobite_cef_c0::session::HOME { String::new() } else { tab.url.clone() }).unwrap_or_default(),
            current.map(|tab| tab.back).unwrap_or(false),
            current.map(|tab| tab.forward).unwrap_or(false),
            tabs.iter()
                .map(|tab| trilobite_cef_c0::TabView {
                    id: tab.id,
                    title: tab.title.clone(),
                    url: tab.url.clone(),
                    active: tab.id == active,
                    icon: tab.icon.clone(),
                })
                .collect::<Vec<_>>(),
        )
    });
    let tabs_full = tabs.len() >= trilobite_cef_c0::MAX_TABS;
    let (bookmarks, panel_open, saved) = (bookmarks_json(), BOOKMARK_PANEL.with(Cell::get), BOOKMARKS.with(|cell| {
        let store = cell.borrow();
        store.as_ref().is_some_and(|store| store.state.contains(&address))
    }));
    TOOLBAR_BROWSER.with(|cell| {
        if let Some(frame) = cell.borrow().as_ref().and_then(|browser| browser.main_frame())
            && CefString::from(&frame.url()).to_string() == trilobite_cef_c0::toolbar_url() {
            let script = trilobite_cef_c0::toolbar_sync_script(&address, back, forward, &tabs, tabs_full, &bookmarks, panel_open, saved)
                + &trilobite_cef_c0::toolbar_state_script(&crate::chat::toolbar_state());
            frame.execute_java_script(Some(&CefString::from(script.as_str())), None, 0);
        }
    });
}

/// Explain a refused "new tab" where the user can actually see it.
///
/// Only the tab-limit case is announced: a pending tab or a not-yet-ready window
/// is transient and the caller retries, so it should not alarm the strip.
fn announce_tab_limit() {
    show_toolbar_notice(&format!(
        "标签已达上限（{} 个），请先关闭一个。",
        trilobite_cef_c0::MAX_TABS
    ));
    sync_toolbar();
}

/// Host-authored notice on the tab strip; the text never comes from a page.
fn show_toolbar_notice(text: &str) {
    TOOLBAR_BROWSER.with(|cell| {
        if let Some(frame) = cell.borrow().as_ref().and_then(|browser| browser.main_frame())
            && CefString::from(&frame.url()).to_string() == trilobite_cef_c0::toolbar_url() {
            let script = trilobite_cef_c0::toolbar_notice_script(text);
            frame.execute_java_script(Some(&CefString::from(script.as_str())), None, 0);
        }
    });
}

/// Star button: save or remove the active page, always with a visible reason
/// when the request is refused.
fn toggle_bookmark() {
    let active = ACTIVE_TAB.with(Cell::get);
    let current = TABS.with(|cell| {
        cell.borrow()
            .iter()
            .find(|tab| tab.id == active)
            .map(|tab| (tab.url.clone(), tab.title.clone()))
    });
    let Some((url, title)) = current else { return };
    if !trilobite_cef_c0::bookmarks::storeable(&url) {
        show_toolbar_notice("这个页面不能收藏：只支持 http/https 网页");
        return;
    }
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_secs())
        .unwrap_or(0);
    let outcome = BOOKMARKS.with(|cell| {
        let mut cell = cell.borrow_mut();
        let Some(store) = cell.as_mut() else { return Err("收藏存储未就绪") };
        let previous = store.state.clone();
        match store.state.toggle(&url, &title, now) {
            None => Err("收藏夹已满（200 条），请先在设置里清理"),
            Some(toggle) => match store.save() {
                Ok(()) => Ok(toggle),
                Err(error) => {
                    store.state = previous;
                    eprintln!("Tbrowser bookmarks save failed: {error}");
                    Err("收藏保存失败，请重试")
                }
            },
        }
    });
    match outcome {
        Ok(_) => sync_toolbar(),
        Err(text) => show_toolbar_notice(text),
    }
}

fn toggle_bookmark_panel() {
    let open = !BOOKMARK_PANEL.with(Cell::get);
    BOOKMARK_PANEL.with(|cell| cell.set(open));
    sync_toolbar();
}

/// Open a saved page in a new tab. The id is host-assigned, never a URL handed
/// over by page content.
fn open_bookmark(id: u32) {
    let url = BOOKMARKS.with(|cell| {
        cell.borrow()
            .as_ref()
            .and_then(|store| store.state.get(id).map(|mark| mark.url.clone()))
    });
    BOOKMARK_PANEL.with(|cell| cell.set(false));
    match url {
        Some(url) => {
            if let Err(message) = open_tab(&url) {
                report_tab_open_failure("bookmark", &message);
            }
        }
        None => show_toolbar_notice("这条收藏已不存在"),
    }
    sync_toolbar();
}

fn remove_bookmark(id: u32) -> bool {
    BOOKMARKS.with(|cell| {
        let mut cell = cell.borrow_mut();
        let Some(store) = cell.as_mut() else { return false };
        let previous = store.state.clone();
        if !store.state.remove(id) {
            return false;
        }
        if let Err(error) = store.save() {
            store.state = previous;
            eprintln!("Tbrowser bookmarks save failed: {error}");
            return false;
        }
        true
    })
}

fn clear_bookmarks() -> bool {
    BOOKMARKS.with(|cell| {
        let mut cell = cell.borrow_mut();
        let Some(store) = cell.as_mut() else { return false };
        let previous = store.state.clone();
        if !store.state.clear() {
            return false;
        }
        if let Err(error) = store.save() {
            store.state = previous;
            eprintln!("Tbrowser bookmarks save failed: {error}");
            return false;
        }
        true
    })
}

// Switching language in place is not offered. Rebuilding the toolbar leaves it
// holding a stale view of the tab bookkeeping: the tabs stay clickable, the page
// area follows the new tab, but the strip and the address bar keep showing the
// previous one, so the window misreports what it is displaying. The toolbar owns
// all of that state and has to keep it in step with `TABS`; the stored locale is
// instead applied by `configure_session` before the next start builds anything.

/// Refresh every local page that shows bookmark state, then the chrome.
fn sync_all_internal(status: &str) {
    let browsers = TABS.with(|cell| cell.borrow().iter().map(|tab| tab.browser.clone()).collect::<Vec<_>>());
    for page in browsers {
        sync_internal(&page, status);
    }
    BOOKMARK_PANEL.with(|cell| cell.set(false));
    sync_toolbar();
}

/// Report a failed tab open, surfacing the limit instead of only logging it.
fn report_tab_open_failure(origin: &str, message: &str) {
    eprintln!("C0 tab open refused ({origin}): {message}");
    if tab_count() >= trilobite_cef_c0::MAX_TABS {
        announce_tab_limit();
    }
}

pub fn controls_open() -> bool {
    CONTROLS_OPEN.with(Cell::get)
}

pub fn set_controls_open(open: bool) {
    let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) else { return; };
    if !open {
        window.cancel_menu();
        return;
    }
    let state = crate::chat::toolbar_state();
    let connected = state["connected"].as_bool().unwrap_or(false);
    let privacy = state["privacy"].as_bool().unwrap_or(false);
    let handover = state["handover"].as_bool().unwrap_or(false);
    let mut delegate = ControlMenu::new();
    let Some(mut menu) = menu_model_create(Some(&mut delegate)) else { return; };
    menu.add_item(100, Some(&CefString::from(if connected {
        trilobite_cef_c0::i18n::lookup("menu.agent_connected")
    } else {
        trilobite_cef_c0::i18n::lookup("menu.agent_disconnected")
    })));
    menu.set_enabled(100, 0);
    menu.add_separator();
    menu.add_check_item(1, Some(&CefString::from(trilobite_cef_c0::i18n::lookup("menu.privacy"))));
    menu.set_checked(1, i32::from(privacy));
    for (id, label, enabled) in [
        (2, trilobite_cef_c0::i18n::lookup("menu.take_over"), connected && !handover),
        (3, trilobite_cef_c0::i18n::lookup("menu.hand_over"), connected && handover),
        (4, trilobite_cef_c0::i18n::lookup("menu.stop"), connected),
    ] {
        menu.add_item(id, Some(&CefString::from(label)));
        menu.set_enabled(id, i32::from(enabled));
    }
    menu.add_separator();
    menu.add_item(5, Some(&CefString::from(trilobite_cef_c0::i18n::lookup("menu.settings"))));
    let mut point = Point { x: window.bounds().width - 12, y: CHROME_HEIGHT.with(Cell::get) };
    if window.convert_point_to_screen(Some(&mut point)) != 1 { return; }
    CONTROLS_OPEN.with(|cell| cell.set(true));
    sync_toolbar();
    eprintln!("C0 native controls menu opened");
    window.show_menu(Some(&mut menu), Some(&point), MenuAnchorPosition::TOPRIGHT);
}

wrap_menu_model_delegate! {
    struct ControlMenu;
    impl MenuModelDelegate {
        fn execute_command(&self, _menu: Option<&mut MenuModel>, id: i32, _flags: EventFlags) {
            use trilobite_cef_c0::ChatCommand;
            eprintln!("C0 native controls command: {id}");
            if id == 5 {
                let mut task = OpenSettings::new(); post_task(ThreadId::UI, Some(&mut task)); return;
            }
            let command = match id {
                1 => ChatCommand::Privacy, 2 => ChatCommand::Handover,
                3 => ChatCommand::Resume, 4 => ChatCommand::Stop, _ => return,
            };
            // Native menu selection is the user gesture. Execute after menu
            // teardown, using the same private-pipe authorization gates.
            let mut task = crate::chat::ChatIntent::new(command);
            post_task(ThreadId::UI, Some(&mut task));
        }
        fn menu_closed(&self, _menu: Option<&mut MenuModel>) {
            CONTROLS_OPEN.with(|cell| cell.set(false));
            sync_toolbar();
            eprintln!("C0 native controls menu closed");
        }
    }
}

// User-approved Stitch palette, shared with the fixed local conversation preview.
const TOOLBAR_BG: u32 = 0xfff2_f3ff;
const TOOLBAR_FG: u32 = 0xff13_1b2e;
const TOOLBAR_FG_DISABLED: u32 = 0xff94_a3b8; // muted
const TOOLBAR_HAIRLINE: u32 = 0xffe2_e7f0;
const ADDRESS_BG: u32 = 0xffff_ffff;

// Keep the native frame/menu palette light in macOS dark appearance. The local
// toolbar's address, focus and selection styling is now owned by its CSS.
fn apply_chrome_theme(window: &Window) {
    for (id, color) in [
        (ColorId::COLOR_PRIMARY_BACKGROUND, TOOLBAR_BG),
        (ColorId::COLOR_PRIMARY_FOREGROUND, TOOLBAR_FG),
        (ColorId::COLOR_FRAME_ACTIVE, TOOLBAR_BG),
        (ColorId::COLOR_FRAME_INACTIVE, TOOLBAR_BG),
        (ColorId::COLOR_BUTTON_BACKGROUND, TOOLBAR_BG),
        (ColorId::COLOR_BUTTON_FOREGROUND, TOOLBAR_FG),
        (ColorId::COLOR_BUTTON_FOREGROUND_DISABLED, TOOLBAR_FG_DISABLED),
        (ColorId::COLOR_TEXTFIELD_BACKGROUND, ADDRESS_BG),
        (ColorId::COLOR_TEXTFIELD_FOREGROUND, TOOLBAR_FG),
        (ColorId::COLOR_TEXTFIELD_FOREGROUND_PLACEHOLDER, 0xff47_5569),
        (ColorId::COLOR_TEXTFIELD_OUTLINE, TOOLBAR_HAIRLINE),
        (ColorId::COLOR_TEXTFIELD_SELECTION_BACKGROUND, 0xffbf_dbfe),
        (ColorId::COLOR_TEXTFIELD_SELECTION_FOREGROUND, TOOLBAR_FG),
        (ColorId::COLOR_SEPARATOR, TOOLBAR_HAIRLINE),
    ] {
        window.set_theme_color(*id.as_ref() as i32, color);
    }
}
// Chrome-style titlebar holds the tab strip, with navigation on the next row.
const TITLEBAR_HEIGHT: f32 = 40.0;
// Frameless windows are not draggable by default; the title-bar gutter on the
// left (around the traffic lights) and a narrow right edge are marked as drag
// regions so the user can move the window.
#[cfg(target_os = "macos")]
const TITLEBAR_GUTTER_LEFT: i32 = 100;
#[cfg(target_os = "macos")]
const TITLEBAR_GUTTER_RIGHT: i32 = 36;
// Width the self-drawn caption cluster occupies at the top right: three 46px
// buttons. Whatever sits under it must stay non-draggable.
const WINDOW_BUTTONS_WIDTH: i32 = 138;

fn update_titlebar_drag_regions(window: &Window) {
    // Fallback only: the toolbar document reports its own drag regions, and
    // those win whenever they arrive. macOS keeps both gutters clear for the
    // traffic lights; elsewhere the right edge belongs to the drawn buttons,
    // so only the strip left of them stays draggable.
    #[cfg(target_os = "macos")]
    let regions = [
        DraggableRegion {
            bounds: Rect { x: 0, y: 0, width: TITLEBAR_GUTTER_LEFT, height: TITLEBAR_HEIGHT as i32 },
            draggable: 1,
        },
        DraggableRegion {
            bounds: Rect {
                x: window.bounds().width - TITLEBAR_GUTTER_RIGHT,
                y: 0,
                width: TITLEBAR_GUTTER_RIGHT,
                height: TITLEBAR_HEIGHT as i32,
            },
            draggable: 1,
        },
    ];
    #[cfg(not(target_os = "macos"))]
    let regions = [DraggableRegion {
        bounds: Rect {
            x: 0,
            y: 0,
            width: (window.bounds().width - WINDOW_BUTTONS_WIDTH).max(0),
            height: TITLEBAR_HEIGHT as i32,
        },
        draggable: 1,
    }];
    let dynamic = TOOLBAR_DRAG.with(|cell| cell.borrow().clone());
    if dynamic.is_empty() { window.set_draggable_regions(Some(&regions)); }
    else { window.set_draggable_regions(Some(&dynamic)); eprintln!("C0 titlebar drag regions applied: {}", dynamic.len()); }
}

// Supplies the fixed main-axis height of the toolbar row inside the vertical root.
wrap_panel_delegate! {
    struct ToolbarPane {}
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1180, height: CHROME_HEIGHT.with(Cell::get) } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 600, height: CHROME_HEIGHT.with(Cell::get) } }
    }
    impl PanelDelegate {}
}

// Keeps the address field in sync with the committed main-frame URL of the tab
// that committed it, and the strip in sync with every tab's title.
wrap_display_handler! {
    struct AddressSync;
    impl DisplayHandler {
        fn on_address_change(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, url: Option<&CefString>) {
            if frame.map(|f| f.is_main()).unwrap_or(0) != 1 { return; }
            let (Some(browser), Some(url)) = (browser, url) else { return };
            crate::chat::navigating();
            let text = url.to_string();
            // Keep the actual URL for classifying fixed local pages. The tab
            // registry stores a short internal address instead of data payloads.
            mark_url(browser.identifier(), &text);
        }
        fn on_title_change(&self, browser: Option<&mut Browser>, title: Option<&CefString>) {
            let (Some(browser), Some(title)) = (browser, title) else { return };
            mark_title(browser.identifier(), &title.to_string());
        }
        // Chromium resolves the page's declared icons (and the origin favicon)
        // for us; the first usable URL wins.
        fn on_favicon_urlchange(&self, browser: Option<&mut Browser>, icon_urls: Option<&mut CefStringList>) {
            let (Some(browser), Some(icons)) = (browser, icon_urls) else { return };
            let usable = icons.clone().into_iter().find(|raw| trilobite_cef_c0::icon_url(raw).is_some());
            if let Some(icon) = usable { mark_icon(browser.identifier(), &icon); }
        }
    }
}

wrap_window_delegate! {
    struct ProbeWindow { browser_view: RefCell<Option<BrowserView>>, toolbar_view: RefCell<Option<BrowserView>> }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1180, height: 760 } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1024, height: 520 } }
    }
    impl PanelDelegate {}
    impl WindowDelegate {
        fn on_theme_colors_changed(&self, window: Option<&mut Window>, _chrome_theme: i32) {
            if let Some(window) = window { apply_chrome_theme(window); }
        }
        fn on_window_bounds_changed(&self, window: Option<&mut Window>, new_bounds: Option<&Rect>) {
            if let Some(b) = new_bounds { eprintln!("C0 workspace bounds: {} {} {} {}", b.x, b.y, b.width, b.height); }
            if let Some(window) = window { update_titlebar_drag_regions(window); }
        }
        fn can_resize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn can_maximize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn can_minimize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        // Chrome-style unified title bar: a frameless window on every platform,
        // with the top strip reserved for our own toolbar so the address bar
        // sits *inside* the title bar.
        //
        // `with_standard_window_buttons` and `titlebar_height` are CEF's macOS
        // hooks, so away from macOS the window gets no native caption buttons
        // at all. The toolbar paints its own cluster and routes each click back
        // as a bounded `/window/*` intent; the host executes it below.
        fn is_frameless(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn titlebar_height(
            &self,
            _window: Option<&mut Window>,
            titlebar_height: Option<&mut f32>,
        ) -> i32 {
            match titlebar_height {
                Some(height) => {
                    *height = TITLEBAR_HEIGHT;
                    1
                }
                None => 0,
            }
        }
        fn with_standard_window_buttons(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn on_window_created(&self, window: Option<&mut Window>) {
            if let (Some(window), Some(browser), Some(chrome)) = (window, self.browser_view.borrow_mut().take(), self.toolbar_view.borrow_mut().take()) {
                WORKSPACE_WINDOW.with(|cell| *cell.borrow_mut() = Some(window.clone()));
                window.set_title(Some(&CefString::from("人机协作浏览器")));
                // Toolbar construction happens below; the main browser handle is
                // captured earlier in ProbeLife::on_after_created.

                // Vertical root: animated toolbar height above a fill content row.
                let root = panel_create(None).expect("CEF root panel");
                ROOT_PANEL.with(|cell| *cell.borrow_mut() = Some(root.clone()));
                root.set_background_color(0xffd9dee8);
                let root_settings = BoxLayoutSettings {
                    horizontal: 0,
                    between_child_spacing: 0,
                    default_flex: 1,
                    cross_axis_alignment: AxisAlignment::STRETCH,
                    ..Default::default()
                };
                let root_layout = root
                    .set_to_box_layout(Some(&root_settings))
                    .expect("CEF root layout");

                // Fixed local HTML chrome. Its request handler accepts only
                // four manual navigation intents from this exact document.
                let mut toolbar_delegate = ToolbarPane::new();
                let toolbar = panel_create(Some(&mut toolbar_delegate)).expect("CEF toolbar");
                TOOLBAR_PANEL.with(|cell| *cell.borrow_mut() = Some(toolbar.clone()));
                toolbar.set_to_fill_layout().expect("CEF toolbar layout");
                let mut chrome_view = View::from(&chrome);
                toolbar.add_child_view(Some(&mut chrome_view));

                // Full-width webpage; controls use a native menu.
                let content = panel_create(None).expect("CEF content panel");
                content.set_to_fill_layout().expect("CEF content layout");
                // Every content tab is a child of this stack, which is a fill
                // layout: switching tabs flips visibility instead of re-parenting,
                // so a background tab keeps its browser, DOM and login state.
                let stack = panel_create(None).expect("CEF tab stack");
                stack.set_background_color(0xffff_ffff);
                stack.set_to_fill_layout().expect("CEF tab stack layout");
                TAB_STACK.with(|cell| *cell.borrow_mut() = Some(stack.clone()));
                // The first BrowserView must join the hierarchy before CEF can
                // create its Browser. BindPendingTab registers it afterwards.
                let mut browser_view = View::from(&browser);
                stack.add_child_view(Some(&mut browser_view));
                let mut stack_child = View::from(&stack);
                content.add_child_view(Some(&mut stack_child));

                let mut toolbar_view = View::from(&toolbar);
                let mut content_view = View::from(&content);
                root.add_child_view(Some(&mut toolbar_view));
                root.add_child_view(Some(&mut content_view));
                root_layout.set_flex_for_view(Some(&mut toolbar_view), 0);

                let mut root_view = View::from(&root);
                window.add_child_view(Some(&mut root_view));
                apply_chrome_theme(window);
                window.theme_changed();
                update_titlebar_drag_regions(window);
                window.show();
                let mut task = ToolbarTick::new();
                post_delayed_task(ThreadId::UI, Some(&mut task), 80);
                // BindPendingTab owns focus once the mounted browser is ready.
            }
        }
        fn can_close(&self, _window: Option<&mut Window>) -> i32 {
            begin_shutdown();
            // Every embedded BrowserView must finish before Window destruction.
            // Do not short-circuit: initiate closure for every view in this pass.
            let browsers = BROWSERS.with(|cell| cell.borrow().clone());
            let mut ready = true;
            for browser in browsers {
                if let Some(host) = browser.host() {
                    ready &= host.try_close_browser() == 1;
                }
            }
            i32::from(ready)
        }
        fn on_window_destroyed(&self, _window: Option<&mut Window>) {
            eprintln!("Workspace native window destroyed");
            ROOT_PANEL.with(|cell| cell.borrow_mut().take());
            TOOLBAR_PANEL.with(|cell| cell.borrow_mut().take());
            CONTROLS_OPEN.with(|cell| cell.set(false));
            TOOLBAR_DRAG.with(|cell| cell.borrow_mut().clear());
            TABS.with(|cell| cell.borrow_mut().clear());
            TAB_STACK.with(|cell| cell.borrow_mut().take());
            self.browser_view.borrow_mut().take();
            self.toolbar_view.borrow_mut().take();
            WORKSPACE_WINDOW.with(|cell| cell.borrow_mut().take());
            // CEF can deliver on_before_close after native Window destruction.
            // Shutdown only when both the window and every browser are gone.
            if BROWSERS.with(|cell| cell.borrow().is_empty()) { quit_message_loop(); }
            // Bounded fallback for the case where the handshake never completes:
            // the window is gone, so if no browser reports on_before_close the
            // message loop keeps running and the process outlives its window. The
            // main app then sees a live pid and reports "already running" forever,
            // and the browser cannot be opened again without killing it by hand.
            // Give the normal path a few seconds to finish, then leave anyway.
            std::thread::spawn(|| {
                std::thread::sleep(std::time::Duration::from_secs(3));
                std::process::exit(0);
            });
        }
        // Use macOS' normal window frame for the host itself. BrowserView remains
        // Alloy because this C0 surface supplies no Chromium toolbar.
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::DEFAULT }
    }
}

wrap_client! {
    struct ProbeClient { life: LifeSpanHandler, requests: RequestHandler, loading: LoadHandler }
    impl Client {
        fn focus_handler(&self) -> Option<FocusHandler> { Some(ContentFocus::new()) }

        fn keyboard_handler(&self) -> Option<KeyboardHandler> { Some(ControlKeys::new()) }

        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(self.life.clone()) }
        fn display_handler(&self) -> Option<DisplayHandler> { Some(AddressSync::new()) }
        fn load_handler(&self) -> Option<LoadHandler> { Some(self.loading.clone()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(self.requests.clone()) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(AllowDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(PickFiles::new()) }
        fn permission_handler(&self) -> Option<PermissionHandler> { Some(DenyPermissions::new()) }
        fn on_process_message_received(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>,
            source: ProcessId, message: Option<&mut ProcessMessage>) -> i32 {
            crate::chat::process_message(browser,frame,source,message)
        }
    }
}

wrap_load_handler! {
    struct PageLoading;
    impl LoadHandler {
        fn on_load_error(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, code: Errorcode, _text: Option<&CefString>, url: Option<&CefString>) {
            // Local form buttons submit to tbrowser.invalid and are cancelled on
            // purpose in `on_before_browse`; CEF then reports the cancellation as
            // ERR_ABORTED. That is not a page failure, so it must not be logged as
            // one nor reported to the agent as a failed navigation.
            let cancelled_local_form = url.is_some_and(|url| {
                url.to_string().starts_with("https://tbrowser.invalid")
            });
            if cancelled_local_form {
                return;
            }
            eprintln!("External page load failed: {:?}", code);
            crate::chat::page_loaded(false, &format!("{code:?}"));
        }
        fn on_load_end(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, _status: i32) {
            // The agent's `navigate` reply is held until this fires, so a page
            // that never committed is never reported as opened.
            if let Some(frame) = frame
                && frame.is_main() == 1
            {
                // The render window exists by now. macOS hears the wheel through
                // NSApplication; Windows needs a sink attached to that child
                // window, and a navigation can recreate it, so re-attach on every
                // committed main-frame load.
                if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) {
                    platform::install_scroll_source(window.window_handle());
                }
                // A committed navigation ends any open bookmark panel.
                if BOOKMARK_PANEL.with(Cell::get) {
                    BOOKMARK_PANEL.with(|cell| cell.set(false));
                    sync_toolbar();
                }
                if let Some(browser) = browser { sync_internal(browser, ""); }
                crate::chat::page_loaded(true, "");
            }
        }
        fn on_loading_state_change(&self, browser: Option<&mut Browser>, _loading: i32, back: i32, forward: i32) {
            if let Some(browser) = browser {
                mark_loading(browser.identifier(), back == 1, forward == 1);
            }
        }
    }
}

wrap_load_handler! {
    struct ToolbarReady;
    impl LoadHandler {
        fn on_load_end(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, _status: i32) {
            if frame.is_some_and(|f| f.is_main() == 1 && CefString::from(&f.url()).to_string() == trilobite_cef_c0::toolbar_url()) {
                TOOLBAR_BROWSER.with(|cell| *cell.borrow_mut() = browser.map(|b| b.clone()));
                sync_toolbar();
            }
        }
    }
}

wrap_client! {
    struct ToolbarClient { life: LifeSpanHandler, requests: RequestHandler, loading: LoadHandler }
    impl Client {
        fn drag_handler(&self) -> Option<DragHandler> { Some(ToolbarDrag::new()) }
        fn focus_handler(&self) -> Option<FocusHandler> { Some(ToolbarFocus::new()) }

        fn keyboard_handler(&self) -> Option<KeyboardHandler> { Some(ControlKeys::new()) }

        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(self.life.clone()) }
        fn load_handler(&self) -> Option<LoadHandler> { Some(self.loading.clone()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(self.requests.clone()) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(AllowDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(PickFiles::new()) }
        fn permission_handler(&self) -> Option<PermissionHandler> { Some(DenyPermissions::new()) }
        fn on_process_message_received(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>,
            _source: ProcessId, _message: Option<&mut ProcessMessage>) -> i32 { 1 }
    }
}

wrap_request_handler! {
    struct ToolbarRequests { toolbar_url: String }
    impl RequestHandler {
        fn on_before_browse(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, request: Option<&mut Request>, gesture: i32, redirect: i32) -> i32 {
            let (Some(browser), Some(frame), Some(request)) = (browser, frame, request) else { return 1; };
            let target = CefString::from(&request.url()).to_string();
            if target == self.toolbar_url && frame.is_main() == 1 { return 0; }
            let known = TOOLBAR_BROWSER.with(|cell| cell.borrow().as_ref().is_some_and(|b| b.identifier() == browser.identifier()));
            if known && let Some(command) = trilobite_cef_c0::toolbar_command(&target, &CefString::from(&frame.url()).to_string(), frame.is_main() == 1, gesture == 1, redirect == 1, &CefString::from(&request.method()).to_string()) {
                // Cancel the local form before touching another Browser. Dispatch
                // on the next UI task to avoid reentrant cross-browser navigation.
                let mut task = ManualNavigation::new(command);
                post_task(ThreadId::UI, Some(&mut task));
            }
            // Every command URL and every unrecognized navigation is canceled;
            // no request to the reserved hostname reaches the network.
            1
        }
    }
}

wrap_drag_handler! {
    struct ToolbarDrag;
    impl DragHandler {
        fn on_draggable_regions_changed(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, regions: Option<&[DraggableRegion]>) {
            let known = browser.is_some_and(|browser| TOOLBAR_BROWSER.with(|cell| cell.borrow().as_ref().is_some_and(|b| b.identifier() == browser.identifier())));
            if !known || !frame.is_some_and(|f| f.is_main() == 1 && CefString::from(&f.url()).to_string() == trilobite_cef_c0::toolbar_url()) { return; }
            let clipped = regions.unwrap_or_default().iter().filter_map(|r| {
                let top = r.bounds.y.max(0);
                let bottom = (r.bounds.y + r.bounds.height).min(TITLEBAR_HEIGHT as i32);
                (bottom > top).then_some(DraggableRegion { bounds: Rect { y: top, height: bottom - top, ..r.bounds }, draggable: r.draggable })
            }).collect();
            TOOLBAR_DRAG.with(|cell| *cell.borrow_mut() = clipped);
            if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) { update_titlebar_drag_regions(&window); }
        }
    }
}

wrap_task! {
    struct DismissControls;
    impl Task { fn execute(&self) { set_controls_open(false); } }
}
wrap_keyboard_handler! {
    struct ControlKeys;
    impl KeyboardHandler {
        #[cfg(target_os = "macos")]
        fn on_pre_key_event(&self, browser: Option<&mut Browser>, event: Option<&KeyEvent>, _os_event: *mut u8, _shortcut: Option<&mut i32>) -> i32 {
            control_keys_pre_key(browser, event)
        }
        #[cfg(windows)]
        fn on_pre_key_event(&self, browser: Option<&mut Browser>, event: Option<&KeyEvent>, _os_event: Option<&mut cef::sys::tagMSG>, _shortcut: Option<&mut i32>) -> i32 {
            control_keys_pre_key(browser, event)
        }
    }
}
/// Shared key handling: Esc dismisses the controls overlay, and
/// PageDown/Down/Space scrolls the chrome back to the page.
///
/// Kept outside the handler impl because the `os_event` parameter type differs
/// between the macOS and Windows CEF bindings.
fn control_keys_pre_key(browser: Option<&mut Browser>, event: Option<&KeyEvent>) -> i32 {
    if controls_open()
        && event.is_some_and(|e| e.windows_key_code == 27 && e.type_ == KeyEventType::RAWKEYDOWN)
    {
        let mut task = DismissControls::new();
        post_task(ThreadId::UI, Some(&mut task));
        return 1;
    }
    if browser.is_some_and(|b| b.identifier() == ACTIVE_TAB.with(Cell::get))
        && let Some(event) = event
        && matches!(event.type_, KeyEventType::RAWKEYDOWN | KeyEventType::KEYDOWN)
        && event.focus_on_editable_field == 0
        && matches!(event.windows_key_code, 34 | 40 | 32)
        && event.modifiers & (cef::sys::cef_event_flags_t::EVENTFLAG_SHIFT_DOWN.0 as u32) == 0
    {
        CHROME.with(|state| state.borrow_mut().visibility.scroll_down());
    }
    0
}

wrap_focus_handler! {
    struct ContentFocus;
    impl FocusHandler {
        fn on_got_focus(&self, browser: Option<&mut Browser>) {
            if browser.is_some_and(|b| b.identifier() == ACTIVE_TAB.with(Cell::get)) {
                TOOLBAR_FOCUSED.with(|cell| cell.set(false));
            }
            if controls_open() { let mut task = DismissControls::new(); post_task(ThreadId::UI, Some(&mut task)); }
        }
    }
}

wrap_focus_handler! {
    struct ToolbarFocus;
    impl FocusHandler {
        fn on_got_focus(&self, _browser: Option<&mut Browser>) {
            TOOLBAR_FOCUSED.with(|cell| cell.set(true));
        }
    }
}

wrap_task! {
    struct DetachClosingTab { id: i32 }
    impl Task {
        fn execute(&self) { forget_tab(self.id); }
    }
}

wrap_task! {
    struct FinishWindowClose;
    impl Task {
        fn execute(&self) {
            let window = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone());
            if let Some(window) = window { window.close(); }
            else { quit_message_loop(); }
        }
    }
}

wrap_task! {
    struct OpenTabTask { url: String }
    impl Task {
        fn execute(&self) {
            if let Err(message) = open_tab(&self.url) {
                report_tab_open_failure("popup", &message);
            }
        }
    }
}

wrap_task! {
    struct OpenSettings;
    impl Task {
        fn execute(&self) { open_settings(); }
    }
}

wrap_task! {
    struct InternalIntent { id: i32, source: String, command: trilobite_cef_c0::internal_pages::Command }
    impl Task {
        fn execute(&self) {
            let browser = TABS.with(|cell| cell.borrow().iter().find(|tab| tab.id == self.id).map(|tab| tab.browser.clone()));
            let Some(browser) = browser else { return; };
            let Some(frame) = browser.main_frame() else { return; };
            if CefString::from(&frame.url()).to_string() != self.source { return; }
            use trilobite_cef_c0::internal_pages::Command;
            match &self.command {
                Command::Settings => open_settings(),
                Command::Home => frame.load_url(Some(&CefString::from(trilobite_cef_c0::home_url().as_str()))),
                Command::Open(url) => {
                    let allowed = CONTENT_SOURCE.with(|cell| cell.borrow().as_ref().is_some_and(|source| trilobite_cef_c0::navigation_allowed(url, &source.fixture, source.fixture_port)));
                    if allowed { frame.load_url(Some(&CefString::from(url.as_str()))); }
                }
                Command::SaveStartup(mode) => {
                    let saved = SESSION.with(|cell| {
                        let mut cell = cell.borrow_mut();
                        let Some(store) = cell.as_mut() else { return false; };
                        let previous = store.state.mode;
                        store.state.mode = *mode;
                        if let Err(error) = store.save() {
                            store.state.mode = previous;
                            eprintln!("Tbrowser settings save failed: {error}"); return false;
                        }
                        true
                    });
                    let browsers = TABS.with(|cell| cell.borrow().iter().map(|tab| tab.browser.clone()).collect::<Vec<_>>());
                    let status = if saved {
                        trilobite_cef_c0::i18n::lookup("settings.saved")
                    } else {
                        trilobite_cef_c0::i18n::lookup("settings.save_failed")
                    };
                    for page in browsers { sync_internal(&page, status); }
                }
                Command::SetLocale(requested) => {
                    let stored = if requested == "follow" { None } else { Some(requested.clone()) };
                    let saved = SESSION.with(|cell| {
                        let mut cell = cell.borrow_mut();
                        let Some(store) = cell.as_mut() else { return None; };
                        let previous = store.state.locale.clone();
                        store.state.locale = stored;
                        if let Err(error) = store.save() {
                            store.state.locale = previous;
                            eprintln!("Tbrowser locale save failed: {error}");
                            return None;
                        }
                        Some(store.state.locale.clone())
                    });
                    match saved {
                        Some(_) => {
                            // Stored, not applied: `configure_session` reads it before
                            // the next start builds any page. Rebuilding the chrome in
                            // place desynchronises it from the tab bookkeeping, so the
                            // strip and address bar start lying about the visible tab.
                            sync_all_internal(trilobite_cef_c0::i18n::lookup("settings.saved_restart"));
                        }
                        None => sync_all_internal(trilobite_cef_c0::i18n::lookup("settings.save_failed")),
                    }
                }
                Command::BookmarkRemove(id) => {
                    let removed = remove_bookmark(*id);
                    sync_all_internal(if removed {
                        trilobite_cef_c0::i18n::lookup("settings.bookmark_removed")
                    } else {
                        trilobite_cef_c0::i18n::lookup("settings.bookmark_missing")
                    });
                }
                Command::BookmarkClear => {
                    let cleared = clear_bookmarks();
                    sync_all_internal(if cleared {
                        trilobite_cef_c0::i18n::lookup("settings.bookmarks_cleared")
                    } else {
                        trilobite_cef_c0::i18n::lookup("settings.bookmarks_empty_already")
                    });
                }
            }
        }
    }
}

wrap_task! {
    struct ManualNavigation { command: trilobite_cef_c0::ToolbarCommand }
    impl Task {
        fn execute(&self) {
            use trilobite_cef_c0::ToolbarCommand;
            // Manual chrome never reaches a background tab: the address bar and
            // the history buttons belong to whichever tab is in front.
            match &self.command {
                ToolbarCommand::Controls => set_controls_open(!controls_open()),
                ToolbarCommand::TabNew => {
                    let url = CONTENT_SOURCE.with(|cell| cell.borrow().as_ref().map(|source| source.initial.clone()));
                    match url {
                        Some(url) => if let Err(message) = open_tab(&url) { report_tab_open_failure("toolbar", &message); },
                        None => eprintln!("C0 tab new refused: browser not ready"),
                    }
                }
                ToolbarCommand::TabActivate(id) => { activate_tab(*id); }
                ToolbarCommand::TabClose(id) => { close_tab(*id); }
                ToolbarCommand::BookmarkToggle => toggle_bookmark(),
                ToolbarCommand::BookmarkPanel => toggle_bookmark_panel(),
                ToolbarCommand::BookmarkOpen(id) => open_bookmark(*id),
                ToolbarCommand::Settings => {
                    BOOKMARK_PANEL.with(|cell| cell.set(false));
                    open_settings();
                }
                // Self-drawn caption buttons. The host owns the window, so the
                // toolbar's click arrives here as a bounded intent instead of
                // reaching any page.
                ToolbarCommand::WindowMinimize => {
                    if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) { window.minimize(); }
                }
                ToolbarCommand::WindowMaximize => {
                    if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) {
                        // One button toggles: maximize when floating, restore when filled.
                        if window.is_maximized() == 1 { window.restore(); } else { window.maximize(); }
                    }
                }
                ToolbarCommand::WindowClose => {
                    if let Some(window) = WORKSPACE_WINDOW.with(|cell| cell.borrow().clone()) { window.close(); }
                }
                other => {
                    let Some(browser) = active_browser() else { return };
                    match other {
                        ToolbarCommand::Back => browser.go_back(),
                        ToolbarCommand::Forward => browser.go_forward(),
                        ToolbarCommand::Reload => browser.reload(),
                        ToolbarCommand::Open(url) => if let Some(frame) = browser.main_frame() { frame.load_url(Some(&CefString::from(url.as_str()))); },
                        _ => {}
                    }
                    eprintln!("Manual toolbar navigation dispatched");
                }
            }
        }
    }
}

wrap_download_handler! {
    struct AllowDownloads;
    impl DownloadHandler {
        fn can_download(&self, _browser: Option<&mut Browser>, url: Option<&CefString>, _request_method: Option<&CefString>) -> i32 {
            let target = url.map(|value| value.to_string()).unwrap_or_default();
            if !downloads::downloadable(&target) {
                eprintln!("Tbrowser download refused: {target}");
                show_toolbar_notice("这个链接不能下载：只支持 http/https、blob 与 data 链接");
                return 0;
            }
            eprintln!("Tbrowser download requested: {target}");
            1
        }
        fn on_before_download(&self, _browser: Option<&mut Browser>, item: Option<&mut DownloadItem>,
            suggested_name: Option<&CefString>, callback: Option<&mut BeforeDownloadCallback>) -> i32 {
            // The page names the file; the host decides where it goes and never
            // lets that name escape the download directory.
            let name = suggested_name
                .map(|value| value.to_string())
                .filter(|value| !value.trim().is_empty())
                .or_else(|| item.as_ref().map(|item| CefString::from(&item.suggested_file_name()).to_string()))
                .unwrap_or_default();
            let path = download_target(&downloads::safe_file_name(&name));
            let target = path.to_string_lossy().to_string();
            eprintln!("Tbrowser download saving to {target}");
            // Without a callback CEF waits for a destination that never comes;
            // refusing is better than a download that hangs at zero bytes.
            let Some(callback) = callback else {
                eprintln!("Tbrowser download had no callback; refusing");
                return 0;
            };
            callback.cont(Some(&CefString::from(target.as_str())), 0);
            1
        }
        fn on_download_updated(&self, _browser: Option<&mut Browser>, item: Option<&mut DownloadItem>,
            _callback: Option<&mut DownloadItemCallback>) {
            let Some(item) = item.as_ref() else { return };
            let path = CefString::from(&item.full_path()).to_string();
            if item.is_complete() == 1 {
                eprintln!("Tbrowser download complete: {path}");
                show_toolbar_notice(&format!("已下载 {}（保存在下载文件夹）", file_name_of(&path)));
            } else if item.is_canceled() == 1 || item.is_interrupted() == 1 {
                eprintln!("Tbrowser download did not finish: {path}");
                show_toolbar_notice("下载没有完成：已取消或中断");
            }
        }
    }
}

wrap_dialog_handler! {
    struct PickFiles;
    impl DialogHandler {
        fn on_file_dialog(&self, _browser: Option<&mut Browser>, mode: FileDialogMode, title: Option<&CefString>,
            default_file_path: Option<&CefString>, _accept_filters: Option<&mut CefStringList>,
            _accept_extensions: Option<&mut CefStringList>, _accept_descriptions: Option<&mut CefStringList>,
            callback: Option<&mut FileDialogCallback>) -> i32 {
            // Chromium delegates the chooser to the client; this host has no
            // views UI to show one, so the platform module runs the native panel.
            let Some(callback) = callback else {
                eprintln!("Tbrowser file dialog had no callback; refusing");
                return 1;
            };
            let raw = mode.get_raw();
            let save = raw == FileDialogMode::SAVE.get_raw();
            let multi = raw == FileDialogMode::OPEN_MULTIPLE.get_raw();
            let folder = raw == FileDialogMode::OPEN_FOLDER.get_raw();
            if !save && !multi && !folder && raw != FileDialogMode::OPEN.get_raw() {
                callback.cancel();
                eprintln!("Tbrowser file dialog mode unsupported: {raw}");
                return 1;
            }
            // An agent upload answers the chooser itself: it parked the paths
            // immediately before clicking the input, so showing the panel would
            // be a dead end. Save and folder modes are never answered this way —
            // an upload writes into a page, it does not hand one a directory.
            if !save && !folder {
                if let Some(pending) = take_pending_upload() {
                    let chosen: Vec<String> = if multi {
                        pending.files
                    } else {
                        pending.files.into_iter().take(1).collect()
                    };
                    let mut list = CefStringList::new();
                    for path in &chosen { list.append(path.as_str()); }
                    callback.cont(Some(&mut list));
                    let names: Vec<&str> = chosen.iter()
                        .filter_map(|path| std::path::Path::new(path).file_name().and_then(|name| name.to_str()))
                        .collect();
                    let joined = names.join("、");
                    let notice = if joined.is_empty() {
                        format!("已按智能体的选择上传 {} 个文件", chosen.len())
                    } else {
                        format!("已按智能体的选择上传 {}", joined.chars().take(60).collect::<String>())
                    };
                    show_toolbar_notice(&notice);
                    // The click that opened this chooser replies only here: a
                    // click that opened nothing must not look like an upload.
                    crate::chat::answer_injected_upload(&pending.op_id, &chosen);
                    eprintln!("Tbrowser file dialog answered with {} injected path(s)", chosen.len());
                    return 1;
                }
            }
            let title = title.map(|value| value.to_string()).filter(|value| !value.is_empty());
            let suggested = default_file_path.map(|value| value.to_string()).filter(|value| !value.is_empty());
            let suggested_name = suggested.as_deref().and_then(|path| std::path::Path::new(path).file_name()).and_then(|name| name.to_str());
            let request = FileDialogRequest {
                title: title.as_deref(),
                default_name: suggested_name,
                default_path: suggested.as_deref(),
                multi,
                choose_directories: folder,
                save,
            };
            let Some(paths) = platform::pick_files(&request) else {
                callback.cancel();
                eprintln!("Tbrowser file dialog dismissed");
                return 1;
            };
            let mut list = CefStringList::new();
            for path in &paths { list.append(path.as_str()); }
            callback.cont(Some(&mut list));
            eprintln!("Tbrowser file dialog returned {} path(s)", paths.len());
            1
        }
    }
}

wrap_permission_handler! {
    struct DenyPermissions;
    impl PermissionHandler {
        fn on_request_media_access_permission(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>,
            _requesting_origin: Option<&CefString>, _requested_permissions: u32, callback: Option<&mut MediaAccessCallback>) -> i32 {
            if let Some(callback) = callback { callback.cont(0); } 1
        }
        fn on_show_permission_prompt(&self, _browser: Option<&mut Browser>, _prompt_id: u64,
            _requesting_origin: Option<&CefString>, _requested_permissions: u32, callback: Option<&mut PermissionPromptCallback>) -> i32 {
            if let Some(callback) = callback { callback.cont(PermissionRequestResult::DENY); } 1
        }
    }
}

wrap_life_span_handler! {
    struct ProbeLife { external_view: bool, fixture_port: Option<u16> }
    impl LifeSpanHandler {
        fn on_after_created(&self, browser: Option<&mut Browser>) {
            if let Some(browser) = browser {
                if let Some(host) = browser.host() { host.set_accessibility_state(State::ENABLED); }
                if self.external_view {
                    // Nothing touches views or focus here. This callback runs while
                    // the browser is still being set up, and view work at that point
                    // is not a no-op — it crashes the browser process. The tab pair
                    // is made later by `BindPendingTab`, which runs as a queued task
                    // once creation has finished.
                    eprintln!("C0 content browser created");
                }
                BROWSERS.with(|b| b.borrow_mut().push(browser.clone()));
            }
        }
        fn do_close(&self, browser: Option<&mut Browser>) -> i32 {
            eprintln!("C0 close ready: id={:?}; content={}", browser.as_ref().map(|b| b.identifier()), self.external_view);
            if self.external_view && tab_count() > 1 && let Some(browser) = browser {
                // Alloy's default closes the top-level window. Detach just this
                // ready-to-close tab instead; dropping its view completes close.
                let mut task = DetachClosingTab::new(browser.identifier());
                post_task(ThreadId::UI, Some(&mut task));
                return 1;
            }
            0
        }
        fn on_before_close(&self, browser: Option<&mut Browser>) {
            if let Some(browser) = browser {
                let id = browser.identifier();
                // Which tab the window should show next is decided before the
                // browser handle goes away.
                forget_tab(id);
                TOOLBAR_BROWSER.with(|cell| {
                    if cell.borrow().as_ref().is_some_and(|b| b.identifier() == id) {
                        cell.borrow_mut().take();
                    }
                });
                let empty = BROWSERS.with(|b| { let mut b = b.borrow_mut(); b.retain(|v| v.identifier() != id); b.is_empty() });
                eprintln!("Workspace view closed; id={id}; content={}; tabs={}; all closed: {empty}", self.external_view, tab_count());
                if empty || !self.external_view || tab_count() == 0 {
                    let mut task = FinishWindowClose::new();
                    post_task(ThreadId::UI, Some(&mut task));
                }
            }
        }
        fn on_before_popup(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, _popup_id: i32,
            target_url: Option<&CefString>, _target_frame_name: Option<&CefString>, _target_disposition: WindowOpenDisposition,
            user_gesture: i32, _popup_features: Option<&PopupFeatures>, _window_info: Option<&mut WindowInfo>,
            _client: Option<&mut Option<Client>>, _settings: Option<&mut BrowserSettings>,
            _extra_info: Option<&mut Option<DictionaryValue>>, _no_javascript_access: Option<&mut i32>) -> i32 {
            // A link that asks for a new window opens as a tab in this window, so
            // an order list that opens rows in a new tab still lands somewhere the
            // agent and the user can both reach. The popup itself never exists.
            match target_url {
                Some(url) if trilobite_cef_c0::popup_link_allowed(&url.to_string(), user_gesture == 1, self.external_view, self.fixture_port) => {
                    // Creating a browser inside this callback would re-enter the
                    // lifecycle handler that delivered it, so it goes on the queue.
                    let mut task = OpenTabTask::new(url.to_string());
                    post_task(ThreadId::UI, Some(&mut task));
                    eprintln!("C0 popup routed to a new tab");
                }
                _ => eprintln!("C0 popup denied"),
            }
            // Cancel popup creation either way: the new tab is ours, not CEF's.
            1
        }
    }
}

wrap_request_handler! {
    struct ProbeRequests { fixture: String, fixture_port: Option<u16> }
    impl RequestHandler {
        fn on_before_browse(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, request: Option<&mut Request>,
            user_gesture: i32, is_redirect: i32) -> i32 {
            if let (Some(browser), Some(frame), Some(request)) = (browser.as_ref(), frame.as_ref(), request.as_ref()) {
                let target = CefString::from(&request.url()).to_string();
                if url::Url::parse(&target).ok().is_some_and(|url| url.host_str() == Some("tbrowser.invalid")) {
                    let source = CefString::from(&frame.url()).to_string();
                    if is_tab_browser(browser.identifier()) && let Some(command) = trilobite_cef_c0::internal_pages::command(
                        &target, &source, frame.is_main() == 1, user_gesture == 1, is_redirect == 1, &CefString::from(&request.method()).to_string()) {
                        let mut task = InternalIntent::new(browser.identifier(), source, command);
                        post_task(ThreadId::UI, Some(&mut task));
                    }
                    return 1;
                }
            }
            if frame.is_some_and(|f| f.is_main() == 1) {
                let allowed = request.is_some_and(|r| trilobite_cef_c0::navigation_allowed(&CefString::from(&r.url()).to_string(), &self.fixture, self.fixture_port));
                if !allowed { eprintln!("C0 top-level navigation denied"); return 1; }
                crate::chat::navigating();
            }
            0
        }
    }
}

#[cfg(test)]
mod upload_choice_tests {
    use super::{clear_pending_upload_for, set_pending_upload, take_pending_upload};

    /// One test, not several: the parked choice lives in one process-wide slot,
    /// and parallel cases in the same binary would answer each other's choosers.
    #[test]
    fn a_parked_choice_is_answered_once_and_only_by_its_owner() {
        set_pending_upload(vec!["/tmp/a.pdf".into()], "op-1");
        assert!(!clear_pending_upload_for("op-0"), "另一请求不该清掉它");
        let taken = take_pending_upload().expect("chooser 应当拿到这些路径");
        assert_eq!(taken.files, vec!["/tmp/a.pdf".to_string()]);
        assert_eq!(taken.op_id, "op-1");
        assert!(take_pending_upload().is_none(), "应答过的选择器不能留下东西");
        set_pending_upload(vec!["/tmp/b.pdf".into()], "op-2");
        assert!(clear_pending_upload_for("op-2"));
        assert!(take_pending_upload().is_none(), "被清掉的选择不能回答之后的手动点击");
    }
}
