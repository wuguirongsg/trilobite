//! Configuration only: testable without downloading or initializing CEF.
use base64::{Engine, engine::general_purpose::STANDARD};
use std::path::{Path, PathBuf};
use url::{Host, Url};

pub fn fixture_url() -> String {
    let html = include_str!("../../../src-tauri/fixtures/browser-manual.html");
    format!("data:text/html;base64,{}", STANDARD.encode(html))
}

pub fn profile_path(root: &Path) -> Result<PathBuf, &'static str> {
    if !root.is_absolute() || root.parent().is_none() {
        return Err("TLB_CEF_DATA_ROOT must be an absolute, dedicated experiment directory");
    }
    if root
        .components()
        .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err("data root must not contain parent traversal");
    }
    Ok(root.join("cef-c0-profile"))
}

/// Top-level navigation gate, NOT a subresource/DNS network sandbox.
pub fn navigation_allowed(raw: &str, fixture: &str, fixture_port: Option<u16>) -> bool {
    if raw == fixture {
        return true;
    }
    let Ok(url) = Url::parse(raw) else {
        return false;
    };
    if !matches!(url.scheme(), "http" | "https")
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return false;
    }
    match url.host() {
        Some(Host::Domain(name)) => {
            !matches!(
                name.trim_end_matches('.'),
                "localhost" | "localhost.localdomain"
            ) && !name.trim_end_matches('.').ends_with(".localhost")
                && !name.trim_end_matches('.').ends_with(".local")
        }
        Some(Host::Ipv4(ip)) => {
            if ip.is_loopback() {
                return fixture_port.is_some_and(|p| {
                    p != 0
                        && url.scheme() == "http"
                        && ip.to_string() == "127.0.0.1"
                        && url.port() == Some(p)
                });
            }
            !ip.is_private()
                && !ip.is_link_local()
                && !ip.is_unspecified()
                && !ip.is_broadcast()
                && !ip.is_multicast()
                && ip.octets()[0] != 0
                && ip.octets()[0] < 240
                && !(ip.octets()[0] == 100 && (64..=127).contains(&ip.octets()[1]))
        }
        Some(Host::Ipv6(ip)) => {
            !ip.is_loopback()
                && !ip.is_unspecified()
                && !ip.is_multicast()
                && ip.to_ipv4_mapped().is_none()
                && (ip.segments()[0] & 0xfe00) != 0xfc00
                && (ip.segments()[0] & 0xffc0) != 0xfe80
        }
        None => false,
    }
}

pub fn fixture_port(raw: Option<&str>) -> Result<Option<u16>, &'static str> {
    raw.map(|s| {
        s.parse::<u16>()
            .ok()
            .filter(|p| *p != 0)
            .ok_or("invalid TLB_CEF_FIXTURE_PORT")
    })
    .transpose()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn profile_is_absolute_and_separate() {
        assert!(profile_path(Path::new("relative")).is_err());
        assert!(profile_path(Path::new("/")).is_err());
        assert!(profile_path(Path::new("/tmp/x/../y")).is_err());
        assert_eq!(
            profile_path(Path::new("/tmp/c0")).unwrap(),
            PathBuf::from("/tmp/c0/cef-c0-profile")
        );
    }
    #[test]
    fn only_exact_fixture_or_public_web_navigation() {
        let fixture = fixture_url();
        assert!(navigation_allowed(&fixture, &fixture, None));
        for raw in [
            "https://example.com/",
            "https://www.baidu.com/",
            "http://example.com/",
        ] {
            assert!(navigation_allowed(raw, &fixture, None), "{raw}");
        }
        for raw in [
            "file:///etc/passwd",
            "data:text/html,test",
            "javascript:alert(1)",
            "chrome://settings",
            "https://user:pass@example.com",
            "http://localhost",
            "http://localhost./",
            "http://a.local",
            "http://127.1/",
            "http://10.0.0.1/",
            "http://169.254.169.254/",
            "http://100.64.0.1/",
            "http://[::1]/",
            "http://[::ffff:127.0.0.1]/",
            "http://[fc00::1]/",
        ] {
            assert!(!navigation_allowed(raw, &fixture, None), "{raw}");
        }
    }
    #[test]
    fn loopback_exception_is_explicit_and_exact() {
        let fixture = fixture_url();
        assert!(!navigation_allowed(
            "http://127.0.0.1:49152/manual.html",
            &fixture,
            None
        ));
        assert!(navigation_allowed(
            "http://127.0.0.1:49152/manual.html",
            &fixture,
            Some(49152)
        ));
        for raw in [
            "http://127.0.0.1:49153/",
            "https://127.0.0.1:49152/",
            "http://127.0.0.2:49152/",
        ] {
            assert!(!navigation_allowed(raw, &fixture, Some(49152)));
        }
        assert!(fixture_port(Some("0")).is_err());
        assert!(fixture_port(Some("invalid")).is_err());
        assert_eq!(fixture_port(None).unwrap(), None);
    }
}
