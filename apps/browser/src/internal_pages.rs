//! Fixed local pages use gesture-gated navigation intents, never a page bridge.
use crate::session::StartupMode;
use url::Url;

#[derive(Clone, Debug, PartialEq)]
pub enum Command {
    Open(String),
    Settings,
    Home,
    SaveStartup(StartupMode),
    /// `"follow"` restores the inherited language; anything else pins one.
    SetLocale(String),
    BookmarkRemove(u32),
    BookmarkClear,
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
        ("/language", [(key, value)]) if settings && key == "lang" => {
            let tag = value.as_ref();
            (tag == "follow" || crate::i18n::SUPPORTED.contains(&tag))
                .then(|| Command::SetLocale(tag.to_owned()))
        }
        // Managing bookmarks is settings-only; the toolbar opens its own panel.
        ("/bookmarks/remove", [(key, value)]) if settings && key == "id" => {
            crate::bookmark_id(value).map(Command::BookmarkRemove)
        }
        ("/bookmarks/clear", []) if settings => Some(Command::BookmarkClear),
        _ => None,
    }
}

/// Reflect the startup choice, the save status and the saved bookmarks.
///
/// Everything is rebuilt from parsed JSON with `textContent`, so a bookmark
/// title can never become markup in the settings document.
pub fn sync_script(
    mode: StartupMode,
    status: &str,
    bookmarks: &str,
    locale: Option<&str>,
) -> String {
    let mode = serde_json::to_string(mode.as_str()).unwrap();
    let status = serde_json::to_string(status).unwrap();
    let marks = serde_json::to_string(bookmarks).unwrap();
    // 注入脚本里的文案同样走字典：序列化成 JS 字符串字面量，避免在脚本里留死中文。
    let summary_restore = serde_json::to_string(crate::i18n::lookup("settings.summary_restore")).unwrap();
    let summary_new_tab = serde_json::to_string(crate::i18n::lookup("settings.summary_new_tab")).unwrap();
    let unsaved = serde_json::to_string(crate::i18n::lookup("settings.unsaved")).unwrap();
    let remove_label = serde_json::to_string(crate::i18n::lookup("settings.remove_bookmark")).unwrap();
    let remove_prefix = serde_json::to_string(crate::i18n::lookup("settings.remove_bookmark_prefix")).unwrap();
    let count_prefix = serde_json::to_string(crate::i18n::lookup("settings.count_prefix")).unwrap();
    let count_suffix = serde_json::to_string(crate::i18n::lookup("settings.count_suffix")).unwrap();
    let clear_confirm = serde_json::to_string(crate::i18n::lookup("settings.clear_confirm")).unwrap();
    let stored_locale = serde_json::to_string(locale.unwrap_or("follow")).unwrap();
    format!(
        "(()=>{{\
const mode={mode};\
let marks=[];try{{marks=JSON.parse({marks});}}catch{{marks=[];}}\
for(const input of document.querySelectorAll('input[name=mode]'))input.checked=input.value===mode;\
for(const input of document.querySelectorAll('input[name=lang]'))input.checked=input.value==={stored_locale};\
const summary=document.getElementById('startup-summary');\
if(summary)summary.textContent=mode==='restore'?{summary_restore}:{summary_new_tab};\
for(const id of ['save-status','lang-status']){{\
  const el=document.getElementById(id);\
  if(el)el.textContent={status};\
}}\
const status=document.getElementById('save-status');\
if(status){{\
  const form=document.querySelector('form[action$=\"/startup\"]');\
  if(form){{\
    form.dataset.savedMode=mode;\
    if(!form.dataset.bound){{\
      form.addEventListener('change',()=>{{\
        const checked=form.querySelector('input:checked');\
        status.textContent=checked&&checked.value===form.dataset.savedMode?'':{unsaved};\
      }});\
      form.dataset.bound='true';\
    }}\
  }}\
}}\
const list=document.getElementById('bookmark-list');\
if(list){{\
  const rows=marks.map(item=>{{\
    const row=document.createElement('li');row.className='bookmark';\
    const meta=document.createElement('div');meta.className='bookmark-meta';\
    const title=document.createElement('span');title.className='bookmark-title';title.textContent=item.title||item.url;\
    const link=document.createElement('span');link.className='bookmark-url';link.textContent=item.url;\
    meta.append(title,link);\
    const form=document.createElement('form');form.method='get';form.action='https://tbrowser.invalid/bookmarks/remove';\
    const id=document.createElement('input');id.type='hidden';id.name='id';id.value=String(item.id);\
    const remove=document.createElement('button');remove.type='submit';remove.className='bookmark-remove';remove.textContent={remove_label};\
    remove.setAttribute('aria-label',{remove_prefix}+(item.title||item.url));\
    form.append(id,remove);\
    row.append(meta,form);\
    return row;\
  }});\
  list.replaceChildren(...rows);\
  const empty=document.getElementById('bookmark-empty');if(empty)empty.hidden=rows.length>0;\
  const count=document.getElementById('bookmark-count');if(count)count.textContent=rows.length===0?'':({count_prefix}+rows.length+{count_suffix});\
}}\
const clear=document.querySelector('form[action$=\"/bookmarks/clear\"]');\
if(clear&&!clear.dataset.bound){{\
  clear.addEventListener('submit',event=>{{\
    if(!window.confirm({clear_confirm}))event.preventDefault();\
  }});\
  clear.dataset.bound='true';\
}}\
}})();"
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

    #[test]
    fn bookmark_management_is_settings_only_and_ids_are_bounded() {
        let remove = "https://tbrowser.invalid/bookmarks/remove?id=12";
        assert_eq!(
            command(remove, &crate::settings_url(), true, true, false, "GET"),
            Some(Command::BookmarkRemove(12))
        );
        assert_eq!(
            command(
                "https://tbrowser.invalid/bookmarks/clear",
                &crate::settings_url(),
                true,
                true,
                false,
                "GET"
            ),
            Some(Command::BookmarkClear)
        );
        // A toolbar document (or any other page) must not clear the list.
        for source in [crate::home_url(), crate::toolbar_url()] {
            assert!(command(remove, &source, true, true, false, "GET").is_none());
            assert!(command(
                "https://tbrowser.invalid/bookmarks/clear",
                &source,
                true,
                true,
                false,
                "GET"
            )
            .is_none());
        }
        for raw in [
            "https://tbrowser.invalid/bookmarks/remove?id=0",
            "https://tbrowser.invalid/bookmarks/remove?id=-1",
            "https://tbrowser.invalid/bookmarks/remove?id=1&extra=2",
            "https://tbrowser.invalid/bookmarks/remove",
            "https://tbrowser.invalid/bookmarks/clear?id=1",
        ] {
            assert!(command(raw, &crate::settings_url(), true, true, false, "GET").is_none());
        }
    }

    #[test]
    fn language_intent_accepts_follow_and_supported_tags_only() {
        let from_settings = |raw: &str| command(raw, &crate::settings_url(), true, true, false, "GET");
        assert_eq!(
            from_settings("https://tbrowser.invalid/language?lang=follow"),
            Some(Command::SetLocale("follow".into()))
        );
        assert_eq!(
            from_settings("https://tbrowser.invalid/language?lang=en-US"),
            Some(Command::SetLocale("en-US".into()))
        );
        // A locale the dictionary cannot render is refused rather than stored.
        assert!(from_settings("https://tbrowser.invalid/language?lang=de-DE").is_none());
        assert!(from_settings("https://tbrowser.invalid/language?lang=en-US&x=1").is_none());
        // Only the settings page may change the language.
        assert!(command(
            "https://tbrowser.invalid/language?lang=en-US",
            &crate::home_url(),
            true,
            true,
            false,
            "GET"
        )
        .is_none());
    }

    #[test]
    fn sync_script_carries_bookmarks_as_parsed_data() {
        let script = sync_script(
            StartupMode::Restore,
            "已删除",
            r#"[{"id":3,"title":"</li><script>alert(1)</script>","url":"https://e.example/"}]"#,
            Some("zh-CN"),
        );
        assert!(script.contains(r#"input.value==="zh-CN""#));
        assert!(script.contains("JSON.parse("));
        assert!(!script.contains("replaceChildren(...rows);alert"));
        assert!(script.contains("bookmark-list"));
        assert!(script.contains("bookmarks/remove"));
    }
}
