// CEF protocol integration follows cef-rs cefsimple (MIT / Apache-2.0),
// revision 2861f6991fae3ee31f877891382adcbc9b9f0953. See UPSTREAM.md.
use cef::application_mac::{CefAppProtocol, CrAppControlProtocol, CrAppProtocol};
use objc2::{
    ClassType, DefinedClass, MainThreadMarker, MainThreadOnly, define_class, extern_methods,
    msg_send,
    rc::Retained,
    runtime::{AnyObject, Bool, NSObjectProtocol},
};
use objc2_app_kit::{NSApp, NSApplication, NSEvent, NSEventType, NSMenu, NSMenuItem, NSView, NSWorkspace};
use objc2_foundation::NSString;
use std::cell::Cell;

#[derive(Default)]
pub struct EventState {
    handling: Cell<Bool>,
}

define_class!(
    #[unsafe(super(NSApplication))]
    #[ivars = EventState]
    pub struct ProbeApplication;
    impl ProbeApplication {
        #[unsafe(method(sendEvent:))]
        unsafe fn send_event(&self, event: &NSEvent) {
            let before = self.ivars().handling.replace(Bool::YES);
            let _: () = unsafe { msg_send![super(self), sendEvent: event] };
            self.ivars().handling.set(before);
            if event.r#type() == NSEventType::ScrollWheel && event.scrollingDeltaY() < -0.5 {
                crate::host::native_scroll_down(event.windowNumber());
            }
        }
        #[unsafe(method(terminate:))]
        unsafe fn terminate(&self, _sender: &AnyObject) { crate::host::close_all(); }
        #[unsafe(method(zoomIn:))]
        unsafe fn zoom_in(&self, _sender: &AnyObject) { crate::host::zoom(Some(0.5)); }
        #[unsafe(method(zoomOut:))]
        unsafe fn zoom_out(&self, _sender: &AnyObject) { crate::host::zoom(Some(-0.5)); }
        #[unsafe(method(resetZoom:))]
        unsafe fn reset_zoom(&self, _sender: &AnyObject) { crate::host::zoom(None); }
    }
    unsafe impl CrAppControlProtocol for ProbeApplication {
        #[unsafe(method(setHandlingSendEvent:))]
        unsafe fn set_handling(&self, value: Bool) { self.ivars().handling.set(value); }
    }
    unsafe impl CrAppProtocol for ProbeApplication {
        #[unsafe(method(isHandlingSendEvent))]
        unsafe fn is_handling(&self) -> Bool { self.ivars().handling.get() }
    }
    unsafe impl CefAppProtocol for ProbeApplication {}
);

/// CEF's macOS window handle is an NSView*, owned by the live CefWindow.
/// Observe only our own key window; never inspect another application's input.
pub fn pointer_in_window(handle: *mut std::ffi::c_void) -> Option<(f64, f64, isize)> {
    let view = unsafe { handle.cast::<NSView>().as_ref() }?;
    let window = view.window()?;
    if !window.isKeyWindow() || !window.isVisible() { return None; }
    let point = view.convertPoint_fromView(window.mouseLocationOutsideOfEventStream(), None);
    let bounds = view.bounds();
    let y = if view.isFlipped() { point.y } else { bounds.size.height - point.y };
    (point.x >= 0.0 && point.x <= bounds.size.width && y >= 0.0 && y <= bounds.size.height)
        .then_some((point.x, y, window.windowNumber()))
}

pub fn reduced_motion() -> bool {
    NSWorkspace::sharedWorkspace().accessibilityDisplayShouldReduceMotion()
}

impl ProbeApplication {
    extern_methods! {
        #[unsafe(method(sharedApplication))]
        fn shared_application() -> Retained<Self>;
    }
}

pub fn setup() {
    objc2_foundation::NSProcessInfo::processInfo()
        .setProcessName(&NSString::from_str("Tbrowser"));
    let _ = ProbeApplication::shared_application();
    assert!(
        NSApp(MainThreadMarker::new().expect("CEF requires main thread"))
            .isKindOfClass(ProbeApplication::class())
    );
    let mtm = MainThreadMarker::new().expect("CEF requires main thread");
    let menu = NSMenu::new(mtm);
    for (name, actions) in [
        (
            "Tbrowser",
            vec![("退出 Tbrowser", objc2::sel!(terminate:), "q")],
        ),
        (
            "编辑",
            vec![
                ("剪切", objc2::sel!(cut:), "x"),
                ("复制", objc2::sel!(copy:), "c"),
                ("粘贴", objc2::sel!(paste:), "v"),
                ("全选", objc2::sel!(selectAll:), "a"),
            ],
        ),
        (
            "视图",
            vec![
                ("放大", objc2::sel!(zoomIn:), "+"),
                ("缩小", objc2::sel!(zoomOut:), "-"),
                ("实际大小", objc2::sel!(resetZoom:), "0"),
            ],
        ),
    ] {
        let item = NSMenuItem::new(mtm);
        let submenu = NSMenu::initWithTitle(NSMenu::alloc(mtm), &NSString::from_str(name));
        for (title, action, key) in actions {
            // Nil target routes standard editing actions to CEF's first responder.
            let action_item = unsafe {
                NSMenuItem::initWithTitle_action_keyEquivalent(
                    NSMenuItem::alloc(mtm),
                    &NSString::from_str(title),
                    Some(action),
                    &NSString::from_str(key),
                )
            };
            submenu.addItem(&action_item);
        }
        item.setSubmenu(Some(&submenu));
        menu.addItem(&item);
    }
    NSApp(mtm).setMainMenu(Some(&menu));
}
