//! Download destination policy.
//!
//! Kept out of the browser callback so the rules are testable without starting
//! CEF: a page names a file, the host decides whether a link may save at all and
//! which path is still free.

use std::path::{Path, PathBuf};

/// Schemes a user click may save. Everything else — `file:`, `chrome:`, custom
/// handlers — stays refused.
pub fn downloadable(url: &str) -> bool {
    let url = url.trim().to_ascii_lowercase();
    ["http://", "https://", "blob:", "data:"].iter().any(|prefix| url.starts_with(prefix))
}

/// A page-chosen name is data, not a path: flatten it to one file name.
pub fn safe_file_name(name: &str) -> String {
    let flattened: String = name
        .chars()
        .filter(|c| !c.is_control() && *c != '/' && *c != '\\' && *c != ':')
        .collect();
    let trimmed = flattened.trim().trim_start_matches('.').trim();
    let bounded: String = trimmed.chars().take(120).collect();
    if bounded.is_empty() { "download".to_string() } else { bounded }
}

/// A target inside `dir` that never overwrites: `name.ext`, `name (1).ext`, ...
pub fn unique_path(dir: &Path, name: &str) -> PathBuf {
    let direct = dir.join(name);
    if !direct.exists() {
        return direct;
    }
    let path = Path::new(name);
    let stem = path
        .file_stem()
        .map(|stem| stem.to_string_lossy().to_string())
        .filter(|stem| !stem.is_empty())
        .unwrap_or_else(|| "download".to_string());
    let extension = path
        .extension()
        .map(|extension| format!(".{}", extension.to_string_lossy()))
        .unwrap_or_default();
    for index in 1..1000 {
        let candidate = dir.join(format!("{stem} ({index}){extension}"));
        if !candidate.exists() {
            return candidate;
        }
    }
    dir.join(format!("{stem}-{}{extension}", std::process::id()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_web_and_generated_payloads_may_download() {
        assert!(downloadable("https://example.com/a.pdf"));
        assert!(downloadable("HTTP://example.com/a.pdf"));
        assert!(downloadable("blob:https://example.com/1234"));
        assert!(downloadable("data:text/plain,hello"));
        assert!(!downloadable("file:///etc/passwd"));
        assert!(!downloadable("chrome://settings"));
        assert!(!downloadable(""));
    }

    #[test]
    fn page_names_cannot_escape_the_target_directory() {
        assert_eq!(safe_file_name("../../etc/passwd"), "etcpasswd");
        assert_eq!(safe_file_name("dir/file.txt"), "dirfile.txt");
        assert_eq!(safe_file_name(".."), "download");
        assert_eq!(safe_file_name("   "), "download");
        assert_eq!(safe_file_name(".hidden"), "hidden");
        assert_eq!(safe_file_name("a\u{0}b\n"), "ab");
        assert!(safe_file_name(&"x".repeat(300)).chars().count() <= 120);
    }

    #[test]
    fn existing_files_are_not_overwritten() {
        let dir = std::env::temp_dir().join(format!("tbrowser-downloads-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let first = unique_path(&dir, "report.csv");
        assert_eq!(first.file_name().unwrap(), "report.csv");
        std::fs::write(&first, b"x").unwrap();
        let second = unique_path(&dir, "report.csv");
        assert_eq!(second.file_name().unwrap(), "report (1).csv");
        std::fs::write(&second, b"x").unwrap();
        let third = unique_path(&dir, "report.csv");
        assert_eq!(third.file_name().unwrap(), "report (2).csv");
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
