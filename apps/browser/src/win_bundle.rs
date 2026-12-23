//! Windows packaging for the C0 host.
//!
//! Free of `cef` types for the same reason as `win_dialog`: the layout work is
//! plain filesystem code, so it can be compiled and unit-tested without the CEF
//! build chain. macOS assembles its `.app` through `cef::build_util::mac`;
//! Windows has no upstream equivalent, so the folder is assembled here.
//!
//! Windows has no bundle container, so executables and runtime share one folder
//! that can be zipped or copied as a unit.

use std::path::{Path, PathBuf};

/// Where the install folder is written, relative to the crate root.
pub const OUTPUT_DIR: &str = "target/c0-bundle";

/// Executables that make up a C0 host install.
pub const EXECUTABLES: &[&str] = &["trilobite-cef-c0.exe", "trilobite-cef-c0-helper.exe"];

/// A directory containing this file is a CEF runtime root.
const RUNTIME_MARKER: &str = "libcef.dll";

/// Directories the runtime loads at startup; copied recursively.
const RUNTIME_DIRS: &[&str] = &["locales", "resources", "swiftshader"];

/// Extensions that belong to the runtime. A CEF distribution ships headers,
/// import libraries and CMake glue in the same tree; those must not be copied
/// into an install folder.
const RUNTIME_EXTENSIONS: &[&str] = &["dll", "dat", "bin", "pak", "json"];

/// Find the directory that actually holds the runtime files.
///
/// A CEF distribution keeps them either at the root or under `Release/`, and
/// `cef-dll-sys` may hand back either shape. Probe instead of assuming.
pub fn resolve_runtime_root(cef_dir: &Path) -> Option<PathBuf> {
    if cef_dir.join(RUNTIME_MARKER).is_file() {
        return Some(cef_dir.to_path_buf());
    }
    for candidate in ["Release", "release"] {
        let path = cef_dir.join(candidate);
        if path.join(RUNTIME_MARKER).is_file() {
            return Some(path);
        }
    }
    // One level deeper, for layouts that nest a version directory.
    for entry in std::fs::read_dir(cef_dir).ok()?.flatten() {
        let path = entry.path();
        if path.is_dir()
            && let Some(root) = resolve_runtime_root(&path)
        {
            return Some(root);
        }
    }
    None
}

/// Locate the runtime that `cef-dll-sys` unpacked for this build.
///
/// `CEF_PATH` wins when set, matching how the build script itself resolves it;
/// otherwise the build directory is searched for the unpacked distribution.
pub fn locate_runtime(profile_dir: &Path) -> Option<PathBuf> {
    if let Some(configured) = std::env::var_os("CEF_PATH")
        && let Some(root) = resolve_runtime_root(&PathBuf::from(configured))
    {
        return Some(root);
    }
    for build in build_dirs(profile_dir) {
        let Ok(entries) = std::fs::read_dir(&build) else {
            continue;
        };
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_ascii_lowercase();
            if !name.starts_with("cef-dll-sys-") {
                continue;
            }
            let out = entry.path().join("out");
            let Ok(children) = std::fs::read_dir(&out) else {
                continue;
            };
            for child in children.flatten() {
                if let Some(root) = resolve_runtime_root(&child.path()) {
                    return Some(root);
                }
            }
        }
    }
    None
}

/// Directories that can hold build-script output.
///
/// Cargo puts it under `<target>/<profile>/build` by default, but `build.build-dir`
/// may relocate it — this repository's managed builds point it at a sibling
/// `cargo-build` directory, so searching the profile directory alone silently
/// finds nothing even though the runtime was unpacked successfully.
fn build_dirs(profile_dir: &Path) -> Vec<PathBuf> {
    let mut dirs = vec![profile_dir.join("build")];
    if let Some(profile) = profile_dir.file_name()
        && let Some(target_root) = profile_dir.parent()
        && let Some(build_root) = target_root.parent()
    {
        dirs.push(build_root.join("cargo-build").join(profile).join("build"));
    }
    dirs
}

fn copy_file(source: &Path, destination_dir: &Path, copied: &mut Vec<PathBuf>) -> Result<(), String> {
    let name = source
        .file_name()
        .ok_or_else(|| format!("{} has no file name", source.display()))?;
    let target = destination_dir.join(name);
    std::fs::copy(source, &target)
        .map_err(|error| format!("copy {} -> {} failed: {error}", source.display(), target.display()))?;
    copied.push(target);
    Ok(())
}

fn copy_tree(source: &Path, destination: &Path, copied: &mut Vec<PathBuf>) -> Result<(), String> {
    std::fs::create_dir_all(destination)
        .map_err(|error| format!("create {} failed: {error}", destination.display()))?;
    let entries = std::fs::read_dir(source)
        .map_err(|error| format!("read {} failed: {error}", source.display()))?;
    for entry in entries {
        let entry = entry.map_err(|error| format!("read {} failed: {error}", source.display()))?;
        let path = entry.path();
        if path.is_dir() {
            copy_tree(&path, &destination.join(entry.file_name()), copied)?;
        } else {
            copy_file(&path, destination, copied)?;
        }
    }
    Ok(())
}

/// Assemble the install folder: the executables plus the CEF runtime.
///
/// Returns every path written, so callers (and tests) can check the result
/// instead of trusting that the copy happened.
pub fn assemble(output: &Path, executables: &Path, runtime: &Path) -> Result<Vec<PathBuf>, String> {
    std::fs::create_dir_all(output)
        .map_err(|error| format!("create {} failed: {error}", output.display()))?;
    let mut copied = Vec::new();
    for name in EXECUTABLES {
        let source = executables.join(name);
        if !source.is_file() {
            return Err(format!(
                "missing {} — run `cargo build --locked --bins` first",
                source.display()
            ));
        }
        copy_file(&source, output, &mut copied)?;
    }
    let entries = std::fs::read_dir(runtime)
        .map_err(|error| format!("read {} failed: {error}", runtime.display()))?;
    for entry in entries {
        let entry = entry.map_err(|error| format!("read {} failed: {error}", runtime.display()))?;
        let path = entry.path();
        let name = entry.file_name();
        let name_text = name.to_string_lossy();
        if path.is_dir() {
            if RUNTIME_DIRS
                .iter()
                .any(|dir| name_text.eq_ignore_ascii_case(dir))
            {
                copy_tree(&path, &output.join(&name), &mut copied)?;
            }
            continue;
        }
        let extension = path
            .extension()
            .map(|value| value.to_string_lossy().to_ascii_lowercase());
        if extension
            .as_deref()
            .is_some_and(|value| RUNTIME_EXTENSIONS.contains(&value))
        {
            copy_file(&path, output, &mut copied)?;
        }
    }
    Ok(copied)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn build_dirs_cover_a_relocated_build_directory() {
        let profile = std::env::temp_dir()
            .join("baseline")
            .join("cargo-target")
            .join("debug");
        let dirs = build_dirs(&profile);
        assert_eq!(dirs.len(), 2, "默认与重定位的 build 目录都要搜");
        assert!(dirs[0].ends_with(Path::new("cargo-target").join("debug").join("build")));
        assert!(dirs[1].ends_with(Path::new("cargo-build").join("debug").join("build")));
    }

    /// A scratch directory that removes itself when the test ends.
    struct Scratch(PathBuf);

    impl Scratch {
        fn new(label: &str) -> Self {
            let base = std::env::temp_dir().join(format!("c0-bundle-{label}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&base);
            std::fs::create_dir_all(&base).expect("create scratch");
            Self(base)
        }

        fn path(&self) -> &Path {
            &self.0
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn write(path: &Path, contents: &str) {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).expect("create parent");
        }
        std::fs::write(path, contents).expect("write fixture");
    }

    /// `cef-dll-sys` may hand back the distribution root or its `Release/`.
    #[test]
    fn runtime_root_probes_release_subdirectory() {
        let scratch = Scratch::new("root-probe");
        write(&scratch.path().join("Release/libcef.dll"), "x");
        let root = resolve_runtime_root(scratch.path()).expect("runtime root");
        assert_eq!(root, scratch.path().join("Release"));
    }

    /// A tree without the marker is not a runtime; guessing would copy junk.
    #[test]
    fn runtime_root_requires_libcef() {
        let scratch = Scratch::new("root-missing");
        write(&scratch.path().join("readme.txt"), "x");
        assert!(resolve_runtime_root(scratch.path()).is_none());
    }

    /// The install folder gets the executables, runtime binaries and the
    /// directories the runtime loads — and nothing else from the distribution.
    #[test]
    fn assemble_copies_runtime_and_skips_development_files() {
        let scratch = Scratch::new("assemble");
        let executables = scratch.path().join("debug");
        let runtime = scratch.path().join("runtime");
        let output = scratch.path().join("out");

        write(&executables.join("trilobite-cef-c0.exe"), "exe");
        write(&executables.join("trilobite-cef-c0-helper.exe"), "helper");
        write(&executables.join("unrelated.txt"), "skip me");

        write(&runtime.join("libcef.dll"), "dll");
        write(&runtime.join("icudtl.dat"), "dat");
        write(&runtime.join("cef.pak"), "pak");
        write(&runtime.join("cef_sandbox.lib"), "import library");
        write(&runtime.join("CMakeLists.txt"), "build glue");
        write(&runtime.join("locales/en-US.pak"), "locale");
        write(&runtime.join("locales/zh-CN.pak"), "locale");
        write(&runtime.join("include/cef_app.h"), "header");

        let copied = assemble(&output, &executables, &runtime).expect("assemble");

        assert!(output.join("trilobite-cef-c0.exe").is_file());
        assert!(output.join("trilobite-cef-c0-helper.exe").is_file());
        assert!(output.join("libcef.dll").is_file());
        assert!(output.join("icudtl.dat").is_file());
        assert!(output.join("cef.pak").is_file());
        assert!(output.join("locales/en-US.pak").is_file());
        assert!(output.join("locales/zh-CN.pak").is_file());

        // Development files must not leak into an install folder.
        assert!(!output.join("cef_sandbox.lib").exists());
        assert!(!output.join("CMakeLists.txt").exists());
        assert!(!output.join("include").exists());
        assert!(!output.join("unrelated.txt").exists());

        // The report has to match what is actually on disk: two executables,
        // three runtime files and two locale packs.
        assert_eq!(copied.len(), 7);
        for path in copied {
            assert!(path.is_file(), "reported a file that is missing: {}", path.display());
        }
    }

    /// A missing executable is a build-order mistake, and the message has to say so.
    #[test]
    fn assemble_reports_missing_executable() {
        let scratch = Scratch::new("assemble-missing");
        let runtime = scratch.path().join("runtime");
        write(&runtime.join("libcef.dll"), "dll");
        let error = assemble(&scratch.path().join("out"), &scratch.path().join("debug"), &runtime)
            .expect_err("missing executable must fail");
        assert!(error.contains("cargo build"), "unhelpful error: {error}");
    }
}
