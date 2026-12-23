//! Windows counterpart of `mac.rs`.
//!
//! Only the two capabilities the CEF Views host borrows from the platform live
//! here: cursor position inside a window, and the reduce-motion preference.
//! `mac.rs` stays untouched; call sites pick a module with `cfg`.
//!
//! Declarations are written by hand because CEF's own `HWND` is a newtype
//! (`pub struct HWND(pub *mut HWND__)`), which is not the same type as the raw
//! pointer `windows-sys` uses.

use cef::sys::cef_window_handle_t;

#[repr(C)]
#[derive(Default)]
struct Point {
    x: i32,
    y: i32,
}

#[repr(C)]
#[derive(Default)]
struct Rect {
    left: i32,
    top: i32,
    right: i32,
    bottom: i32,
}

/// `SystemParametersInfoW` action for the "show animations in Windows" switch.
const SPI_GETCLIENTAREAANIMATION: u32 = 0x1042;

/// `WM_MOUSEWHEEL`. Windows delivers this to the *focused* window, which for
/// page content is CEF's own render child rather than this host's window.
const WM_MOUSEWHEEL: u32 = 0x020A;

/// Class name of CEF's page renderer child window (Alloy + Views, windowed).
const RENDER_WINDOW_CLASS: &str = "Chrome_RenderWidgetHostHWND";

/// Subclass id for the wheel sink. comctl32 keys on (window, proc, id), so this
/// only has to be distinct from the ids CEF itself installs.
const SCROLL_SUBCLASS_ID: usize = 0x7B05_C0;

/// `SUBCLASSPROC` signature used by comctl32's `SetWindowSubclass`.
type SubclassProc = Option<
    unsafe extern "system" fn(
        hwnd: *mut core::ffi::c_void,
        msg: u32,
        wparam: usize,
        lparam: isize,
        id: usize,
        ref_data: usize,
    ) -> isize,
>;

#[link(name = "user32")]
unsafe extern "system" {
    fn GetCursorPos(lp_point: *mut Point) -> i32;
    fn ScreenToClient(hwnd: *mut core::ffi::c_void, lp_point: *mut Point) -> i32;
    fn IsWindow(hwnd: *mut core::ffi::c_void) -> i32;
    fn GetClientRect(hwnd: *mut core::ffi::c_void, lp_rect: *mut Rect) -> i32;
    fn SystemParametersInfoW(
        ui_action: u32,
        ui_param: u32,
        pv_param: *mut core::ffi::c_void,
        f_win_ini: u32,
    ) -> i32;
    fn EnumChildWindows(
        parent: *mut core::ffi::c_void,
        callback: Option<unsafe extern "system" fn(*mut core::ffi::c_void, isize) -> i32>,
        lparam: isize,
    ) -> i32;
    fn GetClassNameW(hwnd: *mut core::ffi::c_void, buffer: *mut u16, max_count: i32) -> i32;
}

#[link(name = "comctl32")]
unsafe extern "system" {
    fn SetWindowSubclass(
        hwnd: *mut core::ffi::c_void,
        proc: SubclassProc,
        id: usize,
        ref_data: usize,
    ) -> i32;
    fn DefSubclassProc(
        hwnd: *mut core::ffi::c_void,
        msg: u32,
        wparam: usize,
        lparam: isize,
    ) -> isize;
}

/// Take the raw handle out of CEF's `HWND` newtype.
fn raw(window_handle: cef_window_handle_t) -> *mut core::ffi::c_void {
    window_handle.0 as *mut core::ffi::c_void
}

/// Cursor position in the window's client area, plus the window identity.
///
/// Returns `None` when the cursor is outside the client area, mirroring the
/// macOS path which only answers for points inside the window.
pub fn pointer_in_window(window_handle: cef_window_handle_t) -> Option<(f64, f64, isize)> {
    let hwnd = raw(window_handle);
    if hwnd.is_null() {
        return None;
    }
    unsafe {
        if IsWindow(hwnd) == 0 {
            return None;
        }
        let mut point = Point::default();
        if GetCursorPos(&mut point) == 0 {
            return None;
        }
        if ScreenToClient(hwnd, &mut point) == 0 {
            return None;
        }
        let mut client = Rect::default();
        if GetClientRect(hwnd, &mut client) == 0 {
            return None;
        }
        if point.x < client.left
            || point.x >= client.right
            || point.y < client.top
            || point.y >= client.bottom
        {
            return None;
        }
        Some((f64::from(point.x), f64::from(point.y), hwnd as isize))
    }
}

/// Windows' "show animations in Windows" switch, inverted to answer the same
/// question macOS asks as *reduce motion*.
pub fn reduced_motion() -> bool {
    let mut animations_enabled: i32 = 1;
    let ok = unsafe {
        SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION,
            0,
            &mut animations_enabled as *mut i32 as *mut core::ffi::c_void,
            0,
        )
    };
    if ok == 0 {
        // Unknown preference: keep the animation rather than silently dropping
        // the transition the toolbar was designed around.
        return false;
    }
    animations_enabled == 0
}

/// Run the native file panel for a page's file input.
///
/// The Win32 side lives in `win_dialog` so it stays free of CEF types and can be
/// compiled and tested without the CEF build chain. Chromium asks the client for
/// this dialog and, with no views UI in this host, nothing would appear if we did
/// not present one ourselves.
pub fn pick_files(request: &crate::host::FileDialogRequest<'_>) -> Option<Vec<String>> {
    crate::win_dialog::pick(
        request.title,
        request.default_name,
        request.default_path,
        request.multi,
        request.choose_directories,
        request.save,
    )
}

/// Collect every CEF render child window under the parent.
unsafe extern "system" fn collect_render_windows(
    child: *mut core::ffi::c_void,
    lparam: isize,
) -> i32 {
    // SAFETY: `lparam` is the `&mut Vec` the caller handed to `EnumChildWindows`.
    let found = unsafe { &mut *(lparam as *mut Vec<*mut core::ffi::c_void>) };
    let mut buffer = [0u16; 64];
    // SAFETY: `child` is a live HWND supplied by the enumeration.
    let len = unsafe { GetClassNameW(child, buffer.as_mut_ptr(), buffer.len() as i32) };
    if len > 0 {
        let name = String::from_utf16_lossy(&buffer[..len as usize]);
        if name == RENDER_WINDOW_CLASS {
            found.push(child);
        }
    }
    1 // keep enumerating
}

/// Forward a downward wheel over the page to the toolbar's collapse logic.
///
/// `ref_data` carries the top-level window handle: `native_scroll_down` re-checks
/// the cursor against that window, and `pointer_in_window` reports the top-level
/// handle, so the two agree.
unsafe extern "system" fn wheel_subclass_proc(
    hwnd: *mut core::ffi::c_void,
    msg: u32,
    wparam: usize,
    lparam: isize,
    _id: usize,
    ref_data: usize,
) -> isize {
    if msg == WM_MOUSEWHEEL {
        // The high word of wParam is the signed wheel delta; negative is "away
        // from the user", i.e. scrolling the page down.
        let delta = ((wparam >> 16) & 0xFFFF) as u16 as i16;
        if delta < 0 {
            crate::host::native_scroll_down(ref_data as isize);
        }
    }
    // SAFETY: hand the message back to whatever CEF installed before us.
    unsafe { DefSubclassProc(hwnd, msg, wparam, lparam) }
}

/// Attach a wheel sink to every CEF render window under `window_handle`.
///
/// macOS gets this for free: `NSApplication.sendEvent:` sees every wheel event
/// that enters the application. Windows has no such choke point — it delivers
/// `WM_MOUSEWHEEL` straight to the focused window, which for page content is
/// CEF's own child HWND. Subclassing that child is the only way to observe the
/// same signal without a process-wide hook.
///
/// Safe to call repeatedly: comctl32 replaces an existing (window, proc, id)
/// subclass rather than stacking a second one, so re-attaching on every load and
/// tab switch costs a window enumeration and nothing else.
pub fn install_scroll_source(window_handle: cef_window_handle_t) -> bool {
    let hwnd = raw(window_handle);
    if hwnd.is_null() {
        return false;
    }
    // SAFETY: the handle is verified to be a live window before use, and the
    // enumeration only reads class names.
    unsafe {
        if IsWindow(hwnd) == 0 {
            return false;
        }
        let mut render: Vec<*mut core::ffi::c_void> = Vec::new();
        EnumChildWindows(
            hwnd,
            Some(collect_render_windows),
            &mut render as *mut Vec<*mut core::ffi::c_void> as isize,
        );
        let mut attached = false;
        for child in render {
            if SetWindowSubclass(
                child,
                Some(wheel_subclass_proc),
                SCROLL_SUBCLASS_ID,
                hwnd as usize,
            ) != 0
            {
                attached = true;
            }
        }
        attached
    }
}
