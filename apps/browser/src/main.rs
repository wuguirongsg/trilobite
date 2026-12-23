#[cfg(not(any(target_os = "macos", windows)))]
compile_error!(
    "C0 host supports macOS and Windows; other platforms have no sandbox bootstrap"
);

mod host;
mod chat;
mod input;
mod devtools;
#[cfg(target_os = "macos")]
mod mac;
#[cfg(windows)]
mod win;
#[cfg(windows)]
mod win_dialog;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // macOS maps the framework out of the .app bundle at runtime, and every CEF
    // entry point below needs it loaded first — including the process dispatch,
    // which reaches CEF before `initialize` runs. The loader must outlive `main`:
    // its Drop unloads the framework, which would turn the first `initialize`
    // call into a jump through a null API pointer. Windows binds libcef.dll at
    // link time and needs nothing here.
    #[cfg(target_os = "macos")]
    {
        let loader = cef::library_loader::LibraryLoader::new(&std::env::current_exe()?, false);
        if !loader.load() {
            return Err("CEF framework missing; run the bundled app, not cargo run".into());
        }
        std::mem::forget(loader);
    }
    // CEF relaunches this binary for renderer, GPU and utility processes with
    // `--type=...` switches. Dispatch those first: the switch guard below would
    // otherwise reject every one of them and leave the page without a renderer.
    // macOS never reaches this path, because its subprocesses are the helper
    // bundle rather than the browser executable.
    {
        let args = cef::args::Args::new();
        let result =
            cef::execute_process(Some(args.as_main_args()), None, std::ptr::null_mut());
        if result >= 0 {
            return Ok(());
        }
    }
    // Do not accept Chromium switches (including --no-sandbox / remote debugging).
    // The single scoped exception is TLB_CEF_DEBUG_PORT: an opt-in loopback CDP
    // port. It never re-enables arbitrary switches, and it is how the action
    // injector reaches the page — `Input.*` is the only route that carries
    // keyboard and wheel input with isTrusted:true. Enabling it also publishes the
    // trusted panes on the same loopback endpoint, so the content page has to be
    // split into its own browser process before any of this ships.
    if std::env::args().skip(1).any(|a| !a.starts_with("-psn_")) {
        return Err(
            "C0 accepts no command-line switches; see README for scoped environment settings"
                .into(),
        );
    }
    // The main application passes its UI language so both windows agree; an
    // unset or unknown tag falls back to English inside `i18n`.
    trilobite_cef_c0::i18n::set_locale(&std::env::var("TLB_CEF_LOCALE").unwrap_or_default());
    let root = std::env::var_os("TLB_CEF_DATA_ROOT")
        .ok_or("set TLB_CEF_DATA_ROOT to a dedicated absolute experiment directory")?;
    let profile = trilobite_cef_c0::profile_path(std::path::Path::new(&root))?;
    if profile.is_symlink() {
        return Err("profile must not be a symlink".into());
    }
    std::fs::create_dir_all(&profile)?;
    // POSIX permission bits are Unix-only. On Windows the profile inherits the
    // ACL of the app-data root it lives under, which is already user-scoped.
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&profile, std::fs::Permissions::from_mode(0o700))?;
    }
    let profile = profile.canonicalize()?;
    let port_raw = std::env::var("TLB_CEF_FIXTURE_PORT").ok();
    let fixture_port = trilobite_cef_c0::fixture_port(port_raw.as_deref())?;
    let fixture = trilobite_cef_c0::fixture_url();
    let explicit = std::env::var("TLB_CEF_URL").ok();
    if explicit.as_ref().is_some_and(|url| !trilobite_cef_c0::navigation_allowed(url, &fixture, fixture_port)) {
        return Err("initial URL is not allowed".into());
    }
    let initial = host::configure_session(&profile, explicit.as_deref(), &fixture, fixture_port);
    let debug_port = match std::env::var("TLB_CEF_DEBUG_PORT") {
        Ok(value) if !value.is_empty() => value
            .parse::<i32>()
            .ok()
            .filter(|port| (1024..=65535).contains(port))
            .ok_or("TLB_CEF_DEBUG_PORT must be an integer in 1024..=65535")?,
        _ => 0,
    };
    // Publish it for the injector: 0 means injection is unavailable, which the
    // action path reports instead of silently degrading.
    trilobite_cef_c0::set_debug_port(debug_port.max(0) as u16);

    use cef::*;
    let _ = api_hash(sys::CEF_API_VERSION_LAST, 0);
    // AppKit protocol integration is macOS-only; on Windows the CEF Views
    // window is driven straight from the message loop below.
    #[cfg(target_os = "macos")]
    mac::setup();
    let args = args::Args::new();
    let settings = Settings {
        no_sandbox: 0,
        command_line_args_disabled: 1,
        root_cache_path: CefString::from(profile.to_string_lossy().as_ref()),
        cache_path: CefString::from(profile.to_string_lossy().as_ref()),
        remote_debugging_port: debug_port,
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
    if debug_port == 0 {
        eprintln!("CEF initialized; sandbox requested; private text chat; no generic IPC or debug port");
    } else {
        eprintln!("CEF initialized; sandbox requested; private text chat; EXPERIMENTAL loopback CDP on port {debug_port} (TLB_CEF_DEBUG_PORT)");
    }
    run_message_loop();
    eprintln!("CEF message loop ended");
    chat::shutdown();
    eprintln!("CEF chat reader stopped; beginning framework shutdown");
    shutdown();
    eprintln!("CEF framework shutdown complete");
    Ok(())
}
