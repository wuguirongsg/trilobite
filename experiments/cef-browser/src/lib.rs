//! Configuration only: testable without downloading or initializing CEF.
use base64::{Engine, engine::general_purpose::STANDARD};
use std::path::{Path, PathBuf};
use url::{Host, Url};

/// Private-pipe/process-message protocol names shared by the host binary, the
/// render helper and the parent application. Names only; payload schemas live
/// with their validators below.
pub const SNAPSHOT_REQUEST: &str = "tlb.page.snapshot.v1";
pub const SNAPSHOT_RESULT: &str = "tlb.page.snapshot.result.v1";
pub const INVENTORY_REQUEST: &str = "tlb.page.inventory.v1";
pub const INVENTORY_RESULT: &str = "tlb.page.inventory.result.v1";
pub const ACT_REQUEST: &str = "tlb.page.act.v1";
pub const ACT_RESULT: &str = "tlb.page.act.result.v1";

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
pub enum ChatCommand {
    Send { text: String, attach: bool },
    /// Agent operates the page: the host runs the observe→act→read loop.
    Operate { text: String },
    Stop,
    Privacy,
    /// Hand control to the user: stop agent page operations until Resume.
    Handover,
    Resume,
}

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
        ("/handover",[])=>Some(ChatCommand::Handover),
        ("/resume",[])=>Some(ChatCommand::Resume),
        ("/send",[(key,text)]) if key=="message" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Send{text:text.trim().into(),attach:false}),
        ("/send",[(key,text),(attach,on)]) if key=="message" && attach=="attach" && on=="on" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Send{text:text.trim().into(),attach:true}),
        ("/operate",[(key,text),(mode_name,mode_value)]) if key=="message" && mode_name=="mode" && mode_value=="operate" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Operate{text:text.trim().into()}),
        ("/operate",[(key,text),(attach,on),(mode_name,mode_value)]) if key=="message" && attach=="attach" && on=="on" && mode_name=="mode" && mode_value=="operate" && !text.trim().is_empty() && text.len()<=16000=>Some(ChatCommand::Operate{text:text.trim().into()}),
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

/// One bounded page action. The renderer executes nothing else.
#[derive(Clone, Debug, PartialEq)]
pub enum PageAction {
    Click { reference: u32 },
    Type { reference: u32, text: String },
    Scroll { dy: i32 },
}

pub const MAX_ELEMENTS: usize = 80;
pub const MAX_ACTION_TEXT: usize = 2000;
pub const MAX_ACTION_JSON: usize = 20000;

/// A viewport-relative box in CSS pixels, exactly as the inventory program
/// reports it. Named to stay unambiguous next to `cef::Rect` in the host binary.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ElementBox { pub x: f64, pub y: f64, pub w: f64, pub h: f64 }

/// A point in CEF view coordinates, where native input is injected.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Point { pub x: i32, pub y: i32 }

fn valid_element_box(value: &serde_json::Value) -> Option<ElementBox> {
    let object = value.as_object()?;
    if object.keys().any(|k| !["x", "y", "w", "h"].contains(&k.as_str())) { return None; }
    let number = |key: &str| object.get(key).and_then(serde_json::Value::as_f64);
    let (x, y, w, h) = (number("x")?, number("y")?, number("w")?, number("h")?);
    if ![x, y, w, h].iter().all(|v| v.is_finite() && v.abs() <= 100_000.0) { return None; }
    if w < 0.0 || h < 0.0 { return None; }
    Some(ElementBox { x, y, w, h })
}

/// Centre of `rect`, clamped into the viewport. Native input outside the visible
/// view is dropped by CEF, so this never returns an off-view point.
pub fn click_point(rect: ElementBox, view_w: i32, view_h: i32) -> Point {
    Point {
        x: (rect.x + rect.w / 2.0).round().clamp(0.0, (view_w.max(1) - 1) as f64) as i32,
        y: (rect.y + rect.h / 2.0).round().clamp(0.0, (view_h.max(1) - 1) as f64) as i32,
    }
}

/// The wheel target for a scroll action: the viewport centre, so the wheel is
/// always delivered to a point CEF accepts.
pub fn wheel_point(view_w: i32, view_h: i32) -> Point {
    Point { x: view_w.max(1) / 2, y: view_h.max(1) / 2 }
}

/// One native key step: a character to insert, or an explicit Enter.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum KeyStep { Char(char), Enter }

/// Split action text into native key steps. A single trailing newline means
/// "submit" and is the only way to press Enter; nothing else is special.
pub fn key_steps(text: &str) -> Vec<KeyStep> {
    let trimmed = text.strip_suffix('\n').unwrap_or(text);
    let submit = trimmed.len() != text.len();
    let mut steps: Vec<KeyStep> = trimmed
        .chars()
        .map(|ch| if ch == '\n' { KeyStep::Enter } else { KeyStep::Char(ch) })
        .collect();
    if submit { steps.push(KeyStep::Enter); }
    if steps.len() > MAX_ACTION_TEXT { steps.truncate(MAX_ACTION_TEXT); }
    steps
}

/// Deterministic, deliberately non-uniform pacing. Perfectly regular timing is
/// itself a fingerprint, but a PRNG would make this untestable — so the jitter
/// is derived from the step index instead.
pub fn jitter_ms(step: usize, base: u32) -> u32 {
    base + (step.wrapping_mul(37) % 41) as u32
}

/// `windows_key_code` for a character. Non-ASCII input (e.g. Chinese) carries 0
/// on purpose and relies on the `character` field instead.
pub fn windows_key_code(ch: char) -> i32 {
    match ch {
        'a'..='z' => ch as i32 - 32,
        'A'..='Z' | '0'..='9' => ch as i32,
        ' ' => 32,
        '\n' | '\r' => 13,
        _ => 0,
    }
}

/// Which injector the host uses. `synthetic` keeps the legacy JS-synthesised
/// path alive *only* so the driver study can compare both arms on one build;
/// anything else (including unset) selects native input injection.
pub fn input_mode_synthetic(raw: Option<&str>) -> bool {
    raw == Some("synthetic")
}

/// Parse one model-proposed action. Unknown keys or out-of-range values are a
/// hard rejection: a page or model can never smuggle a new command through here.
pub fn parse_page_action(raw: &str) -> Option<PageAction> {
    if raw.len() > MAX_ACTION_JSON { return None; }
    let value: serde_json::Value = serde_json::from_str(raw).ok()?;
    let object = value.as_object()?;
    if object.keys().any(|k| !["type", "ref", "text", "dy"].contains(&k.as_str())) { return None; }
    let reference = || {
        object.get("ref").and_then(serde_json::Value::as_u64)
            .filter(|r| (1..=MAX_ELEMENTS as u64).contains(r))
            .map(|r| r as u32)
    };
    match object.get("type")?.as_str()? {
        "click" => Some(PageAction::Click { reference: reference()? }),
        "type" => {
            let text = object.get("text")?.as_str()?;
            if text.is_empty() || text.len() > MAX_ACTION_TEXT { return None; }
            Some(PageAction::Type { reference: reference()?, text: text.to_string() })
        }
        "scroll" => {
            let dy = object.get("dy")?.as_i64()?;
            if dy == 0 || !(-5000..=5000).contains(&dy) { return None; }
            Some(PageAction::Scroll { dy: dy as i32 })
        }
        _ => None,
    }
}

/// Element inventory from the fixed renderer program: bounded, re-sanitized and
/// stripped of any credential-bearing URL parts. Returns None to mean "cannot
/// operate this page" (blocked/sensitive or malformed).
pub fn validate_inventory(raw: &str) -> Option<serde_json::Value> {
    if raw.len() > 64000 { return None; }
    let mut page: serde_json::Value = serde_json::from_str(raw).ok()?;
    if page.get("blocked")?.as_bool()? { return None; }
    if page.get("title")?.as_str()?.len() > 200 { return None; }
    if let Some(viewport) = page.get("viewport") {
        let object = viewport.as_object()?;
        if object.keys().any(|k| !["w", "h"].contains(&k.as_str())) { return None; }
        let (w, h) = (object.get("w")?.as_f64()?, object.get("h")?.as_f64()?);
        if !(1.0..=20000.0).contains(&w) || !(1.0..=20000.0).contains(&h) { return None; }
    }
    let elements = page.get("elements")?.as_array()?;
    if elements.len() > MAX_ELEMENTS { return None; }
    let mut total = 0usize;
    for element in elements {
        let object = element.as_object()?;
        if object.keys().any(|k| !["ref", "role", "name", "type", "rect"].contains(&k.as_str())) { return None; }
        if let Some(rect) = object.get("rect") {
            // Optional: an element without a box simply cannot be clicked
            // natively later, which the host reports instead of guessing.
            valid_element_box(rect)?;
        }
        if object.get("ref")?.as_u64()? == 0 { return None; }
        if object.get("role")?.as_str()?.len() > 32 { return None; }
        if object.get("type")?.as_str()?.len() > 32 { return None; }
        total += object.get("name")?.as_str()?.len();
        if object.get("name")?.as_str()?.len() > 120 { return None; }
    }
    if total > 12000 { return None; }
    let raw_url = page.get("url")?.as_str()?;
    if raw_url.len() > 8192 { return None; }
    let url = if raw_url == "本地测试页" { raw_url.to_string() } else {
        let mut url = Url::parse(raw_url).ok()?;
        if !matches!(url.scheme(), "http" | "https") { return None; }
        url.set_query(None); url.set_fragment(None); url.set_username("").ok()?; url.set_password(None).ok()?;
        url.to_string()
    };
    page["url"] = url.into();
    Some(page)
}

/// Action result from the renderer: bounded, and only `ok` plus a short note.
pub fn validate_action_result(raw: &str) -> Option<(bool, String)> {
    if raw.len() > 8192 { return None; }
    let value: serde_json::Value = serde_json::from_str(raw).ok()?;
    let object = value.as_object()?;
    if object.keys().any(|k| !["ok", "note", "message"].contains(&k.as_str())) { return None; }
    let ok = object.get("ok")?.as_bool()?;
    let note = object.get("note").or_else(|| object.get("message"))
        .and_then(serde_json::Value::as_str).unwrap_or("").to_string();
    if note.len() > 400 { return None; }
    Some((ok, note))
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
    #[test]
    fn page_actions_accept_only_the_whitelist() {
        assert_eq!(parse_page_action(r#"{"type":"click","ref":3}"#), Some(PageAction::Click{reference:3}));
        assert_eq!(parse_page_action(r#"{"type":"type","ref":5,"text":"关键词"}"#), Some(PageAction::Type{reference:5,text:"关键词".into()}));
        assert_eq!(parse_page_action(r#"{"type":"scroll","dy":-600}"#), Some(PageAction::Scroll{dy:-600}));
        for raw in [
            r#"{"type":"eval","code":"alert(1)"}"#, r#"{"type":"click"}"#, r#"{"type":"click","ref":0}"#,
            r#"{"type":"click","ref":81}"#, r##"{"type":"click","ref":3,"selector":"#x"}"##,
            r#"{"type":"type","ref":1,"text":""}"#, r#"{"type":"type","ref":1}"#,
            r#"{"type":"scroll","dy":0}"#, r#"{"type":"scroll","dy":9000}"#, r#"{"type":"scroll","dy":1.5}"#,
            r#"{"type":"click","ref":3,"extra":1}"#, "not json",
        ] { assert!(parse_page_action(raw).is_none(), "{raw}"); }
        assert!(parse_page_action(&format!(r#"{{"type":"type","ref":1,"text":"{}"}}"#, "x".repeat(2001))).is_none());
    }
    #[test]
    fn inventory_is_bounded_and_sanitized() {
        let ok=serde_json::json!({"blocked":false,"url":"https://u:s@example.com/p?token=1#x","title":"页","elements":[{"ref":1,"role":"button","name":"搜索","type":""}]});
        let page=validate_inventory(&ok.to_string()).unwrap();
        assert_eq!(page["url"],"https://example.com/p");
        assert!(validate_inventory(r#"{"blocked":true}"#).is_none());
        assert!(validate_inventory(r#"{"blocked":false,"title":"t","url":"file:///etc/passwd","elements":[]}"#).is_none());
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[]}).to_string()).is_some());
    }
    #[test]
    fn inventory_rejects_oversize_and_leaky_shapes() {
        let element=|name:&str| serde_json::json!({"ref":1,"role":"button","name":name,"type":""});
        let too_many:Vec<_>=(0..81).map(|_| element("a")).collect();
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":too_many}).to_string()).is_none());
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[element(&"x".repeat(121))]}).to_string()).is_none());
        let leaky=serde_json::json!({"ref":1,"role":"button","name":"a","type":"","value":"secret"});
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[leaky]}).to_string()).is_none());
    }
    #[test]
    fn action_result_keeps_only_a_short_note() {
        assert_eq!(validate_action_result(r#"{"ok":true,"note":"已点击"}"#), Some((true,"已点击".into())));
        assert_eq!(validate_action_result(r#"{"ok":false,"message":"元素已失效，请重新感知。"}"#).unwrap().0, false);
        assert!(validate_action_result(r#"{"ok":true,"extra":1}"#).is_none());
        assert!(validate_action_result(&format!(r#"{{"ok":true,"note":"{}"}}"#, "x".repeat(401))).is_none());
    }
    #[test]
    fn click_point_is_the_clamped_centre() {
        assert_eq!(click_point(ElementBox{x:10.0,y:20.0,w:100.0,h:40.0},900,600), Point{x:60,y:40});
        // Off-view boxes clamp into the viewport instead of being dropped by CEF.
        assert_eq!(click_point(ElementBox{x:-500.0,y:-500.0,w:20.0,h:20.0},900,600), Point{x:0,y:0});
        assert_eq!(click_point(ElementBox{x:5000.0,y:5000.0,w:20.0,h:20.0},900,600), Point{x:899,y:599});
        assert_eq!(wheel_point(900,600), Point{x:450,y:300});
        assert_eq!(wheel_point(0,0), Point{x:0,y:0});
    }
    #[test]
    fn key_steps_treat_only_a_trailing_newline_as_submit() {
        assert_eq!(key_steps("ab"), vec![KeyStep::Char('a'), KeyStep::Char('b')]);
        assert_eq!(key_steps("咖啡杯"), vec![KeyStep::Char('咖'), KeyStep::Char('啡'), KeyStep::Char('杯')]);
        assert_eq!(key_steps("ab\n"), vec![KeyStep::Char('a'), KeyStep::Char('b'), KeyStep::Enter]);
        assert_eq!(key_steps("a\nb"), vec![KeyStep::Char('a'), KeyStep::Enter, KeyStep::Char('b')]);
        assert_eq!(key_steps("\n"), vec![KeyStep::Enter]);
        assert!(key_steps("").is_empty());
    }
    #[test]
    fn pacing_jitter_is_deterministic_and_not_flat() {
        assert_eq!(jitter_ms(0,50), 50);
        assert_eq!(jitter_ms(1,50), 87);
        assert_eq!(jitter_ms(3,50), 50 + (111 % 41) as u32);
        let spread: Vec<u32> = (0..10).map(|s| jitter_ms(s,50)).collect();
        assert!(spread.iter().any(|v| *v != spread[0]), "pacing must not be perfectly regular");
    }
    #[test]
    fn inventory_accepts_rect_and_viewport_but_still_rejects_leaks() {
        let element=serde_json::json!({"ref":1,"role":"button","name":"搜索","type":"","rect":{"x":1.5,"y":2.0,"w":30.0,"h":9.0}});
        let page=serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","viewport":{"w":900,"h":600},"elements":[element]});
        assert!(validate_inventory(&page.to_string()).is_some());
        let bad_rect=serde_json::json!({"ref":1,"role":"button","name":"a","type":"","rect":{"x":1,"y":2,"w":-3,"h":4}});
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[bad_rect]}).to_string()).is_none());
        let extra=serde_json::json!({"ref":1,"role":"button","name":"a","type":"","rect":{"x":1,"y":2,"w":3,"h":4,"z":9}});
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","elements":[extra]}).to_string()).is_none());
        assert!(validate_inventory(&serde_json::json!({"blocked":false,"title":"t","url":"https://e.com","viewport":{"w":0,"h":600},"elements":[]}).to_string()).is_none());
    }
    #[test]
    fn operate_and_handover_intents_require_the_fixed_source() {
        let source=trusted_pane_url();
        let decode=|raw:&str| chat_command(raw,&source,true,true,false,"GET");
        let raw="https://trilobite-chat.invalid/operate?message=%E6%90%9C%E7%B4%A2&mode=operate";
        assert_eq!(decode(raw),Some(ChatCommand::Operate{text:"搜索".into()}));
        assert_eq!(decode("https://trilobite-chat.invalid/operate?message=x&attach=on&mode=operate"),Some(ChatCommand::Operate{text:"x".into()}));
        assert_eq!(decode("https://trilobite-chat.invalid/handover"),Some(ChatCommand::Handover));
        assert_eq!(decode("https://trilobite-chat.invalid/resume"),Some(ChatCommand::Resume));
        for missing in ["https://trilobite-chat.invalid/operate?message=x","https://trilobite-chat.invalid/operate?mode=operate","https://trilobite-chat.invalid/operate?message=x&mode=other"] {
            assert!(decode(missing).is_none(),"{missing}");
        }
        assert!(chat_command("https://trilobite-chat.invalid/handover",&toolbar_url(),true,true,false,"GET").is_none());
        assert!(chat_command("https://trilobite-chat.invalid/handover",&source,false,true,false,"GET").is_none());
    }
}
