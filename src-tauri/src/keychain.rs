use std::collections::HashMap;
use std::sync::Mutex;

const KEYRING_SERVICE: &str = "trilobite";
const UNIFIED_ENTRY: &str = "api_keys";

static KEY_CACHE: Mutex<Option<HashMap<String, String>>> = Mutex::new(None);

fn unified_entry() -> Result<keyring::Entry, String> {
    keyring::Entry::new(KEYRING_SERVICE, UNIFIED_ENTRY).map_err(|e| e.to_string())
}

fn read_json() -> HashMap<String, String> {
    unified_entry()
        .ok()
        .and_then(|e| e.get_password().ok())
        .and_then(|json| serde_json::from_str(&json).ok())
        .unwrap_or_default()
}

fn write_json(keys: &HashMap<String, String>) -> Result<(), String> {
    let json = serde_json::to_string(keys).map_err(|e| e.to_string())?;
    unified_entry()?.set_password(&json).map_err(|e| e.to_string())
}

fn migrate_legacy_keys() {
    let mut keys = read_json();
    let mut migrated = false;

    let known_providers = [
        "anthropic", "openai", "gemini", "deepseek", "alibaba",
        "bytedance", "groq", "xai",
    ];
    let known_search = [
        "tavily", "serper", "google", "bing", "github", "nasa", "openalex",
        "unsplash", "pexels", "pixabay",
    ];

    for name in known_providers.iter() {
        if !keys.contains_key(*name) {
            if let Ok(entry) = keyring::Entry::new(KEYRING_SERVICE, name) {
                if let Ok(password) = entry.get_password() {
                    if !password.trim().is_empty() {
                        keys.insert(name.to_string(), password);
                        migrated = true;
                        let _ = entry.delete_credential();
                    }
                }
            }
        }
    }
    for name in known_search.iter() {
        let key_name = format!("search_{name}");
        if !keys.contains_key(&key_name) {
            if let Ok(entry) = keyring::Entry::new(KEYRING_SERVICE, &key_name) {
                if let Ok(password) = entry.get_password() {
                    if !password.trim().is_empty() {
                        keys.insert(key_name, password);
                        migrated = true;
                        let _ = entry.delete_credential();
                    }
                }
            }
        }
    }

    if migrated {
        let _ = write_json(&keys);
    }
}

pub fn load_all_keys() -> HashMap<String, String> {
    let mut cache = KEY_CACHE.lock().unwrap();
    if let Some(ref keys) = *cache {
        return keys.clone();
    }
    migrate_legacy_keys();
    let keys = read_json();
    *cache = Some(keys.clone());
    keys
}

pub fn read_key(name: &str) -> Option<String> {
    load_all_keys().get(name).cloned().filter(|k| !k.trim().is_empty())
}

pub fn write_key(name: &str, value: &str) -> Result<(), String> {
    let mut cache = KEY_CACHE.lock().unwrap();
    let mut keys = cache.clone().unwrap_or_else(read_json);
    keys.insert(name.to_string(), value.to_string());
    write_json(&keys)?;
    *cache = Some(keys);
    Ok(())
}

pub fn delete_key(name: &str) -> Result<(), String> {
    let mut cache = KEY_CACHE.lock().unwrap();
    let mut keys = cache.clone().unwrap_or_else(read_json);
    keys.remove(name);
    write_json(&keys)?;
    *cache = Some(keys);
    Ok(())
}

pub fn invalidate_cache() {
    KEY_CACHE.lock().unwrap().take();
}
