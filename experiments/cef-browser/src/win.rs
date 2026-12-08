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
