//! Local startup preference and a bounded list of open tabs, separate from CEF.
use std::fs::{self, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

pub const HOME: &str = "tbrowser://newtab";
pub const SETTINGS: &str = "tbrowser://settings";
const MAX_BYTES: u64 = 128 * 1024;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum StartupMode {
    #[default]
    Restore,
    NewTab,
}

impl StartupMode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Restore => "restore",
            Self::NewTab => "new_tab",
        }
    }
    pub fn parse(value: &str) -> Option<Self> {
        match value {
            "restore" => Some(Self::Restore),
            "new_tab" => Some(Self::NewTab),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Session {
    pub mode: StartupMode,
    pub tabs: Vec<String>,
    pub active: usize,
    /// Language chosen inside the browser; `None` means "follow the main app".
    pub locale: Option<String>,
}

pub fn resolve(raw: &str) -> String {
    match raw {
        HOME => crate::home_url(),
        SETTINGS => crate::settings_url(),
        _ => raw.into(),
    }
}

pub fn stored_url(raw: &str) -> String {
    if raw.is_empty() || raw == crate::home_url() || raw == crate::fixture_url() {
        HOME.into()
    } else if raw == crate::settings_url() {
        SETTINGS.into()
    } else {
        raw.into()
    }
}

impl Session {
    /// Revalidate saved URLs against today's navigation policy before loading.
    pub fn startup(
        &self,
        explicit: Option<&str>,
        fixture: &str,
        port: Option<u16>,
    ) -> (Vec<String>, usize) {
        if let Some(explicit) = explicit {
            return (vec![explicit.into()], 0);
        }
        if self.mode == StartupMode::NewTab {
            return (vec![crate::home_url()], 0);
        }
        let mut tabs = Vec::new();
        let mut active = 0;
        for (index, raw) in self.tabs.iter().take(crate::MAX_TABS).enumerate() {
            let url = resolve(raw);
            if crate::navigation_allowed(&url, fixture, port) {
                if index == self.active {
                    active = tabs.len();
                }
                tabs.push(url);
            }
        }
        if tabs.is_empty() {
            tabs.push(crate::home_url());
        }
        (tabs, active)
    }

    fn bytes(&self) -> Vec<u8> {
        serde_json::to_vec_pretty(&serde_json::json!({
            "version": 1, "startup": self.mode.as_str(), "tabs": self.tabs, "active": self.active,
            "locale": self.locale
        }))
        .expect("session contains only strings and integers")
    }

    fn decode(bytes: &[u8]) -> Option<Self> {
        let value: serde_json::Value = serde_json::from_slice(bytes).ok()?;
        if value["version"].as_u64()? != 1 {
            return None;
        }
        let mode = StartupMode::parse(value["startup"].as_str()?)?;
        let list = value["tabs"].as_array()?;
        if list.len() > crate::MAX_TABS {
            return None;
        }
        let tabs: Option<Vec<String>> = list
            .iter()
            .map(|url| {
                let url = url.as_str()?;
                (url.len() <= 8192).then(|| url.to_owned())
            })
            .collect();
        let tabs = tabs?;
        let active = usize::try_from(value["active"].as_u64()?).ok()?;
        // Only tags the dictionary actually renders are kept, so a stale or
        // hand-edited profile cannot leave the UI in half a language.
        let locale = value["locale"]
            .as_str()
            .filter(|tag| crate::i18n::SUPPORTED.contains(tag))
            .map(str::to_owned);
        Some(Self {
            mode,
            active: active.min(tabs.len().saturating_sub(1)),
            tabs,
            locale,
        })
    }
}

pub struct SessionStore {
    path: PathBuf,
    pub state: Session,
}

impl SessionStore {
    pub fn load(profile: &Path) -> Self {
        let path = profile.join("tbrowser-session.json");
        let state = (|| {
            if path.is_symlink() {
                return None;
            }
            let mut bytes = Vec::new();
            fs::File::open(&path)
                .ok()?
                .take(MAX_BYTES + 1)
                .read_to_end(&mut bytes)
                .ok()?;
            if bytes.len() as u64 > MAX_BYTES {
                return None;
            }
            Session::decode(&bytes)
        })()
        .unwrap_or_default();
        Self { path, state }
    }

    /// Atomic replacement keeps the last complete session after interruption.
    pub fn save(&self) -> io::Result<()> {
        let temporary = self
            .path
            .with_extension(format!("{}.tmp", std::process::id()));
        let mut options = OpenOptions::new();
        options.write(true).create(true).truncate(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600).custom_flags(libc::O_NOFOLLOW);
        }
        let result = (|| {
            let mut file = options.open(&temporary)?;
            file.write_all(&self.state.bytes())?;
            file.sync_all()?;
            fs::rename(&temporary, &self.path)
        })();
        if result.is_err() {
            let _ = fs::remove_file(temporary);
        }
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn restores_order_active_and_local_pages_but_rechecks_navigation() {
        let session = Session {
            mode: StartupMode::Restore,
            tabs: vec![
                "file:///etc/passwd".into(),
                "https://example.com/a?q=1#x".into(),
                HOME.into(),
                SETTINGS.into(),
            ],
            active: 2,
            locale: None,
        };
        let (tabs, active) = session.startup(None, "", None);
        assert_eq!(
            tabs,
            vec![
                "https://example.com/a?q=1#x".to_owned(),
                crate::home_url(),
                crate::settings_url()
            ]
        );
        assert_eq!(active, 1);
        let new_tab = Session {
            mode: StartupMode::NewTab,
            ..session
        };
        assert_eq!(
            new_tab.startup(None, "", None),
            (vec![crate::home_url()], 0)
        );
        assert_eq!(
            new_tab
                .startup(Some("https://example.com/explicit"), "", None)
                .0,
            vec!["https://example.com/explicit"]
        );
    }

    #[test]
    fn malformed_oversized_or_future_state_falls_back() {
        assert!(Session::decode(b"invalid").is_none());
        assert!(
            Session::decode(br#"{"version":2,"startup":"restore","tabs":[],"active":0}"#).is_none()
        );
        let mut session = Session::default();
        session.tabs = vec![HOME.into(); crate::MAX_TABS + 1];
        assert!(Session::decode(&session.bytes()).is_none());
        assert_eq!(
            Session::default().startup(None, "", None),
            (vec![crate::home_url()], 0)
        );
    }

    #[test]
    fn persistence_round_trip_and_permissions() {
        let root =
            std::env::temp_dir().join(format!("tbrowser-session-test-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let mut store = SessionStore::load(&root);
        store.state = Session {
            mode: StartupMode::NewTab,
            tabs: vec![HOME.into(), "https://example.com/".into()],
            active: 1,
            locale: None,
        };
        store.save().unwrap();
        assert_eq!(SessionStore::load(&root).state, store.state);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(
                fs::metadata(&store.path).unwrap().permissions().mode() & 0o777,
                0o600
            );
        }
        store.state.tabs.clear();
        store.state.active = 0;
        store.save().unwrap();
        assert!(SessionStore::load(&root).state.tabs.is_empty());
        fs::remove_dir_all(root).unwrap();
    }
}
