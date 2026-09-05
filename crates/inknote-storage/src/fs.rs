use std::path::{Path, PathBuf};

use chrono::{DateTime, Utc};
use inknote_core::{FrontMatter, Note, NoteMetadata, TrashNote};
use walkdir::WalkDir;

use crate::error::{Result, StorageError};

pub struct FsStorage {
    pub notes_dir: PathBuf,
}

impl FsStorage {
    pub fn new(notes_dir: PathBuf) -> std::io::Result<Self> {
        std::fs::create_dir_all(&notes_dir)?;
        let fs = FsStorage { notes_dir };
        fs.ensure_trash_gitignored();
        Ok(fs)
    }

    /// 列出 folder 下（默认 notes_dir）所有 .md 文件，按修改时间倒序（跳过隐藏目录）
    pub fn list_notes(&self, folder: Option<&Path>) -> Result<Vec<NoteMetadata>> {
        let base = match folder {
            Some(f) if f.is_absolute() => f.to_path_buf(),
            Some(f) => self.notes_dir.join(f),
            None => self.notes_dir.clone(),
        };

        if !base.exists() {
            return Ok(Vec::new());
        }

        let mut notes = Vec::new();
        for entry in WalkDir::new(&base)
            .follow_links(false)
            .into_iter()
            .filter_entry(|e| {
                // 跳过隐藏目录（含 .trash）
                if e.depth() > 0 && e.file_type().is_dir() {
                    let name = e.file_name().to_str().unwrap_or("");
                    return !name.starts_with('.');
                }
                true
            })
            .filter_map(|e| e.ok())
            .filter(|e| e.file_type().is_file())
            .filter(|e| e.path().extension().map_or(false, |x| x == "md"))
        {
            let path = entry.into_path();
            match self.read_note(&path) {
                Ok(note) => {
                    let mut meta = NoteMetadata::from(&note);
                    if let Some(ann) = &note.front_matter.annotation {
                        let abs = self.notes_dir.join(&ann.svg_path);
                        meta.annotation_svg_path = abs.to_str().map(|s| s.to_owned());
                    }
                    notes.push(meta);
                }
                Err(e) => tracing::warn!("Skipping {:?}: {}", path, e),
            }
        }

        notes.sort_by(|a, b| b.updated_at.cmp(&a.updated_at));
        Ok(notes)
    }

    /// 列出所有子文件夹（相对于 notes_dir，排除隐藏目录）
    pub fn list_folders(&self) -> Result<Vec<String>> {
        if !self.notes_dir.exists() {
            return Ok(Vec::new());
        }
        let mut folders = Vec::new();
        for entry in WalkDir::new(&self.notes_dir)
            .follow_links(false)
            .min_depth(1)
            .into_iter()
            .filter_entry(|e| {
                let name = e.file_name().to_str().unwrap_or("");
                !name.starts_with('.')
            })
            .filter_map(|e| e.ok())
            .filter(|e| e.file_type().is_dir())
        {
            let rel = entry
                .path()
                .strip_prefix(&self.notes_dir)
                .unwrap_or(entry.path());
            folders.push(rel.to_string_lossy().replace('\\', "/"));
        }
        Ok(folders)
    }

    /// 删除空文件夹（非空则返回错误）
    pub fn delete_folder(&self, rel_path: &str) -> Result<()> {
        let folder_path = self.notes_dir.join(rel_path.trim_matches('/'));
        let has_content = std::fs::read_dir(&folder_path)
            .map_err(StorageError::Io)?
            .filter_map(|e| e.ok())
            .any(|e| !e.file_name().to_str().map_or(true, |s| s.starts_with('.')));
        if has_content {
            return Err(StorageError::Other("文件夹不为空，无法删除".to_string()));
        }
        std::fs::remove_dir(&folder_path).map_err(StorageError::Io)
    }

    fn trash_dir(&self) -> PathBuf {
        self.notes_dir.join(".trash")
    }

    /// 将笔记移入 .trash 目录（软删除）
    pub fn trash_note(&self, path: &Path) -> Result<()> {
        let original_id = self.path_to_id(path);
        let mut note = self.read_note(path)?;

        note.front_matter.trash_original_id = Some(original_id);
        note.front_matter.deleted_at_trash = Some(Utc::now());

        let trash_dir = self.trash_dir();
        std::fs::create_dir_all(&trash_dir).map_err(StorageError::Io)?;
        self.ensure_trash_gitignored();

        let original_filename = path
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("note.md");
        let ts = Utc::now().timestamp_millis();
        let trash_filename = format!("{ts}-{original_filename}");
        let trash_path = trash_dir.join(&trash_filename);

        note.path = trash_path.clone();
        note.id = format!(".trash/{trash_filename}");
        let content = render_note(&note)?;
        std::fs::write(&trash_path, content).map_err(StorageError::Io)?;
        std::fs::remove_file(path).map_err(StorageError::Io)?;
        Ok(())
    }

    /// 列出回收站中 7 天内的笔记
    pub fn list_trash(&self) -> Result<Vec<TrashNote>> {
        let trash_dir = self.trash_dir();
        if !trash_dir.exists() {
            return Ok(Vec::new());
        }
        let mut result = Vec::new();
        for entry in std::fs::read_dir(&trash_dir)
            .map_err(StorageError::Io)?
            .filter_map(|e| e.ok())
            .filter(|e| {
                e.path().extension().map_or(false, |x| x == "md")
            })
        {
            let path = entry.path();
            if let Ok(note) = self.read_note(&path) {
                if let (Some(original_id), Some(deleted_at)) = (
                    note.front_matter.trash_original_id.clone(),
                    note.front_matter.deleted_at_trash,
                ) {
                    let trash_id = path
                        .file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or("")
                        .to_string();
                    let summary = note.front_matter.summary.clone();
                    result.push(TrashNote {
                        trash_id,
                        original_id,
                        title: note.front_matter.title.clone(),
                        deleted_at,
                        tags: note.front_matter.tags.clone(),
                        summary,
                    });
                }
            }
        }
        result.sort_by(|a, b| b.deleted_at.cmp(&a.deleted_at));
        Ok(result)
    }

    /// 从回收站还原笔记
    pub fn restore_from_trash(&self, trash_id: &str) -> Result<NoteMetadata> {
        let trash_path = self.trash_dir().join(trash_id);
        let mut note = self.read_note(&trash_path)?;

        let original_id = note
            .front_matter
            .trash_original_id
            .take()
            .ok_or_else(|| StorageError::Other("回收站文件缺少 trash_original_id".to_string()))?;
        note.front_matter.deleted_at_trash = None;

        let mut restore_path = self.notes_dir.join(&original_id);
        if restore_path.exists() {
            let stem = restore_path
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("note");
            let ts = Utc::now().timestamp();
            restore_path = restore_path.with_file_name(format!("{stem}-{ts}.md"));
        }

        if let Some(parent) = restore_path.parent() {
            std::fs::create_dir_all(parent).map_err(StorageError::Io)?;
        }

        note.path = restore_path.clone();
        note.id = self.path_to_id(&restore_path);
        let content = render_note(&note)?;
        std::fs::write(&restore_path, content).map_err(StorageError::Io)?;
        std::fs::remove_file(&trash_path).map_err(StorageError::Io)?;

        Ok(NoteMetadata::from(&note))
    }

    /// 永久删除回收站中某条笔记
    pub fn purge_trash_note(&self, trash_id: &str) -> Result<()> {
        let trash_path = self.trash_dir().join(trash_id);
        std::fs::remove_file(&trash_path).map_err(|e| {
            if e.kind() == std::io::ErrorKind::NotFound {
                StorageError::NotFound(trash_path.display().to_string())
            } else {
                StorageError::Io(e)
            }
        })
    }

    /// 清理超过 7 天的回收站笔记，返回删除数量
    pub fn cleanup_old_trash(&self) -> Result<usize> {
        let trash_dir = self.trash_dir();
        if !trash_dir.exists() {
            return Ok(0);
        }
        let cutoff = Utc::now() - chrono::Duration::days(7);
        let mut count = 0;
        for entry in std::fs::read_dir(&trash_dir)
            .map_err(StorageError::Io)?
            .filter_map(|e| e.ok())
            .filter(|e| e.path().extension().map_or(false, |x| x == "md"))
        {
            let path = entry.path();
            if let Ok(note) = self.read_note(&path) {
                if let Some(deleted_at) = note.front_matter.deleted_at_trash {
                    if deleted_at < cutoff {
                        let _ = std::fs::remove_file(&path);
                        count += 1;
                    }
                }
            }
        }
        Ok(count)
    }

    fn ensure_trash_gitignored(&self) {
        let gitignore = self.notes_dir.join(".gitignore");
        let content = std::fs::read_to_string(&gitignore).unwrap_or_default();
        let mut additions = String::new();
        let entries = [
            (".trash", &[".trash", ".trash/"] as &[&str]),
            (".inknote/search-index/", &[".inknote/search-index", ".inknote/search-index/"]),
            (".inknote/agent-scratch/", &[".inknote/agent-scratch", ".inknote/agent-scratch/"]),
            (".inknote/databases/", &[".inknote/databases", ".inknote/databases/"]),
        ];
        for (line, variants) in &entries {
            if !content.lines().any(|l| variants.contains(&l.trim())) {
                additions.push_str(line);
                additions.push('\n');
            }
        }
        if !additions.is_empty() {
            let sep = if content.is_empty() || content.ends_with('\n') { "" } else { "\n" };
            let _ = std::fs::write(&gitignore, format!("{content}{sep}{additions}"));
        }
    }

    /// 读取单篇笔记，解析 front matter + 正文
    pub fn read_note(&self, path: &Path) -> Result<Note> {
        let content = std::fs::read_to_string(path)?;
        let (mut front_matter, body) = parse_front_matter(&content)?;

        let updated_at: DateTime<Utc> = std::fs::metadata(path)?
            .modified()
            .map(DateTime::from)
            .unwrap_or_else(|_| Utc::now());

        // 优先使用 front matter 中持久化的 created_at，回退到文件修改时间
        let created_at = front_matter.created_at.unwrap_or(updated_at);

        if let Some(file_title) = title_from_path(path) {
            front_matter.title = file_title;
        }

        Ok(Note {
            id: self.path_to_id(path),
            path: path.to_path_buf(),
            front_matter,
            body,
            created_at,
            updated_at,
        })
    }

    /// 将 Note 序列化为 front matter + 正文写入磁盘
    pub fn write_note(&self, note: &Note) -> Result<()> {
        if let Some(parent) = note.path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let content = render_note(note)?;
        // Write beside the target and rename only after the complete file is on
        // disk.  Agent drafts use revision checks, but an interrupted process
        // must still never leave a half-written Markdown note behind.
        let file_name = note
            .path
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("note.md");
        let temp_path = note.path.with_file_name(format!(
            ".{file_name}.{}.{}.tmp",
            std::process::id(),
            Utc::now().timestamp_nanos_opt().unwrap_or_default(),
        ));
        std::fs::write(&temp_path, content)?;
        if let Err(error) = std::fs::rename(&temp_path, &note.path) {
            let _ = std::fs::remove_file(&temp_path);
            return Err(error.into());
        }
        Ok(())
    }

    pub fn delete_note(&self, path: &Path) -> Result<()> {
        std::fs::remove_file(path).map_err(|e| {
            if e.kind() == std::io::ErrorKind::NotFound {
                StorageError::NotFound(path.display().to_string())
            } else {
                StorageError::Io(e)
            }
        })
    }

    pub fn move_note(&self, from: &Path, to: &Path) -> Result<()> {
        if let Some(parent) = to.parent() {
            std::fs::create_dir_all(parent)?;
        }
        std::fs::rename(from, to)?;
        Ok(())
    }

    pub fn path_to_id(&self, path: &Path) -> String {
        path.strip_prefix(&self.notes_dir)
            .unwrap_or(path)
            .to_string_lossy()
            .replace('\\', "/")
    }

    pub fn id_to_path(&self, id: &str) -> PathBuf {
        self.notes_dir.join(id)
    }
}

/// 从 Markdown 文本中解析 YAML front matter，返回 (FrontMatter, 正文)
fn parse_front_matter(content: &str) -> Result<(FrontMatter, String)> {
    // 统一 CRLF → LF，兼容 Windows 文件
    let normalized;
    let content: &str = if content.contains('\r') {
        normalized = content.replace("\r\n", "\n");
        &normalized
    } else {
        content
    };

    let Some(rest) = content.strip_prefix("---\n") else {
        return Ok((FrontMatter::default(), content.to_string()));
    };

    let Some(end_pos) = rest.find("\n---\n") else {
        return Ok((FrontMatter::default(), content.to_string()));
    };

    let yaml_str = &rest[..end_pos];
    let body = rest[end_pos + 5..].trim_start_matches('\n').to_string();

    let fm: FrontMatter = serde_yaml::from_str(yaml_str)
        .map_err(|e| StorageError::Yaml(e.to_string()))?;

    Ok((fm, body))
}

/// 将 Note 序列化为 "---\n<yaml>\n---\n\n<body>" 格式
fn render_note(note: &Note) -> Result<String> {
    let fm_yaml = serde_yaml::to_string(&note.front_matter)
        .map_err(|e| StorageError::Yaml(e.to_string()))?;
    Ok(format!("---\n{}---\n\n{}", fm_yaml, note.body))
}

fn title_from_path(path: &Path) -> Option<String> {
    path.file_stem()
        .and_then(|stem| stem.to_str())
        .map(str::trim)
        .filter(|stem| !stem.is_empty())
        .map(str::to_owned)
}
