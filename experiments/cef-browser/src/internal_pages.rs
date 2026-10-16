//! Fixed local pages use gesture-gated navigation intents, never a page bridge.
use crate::session::StartupMode;
use url::Url;

#[derive(Clone, Debug, PartialEq)]
pub enum Command {
    Open(String),
    Settings,
    Home,
    SaveStartup(StartupMode),
}

pub fn command(
    raw: &str,
    source: &str,
    main: bool,
    gesture: bool,
    redirect: bool,
    method: &str,
) -> Option<Command> {
    let settings = source == crate::settings_url();
    if !(settings || source == crate::home_url())
        || !main
        || !gesture
        || redirect
        || method != "GET"
        || raw.len() > 32768
    {
        return None;
    }
    let url = Url::parse(raw).ok()?;
    if url.scheme() != "https"
        || url.host_str() != Some("tbrowser.invalid")
        || url.port().is_some()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
    {
        return None;
    }
    let pairs: Vec<_> = url.query_pairs().collect();
    match (url.path(), pairs.as_slice()) {
        ("/settings", []) => Some(Command::Settings),
        ("/home", []) => Some(Command::Home),
        ("/open", [(key, value)]) if key == "url" && value.len() <= 8192 => {
            crate::address_to_url(value).map(Command::Open)
        }
        ("/startup", [(key, value)]) if settings && key == "mode" => {
            StartupMode::parse(value).map(Command::SaveStartup)
        }
        _ => None,
    }
}

pub fn sync_script(mode: StartupMode, status: &str) -> String {
    let mode = serde_json::to_string(mode.as_str()).unwrap();
    let status = serde_json::to_string(status).unwrap();
    format!(
        "(()=>{{const mode={mode};for(const input of document.querySelectorAll('input[name=mode]'))input.checked=input.value===mode;const summary=document.getElementById('startup-summary');if(summary)summary.textContent=mode==='restore'?'启动时恢复上次未关闭的标签页':'启动时打开新标签页';const status=document.getElementById('save-status');if(status){{status.textContent={status};const form=document.querySelector('form');form.dataset.savedMode=mode;if(!form.dataset.bound){{form.addEventListener('change',()=>{{status.textContent=form.querySelector('input:checked').value===form.dataset.savedMode?'':'有未保存的更改';}});form.dataset.bound='true';}}}}}})();"
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn settings_require_exact_local_main_document_and_user_gesture() {
        let raw = "https://tbrowser.invalid/startup?mode=new_tab";
        assert_eq!(
            command(raw, &crate::settings_url(), true, true, false, "GET"),
            Some(Command::SaveStartup(StartupMode::NewTab))
        );
        for source in [
            crate::home_url(),
            "https://example.com/".into(),
            "data:text/html,fake".into(),
        ] {
            assert!(command(raw, &source, true, true, false, "GET").is_none());
        }
        for (main, gesture, redirect, method) in [
            (false, true, false, "GET"),
            (true, false, false, "GET"),
            (true, true, true, "GET"),
            (true, true, false, "POST"),
        ] {
            assert!(
                command(raw, &crate::settings_url(), main, gesture, redirect, method).is_none()
            );
        }
        for raw in [
            "https://tbrowser.invalid/startup?mode=bad",
            "https://tbrowser.invalid/startup?mode=restore&extra=1",
            "https://user@tbrowser.invalid/startup?mode=restore",
            "https://tbrowser.invalid/startup?mode=restore#x",
        ] {
            assert!(command(raw, &crate::settings_url(), true, true, false, "GET").is_none());
        }
    }
}
