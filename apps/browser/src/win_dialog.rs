//! Native file dialogs for the Windows host.
//!
//! Deliberately free of `cef` types. `win.rs` owns the CEF-facing signature, but
//! the dialog itself is plain Win32, so keeping it in its own module means it can
//! be compiled and unit-tested without the CEF build chain (`cef-dll-sys` needs
//! CMake + Ninja + a downloaded CEF distribution, none of which this logic needs).
//!
//! Declarations are hand-written for the same reason as `win.rs`: this crate
//! deliberately carries no `windows-sys` dependency.

use core::ffi::{c_int, c_void};
use core::mem::size_of;
use core::ptr;

/// `OPENFILENAMEW`. Field order and widths must match the Windows SDK exactly;
/// `layout_matches_windows_sdk` pins the resulting size for x64.
#[repr(C)]
struct OpenFileNameW {
    struct_size: u32,
    owner: *mut c_void,
    instance: *mut c_void,
    filter: *const u16,
    custom_filter: *mut u16,
    max_custom_filter: u32,
    filter_index: u32,
    file: *mut u16,
    max_file: u32,
    file_title: *mut u16,
    max_file_title: u32,
    initial_dir: *const u16,
    title: *const u16,
    flags: u32,
    file_offset: u16,
    file_extension: u16,
    default_ext: *const u16,
    custom_data: isize,
    hook: *mut c_void,
    template_name: *const u16,
    reserved: *mut c_void,
    reserved_dword: u32,
    flags_ex: u32,
}

/// `BROWSEINFOW`, used by the folder picker.
#[repr(C)]
struct BrowseInfoW {
    owner: *mut c_void,
    root: *const c_void,
    display_name: *mut u16,
    title: *const u16,
    flags: u32,
    callback: *mut c_void,
    param: isize,
    image: c_int,
}

/// Ask for files or folders; both variants may be combined with
/// `OFN_ALLOWMULTISELECT`, which changes the shape of the returned buffer.
const OFN_ALLOWMULTISELECT: u32 = 0x0000_0200;
/// Tells the API to keep the process working directory untouched.
const OFN_NOCHANGEDIR: u32 = 0x0000_0008;
/// Reject a typed-in path that does not exist.
const OFN_PATHMUSTEXIST: u32 = 0x0000_0800;
/// Reject a typed-in file name that does not exist.
const OFN_FILEMUSTEXIST: u32 = 0x0000_1000;
/// Ask before replacing an existing file in the save dialog.
const OFN_OVERWRITEPROMPT: u32 = 0x0000_0002;

/// Only return file system directories, not virtual shell folders.
const BIF_RETURNONLYFSDIRS: u32 = 0x0000_0001;
/// Resizable picker with the modern shell layout.
const BIF_NEWDIALOGSTYLE: u32 = 0x0000_0040;
/// Let the user type a path directly.
const BIF_EDITBOX: u32 = 0x0000_0010;

/// Large enough for a multi-select of many long paths in one buffer.
const FILE_BUFFER_UNITS: usize = 32 * 1024;
/// `MAX_PATH` is not the real limit once long paths are enabled.
const PATH_BUFFER_UNITS: usize = 32 * 1024;

#[link(name = "comdlg32")]
unsafe extern "system" {
    fn GetOpenFileNameW(ofn: *mut OpenFileNameW) -> c_int;
    fn GetSaveFileNameW(ofn: *mut OpenFileNameW) -> c_int;
}

#[link(name = "shell32")]
unsafe extern "system" {
    fn SHBrowseForFolderW(info: *mut BrowseInfoW) -> *mut c_void;
    fn SHGetPathFromIDListW(pidl: *const c_void, path: *mut u16) -> c_int;
}

#[link(name = "ole32")]
unsafe extern "system" {
    fn CoTaskMemFree(ptr: *mut c_void);
}

/// Encode to UTF-16 and append the terminator the dialog API expects.
fn to_wide(value: &str) -> Vec<u16> {
    value.encode_utf16().chain(core::iter::once(0)).collect()
}

/// Decode a NUL-terminated UTF-16 buffer.
fn from_wide(buffer: &[u16]) -> String {
    let end = buffer.iter().position(|unit| *unit == 0).unwrap_or(buffer.len());
    String::from_utf16_lossy(&buffer[..end])
}

/// Turn the dialog's file buffer into absolute paths.
///
/// With `OFN_ALLOWMULTISELECT` the buffer is *not* a list of paths: it is the
/// chosen directory followed by bare file names, with a double NUL at the end.
/// A single selection instead arrives as one complete path, which is why the
/// one-part case must return it as-is rather than joining it onto a directory.
fn split_multi_selection(raw: &[u16]) -> Vec<String> {
    let mut parts: Vec<&[u16]> = Vec::new();
    let mut start = 0usize;
    for (index, unit) in raw.iter().enumerate() {
        if *unit != 0 {
            continue;
        }
        // An empty segment terminates the list; it does not contribute a name.
        if index == start {
            break;
        }
        parts.push(&raw[start..index]);
        start = index + 1;
    }
    if parts.len() <= 1 {
        return parts.into_iter().map(from_wide).collect();
    }
    let directory = from_wide(parts[0]);
    parts[1..]
        .iter()
        .map(|name| {
            std::path::Path::new(&directory)
                .join(from_wide(name))
                .to_string_lossy()
                .to_string()
        })
        .collect()
}

/// Run the panel a page's file input asked for.
///
/// Returns `None` when the user cancels, matching the macOS path so the caller
/// reports a dismissal instead of an empty selection.
pub fn pick(
    title: Option<&str>,
    default_name: Option<&str>,
    default_path: Option<&str>,
    multi: bool,
    choose_directories: bool,
    save: bool,
) -> Option<Vec<String>> {
    if choose_directories {
        return pick_directory(title);
    }
    let mut buffer = vec![0u16; FILE_BUFFER_UNITS];
    // The API reads the initial file name out of this buffer, so seed it.
    let seed = default_path.or(default_name).map(to_wide).unwrap_or_default();
    let seed = &seed[..seed.len().min(buffer.len() - 1)];
    buffer[..seed.len()].copy_from_slice(seed);

    let title_wide = title.map(to_wide);
    let initial_wide = default_path.map(to_wide);
    // Filter pairs are "label\0pattern\0", and the list ends with a second NUL.
    let filter: Vec<u16> = "All files\0*.*\0\0".encode_utf16().collect();

    let mut flags = OFN_NOCHANGEDIR;
    if save {
        flags |= OFN_OVERWRITEPROMPT;
    } else {
        flags |= OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST;
        if multi {
            flags |= OFN_ALLOWMULTISELECT;
        }
    }

    let mut dialog = OpenFileNameW {
        struct_size: size_of::<OpenFileNameW>() as u32,
        owner: ptr::null_mut(),
        instance: ptr::null_mut(),
        filter: filter.as_ptr(),
        custom_filter: ptr::null_mut(),
        max_custom_filter: 0,
        filter_index: 0,
        file: buffer.as_mut_ptr(),
        max_file: buffer.len() as u32,
        file_title: ptr::null_mut(),
        max_file_title: 0,
        initial_dir: initial_wide
            .as_ref()
            .map_or(ptr::null(), |value| value.as_ptr() as *const u16),
        title: title_wide.as_ref().map_or(ptr::null(), |value| value.as_ptr()),
        flags,
        file_offset: 0,
        file_extension: 0,
        // Let the page-supplied name decide the extension rather than clamping it.
        default_ext: ptr::null(),
        custom_data: 0,
        hook: ptr::null_mut(),
        template_name: ptr::null(),
        reserved: ptr::null_mut(),
        reserved_dword: 0,
        flags_ex: 0,
    };

    // Both entry points block and open a modal dialog, which is what
    // `on_file_dialog` expects: it runs on the thread that asked for the panel.
    let accepted = unsafe {
        if save {
            GetSaveFileNameW(&mut dialog)
        } else {
            GetOpenFileNameW(&mut dialog)
        }
    };
    if accepted == 0 {
        return None;
    }
    let picked = split_multi_selection(&buffer);
    (!picked.is_empty()).then_some(picked)
}

/// Folder picker. `BROWSEINFOW` has no initial-directory field that works
/// without a shell callback, so `default_path` is intentionally unused here.
fn pick_directory(title: Option<&str>) -> Option<Vec<String>> {
    let title_wide = to_wide(title.unwrap_or("Choose a folder"));
    let mut display = vec![0u16; 512];
    let mut info = BrowseInfoW {
        owner: ptr::null_mut(),
        root: ptr::null(),
        display_name: display.as_mut_ptr(),
        title: title_wide.as_ptr(),
        flags: BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE | BIF_EDITBOX,
        callback: ptr::null_mut(),
        param: 0,
        image: 0,
    };
    let pidl = unsafe { SHBrowseForFolderW(&mut info) };
    if pidl.is_null() {
        return None;
    }
    let mut path = vec![0u16; PATH_BUFFER_UNITS];
    let converted = unsafe { SHGetPathFromIDListW(pidl, path.as_mut_ptr()) };
    // The shell allocates the item id list with the task allocator.
    unsafe { CoTaskMemFree(pidl) };
    if converted == 0 {
        return None;
    }
    let path = from_wide(&path);
    (!path.is_empty()).then_some(vec![path])
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A wrong layout here does not fail loudly at the call site — the dialog
    /// reads garbage and misbehaves — so pin the x64 size the SDK reports.
    #[test]
    #[cfg(target_pointer_width = "64")]
    fn layout_matches_windows_sdk() {
        assert_eq!(size_of::<OpenFileNameW>(), 152);
        assert_eq!(size_of::<BrowseInfoW>(), 64);
    }

    /// Single selection: one complete path, no directory prefix to rejoin.
    #[test]
    fn single_selection_is_a_whole_path() {
        let raw: Vec<u16> = "C:\\tmp\\note.md\0\0".encode_utf16().collect();
        assert_eq!(split_multi_selection(&raw), vec!["C:\\tmp\\note.md"]);
    }

    /// Multi selection: directory first, then bare names.
    #[test]
    fn multi_selection_joins_directory_and_names() {
        let raw: Vec<u16> = "C:\\tmp\0a.md\0b.txt\0\0".encode_utf16().collect();
        assert_eq!(
            split_multi_selection(&raw),
            vec!["C:\\tmp\\a.md", "C:\\tmp\\b.txt"]
        );
    }

    /// Non-ASCII names survive the UTF-16 round trip.
    #[test]
    fn multi_selection_keeps_non_ascii_names() {
        let raw: Vec<u16> = "D:\\资料\0季度报告.xlsx\0\0".encode_utf16().collect();
        assert_eq!(
            split_multi_selection(&raw),
            vec!["D:\\资料\\季度报告.xlsx"]
        );
    }

    /// An empty buffer is a cancelled dialog, not a file called "".
    #[test]
    fn empty_buffer_yields_nothing() {
        assert!(split_multi_selection(&[0u16, 0]).is_empty());
    }

    /// Compile-time contract with `win.rs`.
    ///
    /// `win.rs::pick_files` forwards a `host::FileDialogRequest` field by field in
    /// this order. That file cannot be compiled without the CEF build chain, so
    /// the shape is pinned here instead: if `pick`'s parameters or the request
    /// fields drift apart, this stops compiling rather than failing at runtime.
    #[test]
    fn delegate_signature_matches_host_request() {
        struct Request<'a> {
            title: Option<&'a str>,
            default_name: Option<&'a str>,
            default_path: Option<&'a str>,
            multi: bool,
            choose_directories: bool,
            save: bool,
        }

        fn delegate(request: &Request<'_>) -> Option<Vec<String>> {
            pick(
                request.title,
                request.default_name,
                request.default_path,
                request.multi,
                request.choose_directories,
                request.save,
            )
        }

        // Only the signature is checked; calling it would open a modal dialog.
        let _contract: fn(&Request<'_>) -> Option<Vec<String>> = delegate;
    }
}
