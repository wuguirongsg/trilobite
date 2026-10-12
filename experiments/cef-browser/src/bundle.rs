#[cfg(target_os = "macos")]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let output = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("target/c0-bundle");
    let info = cef::build_util::mac::BundleInfo::new(
        "trilobite-cef-c0",
        "com.trilobite.cef-feasibility",
        "Trilobite CEF C0 (experimental)",
        "English",
        semver::Version::new(0, 0, 1),
    );
    let target = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("target/debug");
    // Build separately with --locked; avoid the upstream bundler's unlocked nested build.
    let app = cef::build_util::mac::bundle(
        &output,
        &target,
        "trilobite-cef-c0",
        "trilobite-cef-c0-helper",
        None,
        info,
    )?;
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

#[cfg(not(target_os = "macos"))]
fn main() {
    panic!("C0 bundling is currently macOS-only");
}
