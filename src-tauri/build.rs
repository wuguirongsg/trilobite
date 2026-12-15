fn main() {
    #[cfg(target_os = "macos")]
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos") {
        println!("cargo:rerun-if-changed=src/observation.m");
        cc::Build::new()
            .file("src/observation.m")
            .flag("-fobjc-arc")
            .flag("-fblocks")
            .compile("tlb_observation");
        for framework in ["CoreImage", "CoreMedia", "CoreVideo", "AVFoundation", "AppKit"] {
            println!("cargo:rustc-link-lib=framework={framework}");
        }
        println!("cargo:rustc-link-arg=-Wl,-weak_framework,ScreenCaptureKit");
    }
    println!("cargo:rerun-if-env-changed=TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64");
    println!("cargo:rerun-if-env-changed=TLB_RUNTIME_MANIFEST_URL");
    let dev_key_file = std::path::Path::new(".runtime-manifest-dev.env");
    println!("cargo:rerun-if-changed={}", dev_key_file.display());
    let profile = std::env::var("PROFILE").unwrap_or_default();
    let source_runtime = std::env::var_os("CARGO_FEATURE_SOURCE_RUNTIME").is_some();
    let configured_key = std::env::var("TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64")
        .ok()
        .filter(|value| !value.trim().is_empty())
        .or_else(|| {
            (profile != "release")
                .then(|| read_development_public_key(dev_key_file))
                .flatten()
        });
    match configured_key {
        Some(public_key) => {
            println!("cargo:rustc-env=TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64={public_key}");
        }
        _ if profile == "release" && !source_runtime => panic!(
            "release 构建必须设置 TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64；否则应用无法验证按需下载制品"
        ),
        _ => {}
    }
    let configured_manifest_url = std::env::var("TLB_RUNTIME_MANIFEST_URL")
        .ok()
        .filter(|value| !value.trim().is_empty());
    match configured_manifest_url {
        Some(manifest_url) => {
            println!("cargo:rustc-env=TLB_RUNTIME_MANIFEST_URL={manifest_url}");
        }
        _ if profile == "release" && !source_runtime => panic!(
            "release 构建必须设置 TLB_RUNTIME_MANIFEST_URL；否则应用无法获取按需下载制品清单"
        ),
        _ => {}
    }
    tauri_build::build()
}

fn read_development_public_key(path: &std::path::Path) -> Option<String> {
    let contents = std::fs::read_to_string(path).ok()?;
    contents.lines().find_map(|line| {
        line.strip_prefix("TLB_RUNTIME_MANIFEST_PUBLIC_KEY_B64=")
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .map(ToOwned::to_owned)
    })
}
