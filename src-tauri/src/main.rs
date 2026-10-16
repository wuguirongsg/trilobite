#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    // Unbundled development launches otherwise expose the executable name in Dock.
    #[cfg(target_os = "macos")]
    objc2_foundation::NSProcessInfo::processInfo()
        .setProcessName(&objc2_foundation::NSString::from_str("Trilobite"));
    tlb_tauri::run();
}
