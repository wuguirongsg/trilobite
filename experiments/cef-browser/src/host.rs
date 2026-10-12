use cef::*;
use std::cell::RefCell;

thread_local! { static BROWSERS: RefCell<Vec<Browser>> = const { RefCell::new(Vec::new()) }; }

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
            let mut delegate = ProbeWindow::new(RefCell::new(view));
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

wrap_window_delegate! {
    struct ProbeWindow { browser_view: RefCell<Option<BrowserView>> }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1100, height: 760 } }
        fn minimum_size(&self, _view: Option<&mut View>) -> Size { Size { width: 720, height: 520 } }
    }
    impl PanelDelegate {}
    impl WindowDelegate {
        fn can_resize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn can_maximize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn can_minimize(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn with_standard_window_buttons(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn on_window_created(&self, window: Option<&mut Window>) {
            if let (Some(window), Some(browser)) = (window, self.browser_view.borrow().as_ref()) {
                window.set_title(Some(&CefString::from("Trilobite · CEF C0 实验（无 Agent）")));
                window.add_child_view(Some(&mut View::from(browser)));
                window.show();
                browser.request_focus();
            }
        }
        fn can_close(&self, _window: Option<&mut Window>) -> i32 {
            self.browser_view.borrow().as_ref().and_then(|v| v.browser()).and_then(|b| b.host())
                .map(|h| h.try_close_browser()).unwrap_or(1)
        }
        fn on_window_destroyed(&self, _window: Option<&mut Window>) { self.browser_view.borrow_mut().take(); }
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::ALLOY }
    }
}

wrap_client! {
    struct ProbeClient { fixture: String, fixture_port: Option<u16> }
    impl Client {
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(ProbeLife::new()) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(ProbeRequests::new(self.fixture.clone(), self.fixture_port)) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(DenyDownloads::new()) }
        fn dialog_handler(&self) -> Option<DialogHandler> { Some(DenyFiles::new()) }
        fn permission_handler(&self) -> Option<PermissionHandler> { Some(DenyPermissions::new()) }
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
    struct ProbeLife;
    impl LifeSpanHandler {
        fn on_after_created(&self, browser: Option<&mut Browser>) {
            if let Some(browser) = browser {
                if let Some(host) = browser.host() { host.set_accessibility_state(State::ENABLED); }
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
        fn on_before_popup(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, _popup_id: i32,
            _target_url: Option<&CefString>, _target_frame_name: Option<&CefString>, _target_disposition: WindowOpenDisposition,
            _user_gesture: i32, _popup_features: Option<&PopupFeatures>, _window_info: Option<&mut WindowInfo>,
            _client: Option<&mut Option<Client>>, _settings: Option<&mut BrowserSettings>,
            _extra_info: Option<&mut Option<DictionaryValue>>, _no_javascript_access: Option<&mut i32>) -> i32 {
            eprintln!("C0 popup denied"); 1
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
