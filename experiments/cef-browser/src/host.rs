use cef::*;
use std::cell::RefCell;

thread_local! {
    static BROWSERS: RefCell<Vec<Browser>> = const { RefCell::new(Vec::new()) };
    // Handles shared between the window, the toolbar controls and the client's
    // display handler. All CEF Views work happens on this (the UI) thread.
    static MAIN_BROWSER: RefCell<Option<Browser>> = const { RefCell::new(None) };
    static TOOLBAR_BROWSER: RefCell<Option<Browser>> = const { RefCell::new(None) };
    static TOOLBAR_STATE: RefCell<(String, bool, bool)> = const { RefCell::new((String::new(), false, false)) };
    static WORKSPACE_WINDOW: RefCell<Option<Window>> = const { RefCell::new(None) };
}

pub fn close_all() {
    // Clone before callbacks: close_browser can re-enter the lifecycle handler.
    let browsers = BROWSERS.with(|b| b.borrow().clone());
    for browser in browsers {
        if let Some(host) = browser.host() {
            host.close_browser(0);
        }
    }
}

pub fn main_browser()->Option<Browser> { MAIN_BROWSER.with(|b|b.borrow().clone()) }

pub fn zoom(delta: Option<f64>) {
    let browsers = MAIN_BROWSER.with(|b| b.borrow().clone().into_iter().collect::<Vec<_>>());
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

wrap_app! {
    pub struct ProbeApp { initial: String, fixture: String, fixture_port: Option<u16> }
    impl App {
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
            let trusted_url = trilobite_cef_c0::trusted_pane_url();
            let trusted_context_settings = RequestContextSettings {
                persist_session_cookies: 0,
                cookieable_schemes_exclude_defaults: 1,
                ..Default::default()
            };
            let mut trusted_context = request_context_create_context(Some(&trusted_context_settings), None)
                .expect("CEF trusted request context");
            let mut trusted_client = TrustedClient::new(ProbeLife::new(false, None), TrustedRequests::new(trusted_url.clone()), ChatReady::new());
            let mut trusted_delegate = ProbeView::new();
            let trusted_view = browser_view_create(
                Some(&mut trusted_client),
                Some(&CefString::from(trusted_url.as_str())),
                Some(&BrowserSettings::default()),
                None,
                Some(&mut trusted_context),
                Some(&mut trusted_delegate),
            );
            let toolbar_url = trilobite_cef_c0::toolbar_url();
            let mut toolbar_context = request_context_create_context(Some(&trusted_context_settings), None)
                .expect("CEF toolbar context");
            let mut toolbar_client = ToolbarClient::new(ProbeLife::new(false, None), ToolbarRequests::new(toolbar_url.clone()), ToolbarReady::new());
            let mut toolbar_delegate = ProbeView::new();
            let toolbar_view = browser_view_create(Some(&mut toolbar_client), Some(&CefString::from(toolbar_url.as_str())),
                Some(&BrowserSettings::default()), None, Some(&mut toolbar_context), Some(&mut toolbar_delegate));
            let mut delegate = ProbeWindow::new(RefCell::new(view), RefCell::new(trusted_view), RefCell::new(toolbar_view));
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

fn sync_toolbar() {
    let state = TOOLBAR_STATE.with(|cell| cell.borrow().clone());
    TOOLBAR_BROWSER.with(|cell| {
        if let Some(frame) = cell.borrow().as_ref().and_then(|browser| browser.main_frame())
            && CefString::from(&frame.url()).to_string() == trilobite_cef_c0::toolbar_url() {
            let script = trilobite_cef_c0::toolbar_sync_script(&state.0, state.1, state.2);
            frame.execute_java_script(Some(&CefString::from(script.as_str())), None, 0);
        }
    });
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
// Chrome-style unified title bar: the toolbar row shares this height with the
// reserved window title bar strip.
const TITLEBAR_HEIGHT: f32 = 56.0;
// Frameless windows are not draggable by default; the title-bar gutter on the
// left (around the traffic lights) and a narrow right edge are marked as drag
// regions so the user can move the window.
const TITLEBAR_GUTTER_LEFT: i32 = 100;
const TITLEBAR_GUTTER_RIGHT: i32 = 16;

fn update_titlebar_drag_regions(window: &Window) {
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
    window.set_draggable_regions(Some(&regions));
}

// Supplies the fixed main-axis height of the toolbar row inside the vertical root.
wrap_panel_delegate! {
    struct ToolbarPane {}
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1180, height: TITLEBAR_HEIGHT as i32 } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 600, height: TITLEBAR_HEIGHT as i32 } }
    }
    impl PanelDelegate {}
}

// A 1px hairline below the toolbar, mirroring the WebKit chrome's border-bottom.
wrap_panel_delegate! {
    struct HairlinePane {}
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1180, height: 1 } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 600, height: 1 } }
        fn on_theme_changed(&self, view: Option<&mut View>) {
            if let Some(view) = view { view.set_background_color(TOOLBAR_HAIRLINE); }
        }
    }
    impl PanelDelegate {}
}

// Keeps the address field in sync with the committed main-frame URL.
wrap_display_handler! {
    struct AddressSync;
    impl DisplayHandler {
        fn on_address_change(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, url: Option<&CefString>) {
            if frame.map(|f| f.is_main()).unwrap_or(0) != 1 { return; }
            let Some(url) = url else { return };
            crate::chat::navigating();
            let text = url.to_string();
            // The local fixture is a data: URL; its opaque payload would look
            // broken in the bar. Blank it, as the WebKit workspace hides its
            // demo scheme too.
            let shown: &str = if text.starts_with("data:") { "" } else { text.as_str() };
            TOOLBAR_STATE.with(|cell| cell.borrow_mut().0 = shown.to_string());
            sync_toolbar();
        }
    }
}

// A BrowserView has no useful intrinsic width.  Put the fixed local pane in a
// panel whose delegate supplies the width consumed by the outer box layout.
wrap_panel_delegate! {
    struct TrustedPane {}
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 360, height: 760 } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 360, height: 420 } }
    }
    impl PanelDelegate {}
}

wrap_window_delegate! {
    struct ProbeWindow { browser_view: RefCell<Option<BrowserView>>, trusted_view: RefCell<Option<BrowserView>>, toolbar_view: RefCell<Option<BrowserView>> }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1180, height: 760 } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1024, height: 520 } }
    }
    impl PanelDelegate {}
    impl WindowDelegate {
        fn on_theme_colors_changed(&self, window: Option<&mut Window>, _chrome_theme: i32) {
            if let Some(window) = window { apply_chrome_theme(window); }
        }
        fn on_window_bounds_changed(&self, window: Option<&mut Window>, _new_bounds: Option<&Rect>) {
            if let Some(window) = window { update_titlebar_drag_regions(window); }
        }
        fn can_resize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn can_maximize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn can_minimize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        // Chrome-style unified title bar: a frameless window that keeps the
        // native macOS traffic lights, with the top strip reserved for our own
        // toolbar so the address bar sits *inside* the title bar.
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
            if let (Some(window), Some(browser), Some(trusted), Some(chrome)) = (window, self.browser_view.borrow().as_ref(), self.trusted_view.borrow().as_ref(), self.toolbar_view.borrow().as_ref()) {
                WORKSPACE_WINDOW.with(|cell| *cell.borrow_mut() = Some(window.clone()));
                window.set_title(Some(&CefString::from("Trilobite · 浏览器工作区")));
                // Toolbar construction happens below; the main browser handle is
                // captured earlier in ProbeLife::on_after_created.

                // Vertical root: fixed toolbar row above a fill content row.
                let root = panel_create(None).expect("CEF root panel");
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
                toolbar.set_to_fill_layout().expect("CEF toolbar layout");
                let mut chrome_view = View::from(chrome);
                toolbar.add_child_view(Some(&mut chrome_view));

                // Content row: real browser view (flex) + fixed trusted pane.
                let content = panel_create(None).expect("CEF content panel");
                let content_settings = BoxLayoutSettings {
                    horizontal: 1,
                    between_child_spacing: 1,
                    default_flex: 1,
                    cross_axis_alignment: AxisAlignment::STRETCH,
                    ..Default::default()
                };
                let content_layout = content
                    .set_to_box_layout(Some(&content_settings))
                    .expect("CEF content layout");
                let mut trusted_pane_delegate = TrustedPane::new();
                let trusted_pane = panel_create(Some(&mut trusted_pane_delegate))
                    .expect("CEF trusted pane");
                trusted_pane.set_background_color(0xffff_ffff);
                trusted_pane
                    .set_to_fill_layout()
                    .expect("CEF trusted pane layout");
                let mut trusted_view = View::from(trusted);
                trusted_pane.add_child_view(Some(&mut trusted_view));

                let mut browser_view = View::from(browser);
                let mut trusted_pane_view = View::from(&trusted_pane);
                content.add_child_view(Some(&mut browser_view));
                content.add_child_view(Some(&mut trusted_pane_view));
                content_layout.set_flex_for_view(Some(&mut trusted_pane_view), 0);

                // 1px hairline under the toolbar, like the WebKit chrome border.
                let mut hairline_delegate = HairlinePane::new();
                let hairline = panel_create(Some(&mut hairline_delegate)).expect("CEF toolbar hairline");
                hairline.set_background_color(TOOLBAR_HAIRLINE);

                let mut toolbar_view = View::from(&toolbar);
                let mut hairline_view = View::from(&hairline);
                let mut content_view = View::from(&content);
                root.add_child_view(Some(&mut toolbar_view));
                root.add_child_view(Some(&mut hairline_view));
                root.add_child_view(Some(&mut content_view));
                root_layout.set_flex_for_view(Some(&mut toolbar_view), 0);
                root_layout.set_flex_for_view(Some(&mut hairline_view), 0);

                let mut root_view = View::from(&root);
                window.add_child_view(Some(&mut root_view));

                apply_chrome_theme(window);
                window.theme_changed();
                update_titlebar_drag_regions(window);
                window.show();
                browser.request_focus();
            }
        }
        fn can_close(&self, _window: Option<&mut Window>) -> i32 {
            // Every embedded BrowserView must finish before Window destruction.
            // Do not short-circuit: initiate closure for all three in this pass.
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
            self.browser_view.borrow_mut().take();
            self.trusted_view.borrow_mut().take();
            self.toolbar_view.borrow_mut().take();
            WORKSPACE_WINDOW.with(|cell| cell.borrow_mut().take());
            // CEF can deliver on_before_close after native Window destruction.
            // Shutdown only when both the window and every browser are gone.
            if BROWSERS.with(|cell| cell.borrow().is_empty()) { quit_message_loop(); }
        }
        // Use macOS' normal window frame for the host itself. BrowserView remains
        // Alloy because this C0 surface supplies no Chromium toolbar.
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::DEFAULT }
    }
}

wrap_client! {
    struct ProbeClient { life: LifeSpanHandler, requests: RequestHandler, loading: LoadHandler }
    impl Client {
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(self.life.clone()) }
        fn display_handler(&self) -> Option<DisplayHandler> { Some(AddressSync::new()) }
        fn load_handler(&self) -> Option<LoadHandler> { Some(self.loading.clone()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(self.requests.clone()) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(DenyDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(DenyFiles::new()) }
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
        fn on_load_error(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, code: Errorcode, _text: Option<&CefString>, _url: Option<&CefString>) {
            eprintln!("External page load failed: {:?}", code);
            crate::chat::page_loaded(false, &format!("{code:?}"));
        }
        fn on_load_end(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, _status: i32) {
            // The agent's `navigate` reply is held until this fires, so a page
            // that never committed is never reported as opened.
            if let Some(frame) = frame
                && frame.is_main() == 1
            {
                crate::chat::page_loaded(true, "");
            }
        }
        fn on_loading_state_change(&self, _browser: Option<&mut Browser>, _loading: i32, back: i32, forward: i32) {
            TOOLBAR_STATE.with(|cell| { let mut state = cell.borrow_mut(); state.1 = back == 1; state.2 = forward == 1; });
            sync_toolbar();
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
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(self.life.clone()) }
        fn load_handler(&self) -> Option<LoadHandler> { Some(self.loading.clone()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(self.requests.clone()) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(DenyDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(DenyFiles::new()) }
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
    struct ManualNavigation { command: trilobite_cef_c0::ToolbarCommand }
    impl Task {
        fn execute(&self) {
            MAIN_BROWSER.with(|cell| {
                if let Some(browser) = cell.borrow().as_ref() {
                    use trilobite_cef_c0::ToolbarCommand;
                    match &self.command {
                        ToolbarCommand::Back => browser.go_back(),
                        ToolbarCommand::Forward => browser.go_forward(),
                        ToolbarCommand::Reload => browser.reload(),
                        ToolbarCommand::Open(url) => if let Some(frame) = browser.main_frame() { frame.load_url(Some(&CefString::from(url.as_str()))); },
                    }
                    eprintln!("Manual toolbar navigation dispatched");
                }
            });
        }
    }
}

wrap_client! {
    struct TrustedClient { life: LifeSpanHandler, requests: RequestHandler, loading:LoadHandler }
    impl Client {
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(self.life.clone()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(self.requests.clone()) }
        fn load_handler(&self) -> Option<LoadHandler> { Some(self.loading.clone()) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(DenyDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(DenyFiles::new()) }
        fn permission_handler(&self) -> Option<PermissionHandler> { Some(DenyPermissions::new()) }
        fn on_process_message_received(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>,
            _source_process: ProcessId, _message: Option<&mut ProcessMessage>) -> i32 {
            eprintln!("C0 trusted pane process message denied");
            1
        }
    }
}

wrap_download_handler! {
    struct DenyDownloads;
    impl DownloadHandler {
        fn can_download(&self, _browser: Option<&mut Browser>, _url: Option<&CefString>, _request_method: Option<&CefString>) -> i32 {
            eprintln!("C0 download denied"); 0
        }
        fn on_before_download(&self, _browser: Option<&mut Browser>, _download_item: Option<&mut DownloadItem>,
            _suggested_name: Option<&CefString>, _callback: Option<&mut BeforeDownloadCallback>) -> i32 { 1 }
    }
}

wrap_dialog_handler! {
    struct DenyFiles;
    impl DialogHandler {
        fn on_file_dialog(&self, _browser: Option<&mut Browser>, _mode: FileDialogMode, _title: Option<&CefString>,
            _default_file_path: Option<&CefString>, _accept_filters: Option<&mut CefStringList>,
            _accept_extensions: Option<&mut CefStringList>, _accept_descriptions: Option<&mut CefStringList>,
            callback: Option<&mut FileDialogCallback>) -> i32 {
            if let Some(callback) = callback { callback.cancel(); }
            eprintln!("C0 file dialog denied"); 1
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
                // Bind by role, never by creation order across three BrowserViews.
                let clone = browser.clone();
                if self.external_view { MAIN_BROWSER.with(|cell| {
                    let mut slot = cell.borrow_mut();
                    if slot.is_none() {
                        *slot = Some(clone);
                    }
                }); }
                BROWSERS.with(|b| b.borrow_mut().push(browser.clone()));
            }
        }
        fn on_before_close(&self, browser: Option<&mut Browser>) {
            if let Some(browser) = browser {
                let id = browser.identifier();
                crate::chat::closed(browser);
                for clear in [&MAIN_BROWSER, &TOOLBAR_BROWSER] {
                    clear.with(|cell| {
                        if cell.borrow().as_ref().is_some_and(|b| b.identifier() == id) {
                            cell.borrow_mut().take();
                        }
                    });
                }
                let empty = BROWSERS.with(|b| { let mut b = b.borrow_mut(); b.retain(|v| v.identifier() != id); b.is_empty() });
                eprintln!("Workspace view closed; all closed: {empty}");
                if empty {
                    let mut task = FinishWindowClose::new();
                    post_task(ThreadId::UI, Some(&mut task));
                }
            }
        }
        fn on_before_popup(&self, browser: Option<&mut Browser>, _frame: Option<&mut Frame>, _popup_id: i32,
            target_url: Option<&CefString>, _target_frame_name: Option<&CefString>, _target_disposition: WindowOpenDisposition,
            user_gesture: i32, _popup_features: Option<&PopupFeatures>, _window_info: Option<&mut WindowInfo>,
            _client: Option<&mut Option<Client>>, _settings: Option<&mut BrowserSettings>,
            _extra_info: Option<&mut Option<DictionaryValue>>, _no_javascript_access: Option<&mut i32>) -> i32 {
            if let (Some(browser), Some(url)) = (browser, target_url)
                && trilobite_cef_c0::popup_link_allowed(
                    &url.to_string(), user_gesture == 1, self.external_view, self.fixture_port,
                )
                && let Some(frame) = browser.main_frame()
            {
                // Reuse only the opener's external top-level view. Never route
                // via MAIN_BROWSER: the trusted pane must not control it.
                frame.load_url(Some(url));
                eprintln!("C0 user link routed to current view");
            } else {
                eprintln!("C0 popup denied");
            }
            // Cancel popup creation even when the destination was rerouted.
            1
        }
    }
}

wrap_request_handler! {
    struct ProbeRequests { fixture: String, fixture_port: Option<u16> }
    impl RequestHandler {
        fn on_before_browse(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, request: Option<&mut Request>,
            _user_gesture: i32, _is_redirect: i32) -> i32 {
            if frame.is_some_and(|f| f.is_main() == 1) {
                let allowed = request.is_some_and(|r| trilobite_cef_c0::navigation_allowed(&CefString::from(&r.url()).to_string(), &self.fixture, self.fixture_port));
                if !allowed { eprintln!("C0 top-level navigation denied"); return 1; }
                crate::chat::navigating();
            }
            0
        }
    }
}

wrap_request_handler! {
    struct TrustedRequests { trusted_url: String }
    impl RequestHandler {
        fn on_before_browse(&self, browser: Option<&mut Browser>, frame: Option<&mut Frame>, request: Option<&mut Request>,
            gesture: i32, redirect: i32) -> i32 {
            let (Some(browser),Some(frame),Some(request))=(browser,frame,request) else{return 1};
            let target=CefString::from(&request.url()).to_string();
            if target==self.trusted_url&&frame.is_main()==1{return 0}
            if crate::chat::is_pane(browser) && let Some(value)=trilobite_cef_c0::chat_command(&target,&CefString::from(&frame.url()).to_string(),frame.is_main()==1,gesture==1,redirect==1,&CefString::from(&request.method()).to_string()) {
                let mut task=crate::chat::ChatIntent::new(value);post_task(ThreadId::UI,Some(&mut task));
            }
            1
        }
    }
}

wrap_load_handler! {
    struct ChatReady;
    impl LoadHandler {
        fn on_load_end(&self,browser:Option<&mut Browser>,frame:Option<&mut Frame>,_status:i32) {
            if frame.is_some_and(|f|f.is_main()==1&&CefString::from(&f.url()).to_string()==trilobite_cef_c0::trusted_pane_url())&&let Some(browser)=browser {crate::chat::ready(browser);}
        }
    }
}
