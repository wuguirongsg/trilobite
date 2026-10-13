use cef::*;
use std::cell::RefCell;

thread_local! {
    static BROWSERS: RefCell<Vec<Browser>> = const { RefCell::new(Vec::new()) };
    // Handles shared between the window, the toolbar controls and the client's
    // display handler. All CEF Views work happens on this (the UI) thread.
    static MAIN_BROWSER: RefCell<Option<Browser>> = const { RefCell::new(None) };
    static ADDRESS: RefCell<Option<Textfield>> = const { RefCell::new(None) };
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

pub fn zoom(delta: Option<f64>) {
    let browsers = BROWSERS.with(|b| b.borrow().clone());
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
            let mut client = ProbeClient::new(self.fixture.clone(), self.fixture_port);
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
            let mut trusted_client = TrustedClient::new(trusted_url.clone());
            let mut trusted_delegate = ProbeView::new();
            let trusted_view = browser_view_create(
                Some(&mut trusted_client),
                Some(&CefString::from(trusted_url.as_str())),
                Some(&BrowserSettings::default()),
                None,
                Some(&mut trusted_context),
                Some(&mut trusted_delegate),
            );
            let mut delegate = ProbeWindow::new(RefCell::new(view), RefCell::new(trusted_view));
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

// C1 toolbar: back/forward/reload buttons plus a typed address field. The host
// still ships no Agent/IPC surface; these controls only drive the local browser.
#[derive(Clone, Copy)]
enum NavAction { Back, Forward, Reload }

wrap_button_delegate! {
    struct ToolbarButton { action: NavAction }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 32, height: 32 } }
    }
    impl ButtonDelegate {
        fn on_button_pressed(&self, _button: Option<&mut Button>) {
            MAIN_BROWSER.with(|cell| {
                if let Some(browser) = cell.borrow().as_ref() {
                    match self.action {
                        NavAction::Back => browser.go_back(),
                        NavAction::Forward => browser.go_forward(),
                        NavAction::Reload => browser.reload(),
                    }
                }
            });
        }
    }
}

// Enter submits the typed address. The top-level
// navigation gate in RequestHandler still applies afterwards.
fn submit_address(textfield: Option<&mut Textfield>) {
    let Some(textfield) = textfield else { return };
    let typed = CefString::from(&textfield.text()).to_string();
    let Some(url) = trilobite_cef_c0::address_to_url(&typed) else { return };
    MAIN_BROWSER.with(|cell| {
        if let Some(browser) = cell.borrow().as_ref() {
            if let Some(frame) = browser.main_frame() {
                frame.load_url(Some(&CefString::from(url.as_str())));
            }
        }
    });
}

wrap_textfield_delegate! {
    struct AddressField {}
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 640, height: 36 } }
    }
    impl TextfieldDelegate {
        // In current CEF, on_after_user_action fires on every text edit (and on
        // each programmatic set_text), so the only submit trigger is Return.
        fn on_key_event(&self, textfield: Option<&mut Textfield>, event: Option<&KeyEvent>) -> i32 {
            let is_return = event.is_some_and(|e| {
                e.windows_key_code == 13
                    && (e.type_ == KeyEventType::RAWKEYDOWN || e.type_ == KeyEventType::KEYDOWN)
            });
            if is_return {
                submit_address(textfield);
                return 1;
            }
            0
        }
    }
}

// User-approved Stitch palette, shared with the fixed local conversation preview.
const TOOLBAR_BG: u32 = 0xfff2_f3ff;
const TOOLBAR_FG: u32 = 0xff13_1b2e;
const TOOLBAR_FG_DISABLED: u32 = 0xff94_a3b8; // muted
const TOOLBAR_HAIRLINE: u32 = 0xffe2_e7f0;
const ADDRESS_BG: u32 = 0xffff_ffff;
const CHROME_GREEN: u32 = 0xff00_6948;
const CHROME_TINT: u32 = 0xffe6_f5ee;
const SUBMIT_ID: i32 = 101;
const MODE_ID: i32 = 102;
const BRAND_ID: i32 = 103;

// Own the whole chrome palette, including the native textfield's placeholder,
// caret and selection. Per-View backgrounds set before attachment are reset by
// CEF's theme notification; setting only those produces mixed light/dark chrome.
// This manual prototype deliberately keeps the approved light toolbar.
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
        (ColorId::COLOR_FOCUSABLE_BORDER_FOCUSED, CHROME_GREEN),
        (ColorId::COLOR_SEPARATOR, TOOLBAR_HAIRLINE),
    ] {
        window.set_theme_color(*id.as_ref() as i32, color);
    }
    // Theme notifications reset individual Views; restore the two accent surfaces.
    for (id, background) in [(SUBMIT_ID, CHROME_GREEN), (MODE_ID, CHROME_TINT), (BRAND_ID, TOOLBAR_BG)] {
        if let Some(view) = window.view_for_id(id) { view.set_background_color(background); }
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

// Real toolbar icons (SF Symbols rendered to PNG by tools/gen_icons.swift),
// embedded so the buttons no longer show text glyphs.
const ICON_BACK_1X: &[u8] = include_bytes!("../assets/icons/back.png");
const ICON_BACK_2X: &[u8] = include_bytes!("../assets/icons/back@2x.png");
const ICON_FORWARD_1X: &[u8] = include_bytes!("../assets/icons/forward.png");
const ICON_FORWARD_2X: &[u8] = include_bytes!("../assets/icons/forward@2x.png");
const ICON_RELOAD_1X: &[u8] = include_bytes!("../assets/icons/reload.png");
const ICON_RELOAD_2X: &[u8] = include_bytes!("../assets/icons/reload@2x.png");

/// Build a 1x/2x CEF image from two embedded PNGs.
fn toolbar_icon(one_x: &'static [u8], two_x: &'static [u8]) -> Option<Image> {
    let image = image_create()?;
    image.add_png(1.0, Some(one_x));
    image.add_png(2.0, Some(two_x));
    Some(image)
}

/// Compact, consistent controls within the Stitch-style native chrome.
fn style_toolbar_button(button: &LabelButton, min_width: i32) {
    button.set_minimum_size(Some(&Size { width: min_width, height: 32 }));
    button.set_maximum_size(Some(&Size { width: 112, height: 32 }));
    button.set_font_list(Some(&CefString::from("system-ui, 13px")));
    button.set_horizontal_alignment(HorizontalAlignment::CENTER);
    button.set_background_color(TOOLBAR_BG);
    button.set_text_color(ButtonState::NORMAL, TOOLBAR_FG);
    button.set_text_color(ButtonState::HOVERED, TOOLBAR_FG);
    button.set_text_color(ButtonState::PRESSED, TOOLBAR_FG);
    button.set_text_color(ButtonState::DISABLED, TOOLBAR_FG_DISABLED);
}

// Trailing "打开" button: submits whatever is typed in the address field.
wrap_button_delegate! {
    struct ChromeLabel { width: i32, background: u32 }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: self.width, height: 32 } }
        fn on_theme_changed(&self, view: Option<&mut View>) {
            if let Some(view) = view { view.set_background_color(self.background); }
        }
    }
    impl ButtonDelegate {}
}

wrap_button_delegate! {
    struct AddressSubmit {}
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 64, height: 32 } }
        fn on_theme_changed(&self, view: Option<&mut View>) {
            if let Some(view) = view { view.set_background_color(CHROME_GREEN); }
        }
    }
    impl ButtonDelegate {
        fn on_button_pressed(&self, _button: Option<&mut Button>) {
            ADDRESS.with(|cell| {
                if let Some(field) = cell.borrow_mut().as_mut() {
                    submit_address(Some(field));
                }
            });
        }
    }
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
            let text = url.to_string();
            // The local fixture is a data: URL; its opaque payload would look
            // broken in the bar. Blank it, as the WebKit workspace hides its
            // demo scheme too.
            let shown: &str = if text.starts_with("data:") { "" } else { text.as_str() };
            ADDRESS.with(|cell| {
                if let Some(field) = cell.borrow().as_ref() {
                    field.set_text(Some(&CefString::from(shown)));
                }
            });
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
    struct ProbeWindow { browser_view: RefCell<Option<BrowserView>>, trusted_view: RefCell<Option<BrowserView>> }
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
            if let (Some(window), Some(browser), Some(trusted)) = (window, self.browser_view.borrow().as_ref(), self.trusted_view.borrow().as_ref()) {
                window.set_title(Some(&CefString::from("Trilobite · 浏览器工作区（手动版）")));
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

                // Unified reference-style chrome: compact navigation, identity,
                // truthful manual-mode label, native rounded omnibox and primary action.
                let mut toolbar_delegate = ToolbarPane::new();
                let toolbar = panel_create(Some(&mut toolbar_delegate)).expect("CEF toolbar");
                toolbar.set_background_color(TOOLBAR_BG);
                let toolbar_settings = BoxLayoutSettings {
                    horizontal: 1,
                    between_child_spacing: 8,
                    inside_border_insets: Insets { top: 10, left: 100, bottom: 10, right: 16 },
                    cross_axis_alignment: AxisAlignment::CENTER,
                    ..Default::default()
                };
                let toolbar_layout = toolbar
                    .set_to_box_layout(Some(&toolbar_settings))
                    .expect("CEF toolbar layout");
                for (action, name, one_x, two_x) in [
                    (NavAction::Back, "后退", ICON_BACK_1X, ICON_BACK_2X),
                    (NavAction::Forward, "前进", ICON_FORWARD_1X, ICON_FORWARD_2X),
                    (NavAction::Reload, "刷新", ICON_RELOAD_1X, ICON_RELOAD_2X),
                ] {
                    let mut button_delegate = ToolbarButton::new(action);
                    let button = label_button_create(Some(&mut button_delegate), Some(&CefString::from("")))
                        .expect("CEF toolbar button");
                    style_toolbar_button(&button, 32);
                    button.set_tooltip_text(Some(&CefString::from(name)));
                    button.set_accessible_name(Some(&CefString::from(name)));
                    if let Some(mut icon) = toolbar_icon(one_x, two_x) {
                        button.set_image(ButtonState::NORMAL, Some(&mut icon));
                        button.set_image(ButtonState::HOVERED, Some(&mut icon));
                        button.set_image(ButtonState::PRESSED, Some(&mut icon));
                        button.set_image(ButtonState::DISABLED, Some(&mut icon));
                    }
                    let mut button_view = View::from(&button);
                    toolbar.add_child_view(Some(&mut button_view));
                    toolbar_layout.set_flex_for_view(Some(&mut button_view), 0);
                }
                // CEF Views has no standalone Label API: nonfocusable disabled
                // label buttons serve only as text, never as pretend actions.
                for (id, text, width, color, background) in [
                    (BRAND_ID, "TRILOBITE", 104, TOOLBAR_FG, TOOLBAR_BG),
                    (MODE_ID, "手动浏览", 72, CHROME_GREEN, CHROME_TINT),
                ] {
                    let mut label_delegate = ChromeLabel::new(width, background);
                    let label = label_button_create(Some(&mut label_delegate), Some(&CefString::from(text)))
                        .expect("CEF chrome label");
                    style_toolbar_button(&label, width);
                    label.set_id(id);
                    label.set_font_list(Some(&CefString::from("system-ui, Bold 12px")));
                    label.set_text_color(ButtonState::DISABLED, color);
                    label.set_background_color(background);
                    label.set_enabled(0);
                    label.set_focusable(0);
                    let mut label_view = View::from(&label);
                    toolbar.add_child_view(Some(&mut label_view));
                    toolbar_layout.set_flex_for_view(Some(&mut label_view), 0);
                }
                let mut address_delegate = AddressField::new();
                let address = textfield_create(Some(&mut address_delegate)).expect("CEF address field");
                address.set_placeholder_text(Some(&CefString::from("输入网址，例如 www.1688.com")));
                address.set_background_color(ADDRESS_BG);
                address.set_font_list(Some(&CefString::from("system-ui, 13px")));
                address.set_accessible_name(Some(&CefString::from("网址")));
                ADDRESS.with(|cell| *cell.borrow_mut() = Some(address.clone()));
                let mut address_view = View::from(&address);
                toolbar.add_child_view(Some(&mut address_view));
                toolbar_layout.set_flex_for_view(Some(&mut address_view), 1);
                let mut submit_delegate = AddressSubmit::new();
                let submit = label_button_create(Some(&mut submit_delegate), Some(&CefString::from("打开")))
                    .expect("CEF toolbar submit");
                style_toolbar_button(&submit, 64);
                submit.set_id(SUBMIT_ID);
                submit.set_background_color(CHROME_GREEN);
                for state in [ButtonState::NORMAL, ButtonState::HOVERED, ButtonState::PRESSED, ButtonState::DISABLED] {
                    submit.set_text_color(state, ADDRESS_BG);
                }
                submit.set_tooltip_text(Some(&CefString::from("打开输入的网址")));
                let mut submit_view = View::from(&submit);
                toolbar.add_child_view(Some(&mut submit_view));
                toolbar_layout.set_flex_for_view(Some(&mut submit_view), 0);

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
            self.browser_view.borrow().as_ref().and_then(|v| v.browser()).and_then(|b| b.host())
                .map(|h| h.try_close_browser()).unwrap_or(1)
        }
        fn on_window_destroyed(&self, _window: Option<&mut Window>) {
            self.browser_view.borrow_mut().take();
            self.trusted_view.borrow_mut().take();
        }
        // Use macOS' normal window frame for the host itself. BrowserView remains
        // Alloy because this C0 surface supplies no Chromium toolbar.
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::DEFAULT }
    }
}

wrap_client! {
    struct ProbeClient { fixture: String, fixture_port: Option<u16> }
    impl Client {
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(ProbeLife::new(true, self.fixture_port)) }
        fn display_handler(&self) -> Option<DisplayHandler> { Some(AddressSync::new()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(ProbeRequests::new(self.fixture.clone(), self.fixture_port)) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(DenyDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(DenyFiles::new()) }
        fn permission_handler(&self) -> Option<PermissionHandler> { Some(DenyPermissions::new()) }
        fn on_process_message_received(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>,
            _source_process: ProcessId, _message: Option<&mut ProcessMessage>) -> i32 {
            // Even a renderer-created CEF process message is not a host command surface.
            eprintln!("C0 renderer process message denied");
            1
        }
    }
}

wrap_client! {
    struct TrustedClient { trusted_url: String }
    impl Client {
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(ProbeLife::new(false, None)) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(TrustedRequests::new(self.trusted_url.clone())) }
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
                // The main browser is created before the trusted pane, so the first
                // browser seen here is the one the toolbar/address field should drive.
                let clone = browser.clone();
                MAIN_BROWSER.with(|cell| {
                    let mut slot = cell.borrow_mut();
                    if slot.is_none() {
                        *slot = Some(clone);
                    }
                });
                BROWSERS.with(|b| b.borrow_mut().push(browser.clone()));
            }
        }
        fn on_before_close(&self, browser: Option<&mut Browser>) {
            if let Some(browser) = browser {
                let id = browser.identifier();
                let empty = BROWSERS.with(|b| { let mut b = b.borrow_mut(); b.retain(|v| v.identifier() != id); b.is_empty() });
                if empty { quit_message_loop(); }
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
            }
            0
        }
    }
}

wrap_request_handler! {
    struct TrustedRequests { trusted_url: String }
    impl RequestHandler {
        fn on_before_browse(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, request: Option<&mut Request>,
            _user_gesture: i32, _is_redirect: i32) -> i32 {
            let allowed = request.is_some_and(|r| trilobite_cef_c0::trusted_navigation_allowed(
                &CefString::from(&r.url()).to_string(), &self.trusted_url,
            ));
            if !allowed {
                eprintln!("C0 trusted pane navigation denied");
                return 1;
            }
            0
        }
    }
}
