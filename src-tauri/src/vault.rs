use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// 单个 vault 的元数据，持久化到 vaults.json
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VaultEntry {
    pub id: String,
    pub name: String,
    pub path: PathBuf,
}

/// vaults.json 的根结构
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct VaultsConfig {
    pub vaults: Vec<VaultEntry>,
    pub active_id: Option<String>,
}

impl VaultsConfig {
    pub fn load(config_path: &Path) -> Self {
        std::fs::read_to_string(config_path)
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, config_path: &Path) -> std::io::Result<()> {
        if let Some(parent) = config_path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let json = serde_json::to_string_pretty(self)
            .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
        std::fs::write(config_path, json)
    }

    pub fn active_vault(&self) -> Option<&VaultEntry> {
        let id = self.active_id.as_deref()?;
        self.vaults.iter().find(|v| v.id == id)
    }
}

/// 生成唯一 vault ID（路径哈希）
pub fn vault_id_from_path(path: &Path) -> String {
    use std::collections::hash_map::DefaultHasher;
    use std::hash::{Hash, Hasher};
    let mut h = DefaultHasher::new();
    path.hash(&mut h);
    format!("{:x}", h.finish())
}
