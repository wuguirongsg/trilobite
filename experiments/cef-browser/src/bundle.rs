#[cfg(windows)]
mod win_bundle;

/// Where `cargo build` actually put the executables. `CARGO_TARGET_DIR` (set by
/// CI, harnesses and shared build caches) overrides the crate-local `target/`;
/// ignoring it silently packages a stale browser, so resolve it the same way
/// cargo does before falling back to `<manifest>/target`.
#[cfg(any(target_os = "macos", windows))]
fn profile_dir() -> std::path::PathBuf {
    let manifest = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    match std::env::var_os("CARGO_TARGET_DIR") {
        Some(dir) if !dir.is_empty() => {
            let dir = std::path::PathBuf::from(dir);
            let base = if dir.is_absolute() { dir } else { manifest.join(dir) };
            base.join("debug")
        }
        _ => manifest.join("target/debug"),
    }
}

#[cfg(target_os = "macos")]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    // The bundle must stay under the crate so the main app's helper discovery
    // (`experiments/cef-browser/target/c0-bundle/...`) keeps working.
    let output = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("target/c0-bundle");
    let info = cef::build_util::mac::BundleInfo::new(
        "Tbrowser",
        "com.trilobite.cef-feasibility",
        "Tbrowser",
        "English",
        semver::Version::new(0, 0, 1),
    );
    let target = profile_dir();
    for name in ["trilobite-cef-c0", "trilobite-cef-c0-helper"] {
        if !target.join(name).is_file() {
            return Err(format!(
                "missing {} in {} — run `cargo build --locked --bins` first (CARGO_TARGET_DIR is honored)",
                name,
                target.display()
            )
            .into());
        }
    }
    eprintln!("bundling from {}", target.display());
    // Build separately with --locked; avoid the upstream bundler's unlocked nested build.
    let app = cef::build_util::mac::bundle(
        &output,
        &target,
        "trilobite-cef-c0",
        "trilobite-cef-c0-helper",
        None,
        info,
    )?;
    let resources = app.join("Contents/Resources");
    std::fs::create_dir_all(&resources)?;
    std::fs::copy(
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("assets/Tbrowser.icns"),
        resources.join("Tbrowser.icns"),
    )?;
    let main_plist = app.join("Contents/Info.plist");
    let mut value = plist::Value::from_file(&main_plist)?;
    value.as_dictionary_mut().ok_or("invalid app plist")?.insert(
        "CFBundleIconFile".into(),
        plist::Value::String("Tbrowser.icns".into()),
    );
    value.to_file_xml(main_plist)?;
    for helper in std::fs::read_dir(app.join("Contents/Frameworks"))? {
        let helper = helper?.path();
        if helper.extension().is_some_and(|e| e == "app") {
            let name = helper.file_stem().unwrap().to_string_lossy();
            let suffix: String = name
                .chars()
                .map(|c| {
                    if c.is_ascii_alphanumeric() {
                        c.to_ascii_lowercase()
                    } else {
                        '-'
                    }
                })
                .collect();
            let path = helper.join("Contents/Info.plist");
            let mut value = plist::Value::from_file(&path)?;
            value
                .as_dictionary_mut()
                .ok_or("invalid helper plist")?
                .insert(
                    "CFBundleIdentifier".into(),
                    plist::Value::String(format!("com.trilobite.cef-feasibility.helper.{suffix}")),
                );
            value.to_file_xml(path)?;
        }
    }
    // `bundle()` creates a development signature. Re-sign after giving helpers
    // distinct bundle identifiers, otherwise macOS rejects the modified bundle.
    let status = std::process::Command::new("codesign")
        .args(["--force", "--deep", "--sign", "-"])
        .arg(&app)
        .status()?;
    if !status.success() {
        return Err("ad-hoc codesign failed for C0 development bundle".into());
    }
    println!("{}", app.display());
    Ok(())
}

/// Assemble the Windows install folder.
///
/// Windows has no bundle container, so the executables and the CEF runtime share
/// one directory that can be zipped or copied as a unit. The work itself lives in
/// `win_bundle` so it can be tested without the CEF build chain.
#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let output = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join(win_bundle::OUTPUT_DIR);
    let target = profile_dir();
    let runtime = win_bundle::locate_runtime(&target).ok_or_else(|| {
        format!(
            "CEF runtime not found under {} — build once with the cef crate (or set CEF_PATH) so libcef.dll is unpacked",
            target.display()
        )
    })?;
    eprintln!(
        "bundling from {} (runtime {})",
        target.display(),
        runtime.display()
    );
    let copied = win_bundle::assemble(&output, &target, &runtime)?;
    println!("{}", output.display());
    eprintln!("copied {} file(s)", copied.len());
    Ok(())
}

#[cfg(not(any(target_os = "macos", windows)))]
fn main() {
    panic!("C0 bundling supports macOS and Windows only");
}
