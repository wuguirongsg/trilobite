//! Local bookmarks: a bounded list stored next to the session file.
//!
//! Nothing here is reachable from page content: the toolbar and the settings
//! page only send gesture-gated navigation intents that the host translates
//! into these calls.
use std::fs::{self, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

/// Keeps both the toolbar payload and the settings list bounded.
pub const MAX_BOOKMARKS: usize = 200;
const MAX_BYTES: u64 = 256 * 1024;
const MAX_URL: usize = 8192;
const MAX_TITLE: usize = 300;

/// Only real web pages are worth saving; local pages and data: URLs are not.
pub fn storeable(url: &str) -> bool {
    (url.starts_with("http://") || url.starts_with("https://")) && url.len() <= MAX_URL
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Bookmark {
    pub id: u32,
    pub title: String,
    pub url: String,
    pub added_at: u64,
}

impl Bookmark {
    fn to_value(&self) -> Value {
        json!({ "id": self.id, "title": self.title, "url": self.url, "addedAt": self.added_at })
    }

    /// Fields are read with explicit checks: a hand-edited file is untrusted.
    fn from_value(value: &Value) -> Option<Self> {
        let id = u32::try_from(value.get("id")?.as_u64()?).ok()?;
        let title = value.get("title")?.as_str()?.to_owned();
        let url = value.get("url")?.as_str()?.to_owned();
        let added_at = value.get("addedAt").and_then(Value::as_u64).unwrap_or(0);
        (id > 0 && storeable(&url) && title.chars().count() <= MAX_TITLE)
            .then_some(Self { id, title, url, added_at })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Toggle {
    Added,
    Removed,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Bookmarks {
    /// Newest first; ids are never reused so a stale panel click cannot hit a
    /// different bookmark than the one the user saw.
    pub items: Vec<Bookmark>,
}

impl Bookmarks {
    pub fn contains(&self, url: &str) -> bool {
        self.items.iter().any(|item| item.url == url)
    }

    pub fn get(&self, id: u32) -> Option<&Bookmark> {
        self.items.iter().find(|item| item.id == id)
    }

    fn next_id(&self) -> u32 {
        self.items
            .iter()
            .map(|item| item.id)
            .max()
            .unwrap_or(0)
            .saturating_add(1)
    }

    /// Add or remove the page. `None` means "refused": not a web page, or full.
    pub fn toggle(&mut self, url: &str, title: &str, added_at: u64) -> Option<Toggle> {
        if let Some(index) = self.items.iter().position(|item| item.url == url) {
            self.items.remove(index);
            return Some(Toggle::Removed);
        }
        if !storeable(url) || self.items.len() >= MAX_BOOKMARKS {
            return None;
        }
        let title = title.trim();
        let title: String = if title.is_empty() { url } else { title }
            .chars()
            .take(MAX_TITLE)
            .collect();
        self.items.insert(
            0,
            Bookmark {
                id: self.next_id(),
                title,
                url: url.to_owned(),
                added_at,
            },
        );
        Some(Toggle::Added)
    }

    pub fn remove(&mut self, id: u32) -> bool {
        match self.items.iter().position(|item| item.id == id) {
            Some(index) => {
                self.items.remove(index);
                true
            }
            None => false,
        }
    }

    pub fn clear(&mut self) -> bool {
        let had = !self.items.is_empty();
        self.items.clear();
        had
    }
}

/// JSON for the toolbar panel and the settings page. Serialization is written
/// out by hand so the crate keeps its single `serde_json` dependency.
pub fn payload(items: &[Bookmark]) -> String {
    serde_json::to_string(&serde_json::Value::Array(items.iter().map(Bookmark::to_value).collect()))
        .unwrap_or_else(|_| "[]".into())
}

pub struct BookmarkStore {
    path: PathBuf,
    pub state: Bookmarks,
}

impl BookmarkStore {
    pub fn load(profile: &Path) -> Self {
        let path = profile.join("tbrowser-bookmarks.json");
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
            Self::decode(&bytes)
        })()
        .unwrap_or_default();
        Self { path, state }
    }

    /// Saved entries are revalidated on load: a hand-edited file must not turn
    /// into a `javascript:` click target.
    fn decode(bytes: &[u8]) -> Option<Bookmarks> {
        let value: Value = serde_json::from_slice(bytes).ok()?;
        if value.get("version")?.as_u64()? != 1 {
            return None;
        }
        let items = value
            .get("items")?
            .as_array()?
            .iter()
            .filter_map(Bookmark::from_value)
            .take(MAX_BOOKMARKS)
            .collect();
        Some(Bookmarks { items })
    }

    fn bytes(&self) -> Vec<u8> {
        let items = serde_json::Value::Array(self.state.items.iter().map(Bookmark::to_value).collect());
        serde_json::to_vec_pretty(&json!({ "version": 1, "items": items }))
            .expect("bookmarks contain only strings and integers")
    }

    /// Atomic replacement keeps the last complete list after interruption.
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
            file.write_all(&self.bytes())?;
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
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_profile(name: &str) -> PathBuf {
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("tbrowser-bookmarks-{name}-{stamp}"));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn toggle_adds_newest_first_and_removes_the_same_page() {
        let mut list = Bookmarks::default();
        assert_eq!(
            list.toggle("https://example.com/a", "A", 1),
            Some(Toggle::Added)
        );
        assert_eq!(
            list.toggle("https://example.com/b", "B", 2),
            Some(Toggle::Added)
        );
        assert_eq!(list.items[0].url, "https://example.com/b");
        assert!(list.contains("https://example.com/a"));
        assert_eq!(
            list.toggle("https://example.com/a", "", 3),
            Some(Toggle::Removed)
        );
        assert_eq!(list.items.len(), 1);
        assert!(list.items[0].id > 0);
    }

    #[test]
    fn refuses_local_and_oversized_pages_and_stops_at_the_limit() {
        let mut list = Bookmarks::default();
        assert!(list.toggle("tbrowser://newtab", "x", 1).is_none());
        assert!(list.toggle("data:text/html,x", "x", 1).is_none());
        assert!(list.toggle("javascript:alert(1)", "x", 1).is_none());
        assert!(list
            .toggle(&format!("https://example.com/{}", "a".repeat(9000)), "x", 1)
            .is_none());
        for index in 0..MAX_BOOKMARKS {
            assert!(list
                .toggle(&format!("https://example.com/{index}"), "t", 1)
                .is_some());
        }
        assert_eq!(list.items.len(), MAX_BOOKMARKS);
        assert!(list.toggle("https://example.com/overflow", "t", 1).is_none());
        let first = list.items[0].id;
        assert!(list.remove(first));
        assert!(list.toggle("https://example.com/overflow", "t", 1).is_some());
    }

    #[test]
    fn payload_is_json_the_panel_can_parse() {
        let mut list = Bookmarks::default();
        list.toggle("https://example.com/", "例子 <b>", 7);
        let payload = payload(&list.items);
        assert!(payload.contains("\"addedAt\":7"));
        assert!(payload.contains("\"title\":\"例子 <b>\""));
    }

    #[test]
    fn rounds_trip_through_disk_and_revalidates_hostile_entries() {
        let profile = temp_profile("roundtrip");
        let mut store = BookmarkStore::load(&profile);
        assert!(store.state.items.is_empty());
        store.state.toggle("https://example.com/", "例子", 7);
        store.save().unwrap();

        let reloaded = BookmarkStore::load(&profile);
        assert_eq!(reloaded.state.items.len(), 1);
        assert_eq!(reloaded.state.items[0].title, "例子");
        assert_eq!(reloaded.state.items[0].added_at, 7);

        // A hand-edited file with a dangerous scheme is dropped on load.
        let hostile = br#"{"version":1,"items":[{"id":1,"title":"x","url":"javascript:alert(1)","addedAt":0},{"id":2,"title":"ok","url":"https://ok.example/","addedAt":1}]}"#;
        fs::write(profile.join("tbrowser-bookmarks.json"), hostile).unwrap();
        let cleaned = BookmarkStore::load(&profile);
        assert_eq!(cleaned.state.items.len(), 1);
        assert_eq!(cleaned.state.items[0].url, "https://ok.example/");
        let _ = fs::remove_dir_all(profile);
    }
}
