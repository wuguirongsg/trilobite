//! Configuration only: testable without downloading or initializing CEF.
use base64::{Engine, engine::general_purpose::STANDARD};
use std::path::{Path, PathBuf};
use url::{Host, Url};

pub fn fixture_url() -> String {
    let html = include_str!("../../../src-tauri/fixtures/browser-manual.html");
    format!("data:text/html;base64,{}", STANDARD.encode(html))
}

pub fn trusted_pane_url() -> String {
    const HTML: &str = include_str!("../assets/workspace.html");
    format!(
        "data:text/html;charset=utf-8;base64,{}",
        STANDARD.encode(HTML)
    )
}

pub fn trusted_navigation_allowed(raw: &str, trusted: &str) -> bool {
    raw == trusted
}

pub fn toolbar_url() -> String {
    format!("data:text/html;charset=utf-8;base64,{}", STANDARD.encode(include_str!("../assets/toolbar.html")))
}

#[derive(Clone, Debug, PartialEq)]
pub enum ToolbarCommand { Back, Forward, Reload, Open(String) }

#[derive(Clone, Debug, PartialEq)]
pub enum ChatCommand { Send { text:String, attach:bool }, Stop, Privacy }

#[derive(Clone,Debug,PartialEq)]
pub struct SnapshotKey { pub id:String, pub epoch:u64, pub url:String, pub frame:String }
pub fn snapshot_current(pending:&SnapshotKey,current:&SnapshotKey,privacy:bool)->bool {
    !privacy && pending==current
}

pub fn chat_command(raw:&str,source:&str,main:bool,gesture:bool,redirect:bool,method:&str)->Option<ChatCommand> {
    if source!=trusted_pane_url() || !main || !gesture || redirect || method!="GET" || raw.len()>96000 {return None}
    let url=Url::parse(raw).ok()?;
    if url.scheme()!="https" || url.host_str()!=Some("trilobite-chat.invalid") || url.port().is_some()
        || !url.username().is_empty() || url.password().is_some() || url.fragment().is_some(){return None}
    let pairs:Vec<_>=url.query_pairs().collect();
    match (url.path(),pairs.as_slice()) {
        ("/stop",[])=>Some(ChatCommand::Stop),
        ("/privacy",[])=>Some(ChatCommand::Privacy),
        ("/send",[(key,text)]) if key=="message" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Send{text:text.trim().into(),attach:false}),
        ("/send",[(key,text),(attach,on)]) if key=="message" && attach=="attach" && on=="on" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Send{text:text.trim().into(),attach:true}),
        _=>None,
    }
}

/// Renderer output is untrusted data, never a new tool/host command.
pub fn validate_snapshot(raw:&str)->Option<serde_json::Value> {
    if raw.len()>64000{return None}
    let mut page:serde_json::Value=serde_json::from_str(raw).ok()?;
    if page.get("blocked")?.as_bool()? {return None}
    let text=page.get("text")?.as_str()?;
    if text.is_empty() || text.len()>48000 || page.get("title")?.as_str()?.len()>800{return None}
    let raw_url=page.get("url")?.as_str()?;
    if raw_url.len()>8192{return None}
    let url=if raw_url=="本地测试页"{raw_url.to_string()} else {
        let mut url=Url::parse(raw_url).ok()?;
        if !matches!(url.scheme(),"http"|"https"){return None}
        url.set_query(None);url.set_fragment(None);url.set_username("").ok()?;url.set_password(None).ok()?;
        url.to_string()
    };
    page["url"]=url.into();
    Some(page)
}

/// Only a gesture in the exact fixed toolbar main document can issue these
/// bounded manual-navigation intents. These URLs are canceled before networking.
pub fn toolbar_command(raw: &str, source: &str, main: bool, gesture: bool, redirect: bool, method: &str) -> Option<ToolbarCommand> {
    if source != toolbar_url() || !main || !gesture || redirect || method != "GET" || raw.len() > 32768 { return None; }
    let url = Url::parse(raw).ok()?;
    if url.scheme() != "https" || url.host_str() != Some("trilobite-chrome.invalid")
        || url.port().is_some() || !url.username().is_empty() || url.password().is_some() || url.fragment().is_some() { return None; }
    let pairs: Vec<_> = url.query_pairs().collect();
    match (url.path(), pairs.as_slice()) {
        ("/back", []) => Some(ToolbarCommand::Back),
        ("/forward", []) => Some(ToolbarCommand::Forward),
        ("/reload", []) => Some(ToolbarCommand::Reload),
        ("/open", [(key, value)]) if key == "url" && value.len() <= 8192 => address_to_url(value).map(ToolbarCommand::Open),
        _ => None,
    }
}

/// Base64 is a safe JS string alphabet, including for hostile URL quotes/markup.
/// Host updates only its own fixed toolbar, never the external renderer.
pub fn toolbar_sync_script(address: &str, back: bool, forward: bool) -> String {
    let encoded = STANDARD.encode(address.as_bytes());
    format!("{{const e=document.getElementById('address');if(e&&document.activeElement!==e)e.value=new TextDecoder().decode(Uint8Array.from(atob('{encoded}'),c=>c.charCodeAt(0)));document.getElementById('back').disabled={};document.getElementById('forward').disabled={};}}", !back, !forward)
}
/// Normalize a user-typed address into a loadable URL for the C1 toolbar.
/// This only rewrites the scheme; the top-level navigation gate still applies
/// afterwards, so a blocked scheme cannot be smuggled through here.
pub fn address_to_url(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    if trimmed.contains("://") || trimmed.starts_with("about:") || trimmed.starts_with("data:") {
        return Some(trimmed.to_string());
    }
    Some(format!("https://{trimmed}"))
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
                "localhost" | "localhost.localdomain" | "trilobite-chrome.invalid" | "trilobite-chat.invalid"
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

/// A user-opened HTTP(S) link in the external view can replace that view, but
/// must never create a popup or let the trusted pane drive external navigation.
pub fn popup_link_allowed(
    raw: &str,
    user_gesture: bool,
    external_view: bool,
    fixture_port: Option<u16>,
) -> bool {
    external_view
        && user_gesture
        && Url::parse(raw).is_ok_and(|url| matches!(url.scheme(), "http" | "https"))
        && navigation_allowed(raw, "", fixture_port)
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
    fn toolbar_intents_require_fixed_main_document_and_gesture() {
        let local = toolbar_url();
        let raw = "https://trilobite-chrome.invalid/reload?";
        assert_eq!(toolbar_command(raw, &local, true, true, false, "GET"), Some(ToolbarCommand::Reload));
        for source in ["https://example.com/", &trusted_pane_url(), "data:text/html,fake"] {
            assert!(toolbar_command(raw, source, true, true, false, "GET").is_none());
        }
        assert!(toolbar_command(raw, &local, false, true, false, "GET").is_none());
        assert!(toolbar_command(raw, &local, true, false, false, "GET").is_none());
        assert!(toolbar_command(raw, &local, true, true, true, "GET").is_none());
        assert!(toolbar_command(raw, &local, true, true, false, "POST").is_none());
    }

    #[test]
    fn toolbar_intents_have_exact_small_allowlist() {
        let local = toolbar_url();
        let command = |raw| toolbar_command(raw, &local, true, true, false, "GET");
        assert_eq!(command("https://trilobite-chrome.invalid/back?"), Some(ToolbarCommand::Back));
        assert_eq!(command("https://trilobite-chrome.invalid/forward"), Some(ToolbarCommand::Forward));
        assert_eq!(command("https://trilobite-chrome.invalid/open?url=example.com"), Some(ToolbarCommand::Open("https://example.com".into())));
        for raw in ["https://evil.invalid/back", "https://trilobite-chrome.invalid:9443/back", "http://trilobite-chrome.invalid/back", "https://trilobite-chrome.invalid/back?url=x", "https://trilobite-chrome.invalid/exec", "https://trilobite-chrome.invalid/back#x", "https://trilobite-chrome.invalid/open?url=x&url=y", "https://trilobite-chrome.invalid/open?unknown=x"] {
            assert!(command(raw).is_none(), "{raw}");
        }
        // The reserved command origin is not a valid external-view destination.
        assert!(!navigation_allowed("https://trilobite-chrome.invalid/back", "", None));
        assert!(!popup_link_allowed("https://trilobite-chrome.invalid/back", true, true, None));
    }

    #[test]
    fn toolbar_has_no_page_scripts_or_remote_assets_and_sync_escapes_urls() {
        let html = include_str!("../assets/toolbar.html");
        for forbidden in ["<script", "<iframe", "onclick=", "Zero-Leakage", "TLS 1.3"] { assert!(!html.contains(forbidden)); }
        assert!(html.contains("script-src 'none'"));
        assert!(html.contains("connect-src 'none'"));
        assert!(html.contains(":hover:not(:disabled)"));
        assert!(html.contains("border-radius:8px"));
        let malicious = "https://example.com/';alert(1)//<script>中文";
        let script = toolbar_sync_script(malicious, false, true);
        assert!(!script.contains(malicious));
        assert!(script.contains(&STANDARD.encode(malicious)));
        assert!(script.contains("disabled=true"));
        assert!(script.contains("disabled=false"));
    }
    #[test]
    fn popup_links_require_external_view_and_user_gesture() {
        for url in ["https://news.baidu.com/", "http://example.com/"] {
            assert!(popup_link_allowed(url, true, true, None));
            assert!(!popup_link_allowed(url, false, true, None));
            assert!(!popup_link_allowed(url, true, false, None));
            assert!(!popup_link_allowed(url, false, false, None));
        }
    }

    #[test]
    fn popup_links_keep_the_navigation_gate_and_reject_blank_targets() {
        for url in [
            "", "about:blank", "javascript:alert(1)", "data:text/html,test",
            "file:///etc/passwd", "chrome://settings", "https://user:pass@example.com/",
            "http://localhost/", "http://10.0.0.1/", "http://127.0.0.1:49152/",
            "http://[::1]/", "http://169.254.169.254/",
        ] {
            assert!(!popup_link_allowed(url, true, true, None), "{url}");
        }
        assert!(!popup_link_allowed(&fixture_url(), true, true, None));
        assert!(!popup_link_allowed(&trusted_pane_url(), true, true, None));
        assert!(popup_link_allowed("http://127.0.0.1:49152/manual.html", true, true, Some(49152)));
        assert!(!popup_link_allowed("http://127.0.0.1:49153/manual.html", true, true, Some(49152)));
    }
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
    #[test]
    fn trusted_pane_is_fixed_and_has_no_network_or_script_surface() {
        let trusted = trusted_pane_url();
        assert!(trusted_navigation_allowed(&trusted, &trusted));
        assert!(!trusted_navigation_allowed(
            "https://example.com/",
            &trusted
        ));
        let html = String::from_utf8(STANDARD.decode(trusted.split(',').nth(1).unwrap()).unwrap())
            .unwrap();
        assert!(html.contains("default-src 'none'"));
        assert!(!html.contains("<script"));
        assert!(!html.contains("<iframe"));
        assert!(html.contains("connect-src 'none'"));
        assert!(html.contains("script-src 'none'"));
        assert!(html.contains("form-action https://trilobite-chat.invalid"));
        assert!(!navigation_allowed("https://trilobite-chat.invalid/send", "", None));
    }
    #[test]
    fn conversation_starts_disconnected_and_process_is_collapsed() {
        let html = include_str!("../assets/workspace.html");
        assert!(html.contains("正在连接主应用"));
        assert!(html.contains("网页操作仍由你完成"));
        assert!(html.contains("name=\"message\" disabled"));
        assert!(html.contains("<details>"));
        assert!(!html.contains("<details open"));
        assert!(html.contains("id=\"send\" disabled"));
        assert!(html.contains("id=\"stop\" disabled"));
        let sync=include_str!("../assets/chat-sync.js");
        assert!(sync.contains(".textContent="));
        assert!(!sync.contains("innerHTML"));
        for claim in ["Zero-Leakage", "C0 GRADE", "TLS 1.3", "Protobuf", "animate-pulse"] {
            assert!(!html.contains(claim), "unexpected claim: {claim}");
        }
    }
    #[test]
    fn chat_intents_require_exact_trusted_user_main_frame() {
        let source=trusted_pane_url();
        let raw="https://trilobite-chat.invalid/send?message=%E4%BD%A0%E5%A5%BD&attach=on";
        assert_eq!(chat_command(raw,&source,true,true,false,"GET"),Some(ChatCommand::Send{text:"你好".into(),attach:true}));
        for other in [toolbar_url(),fixture_url(),"https://example.com".into()] {
            assert!(chat_command(raw,&other,true,true,false,"GET").is_none());
        }
        for (main,gesture,redirect,method) in [(false,true,false,"GET"),(true,false,false,"GET"),(true,true,true,"GET"),(true,true,false,"POST")] {
            assert!(chat_command(raw,&source,main,gesture,redirect,method).is_none());
        }
        for raw in ["https://trilobite-chat.invalid/send?message=a&message=b","https://trilobite-chat.invalid/send?message=a&tools=x","https://trilobite-chat.invalid/privacy?x=y","https://trilobite-chat.invalid/send?message=","https://trilobite-chat.invalid/exec","http://trilobite-chat.invalid/stop","https://trilobite-chat.invalid:1234/stop"] {
            assert!(chat_command(raw,&source,true,true,false,"GET").is_none(),"{raw}");
        }
    }
    #[test]
    fn snapshot_is_bounded_and_url_secrets_are_removed() {
        let raw=serde_json::json!({"blocked":false,"url":"https://user:secret@example.com/path?token=secret#private","title":"测试","text":"内容","truncated":false});
        let page=validate_snapshot(&raw.to_string()).unwrap();
        assert_eq!(page["url"],"https://example.com/path");
        assert!(validate_snapshot("{\"blocked\":true}").is_none());
        assert!(validate_snapshot(&serde_json::json!({"blocked":false,"url":"file:///secret","title":"t","text":"x"}).to_string()).is_none());
        assert!(validate_snapshot(&serde_json::json!({"blocked":false,"url":"https://example.com","title":"t","text":"x".repeat(48001)}).to_string()).is_none());
    }
    #[test]
    fn snapshot_gate_rejects_privacy_navigation_wrong_frame_and_expired_id() {
        let key=SnapshotKey{id:"1".into(),epoch:2,url:"https://example.com/".into(),frame:"main".into()};
        assert!(snapshot_current(&key,&key,false));
        assert!(!snapshot_current(&key,&key,true));
        let mut stale=key.clone();stale.id="old".into();assert!(!snapshot_current(&stale,&key,false));
        stale=key.clone();stale.epoch=1;assert!(!snapshot_current(&stale,&key,false));
        stale=key.clone();stale.url="https://example.org/".into();assert!(!snapshot_current(&stale,&key,false));
        stale=key.clone();stale.frame="iframe".into();assert!(!snapshot_current(&stale,&key,false));
    }
    #[test]
    fn address_is_normalized_but_is_not_the_gate() {
        assert_eq!(address_to_url("   "), None);
        assert_eq!(address_to_url(""), None);
        assert_eq!(address_to_url("baidu.com").unwrap(), "https://baidu.com");
        assert_eq!(
            address_to_url("https://example.com/").unwrap(),
            "https://example.com/"
        );
        assert_eq!(
            address_to_url("http://example.com/").unwrap(),
            "http://example.com/"
        );
        // A blocked scheme passes through unchanged and is still rejected downstream.
        assert_eq!(
            address_to_url("file:///etc/passwd").unwrap(),
            "file:///etc/passwd"
        );
    }
}
