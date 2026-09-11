use std::fs;
use std::path::{Path, PathBuf};

use trilobite_capability::GitStorage;

const LEGACY_MARKER_RELATIVE_PATH: &str = ".inknote/onboarding-guide-initialized";
const GUIDE_ZH: &str = "getting-started.zh-CN.md";
const GUIDE_EN: &str = "getting-started.en-US.md";
const NOTE_ZH: &str = "欢迎使用 Trilobite.md";
const NOTE_EN: &str = "Welcome to Trilobite.md";

/// Seed the built-in guide exactly once for an empty Vault.
///
/// A stable marker records that the Vault has already been considered. Existing Vaults are
/// marked without receiving a guide, so deleting all of their notes later does not recreate it.
pub fn ensure_getting_started_guide(
    root: &Path,
    git: &GitStorage,
    resource_dir: &Path,
    language: &str,
    marker: &Path,
) -> Result<bool, String> {
    let legacy_marker = root.join(LEGACY_MARKER_RELATIVE_PATH);
    if marker.exists() || legacy_marker.exists() {
        return Ok(false);
    }

    let marker_parent = marker
        .parent()
        .ok_or_else(|| "invalid onboarding marker path".to_string())?;
    fs::create_dir_all(marker_parent)
        .map_err(|e| format!("failed to create onboarding state directory: {e}"))?;

    if contains_visible_markdown(root)? {
        fs::write(&marker, "skipped-existing-vault\n")
            .map_err(|e| format!("failed to record onboarding state: {e}"))?;
        return Ok(false);
    }

    let is_chinese = language.to_ascii_lowercase().starts_with("zh");
    let (resource_name, note_name) = if is_chinese {
        (GUIDE_ZH, NOTE_ZH)
    } else {
        (GUIDE_EN, NOTE_EN)
    };
    let source = resolve_guide_resource(resource_dir, resource_name).ok_or_else(|| {
        format!(
            "bundled onboarding guide not found: {resource_name} (resource dir: {})",
            resource_dir.display()
        )
    })?;
    let content = fs::read_to_string(&source)
        .map_err(|e| format!("failed to read onboarding guide {}: {e}", source.display()))?;
    if !content.starts_with("---\n") || !content.contains("\n# ") {
        return Err(format!(
            "bundled onboarding guide is not valid Trilobite Markdown: {}",
            source.display()
        ));
    }

    let destination = root.join(note_name);
    let temporary = root.join(".onboarding-guide.tmp");
    fs::write(&temporary, content).map_err(|e| format!("failed to stage onboarding guide: {e}"))?;
    fs::rename(&temporary, &destination).map_err(|e| {
        let _ = fs::remove_file(&temporary);
        format!("failed to install onboarding guide: {e}")
    })?;

    if let Err(error) = git.auto_commit(
        Path::new(note_name),
        "docs: add Trilobite getting started guide",
    ) {
        let _ = fs::remove_file(&destination);
        return Err(format!("failed to commit onboarding guide: {error}"));
    }

    fs::write(&marker, "guide-created\n")
        .map_err(|e| format!("failed to record onboarding state: {e}"))?;
    Ok(true)
}

fn contains_visible_markdown(root: &Path) -> Result<bool, String> {
    let entries = fs::read_dir(root)
        .map_err(|e| format!("failed to inspect Vault {}: {e}", root.display()))?;
    for entry in entries {
        let entry = entry.map_err(|e| format!("failed to inspect Vault entry: {e}"))?;
        let path = entry.path();
        let file_name = entry.file_name();
        let name = file_name.to_string_lossy();
        if name.starts_with('.') {
            continue;
        }
        let file_type = entry
            .file_type()
            .map_err(|e| format!("failed to inspect {}: {e}", path.display()))?;
        if file_type.is_dir() {
            if contains_visible_markdown(&path)? {
                return Ok(true);
            }
        } else if file_type.is_file()
            && path
                .extension()
                .and_then(|ext| ext.to_str())
                .is_some_and(|ext| ext.eq_ignore_ascii_case("md"))
        {
            return Ok(true);
        }
    }
    Ok(false)
}

fn resolve_guide_resource(resource_dir: &Path, name: &str) -> Option<PathBuf> {
    let candidates = [
        resource_dir.join("onboarding").join(name),
        resource_dir.join("resources").join("onboarding").join(name),
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("resources")
            .join("onboarding")
            .join(name),
    ];
    candidates.into_iter().find(|path| path.is_file())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn test_root(label: &str) -> PathBuf {
        std::env::temp_dir().join(format!(
            "tlb-onboarding-{label}-{}",
            uuid::Uuid::new_v4()
        ))
    }

    fn write_test_resources(root: &Path) {
        let dir = root.join("resources").join("onboarding");
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join(GUIDE_ZH),
            "---\ntitle: 欢迎使用 Trilobite\nsource_type: manual\n---\n\n# 欢迎使用 Trilobite\n",
        )
        .unwrap();
        fs::write(
            dir.join(GUIDE_EN),
            "---\ntitle: Welcome to Trilobite\nsource_type: manual\n---\n\n# Welcome to Trilobite\n",
        )
        .unwrap();
    }

    #[test]
    fn empty_vault_gets_localized_guide_once() {
        let root = test_root("empty");
        let vault_dir = root.join("vault");
        fs::create_dir_all(&vault_dir).unwrap();
        write_test_resources(&root);
        let git = GitStorage::open_or_init(&vault_dir).unwrap();

        let marker = root.join("onboarding-marker");
        assert!(ensure_getting_started_guide(&vault_dir, &git, &root, "zh-CN", &marker).unwrap());
        assert!(vault_dir.join(NOTE_ZH).is_file());
        assert!(marker.is_file());
        assert!(!ensure_getting_started_guide(&vault_dir, &git, &root, "zh-CN", &marker).unwrap());

        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn existing_vault_is_marked_without_guide_and_never_reseeded() {
        let root = test_root("existing");
        let vault_dir = root.join("vault");
        fs::create_dir_all(vault_dir.join("folder")).unwrap();
        fs::write(vault_dir.join("folder").join("Existing.md"), "# Existing\n").unwrap();
        write_test_resources(&root);
        let git = GitStorage::open_or_init(&vault_dir).unwrap();

        let marker = root.join("onboarding-marker");
        assert!(!ensure_getting_started_guide(&vault_dir, &git, &root, "en-US", &marker).unwrap());
        assert!(!vault_dir.join(NOTE_EN).exists());
        fs::remove_file(vault_dir.join("folder").join("Existing.md")).unwrap();
        assert!(!ensure_getting_started_guide(&vault_dir, &git, &root, "en-US", &marker).unwrap());
        assert!(!vault_dir.join(NOTE_EN).exists());

        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn non_chinese_locale_gets_english_guide() {
        let root = test_root("english");
        let vault_dir = root.join("vault");
        fs::create_dir_all(&vault_dir).unwrap();
        write_test_resources(&root);
        let git = GitStorage::open_or_init(&vault_dir).unwrap();

        let marker = root.join("onboarding-marker");
        assert!(ensure_getting_started_guide(&vault_dir, &git, &root, "en-US", &marker).unwrap());
        assert!(vault_dir.join(NOTE_EN).is_file());
        assert!(!vault_dir.join(NOTE_ZH).exists());

        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn bundled_guides_parse_as_tlb_notes() {
        let root = test_root("parse");
        let vault_dir = root.join("vault");
        fs::create_dir_all(&vault_dir).unwrap();
        let bundled_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("resources")
            .join("onboarding");

        let zh_path = vault_dir.join(NOTE_ZH);
        let en_path = vault_dir.join(NOTE_EN);
        fs::copy(bundled_dir.join(GUIDE_ZH), &zh_path).unwrap();
        fs::copy(bundled_dir.join(GUIDE_EN), &en_path).unwrap();
        let zh = fs::read_to_string(&zh_path).unwrap();
        let en = fs::read_to_string(&en_path).unwrap();
        assert!(zh.contains("title: 欢迎使用 Trilobite"));
        assert!(en.contains("title: Welcome to Trilobite"));
        assert!(zh.contains("## 先完成这 5 件事"));
        assert!(en.contains("## Start with these five actions"));
        assert!(zh.contains("## 8. 设置：应该配置哪些内容"));
        assert!(zh.contains("AI 深度采集"));
        assert!(zh.contains("六个项目页面分别做什么"));
        assert!(en.contains("## 8. Settings reference"));
        assert!(en.contains("AI Deep Capture"));
        assert!(en.contains("The six Project tabs"));

        fs::remove_dir_all(root).unwrap();
    }
}
