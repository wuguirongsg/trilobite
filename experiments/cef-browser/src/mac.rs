// CEF protocol integration follows cef-rs cefsimple (MIT / Apache-2.0),
// revision 2861f6991fae3ee31f877891382adcbc9b9f0953. See UPSTREAM.md.
use cef::application_mac::{CefAppProtocol, CrAppControlProtocol, CrAppProtocol};
use objc2::{
    ClassType, DefinedClass, MainThreadMarker, MainThreadOnly, define_class, extern_methods,
    msg_send,
    rc::Retained,
    runtime::{AnyObject, Bool, NSObjectProtocol},
};
use objc2_app_kit::{NSApp, NSApplication, NSEvent, NSMenu, NSMenuItem};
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

impl ProbeApplication {
    extern_methods! {
        #[unsafe(method(sharedApplication))]
        fn shared_application() -> Retained<Self>;
    }
}

pub fn setup() {
    let _ = ProbeApplication::shared_application();
    assert!(
        NSApp(MainThreadMarker::new().expect("CEF requires main thread"))
            .isKindOfClass(ProbeApplication::class())
    );
    let mtm = MainThreadMarker::new().expect("CEF requires main thread");
    let menu = NSMenu::new(mtm);
    for (name, actions) in [
        (
            "CEF C0",
            vec![("退出 CEF C0", objc2::sel!(terminate:), "q")],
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
