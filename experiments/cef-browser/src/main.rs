#[cfg(not(target_os = "macos"))]
compile_error!(
    "C0 host is macOS-only; Windows sandbox bootstrap remains a separate feasibility gate"
);

mod host;
mod chat;
#[cfg(target_os = "macos")]
mod mac;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // Do not accept Chromium switches (including --no-sandbox / remote debugging).
    if std::env::args().skip(1).any(|a| !a.starts_with("-psn_")) {
        return Err(
            "C0 accepts no command-line switches; see README for scoped environment settings"
                .into(),
        );
    }
    let root = std::env::var_os("TLB_CEF_DATA_ROOT")
        .ok_or("set TLB_CEF_DATA_ROOT to a dedicated absolute experiment directory")?;
    let profile = trilobite_cef_c0::profile_path(std::path::Path::new(&root))?;
    if profile.is_symlink() {
        return Err("profile must not be a symlink".into());
    }
    std::fs::create_dir_all(&profile)?;
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&profile, std::fs::Permissions::from_mode(0o700))?;
    let profile = profile.canonicalize()?;
    let port_raw = std::env::var("TLB_CEF_FIXTURE_PORT").ok();
    let fixture_port = trilobite_cef_c0::fixture_port(port_raw.as_deref())?;
    let fixture = trilobite_cef_c0::fixture_url();
    let initial = std::env::var("TLB_CEF_URL").unwrap_or_else(|_| fixture.clone());
    if !trilobite_cef_c0::navigation_allowed(&initial, &fixture, fixture_port) {
        return Err("initial URL is not allowed".into());
    }

    use cef::*;
    let loader = library_loader::LibraryLoader::new(&std::env::current_exe()?, false);
    if !loader.load() {
        return Err("CEF framework missing; run the bundled app, not cargo run".into());
    }
    let _ = api_hash(sys::CEF_API_VERSION_LAST, 0);
    mac::setup();
    let args = args::Args::new();
    let result = execute_process(Some(args.as_main_args()), None, std::ptr::null_mut());
    if result >= 0 {
        return Ok(());
    }
    let settings = Settings {
        no_sandbox: 0,
        command_line_args_disabled: 1,
        root_cache_path: CefString::from(profile.to_string_lossy().as_ref()),
        cache_path: CefString::from(profile.to_string_lossy().as_ref()),
        ..Default::default()
    };
    let mut app = host::ProbeApp::new(initial, fixture, fixture_port);
    if initialize(
        Some(args.as_main_args()),
        Some(&settings),
        Some(&mut app),
        std::ptr::null_mut(),
    ) != 1
    {
        return Err("CEF initialize failed (sandbox was not disabled)".into());
    }
    chat::start();
    eprintln!("CEF initialized; sandbox requested; private text chat; no generic IPC or debug port");
    run_message_loop();
    eprintln!("CEF message loop ended");
    chat::shutdown();
    eprintln!("CEF chat reader stopped; beginning framework shutdown");
    shutdown();
    eprintln!("CEF framework shutdown complete");
    Ok(())
}
