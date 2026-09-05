#[tauri::command]
pub async fn list_system_fonts() -> Vec<String> {
    list_fonts_impl()
}

#[cfg(target_os = "macos")]
fn list_fonts_impl() -> Vec<String> {
    use objc2::rc::autoreleasepool;
    use objc2::MainThreadMarker;
    use objc2_app_kit::NSFontManager;

    let families = autoreleasepool(|_pool| {
        // SAFETY: availableFontFamilies is a thread-safe read-only operation in practice.
        // MainThreadMarker::new_unchecked is used because Tauri commands run on a thread pool.
        let mtm = unsafe { MainThreadMarker::new_unchecked() };
        let fm = NSFontManager::sharedFontManager(mtm);
        let ns_families = fm.availableFontFamilies();
        let count = ns_families.count();
        let mut result = Vec::with_capacity(count as usize);
        for i in 0..count {
            let name = ns_families.objectAtIndex(i);
            result.push(name.to_string());
        }
        result
    });
    let mut sorted = families;
    sorted.sort_unstable();
    sorted
}

#[cfg(target_os = "windows")]
fn list_fonts_impl() -> Vec<String> {
    let output = std::process::Command::new("powershell")
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "(New-Object System.Drawing.Text.InstalledFontCollection).Families | ForEach-Object { $_.Name }",
        ])
        .output();

    match output {
        Ok(out) => {
            let text = String::from_utf8_lossy(&out.stdout);
            let mut families: Vec<String> = text
                .lines()
                .map(|l| l.trim().to_string())
                .filter(|l| !l.is_empty())
                .collect();
            families.sort_unstable();
            families.dedup();
            families
        }
        Err(_) => vec![],
    }
}

#[cfg(target_os = "linux")]
fn list_fonts_impl() -> Vec<String> {
    let output = std::process::Command::new("fc-list")
        .args(["--format", "%{family}\\n"])
        .output();

    match output {
        Ok(out) => {
            let text = String::from_utf8_lossy(&out.stdout);
            let mut families = std::collections::HashSet::new();
            for line in text.lines() {
                // fc-list can return comma-separated names per line
                for family in line.split(',') {
                    let s = family.trim().to_string();
                    if !s.is_empty() {
                        families.insert(s);
                    }
                }
            }
            let mut sorted: Vec<String> = families.into_iter().collect();
            sorted.sort_unstable();
            sorted
        }
        Err(_) => vec![],
    }
}

#[cfg(not(any(target_os = "macos", target_os = "windows", target_os = "linux")))]
fn list_fonts_impl() -> Vec<String> {
    vec![]
}
