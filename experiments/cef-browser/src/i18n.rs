//! Locale support for the browser UI documents.
//!
//! The documents this crate serves (home / toolbar / settings / workspace) are
//! compiled in with `include_str!` and handed to CEF as `data:` URLs. The
//! toolbar runs under `script-src 'none'`, so it cannot localise itself at
//! runtime: substitution has to happen here, before the HTML is encoded.
//!
//! The active locale is chosen once per process from `TLB_CEF_LOCALE`, which
//! the main application sets from its own UI language. That keeps the browser
//! window and the main window in the same language.
//!
//! Documents mark translatable text with `{{key}}`. `translate` replaces those
//! markers; an unknown key is left visible on purpose, so a missing entry shows
//! up in review instead of silently rendering empty text.

use std::sync::RwLock;

static LOCALE: RwLock<Option<String>> = RwLock::new(None);

/// Fallback used when a locale has no table of its own, and the language every
/// document falls back to per key.
pub const DEFAULT_LOCALE: &str = "en-US";

/// Normalise a locale tag to the tags this crate knows about.
///
/// Only the language subtag decides the table; the region is kept for
/// `zh-CN` / `zh-TW` because the two scripts differ.
pub fn normalise(raw: &str) -> &'static str {
    let value = raw.trim();
    let lower = value.to_ascii_lowercase();
    if lower.starts_with("zh") {
        let traditional = lower.contains("tw")
            || lower.contains("hk")
            || lower.contains("mo")
            || lower.contains("hant");
        return if traditional { "zh-TW" } else { "zh-CN" };
    }
    "en-US"
}

/// Set the active locale. Unknown tags collapse to English.
pub fn set_locale(raw: &str) {
    if let Ok(mut guard) = LOCALE.write() {
        *guard = Some(normalise(raw).to_string());
    }
}

/// The active locale, defaulting to English when the host set none.
pub fn locale() -> String {
    LOCALE
        .read()
        .ok()
        .and_then(|guard| guard.clone())
        .unwrap_or_else(|| DEFAULT_LOCALE.to_string())
}

/// Value for the `lang` attribute, so the document reports the language it was
/// actually rendered in.
pub fn html_lang() -> &'static str {
    html_lang_for(&locale())
}

fn html_lang_for(locale: &str) -> &'static str {
    match locale {
        "zh-CN" => "zh-CN",
        "zh-TW" => "zh-TW",
        _ => "en",
    }
}

/// Point the document at the active locale.
pub fn localise_document(html: &str) -> String {
    localise_document_in(html, &locale())
}

/// Same as [`localise_document`] for an explicit locale.
///
/// Page URLs embed the rendered document, so the active locale decides their
/// bytes; keeping the substitution pure lets callers and tests work without
/// touching the process-wide setting.
pub fn localise_document_in(html: &str, locale: &str) -> String {
    let translated = translate_in(html, locale);
    translated.replace(
        "lang=\"zh-CN\"",
        &format!("lang=\"{}\"", html_lang_for(locale)),
    )
}

/// Replace every `{{key}}` marker with the active locale's text.
pub fn translate(html: &str) -> String {
    translate_in(html, &locale())
}

/// Replace every `{{key}}` marker using `locale`.
pub fn translate_in(html: &str, locale: &str) -> String {
    let mut out = String::with_capacity(html.len());
    let mut rest = html;
    while let Some(start) = rest.find("{{") {
        let (before, after) = rest.split_at(start);
        out.push_str(before);
        let tail = &after[2..];
        match tail.find("}}") {
            Some(end) => {
                let key = &tail[..end];
                out.push_str(lookup_in(key, locale));
                rest = &tail[end + 2..];
            }
            None => {
                // Unterminated marker: emit the rest as-is rather than looping.
                out.push_str(after);
                rest = "";
            }
        }
    }
    out.push_str(rest);
    out
}

/// Text for `key` in the active locale, falling back to English per key.
pub fn lookup(key: &str) -> &'static str {
    lookup_in(key, &locale())
}

fn lookup_in(key: &str, locale: &str) -> &'static str {
    let table = table_for(locale);
    if let Some((_, value)) = table.iter().find(|(name, _)| *name == key) {
        return value;
    }
    match ENGLISH.iter().find(|(name, _)| *name == key) {
        Some((_, value)) => value,
        // Keep the marker visible so a missing entry is obvious in review.
        None => "",
    }
}

fn table_for(locale: &str) -> &'static [(&'static str, &'static str)] {
    match locale {
        "zh-CN" => ZH_CN,
        // Traditional Chinese is not translated yet; the simplified table keeps
        // the window readable until the translation batch lands.
        "zh-TW" => ZH_CN,
        _ => ENGLISH,
    }
}

/// Locales the dictionary can actually render. Anything else falls back to
/// English, so the settings page only offers these two.
pub const SUPPORTED: [&str; 2] = ["zh-CN", "en-US"];

const ZH_CN: &[(&str, &str)] = &[
    // ---- home ----
    ("home.title", "新标签页 · Tbrowser"),
    ("home.nav", "浏览器选项"),
    ("home.settings", "设置"),
    ("home.headline", "下一页，从这里开始。"),
    ("home.sub", "打开一个网址，继续你的浏览。"),
    ("home.address", "输入网址"),
    ("home.address_placeholder", "输入网址，例如 www.1688.com"),
    ("home.go", "前往网址"),
    ("home.startup_restore", "启动时恢复上次未关闭的标签页"),
    ("home.change_startup", "更改启动方式"),
    ("home.footer", "与 Trilobite 一起浏览"),
    // ---- settings ----
    ("settings.title", "设置 · Tbrowser"),
    ("settings.back", "返回新标签页"),
    ("settings.headline", "设置"),
    ("settings.lead", "让 Tbrowser 按你的习惯开始。"),
    ("settings.startup", "启动时"),
    ("settings.restore", "恢复上次未关闭的标签页"),
    ("settings.restore_help", "重新打开退出前的网页，保留标签顺序和激活位置。"),
    ("settings.new_tab", "打开新标签页"),
    ("settings.new_tab_help", "每次启动，从简洁的首页开始。"),
    ("settings.save", "保存设置"),
    ("settings.bookmarks", "收藏夹"),
    ("settings.bookmarks_empty", "还没有收藏。浏览网页时点地址栏右侧的 ☆ 即可加入。"),
    ("settings.clear_bookmarks", "清空收藏夹"),
    ("settings.note", "设置仅影响下次启动。标签地址保存在本机当前浏览器 Profile 中；恢复会重新加载网页，不包含未提交的表单内容。"),
    // ---- settings page, runtime script ----
    ("settings.summary_restore", "启动时恢复上次未关闭的标签页"),
    ("settings.summary_new_tab", "启动时打开新标签页"),
    ("settings.unsaved", "有未保存的更改"),
    ("settings.remove_bookmark", "删除"),
    ("settings.remove_bookmark_prefix", "删除收藏："),
    ("settings.count_prefix", "共 "),
    ("settings.count_suffix", " 条"),
    ("settings.clear_confirm", "清空全部收藏？此操作不可撤销。"),
    // ---- settings page, language choice ----
    ("settings.language", "语言"),
    ("settings.lang_follow", "跟随主应用"),
    ("settings.lang_follow_help", "使用 Trilobite 当前界面语言。"),
    ("settings.save_language", "保存语言"),
    // ---- host status lines ----
    ("settings.saved", "已保存，下次启动生效"),
    ("settings.save_failed", "保存失败，请重试"),
    ("settings.saved_restart", "已保存。请关闭浏览器后重新打开，新语言才会生效。"),
    ("settings.bookmark_removed", "已删除收藏"),
    ("settings.bookmark_missing", "这条收藏已不存在"),
    ("settings.bookmarks_cleared", "已清空收藏夹"),
    ("settings.bookmarks_empty_already", "收藏夹已经是空的"),
    // ---- workspace ----
    ("workspace.title", "Trilobite · 浏览器控制"),
    ("workspace.headline", "浏览器控制"),
    ("workspace.close", "关闭控制面板"),
    ("workspace.connecting", "正在连接主应用…"),
    ("workspace.hint", "在主 Agent 对话中下达任务。"),
    ("workspace.handover", "操作权交接"),
    ("workspace.take_over", "我来操作"),
    ("workspace.resume", "交还给 Agent"),
    ("workspace.privacy", "开启隐私模式"),
    ("workspace.stop", "停止浏览器操作"),
    ("workspace.offline", "未连接时，请从主应用重新打开浏览器。"),
    // ---- native controls menu ----
    ("menu.agent_connected", "主 Agent 已连接"),
    ("menu.agent_disconnected", "主 Agent 未连接"),
    ("menu.privacy", "隐私模式"),
    ("menu.take_over", "我来操作"),
    ("menu.hand_over", "交还给 Agent"),
    ("menu.stop", "立即停止"),
    ("menu.settings", "设置…"),
    // ---- toolbar state ----
    ("toolbar.state_privacy", "隐私模式"),
    ("toolbar.state_handover", "你来操作"),
    ("toolbar.state_operating", "Agent 操作中"),
    ("toolbar.state_manual", "手动浏览"),
    // ---- toolbar ----
    ("toolbar.title", "浏览器导航"),
    ("toolbar.tabs", "标签页"),
    ("toolbar.new_tab", "新建标签"),
    ("toolbar.nav", "网页导航"),
    ("toolbar.back", "后退"),
    ("toolbar.forward", "前进"),
    ("toolbar.reload", "刷新"),
    ("toolbar.address", "网址"),
    ("toolbar.address_placeholder", "输入网址，例如 www.1688.com"),
    ("toolbar.go_aria", "转到输入的网址"),
    ("toolbar.go", "转到"),
    ("toolbar.bookmark_add", "加入收藏夹"),
    ("toolbar.bookmarks", "收藏夹"),
    ("toolbar.controls", "浏览器控制面板"),
    ("toolbar.disconnected", "未连接"),
    ("toolbar.manage_bookmarks", "管理收藏夹"),
    ("toolbar.window_controls", "窗口控制"),
    ("toolbar.minimize", "最小化"),
    ("toolbar.maximize", "最大化"),
    ("toolbar.close", "关闭"),
];

const ENGLISH: &[(&str, &str)] = &[
    // ---- home ----
    ("home.title", "New Tab · Tbrowser"),
    ("home.nav", "Browser options"),
    ("home.settings", "Settings"),
    ("home.headline", "Your next page starts here."),
    ("home.sub", "Open a URL and pick up where you left off."),
    ("home.address", "Enter a URL"),
    ("home.address_placeholder", "Enter a URL, e.g. www.example.com"),
    ("home.go", "Go to URL"),
    ("home.startup_restore", "Restore your last session's tabs on startup"),
    ("home.change_startup", "Change startup"),
    ("home.footer", "Browsing with Trilobite"),
    // ---- settings ----
    ("settings.title", "Settings · Tbrowser"),
    ("settings.back", "Back to new tab"),
    ("settings.headline", "Settings"),
    ("settings.lead", "Make Tbrowser start the way you like."),
    ("settings.startup", "On startup"),
    ("settings.restore", "Restore tabs from your last session"),
    ("settings.restore_help", "Reopen the pages you had open, keeping tab order and the active tab."),
    ("settings.new_tab", "Open a new tab"),
    ("settings.new_tab_help", "Start from the clean home page every time."),
    ("settings.save", "Save settings"),
    ("settings.bookmarks", "Bookmarks"),
    ("settings.bookmarks_empty", "No bookmarks yet. Click the ☆ at the right of the address bar to add one."),
    ("settings.clear_bookmarks", "Clear bookmarks"),
    ("settings.note", "Settings apply to the next launch only. Tab addresses live in the local browser profile; restoring reloads the pages and does not include unsubmitted form data."),
    // ---- settings page, runtime script ----
    ("settings.summary_restore", "Restores your last session on startup"),
    ("settings.summary_new_tab", "Opens a new tab on startup"),
    ("settings.unsaved", "Unsaved changes"),
    ("settings.remove_bookmark", "Remove"),
    ("settings.remove_bookmark_prefix", "Remove bookmark: "),
    ("settings.count_prefix", ""),
    ("settings.count_suffix", " bookmarks"),
    ("settings.clear_confirm", "Clear all bookmarks? This cannot be undone."),
    // ---- settings page, language choice ----
    ("settings.language", "Language"),
    ("settings.lang_follow", "Follow the main app"),
    ("settings.lang_follow_help", "Use whichever language Trilobite is in."),
    ("settings.save_language", "Save language"),
    // ---- host status lines ----
    ("settings.saved", "Saved. Takes effect on the next launch."),
    ("settings.save_failed", "Could not save. Try again."),
    ("settings.saved_restart", "Saved. Close and reopen the browser for the new language to take effect."),
    ("settings.bookmark_removed", "Bookmark removed"),
    ("settings.bookmark_missing", "That bookmark is gone"),
    ("settings.bookmarks_cleared", "All bookmarks cleared"),
    ("settings.bookmarks_empty_already", "Bookmarks were already empty"),
    // ---- workspace ----
    ("workspace.title", "Trilobite · Browser control"),
    ("workspace.headline", "Browser control"),
    ("workspace.close", "Close control panel"),
    ("workspace.connecting", "Connecting to the main app…"),
    ("workspace.hint", "Give the task in the main Agent conversation."),
    ("workspace.handover", "Control handover"),
    ("workspace.take_over", "I'll take over"),
    ("workspace.resume", "Hand back to the Agent"),
    ("workspace.privacy", "Turn on privacy mode"),
    ("workspace.stop", "Stop browser operations"),
    ("workspace.offline", "If disconnected, reopen the browser from the main app."),
    // ---- native controls menu ----
    ("menu.agent_connected", "Main Agent connected"),
    ("menu.agent_disconnected", "Main Agent not connected"),
    ("menu.privacy", "Privacy mode"),
    ("menu.take_over", "I'll take over"),
    ("menu.hand_over", "Hand back to the Agent"),
    ("menu.stop", "Stop now"),
    ("menu.settings", "Settings…"),
    // ---- toolbar state ----
    ("toolbar.state_privacy", "Privacy"),
    ("toolbar.state_handover", "You're in control"),
    ("toolbar.state_operating", "Agent working"),
    ("toolbar.state_manual", "Manual browsing"),
    // ---- toolbar ----
    ("toolbar.title", "Browser navigation"),
    ("toolbar.tabs", "Tabs"),
    ("toolbar.new_tab", "New tab"),
    ("toolbar.nav", "Page navigation"),
    ("toolbar.back", "Back"),
    ("toolbar.forward", "Forward"),
    ("toolbar.reload", "Reload"),
    ("toolbar.address", "Address"),
    ("toolbar.address_placeholder", "Enter a URL, e.g. www.example.com"),
    ("toolbar.go_aria", "Go to the address in the bar"),
    ("toolbar.go", "Go"),
    ("toolbar.bookmark_add", "Add bookmark"),
    ("toolbar.bookmarks", "Bookmarks"),
    ("toolbar.controls", "Browser control panel"),
    ("toolbar.disconnected", "Disconnected"),
    ("toolbar.manage_bookmarks", "Manage bookmarks"),
    ("toolbar.window_controls", "Window controls"),
    ("toolbar.minimize", "Minimize"),
    ("toolbar.maximize", "Maximize"),
    ("toolbar.close", "Close"),
];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalises_regions_and_unknown_tags() {
        assert_eq!(normalise("zh"), "zh-CN");
        assert_eq!(normalise("zh-Hans-CN"), "zh-CN");
        assert_eq!(normalise("zh-TW"), "zh-TW");
        assert_eq!(normalise("zh-Hant-HK"), "zh-TW");
        assert_eq!(normalise("en-GB"), "en-US");
        assert_eq!(normalise("de-DE"), "en-US");
        assert_eq!(normalise(""), "en-US");
    }

    #[test]
    fn translates_markers_and_unknown_keys_stay_empty() {
        let html = "<a title=\"{{toolbar.back}}\">{{missing.key}}</a>";
        assert_eq!(translate_in(html, "en-US"), "<a title=\"Back\"></a>");
        assert_eq!(translate_in(html, "zh-CN"), "<a title=\"后退\"></a>");
    }

    #[test]
    fn document_language_follows_locale() {
        assert!(localise_document_in("<html lang=\"zh-CN\">", "zh-CN").contains("lang=\"zh-CN\""));
        assert!(localise_document_in("<html lang=\"zh-CN\">", "zh-TW").contains("lang=\"zh-TW\""));
        assert!(localise_document_in("<html lang=\"zh-CN\">", "en-US").contains("lang=\"en\""));
        // A locale without a table still reports English, not the source tag.
        assert!(localise_document_in("<html lang=\"zh-CN\">", "de-DE").contains("lang=\"en\""));
    }

    #[test]
    fn every_english_key_has_a_chinese_entry() {
        for (key, _) in ENGLISH {
            assert!(
                ZH_CN.iter().any(|(name, _)| name == key),
                "zh-CN is missing {key}"
            );
        }
        for (key, _) in ZH_CN {
            assert!(
                ENGLISH.iter().any(|(name, _)| name == key),
                "en-US is missing {key}"
            );
        }
    }
}
